#!/usr/bin/env python3
"""PreInvocation hook (Agy Cortex v4.1 · Pull-First, zero push-flashback noise):
1. Steady-state fast path: invocationNum > 0 -> 0 injection, 0 disk writes (KV-cache friendly).
2. Subagent guard: skip background subagents / Swarm workers.
3. /compact self-healing: re-anchor dual cards (00-Core.md + 00-Radar.md) + recent self user turns.
4. Parallel-session live delta sync: lightweight stat-gated incremental sync of other windows' updates.

Note: Push-based automatic keyword/semantic/wikilink flashbacks were intentionally removed in v4.1.
Memory retrieval is Pull-First: the main agent calls `memory_tool.py search` on demand using the
zero-dependency SQLite FTS5 full-text index + 01-Profile/facts.md + recent 98-Inbox/.
"""

from __future__ import annotations

from typing import Any

from hook_common import (
    MAX_DELTA_WM_CHARS,
    emit_json,
    get_latest_inbox_mtime,
    load_impressions_text,
    load_self_recent_turns,
    load_working_memory,
    read_conversation_signals,
    read_runtime,
    read_stdin_event,
    write_runtime,
)


def run_pre_invocation(event: dict[str, Any]) -> dict[str, Any]:
    # Fast path 1: steady-state tool loop -> 0 injection, 0 disk I/O
    inv_num = event.get("invocationNum", 0)
    try:
        if int(inv_num) > 0:
            return {}
    except (TypeError, ValueError):
        pass

    conv_id = str(event.get("conversationId") or "").strip()
    if not conv_id:
        return {}

    # Fast path 2: skip subagents / Swarm workers + check /compact checkpoint
    signals = read_conversation_signals(event, check_subagent=True, check_compact=True)
    if signals["is_subagent"]:
        return {}

    runtime = read_runtime(conv_id)
    last_compact = str(runtime.get("last_compact_marker") or "")
    curr_compact = str(signals.get("compact_marker") or "")
    prev_user_input = str(runtime.get("last_user_input") or "")
    curr_user_input = str(event.get("lastUserInput") or "").strip()

    inject_parts: list[str] = []
    dirty = False

    # 1. /compact self-healing: re-anchor dual cards + recover latest self user turns
    if curr_compact and curr_compact != last_compact:
        msg, digest = load_impressions_text(reason="compact")
        if msg:
            inject_parts.append(msg)
            runtime["impressions_hash"] = digest
        self_recent = load_self_recent_turns(conv_id, max_turns=2)
        if self_recent:
            inject_parts.append(self_recent)
        runtime["last_compact_marker"] = curr_compact
        dirty = True

    # 2. Parallel-session live delta sync (runs on every fresh invocationNum==0 turn,
    #    even when user repeats a short prompt like "continue" / "继续")
    latest_mtime = get_latest_inbox_mtime()
    last_wm_mtime = float(runtime.get("last_wm_mtime") or 0.0)
    last_wm_ts = float(runtime.get("last_wm_ts") or 0.0)
    if latest_mtime > last_wm_mtime:
        wm_delta, new_wm_ts = load_working_memory(
            exclude_conv_id=conv_id,
            since_ts=last_wm_ts,
            max_total_chars=MAX_DELTA_WM_CHARS,
            mode="delta",
        )
        if wm_delta:
            inject_parts.append(wm_delta)
        if new_wm_ts > last_wm_ts:
            runtime["last_wm_ts"] = new_wm_ts
        runtime["last_wm_mtime"] = latest_mtime
        dirty = True

    if curr_user_input and curr_user_input != prev_user_input:
        runtime["last_user_input"] = curr_user_input
        dirty = True

    if dirty:
        write_runtime(conv_id, runtime)

    if not inject_parts:
        return {}

    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": "\n\n---\n\n".join(inject_parts)
                }
            }
        ]
    }


def main() -> None:
    try:
        event = read_stdin_event()
        if not event:
            emit_json({})
            return
        emit_json(run_pre_invocation(event))
    except Exception:
        # Strict Fail-Open: never block model invocation
        emit_json({})


if __name__ == "__main__":
    main()
