#!/usr/bin/env python3
"""Stop hook (Agy Cortex v4.0):
- Skips background subagents / Swarm workers so inbox stays clean.
- Incrementally captures denoised conversation snippets + clean query-stripped URLs
  (including BROWSER_HOST_FACTS visited origins) into per-conversation sharded
  98-Inbox/YYYY-MM-DD/<convId8>.jsonl (eliminates concurrent multi-window write races).
- Settles implicit feedback for Tier-2 reference bookmarks shown in this turn:
  inspects new tool_calls (`read_file`, `memory_tool.py`) to mark each pending bookmark
  as opened (positive reinforcement) or ignored (soft cooldown after 3 consecutive misses).
- Deterministic disposable-artifacts sentinel (zero extra processes): inspects current
  session's `scratch/_disposable/` (never follows symlinks/junctions), always clears
  stale signatures when missing/empty, and reminds once per unique file set on clean
  stop (`NO_TOOL_CALL` and `not continuationActive`) to recycle via OS Trash/Recycle Bin.
  Opt out via `AGY_CORTEX_DISPOSABLE_SENTINEL=0` (or legacy `NIGHT_INDEX_DISPOSABLE_SENTINEL=0` / `AGY_DISPOSABLE_SENTINEL=0`).
- Uses per-conversation sharded runtime JSON with atomic writes (single-writer safe).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from hook_common import (
    INBOX_DIR,
    VAULT_DIR,
    emit_json,
    extract_clean_urls,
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
            if any(tok in cmd.lower() for tok in ("memory_tool.py", "agy-cortex", "night-index", "agy-hippocampus")):
                norm_cmd = cmd.replace("\\", "/").lower()
                for m in re.findall(r"(?:01-profile|02-projects|03-decisions|99-archive)/[a-z0-9._\-]+\.md", norm_cmd):
                    accessed.add(m)
    return accessed


URL_SENSITIVE_SUFFIX_RE = re.compile(r"(https?://[A-Za-z0-9.-]+(?::\d+)?(?:/[A-Za-z0-9._~:/@!$&+,\;=%-]*)?)[?#][^\s\"'`<>)\]]+", re.IGNORECASE)


def _strip_url_queries(text: str) -> str:
    """Strip ?query and #fragment from http(s) URLs in captured text to prevent token/secret leakage."""
    return URL_SENSITIVE_SUFFIX_RE.sub(r"\1", text)


def clean_user_text(raw: str) -> str:
    m = USER_REQ_RE.search(raw)
    text = m.group(1) if m else raw
    text = _strip_url_queries(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > MAX_USER_CHARS:
        text = text[:MAX_USER_CHARS] + "..."
    return text


def clean_model_text(raw: str) -> str:
    text = re.sub(r"```[\s\S]*?```", "[code]", raw)
    text = _strip_url_queries(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > MAX_MODEL_CHARS:
        text = text[:MAX_MODEL_CHARS] + "..."
    return text


def _sentinel_enabled() -> bool:
    for var in ("AGY_CORTEX_DISPOSABLE_SENTINEL", "NIGHT_INDEX_DISPOSABLE_SENTINEL", "AGY_DISPOSABLE_SENTINEL"):
        if var in os.environ:
            raw = str(os.environ.get(var, "1")).strip().lower()
            return raw not in ("0", "false", "no", "off")
    return True


def _is_link_or_junction(path: Path) -> bool:
    """Detect symlinks and Windows NTFS junctions without following them."""
    try:
        if path.is_symlink():
            return True
        isjunction = getattr(os.path, "isjunction", None)
        if callable(isjunction) and isjunction(str(path)):
            return True
    except Exception:
        return True
    return False


def _scan_disposable_dir(disposable_dir: Path) -> tuple[list[str], str]:
    """Scan scratch/_disposable/ safely (never traverses symlinks/junctions; skips dot-hidden).
    Returns (sorted_rel_paths, sha1_sig_12). Empty list & '' when absent or empty.
    """
    if not disposable_dir.exists() or _is_link_or_junction(disposable_dir) or not disposable_dir.is_dir():
        return [], ""

    records: list[tuple[str, int, int]] = []
    root_str = str(disposable_dir)
    for cur_root, dirnames, filenames in os.walk(root_str, topdown=True, followlinks=False):
        cur_path = Path(cur_root)
        safe_dirs = []
        for d in sorted(dirnames):
            if d.startswith("."):
                continue
            dp = cur_path / d
            if _is_link_or_junction(dp):
                continue
            safe_dirs.append(d)
        dirnames[:] = safe_dirs

        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            fp = cur_path / fn
            if _is_link_or_junction(fp):
                continue
            try:
                st = os.lstat(str(fp))
            except Exception:
                continue
            rel = fp.relative_to(disposable_dir).as_posix()
            records.append((rel, int(st.st_size), int(st.st_mtime_ns)))

    if not records:
        return [], ""

    records.sort(key=lambda r: r[0])
    h = hashlib.sha1()
    for rel, size, mtime_ns in records:
        h.update(f"{rel}|{size}|{mtime_ns}\n".encode("utf-8", errors="replace"))
    return [r[0] for r in records], h.hexdigest()[:12]


def _evaluate_disposable_sentinel(
    event: dict[str, Any], runtime: dict[str, Any]
) -> tuple[dict[str, Any], bool]:
    """Inspect scratch/_disposable/ and maintain per-conversation reminder signature.
    Returns (stop_hook_response, runtime_modified). Strict fail-open.
    """
    try:
        if not _sentinel_enabled():
            return {}, False
        artifact_dir = str(event.get("artifactDirectoryPath") or "").strip()
        if not artifact_dir:
            return {}, False
        disposable_dir = Path(artifact_dir) / "scratch" / "_disposable"
        rel_files, sig = _scan_disposable_dir(disposable_dir)

        # Always clear stale signature whenever the folder is absent or empty
        if not rel_files:
            if "disposable_reminded_sig" in runtime:
                runtime.pop("disposable_reminded_sig", None)
                return {}, True
            return {}, False

        # Only remind on a clean normal stop, never during continuation or abnormal exit
        term_reason = str(event.get("terminationReason") or "").strip()
        continuation_active = bool(event.get("continuationActive"))
        if term_reason != "NO_TOOL_CALL" or continuation_active:
            return {}, False

        last_sig = str(runtime.get("disposable_reminded_sig") or "")
        if sig == last_sig:
            return {}, False

        runtime["disposable_reminded_sig"] = sig
        sample = ", ".join(rel_files[:4])
        if len(rel_files) > 4:
            sample += f" (+{len(rel_files) - 4} more)"
        reason = (
            f"[Agy Cortex · Disposable Sentinel] {len(rel_files)} leftover file(s) detected in "
            f"`scratch/_disposable/` ({sample}). If verification is complete and these files "
            f"are no longer needed for user review, move them reversibly to the OS Trash / "
            f"Recycle Bin before finishing (if moving to Trash fails, keep the originals and "
            f"report it — never fall back to hard delete). If intentionally retained for user "
            f"inspection, state so briefly and finish."
        )
        return {"decision": "continue", "reason": reason}, True
    except Exception:
        return {}, False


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
        if not isinstance(runtime, dict):
            runtime = {}
        if "stop_last_step" in runtime:
            try:
                last_step = int(runtime["stop_last_step"])
            except Exception:
                last_step = load_legacy_cursor(conv_id)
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
                        urls = extract_clean_urls(content, max_items=3)
                        if cleaned:
                            rec: dict[str, Any] = {
                                "ts": created_at,
                                "conv": conv_id[:8],
                                "ws": workspace,
                                "step": idx,
                                "role": "user",
                                "text": cleaned,
                            }
                            if urls:
                                rec["urls"] = urls
                            entries.append(rec)
                elif stype == "SYSTEM":
                    content = step.get("content", "")
                    if isinstance(content, str) and "BROWSER_HOST_FACTS" in content:
                        sys_urls = extract_clean_urls(content, max_items=3)
                        if sys_urls and entries:
                            prev_u = list(entries[-1].get("urls") or [])
                            for u in sys_urls:
                                if u not in prev_u:
                                    prev_u.append(u)
                            entries[-1]["urls"] = prev_u[:4]
                elif stype == "PLANNER_RESPONSE":
                    if step.get("tool_calls"):
                        accessed_paths.update(_collect_accessed_vault_paths(step.get("tool_calls"), VAULT_DIR))
                        continue
                    content = step.get("content") or step.get("response") or ""
                    if isinstance(content, str):
                        cleaned = clean_model_text(content)
                        urls = extract_clean_urls(content, max_items=3)
                        if cleaned:
                            rec = {
                                "ts": created_at,
                                "conv": conv_id[:8],
                                "ws": workspace,
                                "step": idx,
                                "role": "assistant",
                                "text": cleaned,
                            }
                            if urls:
                                rec["urls"] = urls
                            entries.append(rec)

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

        # Evaluate scratch/_disposable/ sentinel AFTER inbox capture & cursor advance
        stop_response, sentinel_dirty = _evaluate_disposable_sentinel(event, runtime)
        if sentinel_dirty:
            runtime_dirty = True

        if runtime_dirty:
            write_runtime(conv_id, runtime)

        emit_json(stop_response)
    except Exception:
        # Strict Fail-Open
        emit_json({})


if __name__ == "__main__":
    main()
