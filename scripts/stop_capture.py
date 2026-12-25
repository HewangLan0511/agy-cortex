#!/usr/bin/env python3
"""Stop hook (v2.3):
- Skips background subagents / Swarm workers so inbox stays clean.
- Incrementally captures denoised conversation snippets into per-conversation sharded
  98-Inbox/YYYY-MM-DD/<convId8>.jsonl (eliminates concurrent multi-window write races).
- Settles implicit feedback for Tier-2 subconscious bookmarks shown in this turn:
  inspects new tool_calls (`read_file`, `memory_tool.py`) to mark each pending bookmark
  as opened (positive reinforcement) or ignored (soft cooldown after 3 consecutive misses).
- Uses per-conversation sharded runtime JSON with atomic writes (single-writer safe).
"""

from __future__ import annotations

import datetime
import json
import re
from pathlib import Path
from typing import Any

from hook_common import (
    INBOX_DIR,
    VAULT_DIR,
    emit_json,
    load_legacy_cursor,
    read_conversation_signals,
    read_runtime,
    read_stdin_event,
    write_runtime,
)

USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)
MAX_USER_CHARS = 500
MAX_MODEL_CHARS = 600


def _unwrap_tool_arg_str(val: Any) -> str:
    """Unwrap potentially JSON-quoted string values stored in transcript tool_calls args."""
    if not isinstance(val, str):
        return ""
    s = val.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        try:
            decoded = json.loads(s)
            if isinstance(decoded, str):
                return decoded.strip()
        except Exception:
            return s.strip('"')
    return s


def _collect_accessed_vault_paths(tool_calls: Any, vault_dir: Path) -> set[str]:
    """Extract normalized vault-relative paths accessed by read_file or memory CLI in this turn."""
    accessed: set[str] = set()
    if not isinstance(tool_calls, list):
        return accessed
    vault_prefix = str(vault_dir).replace("\\", "/").rstrip("/").lower() + "/"

    for tc in tool_calls:
        if not isinstance(tc, dict):
            continue
        name = str(tc.get("name") or "").lower()
        args = tc.get("args")
        if not isinstance(args, dict):
            continue

        if name in ("read_file", "view_file", "edit_file", "write_file"):
            raw_path = _unwrap_tool_arg_str(args.get("Path") or args.get("path") or args.get("AbsolutePath"))
            if not raw_path:
                continue
            norm = raw_path.replace("\\", "/")
            low = norm.lower()
            if low.startswith(vault_prefix):
                accessed.add(low[len(vault_prefix):])
            else:
                accessed.add(Path(norm).name.lower())
        elif name == "run_command":
            cmd = _unwrap_tool_arg_str(args.get("CommandLine") or args.get("command"))
            if "memory_tool.py" in cmd.lower() or "agy-hippocampus" in cmd.lower():
                norm_cmd = cmd.replace("\\", "/").lower()
                for m in re.findall(r"(?:01-profile|02-projects|03-decisions|99-archive)/[a-z0-9._\-]+\.md", norm_cmd):
                    accessed.add(m)
    return accessed


def clean_user_text(raw: str) -> str:
    m = USER_REQ_RE.search(raw)
    text = m.group(1) if m else raw
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > MAX_USER_CHARS:
        text = text[:MAX_USER_CHARS] + "..."
    return text


def clean_model_text(raw: str) -> str:
    text = re.sub(r"```[\s\S]*?```", "[code]", raw)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > MAX_MODEL_CHARS:
        text = text[:MAX_MODEL_CHARS] + "..."
    return text


def main() -> None:
    try:
        event = read_stdin_event()
        if not event:
            emit_json({})
            return

        # Skip background subagents / Swarm workers
        signals = read_conversation_signals(event, check_subagent=True, check_compact=False)
        if signals["is_subagent"]:
            emit_json({})
            return

        conv_id = str(event.get("conversationId") or "").strip()
        transcript_path = str(event.get("transcriptPath") or "").strip()
        workspaces = event.get("workspacePaths") or []
        workspace = workspaces[0] if workspaces else ""

        if not conv_id or not transcript_path:
            emit_json({})
            return

        tpath = Path(transcript_path)
        if not tpath.is_file():
            emit_json({})
            return

        runtime = read_runtime(conv_id)
        if "stop_last_step" in runtime:
            last_step = int(runtime["stop_last_step"])
        else:
            last_step = load_legacy_cursor(conv_id)

        max_step = last_step
        entries = []
        accessed_paths: set[str] = set()

        with tpath.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    step = json.loads(line)
                except Exception:
                    continue

                idx = step.get("step_index")
                if not isinstance(idx, int) or idx <= last_step:
                    continue
                if idx > max_step:
                    max_step = idx

                stype = step.get("type", "")
                created_at = step.get("created_at", "")

                if stype == "USER_INPUT":
                    content = step.get("content", "")
                    if isinstance(content, str):
                        cleaned = clean_user_text(content)
                        if cleaned:
                            entries.append({
                                "ts": created_at,
                                "conv": conv_id[:8],
                                "ws": workspace,
                                "step": idx,
                                "role": "user",
                                "text": cleaned,
                            })
                elif stype == "PLANNER_RESPONSE":
                    if step.get("tool_calls"):
                        accessed_paths.update(_collect_accessed_vault_paths(step.get("tool_calls"), VAULT_DIR))
                        continue
                    content = step.get("content") or step.get("response") or ""
                    if isinstance(content, str):
                        cleaned = clean_model_text(content)
                        if cleaned:
                            entries.append({
                                "ts": created_at,
                                "conv": conv_id[:8],
                                "ws": workspace,
                                "step": idx,
                                "role": "assistant",
                                "text": cleaned,
                            })

        if entries:
            today = datetime.datetime.now().strftime("%Y-%m-%d")
            day_dir = INBOX_DIR / today
            day_dir.mkdir(parents=True, exist_ok=True)
            out_file = day_dir / f"{conv_id[:8]}.jsonl"
            with out_file.open("a", encoding="utf-8") as out:
                for item in entries:
                    out.write(json.dumps(item, ensure_ascii=False) + "\n")

        runtime_dirty = False
        pending_bms = runtime.get("pending_bookmarks")
        if isinstance(pending_bms, list) and pending_bms and max_step > last_step:
            settled = []
            for bm in pending_bms:
                if not isinstance(bm, dict):
                    continue
                rel_p = str(bm.get("rel_path") or "").replace("\\", "/").lstrip("./")
                rel_low = rel_p.lower()
                fname_low = Path(rel_p).name.lower() if rel_p else ""
                opened = bool(rel_low and (rel_low in accessed_paths or (fname_low and fname_low in accessed_paths)))
                settled.append(
                    {
                        "target_key": bm.get("target_key", ""),
                        "channel": bm.get("channel", "semantic"),
                        "rel_path": rel_p,
                        "title": bm.get("title", rel_p),
                        "opened": opened,
                    }
                )
            if settled:
                try:
                    import semantic_index as si

                    si.settle_bookmark_feedback(settled, vault_dir=VAULT_DIR)
                except Exception:
                    pass
            runtime["pending_bookmarks"] = []
            runtime_dirty = True

        if max_step > last_step or "stop_last_step" not in runtime:
            runtime["stop_last_step"] = max_step
            runtime_dirty = True

        if runtime_dirty:
            write_runtime(conv_id, runtime)

        emit_json({})
    except Exception:
        # Strict Fail-Open
        emit_json({})


if __name__ == "__main__":
    main()
