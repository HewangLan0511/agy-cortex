#!/usr/bin/env python3
"""PreInvocation hook (Agy Cortex v4.0):
1. Steady-state fast path: invocationNum > 0 -> 0 injection, 0 disk writes (KV-cache friendly).
2. Subagent guard: skip background subagents / Swarm workers.
3. /compact self-healing: re-anchor dual cards (00-Core.md + 00-Radar.md) + recent self user turns.
4. Parallel-session live delta sync: lightweight stat-gated incremental sync of other windows' updates.
5. Two-tier single-shot deduplicated recall (eliminates 0-24h blackout, respects `until` & feedback rules):
   - Tier 1 (0ms, direct hits): high-precision keyword/alias, decision-bullet, and 01-Profile/preferences
     matching (generic single-word guards + per-note `suppress_triggers`), injecting concise snippets.
   - Tier 2 (recall by reference — directory titles & line ranges only, NEVER body paragraphs):
     * Immediate 0-7d 98-Inbox entity/quoted-term cues (surfaces new URLs/entities before nightly curation).
     * Optional offline BYOM ONNX section-level semantic recall (for substantive non-chitchat
       queries, filtered by explicit negative anchors & soft implicit-feedback cooldowns).
     * Pure SQLite (<2ms) explicit [[wikilink]] 1-hop neighbor (canonical sec_idx=0,
       filtered by explicit `mute_edges` & soft cooldowns).
   - Explicitly declares search scope ("miss != does not exist") so the model never treats a recall
     miss as proof of absence; Stop hook settles bookmark hit/miss automatically.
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
    search_recent_inbox,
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
    "model", "antigravity", "hippocampus", "night-index", "nightindex", "agy-cortex", "agycortex", "cortex",
    "check", "open", "show", "read", "write", "make", "find", "look", "keep", "help", "what", "where", "when",
    "why", "how", "this", "that", "with", "from", "into", "again", "still", "just", "also", "then", "else",
    "continue", "start", "stop", "great", "good", "please", "thanks", "thank", "need", "want", "using",
    "项目", "插件", "记忆", "记录", "决策",
    "备忘", "归档", "笔记", "文件", "问题", "方案", "设置", "配置", "系统",
    "上传", "云盘", "脚本", "清理", "备份", "缓存", "边界", "策略", "优化",
    "报错", "修复", "升级", "安装", "卸载", "登录", "权限", "路径", "目录",
    "界面", "皮肤", "报告", "定位", "规范", "分工", "协作", "模式", "环境",
    "桌面", "手机", "网页", "浏览器", "账号", "链接", "下载", "避坑", "排查",
}

MAX_FLASHBACK_ITEMS = 2
MAX_FLASHBACK_TOTAL_CHARS = 850
MAX_SINGLE_SNIPPET_CHARS = 400
MAX_BOOKMARK_ITEMS = 3
MAX_BOOKMARK_SUMMARY_CHARS = 48

ASSOC_MIN_STRENGTH = 0.80

# Calibrated section-level semantic gates (suppresses generic noise while catching real clues)
SEM_MIN_COSINE = 0.52
SEM_HIGH_COSINE = 0.56
SEM_MIN_FILE_MARGIN = 0.015
SEM_MIN_LIFT = 0.045
SEM_MIN_EFFECTIVE_CHARS = 6

UNTIL_TAG_RE = re.compile(r"\[until:(\d{4}-\d{2}-\d{2})\]", re.IGNORECASE)
CHITCHAT_RE = re.compile(
    r"^(?:早安|早啊|早上好|午安|晚安|睡了|睡觉了|我去睡了|去睡了|好累|累了|困了|饿了|"
    r"谢谢|感谢|辛苦了|好的|好吧|好耶|行吧|可以|没问题|收到|明白|知道了|懂了|"
    r"嗯+|哦+|啊+|哈哈+|呵呵+|嘿嘿+|呜呜+|来做吧|开始吧|继续吧?|搞吧|弄吧|来吧|"
    r"ok|okay|yes|no|thx|thanks|good\s*(?:morning|night)|hi|hello|hey|sure|got it|continue)[!！。.~～?？\s]*$",
    re.IGNORECASE,
)
EFFECTIVE_CHAR_RE = re.compile(r"[A-Za-z0-9\u4e00-\u9fff]")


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

    for key in ("keywords", "aliases"):
        triggers.extend(_clean_list_field(meta.get(key, "")))

    stem = path.stem.strip()
    if stem.lower() != "readme":
        triggers.append(stem)
        if "-" in stem or "_" in stem:
            parts = [p for p in re.split(r"[-_]+", stem) if len(p) >= 3]
            for p in parts:
                triggers.append(p)

    title = meta.get("title", "").strip()
    if title:
        for chunk in re.split(r"[()（）/|\-—:：]+", title):
            c = chunk.strip()
            if c:
                triggers.append(c)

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


def _is_suppressed_trigger(
    rel: str,
    trigger: str,
    suppressed_map: dict[str, set[str]],
) -> bool:
    if not suppressed_map:
        return False
    tl = trigger.strip().lower()
    if not tl:
        return False
    rel_low = rel.replace("\\", "/").lstrip("./").lower()
    if tl in suppressed_map.get("*", set()):
        return True
    return tl in suppressed_map.get(rel_low, set())


def _is_substantive_for_semantic(user_clean: str) -> bool:
    if not user_clean or CHITCHAT_RE.match(user_clean):
        return False
    eff = EFFECTIVE_CHAR_RE.findall(user_clean)
    return len(eff) >= SEM_MIN_EFFECTIVE_CHARS


def _format_line_ref(rel_path: str, line_start: int, line_end: int) -> str:
    if line_start >= 1 and line_end >= line_start:
        if line_end == line_start:
            return f"{rel_path}#L{line_start}"
        return f"{rel_path}#L{line_start}-L{line_end}"
    return rel_path


def _match_decision_bullets(
    path: Path,
    rel: str,
    user_lower: str,
    already_flashed: set[str],
    suppressed_map: dict[str, set[str]],
) -> list[tuple[str, str, str]]:
    """Match individual bullet entries in 03-Decisions/README.md."""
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

        # Rule 1b: adjacent non-trivial bigram phrase (e.g. "Google Flow", "Clash Party")
        if not matched_kw:
            raw_for_bg = [
                tok.strip().strip("`")
                for tok in TOKEN_SPLIT_RE.split(topic_plain)
                if tok.strip().strip("`")
            ]
            for i in range(len(raw_for_bg) - 1):
                w1, w2 = raw_for_bg[i], raw_for_bg[i + 1]
                if not (all(ord(c) < 128 for c in w1) and all(ord(c) < 128 for c in w2)):
                    continue
                if len(w1) < 3 or len(w2) < 3:
                    continue
                if w1.lower() in STOP_TRIGGERS and w2.lower() in STOP_TRIGGERS:
                    continue
                phrase = f"{w1} {w2}"
                if _is_suppressed_trigger(rel, phrase, suppressed_map):
                    continue
                if re.search(rf"(?<![a-z0-9]){re.escape(w1.lower())}\s+{re.escape(w2.lower())}(?![a-z0-9])", user_lower):
                    matched_kw = phrase
                    break

        # Rule 2 & 3: distinctive identifier or >= 2 meaningful terms
        raw_tokens = [
            tok.strip().strip("`")
            for tok in TOKEN_SPLIT_RE.split(topic_plain)
            if tok.strip().strip("`")
        ]
        if not matched_kw:
            ident_hits: list[str] = re.findall(r"[A-Za-z0-9][A-Za-z0-9._\-]{3,}", topic_clean)
            for ident in ident_hits:
                il = ident.lower()
                if il in STOP_TRIGGERS or _is_suppressed_trigger(rel, ident, suppressed_map):
                    continue
                if any(ch in ident for ch in ("-", "_", ".")) and _keyword_matches(user_lower, ident):
                    matched_kw = ident
                    break

        if not matched_kw:
            matched_terms: list[str] = []
            seen_terms: set[str] = set()
            for cand in raw_tokens:
                cl = cand.lower()
                if cl in STOP_TRIGGERS or cl in seen_terms or _is_suppressed_trigger(rel, cand, suppressed_map):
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
        if not matched_kw or _is_suppressed_trigger(rel, matched_kw, suppressed_map):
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


def _extract_inbox_probe_terms(user_clean: str) -> list[str]:
    """Extract high-specificity entity/product terms from user input for 0-7d 98-Inbox lookup."""
    terms: list[str] = []
    seen: set[str] = set()
    for tok in re.findall(r"[A-Za-z][A-Za-z0-9._-]{2,24}", user_clean):
        tl = tok.lower()
        if tl in STOP_TRIGGERS or tl in seen:
            continue
        seen.add(tl)
        terms.append(tok)
    for q in re.findall(r"[「《“\"]([^」》”\"\n]{2,18})[」》”\"]", user_clean):
        ql = q.strip().lower()
        if ql and ql not in STOP_TRIGGERS and ql not in seen:
            seen.add(ql)
            terms.append(q.strip())
    return terms[:3]


def find_flashbacks(
    user_input: str,
    already_flashed: set[str],
    *,
    exclude_conv_id: str = "",
) -> tuple[list[tuple[str, str, str]], list[dict[str, Any]]]:
    """Two-tier recall (v4.0 — eliminates 0-24h visibility blackout):
    - hard_hits: up to MAX_FLASHBACK_ITEMS high-precision keyword/decision/profile snippets.
    - bookmarks: up to 3 tiny directory-only cues (recent 98-Inbox + semantic + wikilink 1-hop).
    """
    user_clean = (user_input or "").strip()
    if len(user_clean) < 2:
        return [], []
    user_lower = user_clean.lower()

    suppressed_map: dict[str, set[str]] = {}
    try:
        import semantic_index as si

        suppressed_map = si.get_suppressed_triggers_map(VAULT_DIR)
    except Exception:
        si = None  # type: ignore[assignment]

    hard_hits: list[tuple[str, str, str]] = []
    total_chars = 0

    # Tier 1a. Decision & Profile bullets (high-value pitfall & collaborator/environment reminders)
    bullet_files = [
        VAULT_DIR / "03-Decisions" / "README.md",
        VAULT_DIR / "01-Profile" / "preferences.md",
    ]
    for bpath in bullet_files:
        if len(hard_hits) >= MAX_FLASHBACK_ITEMS or not bpath.is_file():
            continue
        rel = str(bpath.relative_to(VAULT_DIR)).replace("\\", "/")
        for item in _match_decision_bullets(bpath, rel, user_lower, already_flashed, suppressed_map):
            if len(hard_hits) >= MAX_FLASHBACK_ITEMS:
                break
            if total_chars + len(item[2]) > MAX_FLASHBACK_TOTAL_CHARS and hard_hits:
                break
            hard_hits.append(item)
            total_chars += len(item[2])

    # Tier 1b. Active project notes & archived notes (exact keyword/alias match)
    for folder in (VAULT_DIR / "02-Projects", VAULT_DIR / "99-Archive"):
        if len(hard_hits) >= MAX_FLASHBACK_ITEMS or not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.md")):
            if len(hard_hits) >= MAX_FLASHBACK_ITEMS:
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
                if _is_suppressed_trigger(rel, trig, suppressed_map):
                    continue
                if _keyword_matches(user_lower, trig):
                    matched_kw = trig
                    break
            if not matched_kw:
                continue
            snippet = _summarize_note_body(body)
            if not snippet:
                continue
            if total_chars + len(snippet) > MAX_FLASHBACK_TOTAL_CHARS and hard_hits:
                break
            title = meta.get("title") or path.stem
            hard_hits.append((rel, f"{title} ({rel} · matched '{matched_kw}')", snippet))
            total_chars += len(snippet)

    # Tier 2: Subconscious directory-only bookmarks (semantic + wikilink 1-hop + recent 98-Inbox)
    bookmarks: list[dict[str, Any]] = []
    bookmark_budget = max(1, MAX_BOOKMARK_ITEMS - len(hard_hits))

    hard_ids = {item[0] for item in hard_hits}
    hard_rels = {item[0].split("#", 1)[0].lower() for item in hard_hits}
    # Terms already surfaced by Tier 1 direct recall do not need duplicate 98-Inbox bookmarks
    hard_matched_terms: set[str] = set()
    for _, lbl, _ in hard_hits:
        m_kw = re.search(r"matched '([^']+)'", lbl)
        if m_kw:
            for part in re.split(r"\s*\+\s*", m_kw.group(1).strip().lower()):
                if part:
                    hard_matched_terms.add(part)

    seen_bm_rels: set[str] = set(hard_rels) | {x.split("#", 1)[0].lower() for x in already_flashed if "#" not in x}

    # Tier 2a: Optional offline ONNX section-level semantic bookmarks (strict Fail-Open)
    sem_budget = max(0, bookmark_budget - (1 if hard_hits else 0))
    if si is not None and sem_budget > 0 and _is_substantive_for_semantic(user_clean):
        try:
            excl_ids = set(already_flashed) | hard_ids
            sem_hits = si.semantic_search(
                user_clean,
                top_k=sem_budget + 2,
                min_cosine=SEM_MIN_COSINE,
                include_archive=True,
                exclude_ids=excl_ids,
                dedupe_by_file=True,
                max_per_file=1,
                apply_feedback=True,
                vault_dir=VAULT_DIR,
            )
            for h in sem_hits:
                if len(bookmarks) >= sem_budget:
                    break
                cos = float(h.get("cosine") or 0.0)
                f_margin = float(h.get("file_margin") or 0.0)
                lift = float(h.get("lift") or 0.0)
                passes = (cos >= SEM_HIGH_COSINE) or (
                    cos >= SEM_MIN_COSINE and (f_margin >= SEM_MIN_FILE_MARGIN or lift >= SEM_MIN_LIFT)
                )
                if not passes:
                    continue
                rel_p = str(h["rel_path"])
                rel_low = rel_p.lower()
                if h["kind"] != "decision" and rel_low in seen_bm_rels:
                    continue
                seen_bm_rels.add(rel_low)
                summ = (h.get("summary") or "").strip()
                if len(summ) > MAX_BOOKMARK_SUMMARY_CHARS:
                    summ = summ[: MAX_BOOKMARK_SUMMARY_CHARS - 1].rstrip() + "..."
                stat_key = f"semantic:{str(h['entry_id']).lower()}" if h["kind"] == "decision" else f"semantic:{rel_low}"
                bookmarks.append(
                    {
                        "entry_id": h["entry_id"],
                        "target_key": stat_key,
                        "channel": "semantic",
                        "rel_path": rel_p,
                        "kind": h["kind"],
                        "title": h["title"],
                        "summary": summ,
                        "line_start": int(h.get("line_start") or 1),
                        "line_end": int(h.get("line_end") or 1),
                        "tag": f"semantic {cos:.2f}",
                    }
                )
        except Exception:
            pass

    # Tier 2b: Pure SQLite (<2ms) explicit [[wikilink]] 1-hop bookmark (canonical sec_idx=0)
    if si is not None and len(bookmarks) < bookmark_budget:
        anchors: list[str] = [item[0] for item in hard_hits]
        if not anchors and bookmarks:
            anchors = [bookmarks[0]["entry_id"]]
        if anchors:
            try:
                excl_all = set(already_flashed) | hard_ids | {b["entry_id"] for b in bookmarks} | {
                    b["rel_path"] for b in bookmarks if b.get("kind") != "decision"
                }
                related = si.get_related_entries(
                    anchors,
                    exclude_ids=excl_all,
                    max_items=1,
                    min_strength=ASSOC_MIN_STRENGTH,
                    reasons=("wikilink",),
                    include_archive=True,
                    apply_feedback=True,
                    vault_dir=VAULT_DIR,
                )
                if related:
                    r = related[0]
                    dst_rel = str(r["rel_path"])
                    dst_low = dst_rel.lower()
                    src_low = str(r.get("anchor_rel") or "").lower()
                    if dst_low not in seen_bm_rels:
                        seen_bm_rels.add(dst_low)
                        summ = (r.get("summary") or "").strip()
                        if len(summ) > MAX_BOOKMARK_SUMMARY_CHARS:
                            summ = summ[: MAX_BOOKMARK_SUMMARY_CHARS - 1].rstrip() + "..."
                        bookmarks.append(
                            {
                                "entry_id": r["entry_id"],
                                "target_key": f"wikilink:{src_low}->{dst_low}",
                                "channel": "wikilink",
                                "rel_path": dst_rel,
                                "kind": r.get("kind", "note"),
                                "title": r["title"],
                                "summary": summ,
                                "line_start": int(r.get("line_start") or 1),
                                "line_end": int(r.get("line_end") or 1),
                                "tag": f"1-hop wikilink <- {r['anchor_title']}",
                            }
                        )
            except Exception:
                pass

    # Tier 2c (v4.0): Immediate 0-7d 98-Inbox lookup for fresh entities/URLs not already covered by Tier 1
    if len(bookmarks) < bookmark_budget:
        probe_terms = [t for t in _extract_inbox_probe_terms(user_clean) if t.lower() not in hard_matched_terms]
        seen_ib_convs: set[str] = set()
        for term in probe_terms:
            if len(bookmarks) >= bookmark_budget:
                break
            try:
                ib_hits, _ = search_recent_inbox(term, days=7, max_hits=1, exclude_conv_id=exclude_conv_id)
            except Exception:
                ib_hits = []
            if not ib_hits:
                continue
            top_ib = ib_hits[0]
            conv_key = str(top_ib.get("conv") or "")
            if conv_key and conv_key in seen_ib_convs:
                continue
            ib_key = f"inbox:{conv_key}:{term.lower()}"
            if ib_key in already_flashed:
                continue
            if conv_key:
                seen_ib_convs.add(conv_key)
            url_part = f" | URL: {', '.join(top_ib['urls'][:2])}" if top_ib.get("urls") else ""
            summ = f"{top_ib['snippet'][:60]}{url_part}"
            bookmarks.append(
                {
                    "entry_id": ib_key,
                    "target_key": ib_key,
                    "channel": "inbox",
                    "rel_path": top_ib["rel_path"],
                    "kind": "inbox",
                    "title": f"Recent session #{conv_key} ({top_ib['date']}) matched '{term}'",
                    "summary": summ,
                    "line_start": 1,
                    "line_end": 1,
                    "tag": "recent 7d inbox",
                }
            )
            break

    return hard_hits, bookmarks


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
        flashed_set.clear()
        dirty = True

    # 2. Fresh user input: parallel-session live delta sync + two-tier flashback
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

        hard_hits, bookmarks = find_flashbacks(curr_user_input, flashed_set, exclude_conv_id=conv_id)
        if hard_hits:
            lines = ["[Agy Cortex · Direct Recall (Scope: Projects/01-Profile/03-Decisions; miss != absent)]"]
            for entry_id, label, snippet in hard_hits:
                flashed_set.add(entry_id)
                lines.append(f"### {label}\n{snippet}")
            lines.append("(Read the full note via read_file, or run memory_tool.py search for recent 98-Inbox records.)")
            inject_parts.append("\n\n".join(lines))

        if bookmarks:
            bm_lines = ["[Agy Cortex · Reference Bookmarks (Titles, Line Ranges & 7d Inbox Cues; miss != absent)]"]
            pending = list(runtime.get("pending_bookmarks") or [])
            pending_keys = {str(x.get("target_key") or "") for x in pending if isinstance(x, dict)}
            for b in bookmarks:
                flashed_set.add(b["entry_id"])
                if b.get("kind") != "decision":
                    flashed_set.add(b["rel_path"])
                ref = _format_line_ref(b["rel_path"], b["line_start"], b["line_end"])
                summ_part = f" — {b['summary']}" if b.get("summary") else ""
                bm_lines.append(f"- [{b['tag']}] {b['title']}{summ_part} ({ref})")
                if b["target_key"] not in pending_keys:
                    pending.append(
                        {
                            "target_key": b["target_key"],
                            "channel": b["channel"],
                            "rel_path": b["rel_path"],
                            "title": b["title"],
                        }
                    )
                    pending_keys.add(b["target_key"])
            bm_lines.append("(Only call read_file with the path/line range if relevant; ignored cues cool down automatically.)")
            inject_parts.append("\n".join(bm_lines))
            runtime["pending_bookmarks"] = pending[-10:]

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
