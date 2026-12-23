#!/usr/bin/env python3
"""PreInvocation hook (v2.2):
1. Steady-state fast path: invocationNum > 0 -> 0 injection, 0 disk writes (KV-cache friendly).
2. Subagent guard: skip background subagents / Swarm workers.
3. /compact self-healing: re-anchor dual cards (00-Core.md + 00-Radar.md) + recent self user turns.
4. Parallel-session live delta sync: lightweight stat-gated incremental sync of other windows' updates.
5. High-precision single-shot deduplicated flashback (respecting optional `until` expiry):
   - Stage 1 (0ms): high-precision keyword & colloquial alias matching (generic single-word guards).
   - Stage 2 (<2ms, pure SQLite): explicit [[wikilink]] 1-hop neighbor ONLY (max 1 neighbor).
   Optional local ONNX semantic search is reserved strictly for explicit on-demand `recall`/`search`.
"""

from __future__ import annotations

import datetime
import hashlib
import re
from pathlib import Path
from typing import Any

from hook_common import (
    MAX_DELTA_WM_CHARS,
    VAULT_DIR,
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

FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
TOKEN_SPLIT_RE = re.compile(r"[\s,，、/|()（）\[\]《》「」【】`\"':：;；·\-_]+")

# Too generic words that should never trigger a flashback on their own
STOP_TRIGGERS = {
    "project", "projects", "plugin", "plugins", "memory", "memories", "readme",
    "active", "done", "archived", "archive", "decision", "decisions", "daily",
    "task", "tasks", "note", "notes", "work", "test", "code", "file", "files",
    "python", "node", "git", "windows", "macos", "linux", "local", "tool", "tools",
    "script", "google", "drive", "upload", "login", "backup", "cache", "update",
    "install", "error", "issue", "debug", "build", "config", "system", "desktop",
    "model", "antigravity", "hippocampus", "项目", "插件", "记忆", "记录", "决策",
    "备忘", "归档", "笔记", "文件", "问题", "方案", "设置", "配置", "系统",
    "上传", "云盘", "脚本", "清理", "备份", "缓存", "边界", "策略", "优化",
    "报错", "修复", "升级", "安装", "卸载", "登录", "权限", "路径", "目录",
    "界面", "皮肤", "报告", "定位", "规范", "分工", "协作", "模式", "环境",
    "桌面", "手机", "网页", "浏览器", "账号", "链接", "下载", "避坑", "排查",
}

MAX_FLASHBACK_ITEMS = 2
MAX_FLASHBACK_TOTAL_CHARS = 900
MAX_SINGLE_SNIPPET_CHARS = 420
MAX_RELATED_SNIPPET_CHARS = 260

ASSOC_MIN_STRENGTH = 0.80

UNTIL_TAG_RE = re.compile(r"\[until:(\d{4}-\d{2}-\d{2})\]", re.IGNORECASE)


def _is_until_expired(until_raw: str | None, today_iso: str) -> bool:
    if not until_raw:
        return False
    s = until_raw.strip()[:10]
    try:
        cleaned = datetime.date.fromisoformat(s).isoformat()
    except ValueError:
        return False
    return today_iso > cleaned


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    return meta, text[m.end() :]


def _clean_list_field(raw: str) -> list[str]:
    if not raw:
        return []
    inner = raw.strip().strip("[]")
    return [p.strip().strip('"').strip("'") for p in re.split(r"[,，]", inner) if p.strip()]


def _extract_triggers_from_note(path: Path, meta: dict[str, str]) -> list[str]:
    triggers: list[str] = []

    # 1. Explicit keywords / colloquial aliases in YAML frontmatter (highest precision)
    for key in ("keywords", "aliases"):
        triggers.extend(_clean_list_field(meta.get(key, "")))

    # 2. Stem (e.g. quantum-router, billing-service)
    stem = path.stem.strip()
    if stem.lower() != "readme":
        triggers.append(stem)
        if "-" in stem or "_" in stem:
            parts = [p for p in re.split(r"[-_]+", stem) if len(p) >= 3]
            for p in parts:
                triggers.append(p)

    # 3. Title chunks
    title = meta.get("title", "").strip()
    if title:
        for chunk in re.split(r"[()（）/|\-—:：]+", title):
            c = chunk.strip()
            if c:
                triggers.append(c)

    # 4. Specific tags
    for tag in _clean_list_field(meta.get("tags", "")):
        triggers.append(tag)

    seen: set[str] = set()
    cleaned: list[str] = []
    for t in triggers:
        tl = t.strip().lower()
        if not tl or tl in seen or tl in STOP_TRIGGERS:
            continue
        is_ascii = all(ord(ch) < 128 for ch in tl)
        if is_ascii and len(tl) < 3:
            continue
        if (not is_ascii) and len(tl) < 2:
            continue
        seen.add(tl)
        cleaned.append(t.strip())
    return cleaned


def _keyword_matches(user_lower: str, trigger: str) -> bool:
    tl = trigger.lower()
    if all(ord(ch) < 128 for ch in tl):
        return re.search(rf"(?<![a-z0-9]){re.escape(tl)}(?![a-z0-9])", user_lower) is not None
    return tl in user_lower


def _summarize_note_body(body: str, max_chars: int = MAX_SINGLE_SNIPPET_CHARS) -> str:
    lines: list[str] = []
    for raw in body.splitlines():
        s = raw.strip()
        if not s or s.startswith("# "):
            continue
        lines.append(s)
        if sum(len(x) + 1 for x in lines) >= max_chars:
            break
    joined = "\n".join(lines).strip()
    if len(joined) > max_chars:
        joined = joined[:max_chars].rstrip() + "..."
    return joined


def _match_decision_bullets(
    path: Path,
    rel: str,
    user_lower: str,
    already_flashed: set[str],
) -> list[tuple[str, str, str]]:
    """For bullet-list notes like 03-Decisions/README.md, match individual bullet lines."""
    hits: list[tuple[str, str, str]] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return hits

    _, body = parse_frontmatter(text)
    today_iso = datetime.date.today().isoformat()
    for line in body.splitlines():
        s = line.strip()
        if not s.startswith("- "):
            continue
        until_m = UNTIL_TAG_RE.search(s)
        if until_m and _is_until_expired(until_m.group(1), today_iso):
            continue
        m = re.match(r"-\s+\*\*(.*?)\*\*[：:]\s*(.*)", s)
        if not m:
            continue
        topic = m.group(1)
        topic_clean = re.sub(r"^\d{4}-\d{2}-\d{2}\s*\|\s*", "", topic).strip()
        topic_main = re.sub(r"[（(][^）)]*[）)]", "", topic_clean).strip()
        topic_plain = re.sub(r"`([^`]+)`", r"\1", topic_main).strip()

        matched_kw = ""
        # Rule 1: full topic phrase hit
        topic_compact = re.sub(r"\s+", "", topic_plain.lower())
        user_compact = re.sub(r"\s+", "", user_lower)
        if len(topic_compact) >= 4 and topic_compact in user_compact:
            matched_kw = topic_plain

        raw_tokens = [
            tok.strip().strip("`")
            for tok in TOKEN_SPLIT_RE.split(topic_plain)
            if tok.strip().strip("`")
        ]

        # Rule 1b: adjacent English bigram phrase (e.g. "Google Flow", "Clash Party")
        if not matched_kw:
            for i in range(len(raw_tokens) - 1):
                w1, w2 = raw_tokens[i], raw_tokens[i + 1]
                if not (all(ord(c) < 128 for c in w1) and all(ord(c) < 128 for c in w2)):
                    continue
                if len(w1) < 3 or len(w2) < 3:
                    continue
                if w1.lower() in STOP_TRIGGERS and w2.lower() in STOP_TRIGGERS:
                    continue
                if re.search(rf"(?<![a-z0-9]){re.escape(w1.lower())}\s+{re.escape(w2.lower())}(?![a-z0-9])", user_lower):
                    matched_kw = f"{w1} {w2}"
                    break

        # Rule 2: distinctive identifier (hyphen/underscore/dot)
        if not matched_kw:
            ident_hits: list[str] = re.findall(r"[A-Za-z0-9][A-Za-z0-9._\-]{3,}", topic_clean)
            for ident in ident_hits:
                if ident.lower() in STOP_TRIGGERS:
                    continue
                if any(ch in ident for ch in ("-", "_", ".")) and _keyword_matches(user_lower, ident):
                    matched_kw = ident
                    break

        # Rule 3: >= 2 distinct meaningful terms, OR single distinctive ASCII proper noun (>= 5 chars)
        if not matched_kw:
            matched_terms: list[str] = []
            seen_terms: set[str] = set()
            for cand in raw_tokens:
                cl = cand.lower()
                if cl in STOP_TRIGGERS or cl in seen_terms:
                    continue
                is_ascii = all(ord(ch) < 128 for ch in cl)
                if (is_ascii and len(cl) < 3) or ((not is_ascii) and len(cl) < 2):
                    continue
                if _keyword_matches(user_lower, cand):
                    seen_terms.add(cl)
                    matched_terms.append(cand)
            if len(matched_terms) >= 2:
                matched_kw = " + ".join(matched_terms[:2])
            elif len(matched_terms) == 1:
                only = matched_terms[0]
                if all(ord(ch) < 128 for ch in only) and len(only) >= 5 and only.lower() not in STOP_TRIGGERS:
                    matched_kw = only
        if not matched_kw:
            continue

        entry_hash = hashlib.sha1(topic_clean.encode("utf-8")).hexdigest()[:8]
        entry_id = f"{rel}#{entry_hash}"
        if entry_id in already_flashed:
            continue

        snippet = s
        if len(snippet) > MAX_SINGLE_SNIPPET_CHARS:
            snippet = snippet[:MAX_SINGLE_SNIPPET_CHARS].rstrip() + "..."
        hits.append((entry_id, f"{rel} (matched '{matched_kw}')", snippet))
    return hits


def find_flashbacks(user_input: str, already_flashed: set[str]) -> list[tuple[str, str, str]]:
    """Return up to MAX_FLASHBACK_ITEMS tuples of (entry_id, label, snippet)."""
    user_clean = (user_input or "").strip()
    if len(user_clean) < 2:
        return []
    user_lower = user_clean.lower()

    results: list[tuple[str, str, str]] = []
    total_chars = 0

    # 1. Decision bullets (high-value pitfall reminders)
    decisions_readme = VAULT_DIR / "03-Decisions" / "README.md"
    if decisions_readme.is_file():
        rel = str(decisions_readme.relative_to(VAULT_DIR)).replace("\\", "/")
        for item in _match_decision_bullets(decisions_readme, rel, user_lower, already_flashed):
            if len(results) >= MAX_FLASHBACK_ITEMS:
                break
            if total_chars + len(item[2]) > MAX_FLASHBACK_TOTAL_CHARS and results:
                break
            results.append(item)
            total_chars += len(item[2])

    # 2. Active project notes & archived notes
    scan_dirs = [VAULT_DIR / "02-Projects", VAULT_DIR / "99-Archive"]
    for folder in scan_dirs:
        if len(results) >= MAX_FLASHBACK_ITEMS or not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.md")):
            if len(results) >= MAX_FLASHBACK_ITEMS:
                break
            if path.name.lower() == "readme.md":
                continue
            rel = str(path.relative_to(VAULT_DIR)).replace("\\", "/")
            if rel in already_flashed:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            meta, body = parse_frontmatter(text)
            if _is_until_expired(meta.get("until"), datetime.date.today().isoformat()):
                continue
            triggers = _extract_triggers_from_note(path, meta)
            matched_kw = ""
            for trig in triggers:
                if _keyword_matches(user_lower, trig):
                    matched_kw = trig
                    break
            if not matched_kw:
                continue
            snippet = _summarize_note_body(body)
            if not snippet:
                continue
            if total_chars + len(snippet) > MAX_FLASHBACK_TOTAL_CHARS and results:
                break
            title = meta.get("title") or path.stem
            results.append((rel, f"{title} ({rel} · matched '{matched_kw}')", snippet))
            total_chars += len(snippet)

    # 3. Stage 2 (<2ms pure SQLite explicit [[wikilink]] 1-hop only): at most 1 neighbor
    # Automatic per-turn semantic fallback is disabled to avoid noisy low-confidence hits.
    if results and len(results) < MAX_FLASHBACK_ITEMS:
        try:
            import semantic_index as si

            anchor_ids = [item[0] for item in results]
            excl = set(already_flashed) | set(anchor_ids)
            related = si.get_related_entries(
                anchor_ids,
                exclude_ids=excl,
                max_items=1,
                min_strength=ASSOC_MIN_STRENGTH,
                reasons=("wikilink",),
                include_archive=True,
                vault_dir=VAULT_DIR,
            )
            if related:
                rel_item = related[0]
                snippet = (rel_item.get("snippet") or rel_item.get("summary") or "").strip()
                if snippet:
                    if len(snippet) > MAX_RELATED_SNIPPET_CHARS:
                        snippet = snippet[:MAX_RELATED_SNIPPET_CHARS].rstrip() + "..."
                    if total_chars + len(snippet) <= MAX_FLASHBACK_TOTAL_CHARS:
                        label = (
                            f"{rel_item['title']} ({rel_item['rel_path']} · "
                            f"1-hop {rel_item['reason']} from '{rel_item['anchor_title']}' {rel_item['strength']:.2f})"
                        )
                        results.append((rel_item["entry_id"], label, snippet))
                        total_chars += len(snippet)
        except Exception:
            pass

    return results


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
    flashed_set = set(str(x) for x in runtime.get("flashed_notes", []) if x)
    prev_user_input = str(runtime.get("last_user_input") or "")
    curr_user_input = str(event.get("lastUserInput") or "").strip()

    inject_parts: list[str] = []
    dirty = False

    # 1. /compact self-healing: re-anchor dual cards + recent self user turns
    if curr_compact and curr_compact != last_compact:
        msg, digest = load_impressions_text(reason="compact")
        if msg:
            inject_parts.append(msg)
            runtime["impressions_hash"] = digest
        self_recent = load_self_recent_turns(conv_id, max_turns=2)
        if self_recent:
            inject_parts.append(self_recent)
        runtime["last_compact_marker"] = curr_compact
        flashed_set.clear()
        dirty = True

    # 2. Fresh user input: parallel-session working memory delta sync + keyword flashback
    if curr_user_input and curr_user_input != prev_user_input:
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

        flashbacks = find_flashbacks(curr_user_input, flashed_set)
        if flashbacks:
            lines = ["[AGY Hippocampus · Single-Shot Memory Flashback]"]
            for entry_id, label, snippet in flashbacks:
                flashed_set.add(entry_id)
                lines.append(f"### {label}\n{snippet}")
            lines.append("(Read the full Markdown note via read_file if deeper context is needed.)")
            inject_parts.append("\n\n".join(lines))
        runtime["last_user_input"] = curr_user_input
        dirty = True

    if dirty:
        runtime["flashed_notes"] = sorted(flashed_set)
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
