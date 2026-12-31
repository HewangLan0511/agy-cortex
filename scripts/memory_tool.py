#!/usr/bin/env python3
"""CLI helper for Agy Cortex (agy-cortex v4.0):
init, search (unified notes + 98-Inbox + semantic), recall, rank, touch, decay,
build-radar, core-check, candidate-list/record/decide/gc, fb-*, index-*,
inbox-dump, inbox-clear, commit, pack-backup.
Python 3.10+ stdlib by default (optional ONNX packages only for offline semantic recall).
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import zipfile
from collections import defaultdict
from pathlib import Path


def get_vault_dir() -> Path:
    for var in ("AGY_CORTEX_VAULT", "NIGHT_INDEX_VAULT", "AGY_MEMORY_VAULT"):
        env_val = os.environ.get(var, "").strip()
        if env_val:
            return Path(env_val).expanduser()
    preferred = Path.home() / "AgyCortex"
    if preferred.exists():
        return preferred
    for legacy in (Path.home() / "NightIndex", Path.home() / "AgyMemory"):
        if legacy.exists():
            return legacy
    return preferred


VAULT_DIR = get_vault_dir()
CORE_FILE = VAULT_DIR / "00-Core.md"
RADAR_FILE = VAULT_DIR / "00-Radar.md"
FACTS_FILE = VAULT_DIR / "01-Profile" / "facts.md"
CANDIDATES_JSON = VAULT_DIR / "01-Profile" / "core-candidates.json"
CANDIDATES_MD = VAULT_DIR / "01-Profile" / "core-candidates.md"
INBOX_DIR = VAULT_DIR / "98-Inbox"
PROCESSED_DIR = INBOX_DIR / "processed"
PROJECTS_DIR = VAULT_DIR / "02-Projects"
ARCHIVE_DIR = VAULT_DIR / "99-Archive"

MAX_CORE_CHARS = 800
MAX_ACTIVE_CANDIDATES = 15
OBSERVE_EXPIRE_DAYS = 21
READY_EXPIRE_DAYS = 30
DEFAULT_SNOOZE_DAYS = 7
DEFAULT_DISMISS_DAYS = 60

CANDIDATE_CATEGORIES = ("expression", "debugging", "engineering", "collaboration")
CATEGORY_LABELS = {
    "expression": "Expression",
    "debugging": "Debugging",
    "engineering": "Engineering",
    "collaboration": "Collaboration",
}

DEFAULT_WEIGHTS = {
    "preference": 5.0,
    "decision": 4.0,
    "project": 3.0,
    "task": 1.5,
}

HALF_LIVES = {
    "preference": 90.0,
    "decision": 90.0,
    "project": 30.0,
    "task": 7.0,
}

FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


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


def update_frontmatter(path: Path, updates: dict[str, str]) -> None:
    raw = path.read_text(encoding="utf-8", errors="replace")
    m = FRONTMATTER_RE.match(raw)
    if m:
        lines = m.group(1).splitlines()
        body = raw[m.end() :]
        seen = set()
        new_lines = []
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and ":" in stripped:
                key = stripped.split(":", 1)[0].strip().lower()
                if key in updates:
                    new_lines.append(f"{key}: {updates[key]}")
                    seen.add(key)
                    continue
            new_lines.append(line)
        for k, v in updates.items():
            if k not in seen:
                new_lines.append(f"{k}: {v}")
        out = "---\n" + "\n".join(new_lines) + "\n---\n" + body
    else:
        header = "\n".join(f"{k}: {v}" for k, v in updates.items())
        out = f"---\n{header}\n---\n\n{raw}"
    path.write_text(out, encoding="utf-8")


def infer_category(rel: Path, meta: dict[str, str]) -> str:
    cat = meta.get("category", "").lower()
    if cat in DEFAULT_WEIGHTS:
        return cat
    top = rel.parts[0] if rel.parts else ""
    if top == "01-Profile":
        return "preference"
    if top == "03-Decisions":
        return "decision"
    if top == "02-Projects":
        return "project"
    return "task"


def parse_date(val: str | None, fallback_path: Path) -> datetime.date:
    if val:
        try:
            return datetime.date.fromisoformat(val[:10])
        except ValueError:
            pass
    return datetime.date.fromtimestamp(fallback_path.stat().st_mtime)


def compute_note_metrics(path: Path, today: datetime.date | None = None) -> dict:
    today = today or datetime.date.today()
    rel = path.relative_to(VAULT_DIR)
    text = path.read_text(encoding="utf-8", errors="replace")
    meta, _ = parse_frontmatter(text)

    category = infer_category(rel, meta)
    try:
        weight = float(meta.get("weight", DEFAULT_WEIGHTS.get(category, 2.0)))
    except ValueError:
        weight = DEFAULT_WEIGHTS.get(category, 2.0)

    pinned_raw = meta.get("pinned", "").lower()
    if pinned_raw in ("true", "1", "yes"):
        pinned = True
    elif pinned_raw in ("false", "0", "no"):
        pinned = False
    else:
        pinned = category in ("preference", "decision")

    last_touched = parse_date(meta.get("last_touched") or meta.get("updated"), path)
    delta_days = max(0, (today - last_touched).days)
    half_life = HALF_LIVES.get(category, 30.0)

    if pinned:
        raw_score = weight
    else:
        raw_score = weight * math.pow(0.5, delta_days / half_life)

    in_archive = "99-Archive" in rel.parts
    search_score = raw_score * (0.6 if in_archive else 1.0)

    try:
        recall_count = int(meta.get("recall_count", "0"))
    except ValueError:
        recall_count = 0

    return {
        "path": path,
        "rel": str(rel),
        "category": category,
        "weight": weight,
        "pinned": pinned,
        "last_touched": last_touched.isoformat(),
        "delta_days": delta_days,
        "half_life": half_life,
        "score": round(raw_score, 2),
        "search_score": round(search_score, 2),
        "in_archive": in_archive,
        "recall_count": recall_count,
        "capability": meta.get("capability", ""),
        "status": meta.get("status", ""),
        "title": meta.get("title", path.stem),
    }


def iter_memory_notes(include_archive: bool = True) -> list[Path]:
    notes = []
    if not VAULT_DIR.is_dir():
        return notes
    for path in sorted(VAULT_DIR.rglob("*.md")):
        rel = path.relative_to(VAULT_DIR)
        parts = set(rel.parts)
        if ".git" in parts or "98-Inbox" in parts:
            continue
        if not include_archive and "99-Archive" in parts:
            continue
        notes.append(path)
    return notes


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
        except Exception:
            pass


def _atomic_write_json(path: Path, data: dict) -> None:
    _atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def cmd_init() -> int:
    """Initialize a fresh Obsidian-compatible vault from bundled templates without overwriting."""
    template_dir = Path(__file__).resolve().parent.parent / "vault-template"
    VAULT_DIR.mkdir(parents=True, exist_ok=True)
    for sub in ("01-Profile", "02-Projects", "03-Decisions", "04-Daily", "98-Inbox", "99-Archive"):
        (VAULT_DIR / sub).mkdir(parents=True, exist_ok=True)

    copied = 0
    if template_dir.is_dir():
        for src in sorted(template_dir.rglob("*")):
            if not src.is_file():
                continue
            rel = src.relative_to(template_dir)
            dest = VAULT_DIR / rel
            if not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                copied += 1

    gi = VAULT_DIR / ".gitignore"
    if not gi.exists():
        gi.write_text("98-Inbox/\n*.zip\n.DS_Store\nThumbs.db\n", encoding="utf-8")

    print(f"INITIALIZED_VAULT: {VAULT_DIR} (seeded {copied} file(s))")
    return 0


def _is_until_expired(until_raw: str | None, today: datetime.date | None = None) -> bool:
    if not until_raw:
        return False
    s = until_raw.strip()[:10]
    try:
        cleaned = datetime.date.fromisoformat(s).isoformat()
    except ValueError:
        return False
    ref = today or datetime.date.today()
    return ref.isoformat() > cleaned


def _get_semantic_index_watermark() -> str:
    idx_path = INBOX_DIR / "runtime" / "semantic_index.sqlite"
    try:
        if idx_path.is_file():
            return datetime.datetime.fromtimestamp(idx_path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    except Exception:
        pass
    return "unavailable"


def cmd_search(
    query: str,
    max_hits: int = 18,
    include_archive: bool = True,
    lexical_only: bool = False,
    include_inbox: bool = True,
    inbox_days: int = 14,
    use_semantic: bool = False,
) -> int:
    q = query.strip()
    if not q:
        print("EMPTY_QUERY")
        return 1

    fts_hits: list[dict] = []
    fts_info: dict = {"total_files": 0, "total_chunks": 0, "elapsed_ms": 0}
    fts_failed = False
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import fts_index as fi

        fts_hits, fts_info = fi.search_fts(
            VAULT_DIR,
            q,
            limit=max_hits,
            include_archive=include_archive,
            auto_sync=True,
        )
    except Exception as exc:
        fts_failed = True
        print(f"FTS_WARN: fallback to linear scan ({type(exc).__name__}: {exc})", file=sys.stderr)
        fts_hits = []

    matched_rels: set[str] = {h["rel_path"] for h in fts_hits}

    # Linear fallback ONLY when FTS failed/unavailable (never resurrects expired hits filtered by FTS!)
    linear_hits = []
    if fts_failed:
        ql = q.lower()
        today_iso = datetime.date.today().isoformat()
        until_re = re.compile(r"\[until:(\d{4}-\d{2}-\d{2})\]", re.IGNORECASE)
        for path in iter_memory_notes(include_archive=include_archive):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            meta, _ = parse_frontmatter(text)
            if _is_until_expired(meta.get("until")):
                continue
            lines = text.splitlines()
            matched_lines = []
            for lineno, line in enumerate(lines, start=1):
                if ql not in line.lower():
                    continue
                um = until_re.search(line)
                if um and today_iso > um.group(1):
                    continue
                matched_lines.append((lineno, line.strip()))
            if not matched_lines:
                continue
            metrics = compute_note_metrics(path)
            rel_norm = metrics["rel"].replace("\\", "/")
            matched_rels.add(rel_norm)
            for lineno, line_text in matched_lines:
                linear_hits.append((metrics["search_score"], metrics["in_archive"], rel_norm, lineno, line_text))

    inbox_hits: list[dict] = []
    inbox_files_scanned = 0
    if include_inbox:
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import hook_common as hc

            inbox_hits, inbox_files_scanned = hc.search_recent_inbox(
                q, days=inbox_days, max_hits=min(8, max_hits)
            )
        except Exception:
            inbox_hits, inbox_files_scanned = [], 0

    sem_hits: list[dict] = []
    if use_semantic and not lexical_only and len(q) >= 4:
        try:
            import semantic_index as si

            raw_sem = si.semantic_search(
                q,
                top_k=5,
                min_cosine=0.45,
                include_archive=include_archive,
                vault_dir=VAULT_DIR,
            )
            sem_hits = [h for h in raw_sem if h["rel_path"] not in matched_rels][:5]
        except Exception:
            sem_hits = []

    if not fts_hits and not linear_hits and not inbox_hits and not sem_hits:
        print(f"NO_MATCHES for '{query}'")
        print(
            f"[coverage] fts={fts_info.get('total_files', 0)} files/{fts_info.get('total_chunks', 0)} chunks "
            f"| inbox={inbox_days}d({inbox_files_scanned} files) "
            f"| note: a miss only reflects the searched scope above, not older transcripts or external sources"
        )
        return 0

    for h in fts_hits[:max_hits]:
        ls, le = h["line_start"], h["line_end"]
        loc = f"{h['rel_path']}#L{ls}-L{le}" if le > ls else f"{h['rel_path']}#L{ls}"
        mode_s = f",{h['match_mode']}" if h.get("match_mode") else ""
        sc_fmt = f"{h['score']:.4g}"
        print(f"[{h['kind']}:{sc_fmt}{mode_s}] {loc} ({h['section']}): {h['snippet']}")

    if linear_hits:
        linear_hits.sort(key=lambda item: (-item[0], item[2], item[3]))
        for score, in_archive, rel, lineno, text in linear_hits[:max_hits]:
            tag = f"archive:{score:.2f}" if in_archive else f"exact:{score:.2f}"
            print(f"[{tag}] {rel}#L{lineno}: {text}")

    if inbox_hits:
        if fts_hits or linear_hits:
            print(f"\n--- Recent 98-Inbox Live Matches (past {inbox_days}d, including unconsolidated sessions) ---")
        for h in inbox_hits:
            url_part = f" | URLs: {', '.join(h['urls'])}" if h.get("urls") else ""
            print(f"[inbox:{h['date']} #{h['conv']} {h['role']}] {h['rel_path']}: {h['snippet']}{url_part}")

    if sem_hits:
        print("\n--- Optional Offline Semantic Matches ---")
        for h in sem_hits:
            tag = f"semantic-archive:{h['cosine']:.3f}" if h["in_archive"] else f"semantic:{h['cosine']:.3f}"
            print(f"[{tag}] {h['rel_path']} | {h['title']} — {h['summary']}")

    print(
        f"\n[coverage] fts={fts_info.get('total_files', 0)} files/{fts_info.get('total_chunks', 0)} chunks({fts_info.get('elapsed_ms', 0)}ms) "
        f"| inbox={inbox_days}d({inbox_files_scanned} files) "
        f"| note: open exact #Lstart-Lend ranges via read_file; a miss only reflects the searched scope above"
    )
    return 0


def cmd_fts_build(force: bool = False) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import fts_index as fi

    res = fi.sync_index(VAULT_DIR, force=force)
    print(
        f"FTS_BUILT: files={res['total_files']} chunks={res['total_chunks']} "
        f"updated={res['updated_files']} removed={res['removed_files']} ({res['elapsed_ms']}ms)"
    )
    return 0


def cmd_fact_add(
    entity: str,
    detail: str,
    *,
    key: str = "",
    scope: str = "global",
    category: str = "entity",
    note: str = "",
    mode: str = "direct",
    pin: bool | None = None,
    until: str = "",
    supersedes: str = "",
) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import facts_store as fs

    res = fs.add_or_update_fact(
        VAULT_DIR,
        entity=entity,
        value=detail,
        key=key,
        scope=scope,
        category=category,
        note=note,
        mode=mode,
        pin=pin,
        until=until,
        supersedes=supersedes,
    )
    if not res.get("ok"):
        print(f"ERROR: {res.get('error')}")
        return 1
    try:
        import fts_index as fi

        fi.sync_index(VAULT_DIR, force=False)
    except Exception:
        pass
    it = res["item"]
    sup_s = f" supersedes={res['superseded']}" if res.get("superseded") else ""
    pin_s = " pin=true" if it.get("pin") else ""
    print(
        f"{res['action']}: id={it['id']} scope={it['scope']} key={it['key']} "
        f"mode={it['mode']}{pin_s}{sup_s} | {it['entity']} = {it['value']}"
    )
    return 0


def cmd_fact_list(query: str = "", include_history: bool = False) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import facts_store as fs

    facts = fs.get_effective_facts(VAULT_DIR, include_history=include_history)
    if not facts:
        print("FACTS_EMPTY (01-Profile/facts.json has no active facts)")
        return 0
    ql = query.strip().lower()
    shown = 0
    for it in facts:
        hay = " ".join(
            str(it.get(k) or "") for k in ("id", "entity", "key", "scope", "category", "value", "note", "status")
        ).lower()
        if ql and ql not in hay:
            continue
        tags = [f"{it.get('scope')}/{it.get('key')}", str(it.get("mode") or "direct")]
        if it.get("pin"):
            tags.append("pin")
        if it.get("until"):
            tags.append(f"until:{it['until']}")
        if it.get("supersedes"):
            tags.append(f"supersedes:{it['supersedes']}")
        if include_history and str(it.get("status") or "active") != "active":
            tags.append(f"status:{it.get('status')}")
        note_s = f" — {it['note']}" if it.get("note") else ""
        print(f"[{it.get('id')}] ({' | '.join(tags)}) {it.get('entity')}: {it.get('value')}{note_s}")
        shown += 1
    if shown == 0:
        print(f"FACTS_NO_MATCH for '{query}'" if ql else "FACTS_EMPTY")
    return 0


def cmd_fact_cues(max_chars: int = 600) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import facts_store as fs

    text, meta = fs.build_fact_cues(VAULT_DIR, max_chars=max_chars, lang="en")
    if text:
        print(text)
    print(f"\n[cues] shown={meta['shown']}/{meta['total']} chars={len(text)}/{max_chars} pin_overflow={meta['pin_overflow']}")
    return 0


def cmd_recall(
    query: str,
    top_k: int = 5,
    include_archive: bool = True,
    lexical_only: bool = False,
) -> int:
    q = query.strip()
    if not q:
        print("EMPTY_QUERY")
        return 1

    if lexical_only:
        return cmd_search(q, max_hits=top_k * 3, include_archive=include_archive, lexical_only=True)

    try:
        import semantic_index as si

        hits = si.semantic_search(
            q,
            top_k=top_k,
            min_cosine=0.40,
            include_archive=include_archive,
            dedupe_by_file=True,
            vault_dir=VAULT_DIR,
        )
    except Exception as exc:
        print(f"SEMANTIC_FALLBACK: {exc}", file=sys.stderr)
        return cmd_search(q, max_hits=top_k * 3, include_archive=include_archive, lexical_only=True)

    if not hits:
        print(f"NO_SEMANTIC_MATCHES for '{q}' (falling back to keyword search)")
        return cmd_search(q, max_hits=top_k * 3, include_archive=include_archive, lexical_only=True)

    for idx, h in enumerate(hits, start=1):
        arch = " [archive]" if h["in_archive"] else ""
        ls, le = h.get("line_start", 1), h.get("line_end", 1)
        loc = f"{h['rel_path']}#L{ls}-L{le}" if le > ls else f"{h['rel_path']}#L{ls}"
        print(
            f"{idx}. [cos={h['cosine']:.3f} fm={h.get('file_margin', h['margin']):+.3f} lift={h.get('lift', 0.0):+.3f}]"
            f"{arch} {h['title']} ({loc})"
        )
        print(f"   {h['summary']}")

    try:
        import semantic_index as si

        excl = {h["entry_id"] for h in hits}
        related = si.get_related_entries(
            [hits[0]["entry_id"]],
            exclude_ids=excl,
            max_items=2,
            min_strength=0.80,
            reasons=("wikilink",),
            include_archive=include_archive,
            vault_dir=VAULT_DIR,
        )
        if related:
            print("\n[1-hop Associations]")
            for r in related:
                print(
                    f"- ({r['reason']} {r['strength']:.2f} <- {r['anchor_title']}) "
                    f"{r['title']} ({r['rel_path']}): {r['summary']}"
                )
    except Exception:
        pass
    return 0


def cmd_index_build(force: bool = False) -> int:
    try:
        import semantic_index as si

        res = si.build_index(vault_dir=VAULT_DIR, force=force)
    except Exception as exc:
        print(f"INDEX_BUILD_FAILED: {exc}")
        return 1
    if not res.get("ok"):
        print(f"INDEX_BUILD_SKIPPED: reason={res.get('reason')} db={res.get('db_path')}")
        return 1
    print(
        f"INDEX_BUILT: docs={res['total_docs']} encoded={res['encoded']} removed={res['removed']} "
        f"edges={res['edges']} neg={res.get('negative_anchors', 0)} pooling={res['pooling']} force={res['force']} "
        f"elapsed={res['elapsed_ms']}ms | model={res['model_dir']}"
    )
    return 0


def cmd_fb_mute_trigger(rel_path: str, trigger: str, reason: str = "") -> int:
    import semantic_index as si

    res = si.add_suppress_trigger(rel_path, trigger, reason=reason, vault_dir=VAULT_DIR)
    r = res["rule"]
    print(f"FB_TRIGGER_{res['status'].upper()}: id={r['id']} rel={r['rel_path']} trigger={r['trigger']}")
    return 0


def cmd_fb_mute_edge(src_rel: str, dst_rel: str, reason: str = "") -> int:
    import semantic_index as si

    res = si.add_mute_edge(src_rel, dst_rel, reason=reason, vault_dir=VAULT_DIR)
    r = res["rule"]
    print(f"FB_EDGE_{res['status'].upper()}: id={r['id']} {r['src_rel']} -> {r['dst_rel']}")
    return 0


def cmd_fb_ban_query(rel_path: str, query_text: str, reason: str = "") -> int:
    import semantic_index as si

    res = si.add_negative_anchor(rel_path, query_text, reason=reason, vault_dir=VAULT_DIR)
    r = res["rule"]
    print(
        f"FB_NEG_ANCHOR_{res['status'].upper()}: id={r['id']} rel={r['rel_path']} "
        f"synced={res.get('synced', False)} | query={r['query']}"
    )
    return 0


def cmd_fb_rules() -> int:
    import semantic_index as si

    rules = si.load_flashback_rules(VAULT_DIR)
    st = rules.get("suppress_triggers", [])
    me = rules.get("mute_edges", [])
    na = rules.get("negative_anchors", [])
    print(
        f"FLASHBACK_RULES (updated={rules.get('updated_at') or '-'}): "
        f"suppress_triggers={len(st)} mute_edges={len(me)} negative_anchors={len(na)}"
    )
    if st:
        print("\n[Suppressed Triggers]")
        for r in st:
            rs = f" ({r['reason']})" if r.get("reason") else ""
            print(f"- {r['id']} | {r['rel_path']} x '{r['trigger']}'{rs}")
    if me:
        print("\n[Muted Wikilink Edges]")
        for r in me:
            rs = f" ({r['reason']})" if r.get("reason") else ""
            print(f"- {r['id']} | {r['src_rel']} -x-> {r['dst_rel']}{rs}")
    if na:
        print("\n[Semantic Negative Anchors]")
        for r in na:
            rs = f" ({r['reason']})" if r.get("reason") else ""
            print(f"- {r['id']} | {r['rel_path']} x '{r['query']}'{rs}")
    if not (st or me or na):
        print("EMPTY (no explicit correction rules)")
    return 0


def cmd_fb_unmute(rule_id: str) -> int:
    import semantic_index as si

    res = si.remove_flashback_rule(rule_id, vault_dir=VAULT_DIR)
    if res["status"] == "not_found":
        print(f"FB_RULE_NOT_FOUND: {rule_id}")
        return 1
    print(f"FB_RULE_REMOVED: id={rule_id} bucket={res['bucket']}")
    return 0


def cmd_fb_report(days: int = 7) -> int:
    import semantic_index as si

    rep = si.get_flashback_report(days=days, vault_dir=VAULT_DIR)
    rs = rep["rules_summary"]
    print(
        f"FLASHBACK_REPORT (as_of={rep['as_of']}, window={rep['window_days']}d, tracked={rep['total_tracked']}) | "
        f"rules: trigger={rs['suppress_triggers']} edge={rs['mute_edges']} neg={rs['negative_anchors']}"
    )
    print("\n[Noisy Candidates (repeatedly shown, 0 opened)]")
    if rep["noisy_candidates"]:
        for it in rep["noisy_candidates"]:
            cool = f" [cooled until {it['cooldown_until']}]" if it.get("cooldown_until") else ""
            print(
                f"- {it['target_key']} | shown={it['shown_count']} hit={it['hit_count']} "
                f"miss={it['miss_count']} streak={it['miss_streak']}{cool} | {it['title']}"
            )
    else:
        print("- (none)")

    if rep["in_cooldown"]:
        print("\n[In Soft Cooldown (30-day quiet window)]")
        for it in rep["in_cooldown"]:
            print(
                f"- {it['target_key']} | until={it['cooldown_until']} "
                f"(shown={it['shown_count']} hit={it['hit_count']} miss={it['miss_count']})"
            )

    if rep["top_useful"]:
        print("\n[Top Useful Hits]")
        for it in rep["top_useful"]:
            print(
                f"- {it['target_key']} | hit={it['hit_count']}/{it['shown_count']} | {it['title']}"
            )
    return 0


def cmd_fb_reset_stats(target: str | None = None) -> int:
    import semantic_index as si

    removed = si.reset_flashback_stats(target, vault_dir=VAULT_DIR)
    print(f"FB_STATS_RESET: removed={removed} target={target or 'ALL'}")
    return 0


def cmd_index_status() -> int:
    try:
        import semantic_index as si

        st = si.index_status(vault_dir=VAULT_DIR)
    except Exception as exc:
        print(f"INDEX_STATUS_ERROR: {exc}")
        return 1
    print(json.dumps(st, ensure_ascii=False, indent=2))
    return 0


def _extract_note_summary(meta: dict[str, str], body: str, max_len: int = 90) -> str:
    raw = meta.get("summary", "").strip()
    if not raw:
        lines = body.splitlines()
        in_one_liner = False
        for line in lines:
            s = line.strip()
            if s.startswith("## Summary") or s.startswith("## Overview") or s.startswith("## 一句话定位"):
                in_one_liner = True
                continue
            if in_one_liner:
                if s.startswith("#"):
                    break
                if s:
                    raw = s
                    break
        if not raw:
            for line in lines:
                s = line.strip()
                if s and not s.startswith("#") and not s.startswith(">"):
                    raw = s
                    break
    raw = re.sub(r"\s+", " ", raw).strip()
    if len(raw) > max_len:
        raw = raw[: max_len - 3].rstrip() + "..."
    return raw or "(no summary)"


def _core_budget_info() -> tuple[int, str]:
    if not CORE_FILE.is_file():
        return 0, "MISSING"
    chars = len(CORE_FILE.read_text(encoding="utf-8", errors="replace").strip())
    if chars > MAX_CORE_CHARS:
        return chars, "OVER_LIMIT"
    if chars >= int(MAX_CORE_CHARS * 0.85):
        return chars, "NEAR_LIMIT"
    return chars, "OK"


def cmd_core_check() -> int:
    chars, state = _core_budget_info()
    rem = MAX_CORE_CHARS - chars
    print(f"CORE_CHECK: chars={chars}/{MAX_CORE_CHARS} remaining={rem} state={state}")
    return 0 if state != "OVER_LIMIT" else 2


def cmd_build_radar(top: int = 5) -> int:
    if not PROJECTS_DIR.is_dir():
        print(f"PROJECTS_DIR_NOT_FOUND: {PROJECTS_DIR}")
        return 1

    today = datetime.date.today()
    items = []
    for path in sorted(PROJECTS_DIR.glob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        meta, body = parse_frontmatter(text)
        if _is_until_expired(meta.get("until"), today=today):
            continue
        st_low = str(meta.get("status") or "active").strip().lower()
        if st_low in ("done", "completed", "archived"):
            continue
        m = compute_note_metrics(path, today=today)
        m["summary"] = _extract_note_summary(meta, body, max_len=56)
        items.append(m)

    items.sort(key=lambda r: (r["last_touched"], r["score"], r["path"].stem), reverse=True)
    shown = items[: max(1, top)]
    shelved_items = items[max(1, top) :]

    max_radar_chars = 800
    lines = [
        f"# Active Project Radar (Top {top})",
        "",
        f"> Auto-generated by `memory_tool.py build-radar`. Pull deeper details via `memory_tool.py search`.",
        "",
        f"## Recently Active Projects (Top {len(shown)})",
    ]
    used = sum(len(x) + 1 for x in lines)
    actual_shown = 0
    if shown:
        for r in shown:
            stem = r["path"].stem
            title = r["title"]
            touched = r["last_touched"]
            summary = r["summary"]
            entry = f"- **{title}** (`{touched}`): {summary} -> [[02-Projects/{stem}]]"
            if used + len(entry) + 1 > max_radar_chars - 120 and actual_shown > 0:
                shelved_items.insert(0, r)
                continue
            lines.append(entry)
            used += len(entry) + 1
            actual_shown += 1
    else:
        lines.append("- (No active project notes in `02-Projects/` yet.)")

    shelved = len(shelved_items)
    if shelved > 0:
        shelf_parts: list[str] = []
        prefix = f"> Shelved active projects ({shelved} additional project(s)): "
        budget_left = max_radar_chars - used - len(prefix) - 36
        for r in shelved_items:
            tok = f"`{r['path'].stem}` ({r['title']})"
            add_len = len(tok) + (2 if shelf_parts else 0)
            if budget_left - add_len < 0:
                break
            shelf_parts.append(tok)
            budget_left -= add_len
        omitted_shelf = shelved - len(shelf_parts)
        tail = f" (+{omitted_shelf} more)" if omitted_shelf > 0 else ""
        lines.append("")
        lines.append(f"{prefix}{', '.join(shelf_parts)}{tail} — pull via `memory_tool.py search`.")

    _atomic_write_text(RADAR_FILE, "\n".join(lines).rstrip() + "\n")
    core_chars, core_state = _core_budget_info()
    fts_note = ""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import fts_index as fi

        res = fi.sync_index(VAULT_DIR, force=False)
        fts_note = f" | fts=files:{res['total_files']},chunks:{res['total_chunks']}({res['elapsed_ms']}ms)"
    except Exception as exc:
        print(f"FTS_WARN: sync_index failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        fts_note = f" | fts=ERROR({type(exc).__name__})"
    print(
        f"RADAR_BUILT: shown={actual_shown} total={len(items)} shelved={shelved} "
        f"| core_chars={core_chars}/{MAX_CORE_CHARS} ({core_state}){fts_note}"
    )
    return 0


# ---------------------------------------------------------------------------
# Core-card growth observation pool (v2.0): deterministic accounting
# ---------------------------------------------------------------------------

def _load_candidates_store() -> dict:
    if CANDIDATES_JSON.is_file():
        try:
            data = json.loads(CANDIDATES_JSON.read_text(encoding="utf-8", errors="replace"))
            if isinstance(data, dict) and isinstance(data.get("items"), list):
                return data
        except Exception:
            pass
    return {"version": 1, "updated_at": datetime.date.today().isoformat(), "items": []}


def _render_candidates_md(store: dict) -> str:
    items = store.get("items", [])
    ready = [x for x in items if x.get("status") == "ready"]
    observing = [x for x in items if x.get("status") == "observing"]
    promoted = [x for x in items if x.get("status") == "promoted"]
    dismissed = [x for x in items if x.get("status") == "dismissed"]

    core_chars, core_state = _core_budget_info()
    lines = [
        "---",
        "title: Core-Card Growth Observation Pool (core-candidates)",
        f"updated: {store.get('updated_at', datetime.date.today().isoformat())}",
        "tags: [profile, growth, candidates]",
        "---",
        "",
        "# Core-Card Growth Observation Pool",
        "",
        (
            f"> Auto-maintained by `memory_tool.py` (source of truth: `core-candidates.json`). "
            f"Promotes to `ready` only after >= 2 distinct days AND >= 2 distinct sessions. "
            f"Single-hit observations expire after {OBSERVE_EXPIRE_DAYS} days; dismissals cool down for {DEFAULT_DISMISS_DAYS} days. "
            f"Current `00-Core.md` budget: `{core_chars}/{MAX_CORE_CHARS}` ({core_state})."
        ),
        "",
    ]

    def _fmt_item(it: dict) -> str:
        cat = CATEGORY_LABELS.get(str(it.get("category") or ""), str(it.get("category") or ""))
        scope = "global" if it.get("scope") != "project" else f"project:{it.get('project') or 'local'}"
        act = "revise" if it.get("action") == "revise" else "add"
        days = it.get("days") or []
        sessions = it.get("sessions") or []
        target = f" (replaces: {it['target_clause']})" if it.get("target_clause") else ""
        extra = ""
        if it.get("snooze_until"):
            extra += f" | snooze until `{it['snooze_until']}`"
        if it.get("dismiss_until"):
            extra += f" | cooldown until `{it['dismiss_until']}`"
        if it.get("promoted_at"):
            extra += f" | promoted `{it['promoted_at']}`"
        ev = " / ".join(it.get("evidences") or [])
        return (
            f"- **`{it['id']}`** [{cat} · {scope} · {act}]{target}: {it['rule']}\n"
            f"  - days=`{len(days)}` / sessions=`{len(sessions)}` (last `{it.get('last_seen', '')}`){extra}\n"
            f"  - evidence: {ev or '(none)'}"
        )

    lines.append(f"## Ready for User Confirmation ({len(ready)})")
    if ready:
        lines.extend(_fmt_item(it) for it in ready)
    else:
        lines.append("- (none)")
    lines.append("")

    lines.append(f"## Observing ({len(observing)} / cap {MAX_ACTIVE_CANDIDATES} incl. ready)")
    if observing:
        lines.extend(_fmt_item(it) for it in observing)
    else:
        lines.append("- (none)")
    lines.append("")

    if promoted:
        lines.append(f"## Promoted ({len(promoted)})")
        lines.extend(_fmt_item(it) for it in promoted[-10:])
        lines.append("")

    if dismissed:
        lines.append(f"## Dismissed Cooldown ({len(dismissed)})")
        lines.extend(_fmt_item(it) for it in dismissed)
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _save_candidates_store(store: dict, today_str: str) -> None:
    store["updated_at"] = today_str
    _atomic_write_json(CANDIDATES_JSON, store)
    _atomic_write_text(CANDIDATES_MD, _render_candidates_md(store))


def _make_candidate_id(category: str, rule: str) -> str:
    prefix = category[:4] if category else "misc"
    digest = hashlib.sha1(rule.strip().encode("utf-8")).hexdigest()[:6]
    return f"{prefix}-{digest}"


def _parse_iso_day(day_str: str | None) -> datetime.date:
    if day_str:
        try:
            return datetime.date.fromisoformat(day_str[:10])
        except ValueError:
            pass
    return datetime.date.today()


def cmd_candidate_list(status_filter: str = "active") -> int:
    store = _load_candidates_store()
    items = store.get("items", [])
    if status_filter == "active":
        filtered = [x for x in items if x.get("status") in ("observing", "ready")]
    elif status_filter == "all":
        filtered = list(items)
    else:
        filtered = [x for x in items if x.get("status") == status_filter]

    core_chars, core_state = _core_budget_info()
    print(f"CANDIDATES (filter={status_filter}, count={len(filtered)}/{len(items)}) | CORE={core_chars}/{MAX_CORE_CHARS} ({core_state})")
    if not filtered:
        print("EMPTY")
        return 0
    for it in filtered:
        days_n = len(it.get("days") or [])
        sess_n = len(it.get("sessions") or [])
        snooze = f" snooze={it['snooze_until']}" if it.get("snooze_until") else ""
        dismiss = f" dismiss={it['dismiss_until']}" if it.get("dismiss_until") else ""
        print(
            f"- [{it.get('status')}] id={it.get('id')} cat={it.get('category')} "
            f"scope={it.get('scope')}/{it.get('project') or '-'} act={it.get('action')} "
            f"days={days_n} sess={sess_n} last={it.get('last_seen')}{snooze}{dismiss} | {it.get('rule')}"
        )
    return 0


def cmd_candidate_record(
    *,
    cid: str | None,
    category: str,
    scope: str,
    project: str,
    action: str,
    target_clause: str,
    rule: str,
    evidence: str,
    session: str,
    date_str: str | None,
) -> int:
    today = _parse_iso_day(date_str)
    today_str = today.isoformat()
    cat = category if category in CANDIDATE_CATEGORIES else "expression"
    scp = "project" if scope == "project" else "global"
    act = "revise" if action == "revise" else "add"
    rule_clean = re.sub(r"\s+", " ", (rule or "").strip())
    if not rule_clean:
        print("ERROR: empty rule")
        return 1
    if len(rule_clean) > 80:
        rule_clean = rule_clean[:77].rstrip() + "..."
    sess_clean = (session or f"day-{today_str}").strip()[:16]
    ev_clean = re.sub(r"\s+", " ", (evidence or "").strip())
    ev_entry = f"{today_str}: {ev_clean[:80]}" if ev_clean else ""

    store = _load_candidates_store()
    items: list[dict] = store.setdefault("items", [])

    target_id = (cid or "").strip() or _make_candidate_id(cat, rule_clean)
    existing = next((x for x in items if x.get("id") == target_id), None)

    if existing is not None:
        if existing.get("status") == "dismissed":
            d_until = str(existing.get("dismiss_until") or "")
            if d_until and today_str < d_until:
                print(f"SKIPPED_DISMISSED_COOLDOWN: id={target_id} until={d_until}")
                return 0
            existing["status"] = "observing"
            existing["dismiss_until"] = ""
            existing["days"] = []
            existing["sessions"] = []
            existing["evidences"] = []
            existing["first_seen"] = today_str
        elif existing.get("status") == "promoted":
            print(f"ALREADY_PROMOTED: id={target_id}")
            return 0

        days = list(existing.get("days") or [])
        if today_str not in days:
            days.append(today_str)
        sessions = list(existing.get("sessions") or [])
        if sess_clean not in sessions:
            sessions.append(sess_clean)
        evidences = list(existing.get("evidences") or [])
        if ev_entry and ev_entry not in evidences:
            evidences.append(ev_entry)
            evidences = evidences[-2:]

        existing["category"] = cat
        existing["scope"] = scp
        if project:
            existing["project"] = project.strip()
        existing["action"] = act
        if target_clause:
            existing["target_clause"] = target_clause.strip()
        existing["rule"] = rule_clean
        existing["days"] = days
        existing["sessions"] = sessions
        existing["last_seen"] = today_str
        existing["evidences"] = evidences

        promoted_to_ready = False
        if existing.get("status") == "observing" and len(days) >= 2 and len(sessions) >= 2:
            existing["status"] = "ready"
            existing["ready_since"] = today_str
            existing["snooze_until"] = ""
            promoted_to_ready = True

        _save_candidates_store(store, today_str)
        tag = "PROMOTED_TO_READY" if promoted_to_ready else "UPDATED"
        print(f"{tag}: id={target_id} status={existing['status']} days={len(days)} sessions={len(sessions)}")
        return 0

    active = [x for x in items if x.get("status") in ("observing", "ready")]
    if len(active) >= MAX_ACTIVE_CANDIDATES:
        evictable = [x for x in active if x.get("status") == "observing" and len(x.get("days") or []) <= 1]
        if evictable:
            evictable.sort(key=lambda x: str(x.get("last_seen") or ""))
            items.remove(evictable[0])

    new_item = {
        "id": target_id,
        "category": cat,
        "scope": scp,
        "project": project.strip() if scp == "project" else "",
        "action": act,
        "target_clause": target_clause.strip() if act == "revise" else "",
        "rule": rule_clean,
        "days": [today_str],
        "sessions": [sess_clean],
        "first_seen": today_str,
        "last_seen": today_str,
        "evidences": [ev_entry] if ev_entry else [],
        "status": "observing",
        "ready_since": "",
        "snooze_until": "",
        "dismiss_until": "",
        "promoted_at": "",
    }
    items.append(new_item)
    _save_candidates_store(store, today_str)
    print(f"CREATED: id={target_id} status=observing days=1 sessions=1")
    return 0


def cmd_candidate_decide(
    cid: str,
    decision: str,
    date_str: str | None = None,
    days_override: int | None = None,
) -> int:
    today = _parse_iso_day(date_str)
    today_str = today.isoformat()
    store = _load_candidates_store()
    items: list[dict] = store.get("items", [])
    target = next((x for x in items if x.get("id") == cid), None)
    if target is None:
        print(f"NOT_FOUND: {cid}")
        return 1

    if decision == "promote":
        target["status"] = "promoted"
        target["promoted_at"] = today_str
        target["snooze_until"] = ""
        target["dismiss_until"] = ""
        _save_candidates_store(store, today_str)
        chars, state = _core_budget_info()
        print(f"PROMOTED: id={cid} scope={target.get('scope')} | CORE={chars}/{MAX_CORE_CHARS} ({state})")
        if state in ("NEAR_LIMIT", "OVER_LIMIT"):
            print("WARNING: 00-Core.md is near/over 800-char budget; merge or trim overlapping clauses before adding.")
        return 0

    if decision == "dismiss":
        cool = days_override if days_override and days_override > 0 else DEFAULT_DISMISS_DAYS
        until = (today + datetime.timedelta(days=cool)).isoformat()
        target["status"] = "dismissed"
        target["dismiss_until"] = until
        target["snooze_until"] = ""
        _save_candidates_store(store, today_str)
        print(f"DISMISSED: id={cid} cooldown_until={until}")
        return 0

    if decision == "snooze":
        cool = days_override if days_override and days_override > 0 else DEFAULT_SNOOZE_DAYS
        until = (today + datetime.timedelta(days=cool)).isoformat()
        target["snooze_until"] = until
        _save_candidates_store(store, today_str)
        print(f"SNOOZED: id={cid} snooze_until={until}")
        return 0

    print(f"INVALID_DECISION: {decision}")
    return 1


def cmd_candidate_gc(date_str: str | None = None) -> int:
    today = _parse_iso_day(date_str)
    today_str = today.isoformat()
    store = _load_candidates_store()
    items: list[dict] = store.get("items", [])

    kept: list[dict] = []
    removed_obs = 0
    removed_ready = 0
    removed_dismissed = 0

    for it in items:
        st = it.get("status")
        last_seen = _parse_iso_day(it.get("last_seen"))
        if st == "observing":
            days_cnt = len(it.get("days") or [])
            if days_cnt <= 1 and (today - last_seen).days > OBSERVE_EXPIRE_DAYS:
                removed_obs += 1
                continue
        elif st == "ready":
            ref_day = _parse_iso_day(it.get("ready_since") or it.get("last_seen"))
            if (today - ref_day).days > READY_EXPIRE_DAYS:
                removed_ready += 1
                continue
        elif st == "dismissed":
            d_until = str(it.get("dismiss_until") or "")
            if d_until and today_str >= d_until:
                removed_dismissed += 1
                continue
        kept.append(it)

    store["items"] = kept
    _save_candidates_store(store, today_str)
    print(
        f"CANDIDATE_GC (date={today_str}): removed_observing={removed_obs} "
        f"removed_ready={removed_ready} expired_dismissed={removed_dismissed} remaining={len(kept)}"
    )
    return 0


def cmd_rank(include_archive: bool = True) -> int:
    rows = []
    skip_names = {"readme.md", "00-impressions.md", "00-core.md", "00-radar.md", "core-candidates.md"}
    for path in iter_memory_notes(include_archive=include_archive):
        if path.name.lower() in skip_names:
            continue
        rows.append(compute_note_metrics(path))

    if not rows:
        print("NO_NOTES")
        return 0

    rows.sort(key=lambda r: (-r["search_score"], r["rel"]))
    print(f"{'SCORE':>6}  {'TIER':<7}  {'CAT':<10}  {'PIN':<3}  {'TOUCHED':<10}  {'FILE'}")
    print("-" * 78)
    for r in rows:
        tier = "L2:Arch" if r["in_archive"] else "L1:Actv"
        pin = "yes" if r["pinned"] else "no"
        print(f"{r['score']:6.2f}  {tier:<7}  {r['category']:<10}  {pin:<3}  {r['last_touched']:<10}  {r['rel']}")
    return 0


def cmd_touch(rel_path: str, revive: bool = False) -> int:
    target = (VAULT_DIR / rel_path).resolve()
    if not target.is_file():
        print(f"NOT_FOUND: {rel_path}")
        return 1

    today = datetime.date.today().isoformat()
    metrics = compute_note_metrics(target)
    updates = {"last_touched": today}

    if metrics["in_archive"]:
        new_count = metrics["recall_count"] + 1
        updates["recall_count"] = str(new_count)
        update_frontmatter(target, updates)
        if revive or new_count >= 2:
            PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
            dest = PROJECTS_DIR / target.name
            if dest.exists():
                dest = PROJECTS_DIR / f"{target.stem}-{today}{target.suffix}"
            shutil.move(str(target), str(dest))
            update_frontmatter(dest, {"status": "active", "recall_count": "0", "last_touched": today})
            print(f"REVIVED: {rel_path} -> {dest.relative_to(VAULT_DIR)} (recall_count={new_count})")
            return 0
        print(f"TOUCHED_ARCHIVE: {rel_path} (last_touched={today}, recall_count={new_count}/2)")
        return 0

    update_frontmatter(target, updates)
    print(f"TOUCHED: {rel_path} (last_touched={today})")
    return 0


def cmd_decay(threshold: float = 0.8, apply: bool = False) -> int:
    today = datetime.date.today()
    today_str = today.isoformat()
    candidates = []
    kept = []

    if PROJECTS_DIR.is_dir():
        for path in sorted(PROJECTS_DIR.glob("*.md")):
            if path.name.lower() == "readme.md":
                continue
            m = compute_note_metrics(path, today=today)
            if (not m["pinned"]) and m["score"] < threshold:
                candidates.append(m)
            else:
                kept.append(m)

    print(f"DECAY_CHECK (date={today_str}, threshold={threshold:.2f}, mode={'APPLY' if apply else 'DRY-RUN'})")
    print(f"KEEP: {len(kept)} note(s) | DEMOTE_CANDIDATES: {len(candidates)} note(s)")

    if not candidates:
        return 0

    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    for m in candidates:
        cap_hint = f" | capability={m['capability']}" if m["capability"] else ""
        print(f"  - {m['rel']} (score={m['score']:.2f}, days={m['delta_days']}, cat={m['category']}{cap_hint})")
        if apply:
            src: Path = m["path"]
            dest = ARCHIVE_DIR / src.name
            if dest.exists():
                dest = ARCHIVE_DIR / f"{src.stem}-{today_str}{src.suffix}"
            shutil.move(str(src), str(dest))
            update_frontmatter(
                dest,
                {
                    "status": "archived",
                    "archived_at": today_str,
                    "recall_count": "0",
                },
            )
            print(f"    -> MOVED to {dest.relative_to(VAULT_DIR)}")

    if apply:
        print("REMINDER: Distill capability tags into 00-Core.md (with user approval) and run `build-radar` to refresh 00-Radar.md.")
    else:
        print("NOTE: Unconfirmed active projects must NOT be archived automatically; ask user before running --apply.")
    return 0


def _collect_pending_inbox_files() -> list[tuple[str, Path]]:
    """Collect both legacy flat 98-Inbox/*.jsonl and v2.0 sharded 98-Inbox/YYYY-MM-DD/*.jsonl."""
    found: list[tuple[str, Path]] = []
    if not INBOX_DIR.is_dir():
        return found
    for child in sorted(INBOX_DIR.iterdir()):
        if child.is_file() and child.suffix == ".jsonl":
            found.append((child.stem, child))
        elif child.is_dir() and child.name not in ("runtime", "processed"):
            for sub in sorted(child.glob("*.jsonl")):
                if sub.is_file():
                    found.append((child.name, sub))
    return found


def cmd_inbox_dump() -> int:
    if not INBOX_DIR.is_dir():
        print("INBOX_EMPTY")
        return 0

    files = _collect_pending_inbox_files()
    if not files:
        print("INBOX_EMPTY")
        return 0

    grouped = defaultdict(list)
    total = 0
    for day_label, f in files:
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            key = (day_label, rec.get("conv", "unknown"), rec.get("ws", ""))
            grouped[key].append(rec)
            total += 1

    if total == 0:
        print("INBOX_EMPTY")
        return 0

    print(f"INBOX_ENTRIES: {total} across {len(grouped)} conversation(s)\n")
    for (day, conv, ws), items in sorted(grouped.items()):
        items.sort(key=lambda x: (str(x.get("ts") or ""), int(x.get("step") or 0)))
        ws_label = ws if ws else "(no workspace)"
        print(f"=== [{day}] conv={conv} ws={ws_label} ===")
        for it in items:
            role = "User" if it.get("role") == "user" else "Assistant"
            print(f"- ({role}) {it.get('text', '')}")
        print()
    return 0


def cmd_inbox_clear() -> int:
    if not INBOX_DIR.is_dir():
        print("INBOX_EMPTY")
        return 0

    files = _collect_pending_inbox_files()
    if not files:
        print("INBOX_EMPTY")
        return 0

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    moved = 0
    touched_dirs: set[Path] = set()
    for day_label, f in files:
        if f.parent != INBOX_DIR:
            dest_name = f"{day_label}_{f.stem}_{ts}.jsonl"
            touched_dirs.add(f.parent)
        else:
            dest_name = f"{f.stem}_{ts}.jsonl"
        dest = PROCESSED_DIR / dest_name
        shutil.move(str(f), str(dest))
        moved += 1

    for d in touched_dirs:
        try:
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        except Exception:
            pass

    cutoff = datetime.datetime.now() - datetime.timedelta(days=14)
    for pf in PROCESSED_DIR.glob("*.jsonl"):
        if datetime.datetime.fromtimestamp(pf.stat().st_mtime) < cutoff:
            pf.unlink(missing_ok=True)

    print(f"CLEARED {moved} inbox file(s) -> 98-Inbox/processed/")
    return 0


def cmd_commit(message: str) -> int:
    if not VAULT_DIR.is_dir():
        print(f"VAULT_NOT_FOUND: {VAULT_DIR}")
        return 1

    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if not (VAULT_DIR / ".git").is_dir():
        subprocess.run(["git", "init"], cwd=VAULT_DIR, check=True, capture_output=True, creationflags=no_win)
        subprocess.run(["git", "config", "user.name", "Agy Cortex"], cwd=VAULT_DIR, check=True, capture_output=True, creationflags=no_win)
        subprocess.run(["git", "config", "user.email", "agy-cortex@local"], cwd=VAULT_DIR, check=True, capture_output=True, creationflags=no_win)

    subprocess.run(["git", "add", "-A"], cwd=VAULT_DIR, check=True, capture_output=True, creationflags=no_win)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=VAULT_DIR, check=True, capture_output=True, text=True, creationflags=no_win)
    if not status.stdout.strip():
        print("NOTHING_TO_COMMIT")
        return 0

    subprocess.run(["git", "commit", "-m", message], cwd=VAULT_DIR, check=True, capture_output=True, creationflags=no_win)
    print(f"COMMITTED: {message}")
    return 0


def cmd_pack_backup(out_dir: str | None, include_persona: bool = True) -> int:
    if not VAULT_DIR.is_dir():
        print(f"VAULT_NOT_FOUND: {VAULT_DIR}")
        return 1

    target_dir = Path(out_dir) if out_dir else Path(os.environ.get("TEMP", os.environ.get("TMPDIR", str(VAULT_DIR))))
    target_dir.mkdir(parents=True, exist_ok=True)
    day = datetime.datetime.now().strftime("%Y-%m-%d")
    zip_path = target_dir / f"agy-cortex-backup-{day}.zip"
    persona_file = Path.home() / ".gemini" / "config" / "GEMINI.md"

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(VAULT_DIR.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(VAULT_DIR)
            parts = set(rel.parts)
            if ".git" in parts or "98-Inbox" in parts or path.suffix.lower() == ".zip":
                continue
            zf.write(path, arcname=str(rel))

        if include_persona and persona_file.is_file():
            zf.write(persona_file, arcname="_persona/GEMINI.md")

        restore_guide = (
            "# Agy Cortex Backup Restore Guide\n\n"
            "1. Extract all Markdown folders (excluding `_persona/`) into your vault directory (default `~/AgyCortex`, `$AGY_CORTEX_VAULT`, or legacy `$NIGHT_INDEX_VAULT` / `$AGY_MEMORY_VAULT` / `~/NightIndex` / `~/AgyMemory`).\n"
            "2. If `_persona/GEMINI.md` is included, copy it to `~/.gemini/config/GEMINI.md` to restore your global rules.\n"
            "3. Install and enable the `agy-cortex` plugin in Antigravity.\n"
        )
        zf.writestr("_persona/RESTORE.md", restore_guide)

    print(str(zip_path))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Agy Cortex CLI (v4.2 · Lossless JSON Facts + L1 Fact Cues + Pull-First FTS5)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="Initialize vault folders and starter templates")

    p_search = sub.add_parser("search", help="Pull-First SQLite FTS5 full-text + recent 98-Inbox search across the entire vault")
    p_search.add_argument("query", help="Keyword, entity name, or multi-term query to search")
    p_search.add_argument("--no-archive", action="store_true", help="Exclude 99-Archive from search")
    p_search.add_argument("--no-inbox", action="store_true", help="Exclude recent 98-Inbox shards from search")
    p_search.add_argument("--inbox-days", type=int, default=14, help="Lookback window in days for 98-Inbox (default: 14)")
    p_search.add_argument("--max-hits", type=int, default=18, help="Max FTS results to print")
    p_search.add_argument("--semantic", action="store_true", help="Opt-in: also run optional offline semantic search")
    p_search.add_argument("--lexical", action="store_true", help="Legacy alias (FTS5 is already default)")

    p_fts = sub.add_parser("fts-build", help="Sync or rebuild the zero-dependency SQLite FTS5 full-text index")
    p_fts.add_argument("--force", action="store_true", help="Rebuild FTS5 index from scratch")

    p_fadd = sub.add_parser("fact-add", help="Add or append a versioned atomic fact in 01-Profile/facts.json (+ auto-render facts.md)")
    p_fadd.add_argument("entity", help="Entity or topic name (e.g. Gateway, Portal, Blender)")
    p_fadd.add_argument("detail", help="Exact value / URL / port / path / concise fact")
    p_fadd.add_argument("--key", default="", help="Stable attribute key (e.g. gateway.port, portal.url)")
    p_fadd.add_argument("--scope", default="global", help="Scope (e.g. global, dev, prod)")
    p_fadd.add_argument("--category", default="entity", help="Short category label (e.g. endpoint/tool/person/pitfall)")
    p_fadd.add_argument("--note", default="", help="Concise applicability note or context")
    p_fadd.add_argument("--mode", default="direct", choices=["direct", "verify"], help="L1 cue mode: direct value or verify-before-acting")
    p_fadd.add_argument("--pin", action="store_true", default=None, help="Pin critical fact/pitfall in L1 Fact Cues")
    p_fadd.add_argument("--unpin", action="store_true", help="Unpin fact from L1 priority bucket")
    p_fadd.add_argument("--until", default="", help="Optional expiry date YYYY-MM-DD")
    p_fadd.add_argument("--supersedes", default="", help="Optional prior fact ID (e.g. F007) to supersede")

    p_flist = sub.add_parser("fact-list", help="List or filter atomic facts from 01-Profile/facts.json")
    p_flist.add_argument("query", nargs="?", default="", help="Optional substring filter")
    p_flist.add_argument("--history", action="store_true", help="Include superseded and expired versions")

    p_fcues = sub.add_parser("fact-cues", help="Preview deterministic L1 Fact Cues (<= 600 chars)")
    p_fcues.add_argument("--max-chars", type=int, default=600, help="Hard character cap (default: 600)")

    p_recall = sub.add_parser("recall", help="Semantic recall + 1-hop association lookup (falls back to keyword search)")
    p_recall.add_argument("query", help="Natural-language clue to recall")
    p_recall.add_argument("--top", type=int, default=5, help="Max semantic hits (default: 5)")
    p_recall.add_argument("--no-archive", action="store_true", help="Exclude 99-Archive")
    p_recall.add_argument("--lexical", action="store_true", help="Force keyword-only fallback")

    p_idx_build = sub.add_parser("index-build", help="Build or incrementally update optional local ONNX semantic index")
    p_idx_build.add_argument("--force", action="store_true", help="Rebuild all vectors from scratch")

    sub.add_parser("index-status", help="Inspect optional local ONNX model and semantic index status")

    p_fb_mt = sub.add_parser("fb-mute-trigger", help="Suppress a specific keyword trigger for one note (or '*')")
    p_fb_mt.add_argument("rel_path", help="Vault-relative note path (e.g. 02-Projects/foo.md) or '*'")
    p_fb_mt.add_argument("trigger", help="Trigger keyword/alias to suppress for this note")
    p_fb_mt.add_argument("--reason", default="", help="Optional human note")

    p_fb_me = sub.add_parser("fb-mute-edge", help="Mute an automatic wikilink 1-hop edge without editing Markdown")
    p_fb_me.add_argument("src_rel", help="Source note relative path (or '*')")
    p_fb_me.add_argument("dst_rel", help="Destination note relative path")
    p_fb_me.add_argument("--reason", default="", help="Optional human note")

    p_fb_bq = sub.add_parser("fb-ban-query", help="Add a semantic negative anchor (minefield) for a note")
    p_fb_bq.add_argument("rel_path", help="Vault-relative note path that falsely triggered")
    p_fb_bq.add_argument("query", help="The user phrase that should NOT recall this note")
    p_fb_bq.add_argument("--reason", default="", help="Optional human note")

    sub.add_parser("fb-rules", help="List all explicit flashback correction rules")

    p_fb_un = sub.add_parser("fb-unmute", help="Remove an explicit correction rule by ID (fully reversible)")
    p_fb_un.add_argument("rule_id", help="Rule ID from fb-rules (e.g. tr-xxxxxx / ed-xxxxxx / na-xxxxxx)")

    p_fb_rep = sub.add_parser("fb-report", help="Show weekly flashback hygiene report (noisy/cooled/useful)")
    p_fb_rep.add_argument("--days", type=int, default=7, help="Lookback window in days (default: 7)")

    p_fb_rst = sub.add_parser("fb-reset-stats", help="Reset implicit flashback cooldown/stats")
    p_fb_rst.add_argument("--target", default=None, help="Optional target_key or rel_path (default: reset all)")

    p_rank = sub.add_parser("rank", help="List memory notes ranked by effective heat score")
    p_rank.add_argument("--no-archive", action="store_true", help="Exclude 99-Archive")

    p_touch = sub.add_parser("touch", help="Refresh last_touched (and increment recall_count for archived notes)")
    p_touch.add_argument("rel_path", help="Relative path inside vault, e.g. 02-Projects/my-app.md")
    p_touch.add_argument("--revive", action="store_true", help="Force revive an archived note back to 02-Projects/")

    p_decay = sub.add_parser("decay", help="Check or apply memory decay (demote cold notes to 99-Archive/)")
    p_decay.add_argument("--threshold", type=float, default=0.8, help="Demotion score threshold (default: 0.8)")
    p_decay.add_argument("--apply", action="store_true", help="Actually move cold notes to 99-Archive/ (default: dry-run)")

    p_radar = sub.add_parser("build-radar", help="Deterministically build 00-Radar.md from Top-N active projects")
    p_radar.add_argument("--top", type=int, default=5, help="Max active projects shown on radar (default: 5)")

    sub.add_parser("core-check", help="Check 00-Core.md character budget against 800-char limit")

    p_clist = sub.add_parser("candidate-list", help="List core-card growth observation candidates")
    p_clist.add_argument(
        "--status",
        default="active",
        choices=["active", "all", "observing", "ready", "promoted", "dismissed"],
        help="Filter candidate status (default: active)",
    )

    p_crec = sub.add_parser("candidate-record", help="Record or merge an observed preference candidate")
    p_crec.add_argument("--id", default=None, help="Existing or custom candidate ID (auto-generated if omitted)")
    p_crec.add_argument("--category", default="expression", choices=list(CANDIDATE_CATEGORIES))
    p_crec.add_argument("--scope", default="global", choices=["global", "project"])
    p_crec.add_argument("--project", default="", help="Target project name when scope=project")
    p_crec.add_argument("--action", default="add", choices=["add", "revise"])
    p_crec.add_argument("--target-clause", default="", help="Existing 00-Core clause to replace when action=revise")
    p_crec.add_argument("--rule", required=True, help="Concise rule draft (<= 80 chars)")
    p_crec.add_argument("--evidence", default="", help="Short quote of user's actual words")
    p_crec.add_argument("--session", default="", help="Conversation ID short prefix for cross-session dedup")
    p_crec.add_argument("--date", default=None, help="Override date YYYY-MM-DD (default: today)")

    p_cdec = sub.add_parser("candidate-decide", help="Apply user decision (promote/dismiss/snooze) to a candidate")
    p_cdec.add_argument("--id", required=True, help="Candidate ID")
    p_cdec.add_argument("--decision", required=True, choices=["promote", "dismiss", "snooze"])
    p_cdec.add_argument("--date", default=None, help="Override date YYYY-MM-DD (default: today)")
    p_cdec.add_argument("--days", type=int, default=None, help="Custom cooldown days for snooze/dismiss")

    p_cgc = sub.add_parser("candidate-gc", help="Expire stale single-hit observations, ignored ready items, and old dismissals")
    p_cgc.add_argument("--date", default=None, help="Override reference date YYYY-MM-DD (default: today)")

    sub.add_parser("inbox-dump", help="Print pending inbox items")
    sub.add_parser("inbox-clear", help="Archive processed inbox items")

    p_commit = sub.add_parser("commit", help="Git commit vault changes")
    p_commit.add_argument("message", help="Commit message")

    p_pack = sub.add_parser("pack-backup", help="Create a zip backup of the vault (and optionally GEMINI.md)")
    p_pack.add_argument("--out-dir", default=None, help="Output directory for zip")
    p_pack.add_argument("--no-persona", action="store_true", help="Exclude ~/.gemini/config/GEMINI.md from backup")

    args = parser.parse_args()
    if args.cmd == "init":
        return cmd_init()
    if args.cmd == "search":
        return cmd_search(
            args.query,
            max_hits=args.max_hits,
            include_archive=not args.no_archive,
            lexical_only=args.lexical,
            include_inbox=not args.no_inbox,
            inbox_days=args.inbox_days,
            use_semantic=args.semantic,
        )
    if args.cmd == "fts-build":
        return cmd_fts_build(force=args.force)
    if args.cmd == "fact-add":
        pin_val = False if args.unpin else (True if args.pin else None)
        return cmd_fact_add(
            args.entity,
            args.detail,
            key=args.key,
            scope=args.scope,
            category=args.category,
            note=args.note,
            mode=args.mode,
            pin=pin_val,
            until=args.until,
            supersedes=args.supersedes,
        )
    if args.cmd == "fact-list":
        return cmd_fact_list(args.query, include_history=args.history)
    if args.cmd == "fact-cues":
        return cmd_fact_cues(max_chars=args.max_chars)
    if args.cmd == "recall":
        return cmd_recall(
            args.query,
            top_k=args.top,
            include_archive=not args.no_archive,
            lexical_only=args.lexical,
        )
    if args.cmd == "index-build":
        return cmd_index_build(force=args.force)
    if args.cmd == "index-status":
        return cmd_index_status()
    if args.cmd == "fb-mute-trigger":
        return cmd_fb_mute_trigger(args.rel_path, args.trigger, reason=args.reason)
    if args.cmd == "fb-mute-edge":
        return cmd_fb_mute_edge(args.src_rel, args.dst_rel, reason=args.reason)
    if args.cmd == "fb-ban-query":
        return cmd_fb_ban_query(args.rel_path, args.query, reason=args.reason)
    if args.cmd == "fb-rules":
        return cmd_fb_rules()
    if args.cmd == "fb-unmute":
        return cmd_fb_unmute(args.rule_id)
    if args.cmd == "fb-report":
        return cmd_fb_report(days=args.days)
    if args.cmd == "fb-reset-stats":
        return cmd_fb_reset_stats(target=args.target)
    if args.cmd == "rank":
        return cmd_rank(include_archive=not args.no_archive)
    if args.cmd == "touch":
        return cmd_touch(args.rel_path, revive=args.revive)
    if args.cmd == "decay":
        return cmd_decay(threshold=args.threshold, apply=args.apply)
    if args.cmd == "build-radar":
        return cmd_build_radar(top=args.top)
    if args.cmd == "core-check":
        return cmd_core_check()
    if args.cmd == "candidate-list":
        return cmd_candidate_list(status_filter=args.status)
    if args.cmd == "candidate-record":
        return cmd_candidate_record(
            cid=args.id,
            category=args.category,
            scope=args.scope,
            project=args.project,
            action=args.action,
            target_clause=args.target_clause,
            rule=args.rule,
            evidence=args.evidence,
            session=args.session,
            date_str=args.date,
        )
    if args.cmd == "candidate-decide":
        return cmd_candidate_decide(cid=args.id, decision=args.decision, date_str=args.date, days_override=args.days)
    if args.cmd == "candidate-gc":
        return cmd_candidate_gc(date_str=args.date)
    if args.cmd == "inbox-dump":
        return cmd_inbox_dump()
    if args.cmd == "inbox-clear":
        return cmd_inbox_clear()
    if args.cmd == "commit":
        return cmd_commit(args.message)
    if args.cmd == "pack-backup":
        return cmd_pack_backup(args.out_dir, include_persona=not args.no_persona)
    return 1


if __name__ == "__main__":
    sys.exit(main())
