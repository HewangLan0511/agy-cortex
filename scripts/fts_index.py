#!/usr/bin/env python3
"""Zero-dependency SQLite FTS5 full-text & entity index for Agy Cortex (v4.1 · Pull-First).

Design principles:
- 100% Python stdlib (sqlite3 FTS5) — zero ONNX/numpy/third-party packages, millisecond sync.
- Markdown vault remains the sole source of truth; derived cache lives at
  `98-Inbox/runtime/fts_index.sqlite` (excluded from Git & backups, rebuildable in <50ms).
- Indexes full body text (with exact 1-indexed `#Lstart-Lend` line ranges) across:
  01-Profile/ (including facts.md & preferences.md), 02-Projects/, 03-Decisions/,
  04-Daily/, and 99-Archive/ — never blind to facts buried inside note bodies.
- Bilingual CJK + ASCII tokenization: extracts ASCII identifiers + split sub-tokens
  (e.g. `example.org` -> `example.org`, `example`, `org`) and overlapping CJK bigrams/trigrams so
  2-char CJK terms and product names match accurately.
- Automatic incremental mtime+size sync on every search: newly edited notes are searchable
  immediately with zero manual index rebuilds.
"""

from __future__ import annotations

import datetime
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0.0"

FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
ASCII_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,63}")
ASCII_SUB_RE = re.compile(r"[A-Za-z0-9]+")
CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]+")
WHITESPACE_RE = re.compile(r"\s+")
HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")
UNTIL_TAG_RE = re.compile(r"\[until:(\d{4}-\d{2}-\d{2})\]", re.IGNORECASE)

KIND_BOOST = {
    "fact": 1.85,
    "profile": 1.45,
    "decision": 1.40,
    "project": 1.20,
    "daily": 0.95,
    "archive": 0.80,
}

FTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
    rel_path TEXT PRIMARY KEY,
    mtime_ns INTEGER NOT NULL,
    size INTEGER NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    until_day TEXT NOT NULL DEFAULT '',
    in_archive INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
    rel_path TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    section TEXT NOT NULL,
    line_start INTEGER NOT NULL,
    line_end INTEGER NOT NULL,
    raw_text TEXT NOT NULL,
    until_day TEXT NOT NULL DEFAULT '',
    in_archive INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_chunks_rel ON chunks(rel_path);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    tokens,
    content='',
    tokenize='unicode61 remove_diacritics 1'
);
"""


def default_fts_path(vault_dir: Path) -> Path:
    return vault_dir / "98-Inbox" / "runtime" / "fts_index.sqlite"


def parse_frontmatter(text: str) -> tuple[dict[str, str], int]:
    """Return (meta_dict, body_start_line_1indexed)."""
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}, 1
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        s = line.strip()
        if not s or s.startswith("#") or ":" not in s:
            continue
        k, v = line.split(":", 1)
        meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    body_start_line = text[: m.end()].count("\n") + 1
    return meta, body_start_line


def tokenize_for_fts(text: str) -> str:
    """Produce space-separated ASCII + CJK n-gram tokens for SQLite FTS5 unicode61."""
    if not text:
        return ""
    tokens: list[str] = []

    for m in ASCII_TOKEN_RE.finditer(text):
        raw = m.group(0).lower().strip("._:/-")
        if not raw:
            continue
        comp = re.sub(r"[^a-z0-9]+", "", raw)
        if comp:
            tokens.append(comp)
        for sub in ASCII_SUB_RE.findall(raw):
            if sub and sub != comp:
                tokens.append(sub)

    for m in CJK_RUN_RE.finditer(text):
        run = m.group(0)
        n = len(run)
        if n == 1:
            tokens.append(run)
            continue
        for i in range(n - 1):
            tokens.append(run[i : i + 2])
        for i in range(n - 2):
            tokens.append(run[i : i + 3])

    return " ".join(tokens)


def _query_term_to_fts_clause(term: str) -> str:
    """Convert a single search term into an FTS5 match expression."""
    t = term.strip()
    if not t:
        return ""
    parts: list[str] = []
    for m in ASCII_TOKEN_RE.finditer(t):
        raw = m.group(0).lower().strip("._:/-")
        if not raw:
            continue
        subs = ASCII_SUB_RE.findall(raw)
        if len(subs) == 1:
            parts.append(f'"{subs[0]}"')
        elif len(subs) > 1:
            parts.append("(" + " AND ".join(f'"{s}"' for s in subs) + ")")
    for m in CJK_RUN_RE.finditer(t):
        run = m.group(0)
        n = len(run)
        if n <= 2:
            parts.append(f'"{run}"')
        else:
            bigrams = [f'"{run[i : i + 2]}"' for i in range(n - 1)]
            parts.append("(" + " AND ".join(bigrams) + ")")
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    return "(" + " AND ".join(parts) + ")"


def _infer_kind(rel_path: str) -> tuple[str, int]:
    norm = rel_path.replace("\\", "/")
    low = norm.lower()
    if low == "01-profile/facts.md":
        return "fact", 0
    if low.startswith("01-profile/"):
        return "profile", 0
    if low.startswith("03-decisions/"):
        return "decision", 0
    if low.startswith("02-projects/"):
        return "project", 0
    if low.startswith("04-daily/"):
        return "daily", 0
    if low.startswith("99-archive/"):
        return "archive", 1
    return "note", 0


def _is_indexable_note(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    low = norm.lower()
    if not low.endswith(".md"):
        return False
    parts = norm.split("/")
    if ".git" in parts or "98-inbox" in [p.lower() for p in parts]:
        return False
    if low in ("00-core.md", "00-radar.md", "00-impressions.md"):
        return False
    if low == "01-profile/core-candidates.md":
        return False
    if parts[-1].lower() == "readme.md" and not low.startswith("03-decisions/"):
        return False
    return True


def _chunk_markdown(path: Path, rel_path: str, kind: str, in_archive: int) -> tuple[str, str, list[dict[str, Any]]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    meta, body_start = parse_frontmatter(text)
    title = (meta.get("title") or path.stem).strip()
    until_day = (meta.get("until") or "").strip()[:10]
    aliases = (meta.get("aliases") or "").strip()
    keywords = (meta.get("keywords") or "").strip()
    summary = (meta.get("summary") or "").strip()

    all_lines = text.splitlines()
    chunks: list[dict[str, Any]] = []

    meta_header = " | ".join(x for x in (title, aliases, keywords, summary) if x)
    if meta_header and kind in ("project", "archive", "profile"):
        chunks.append(
            {
                "section": "metadata",
                "line_start": 1,
                "line_end": max(1, min(len(all_lines), body_start - 1 if body_start > 1 else 3)),
                "raw_text": meta_header,
                "until_day": until_day,
            }
        )

    line_granular = kind in ("fact", "decision") or rel_path.lower().endswith("preferences.md")
    cur_section = title
    buf_lines: list[str] = []
    buf_start = body_start
    buf_chars = 0
    max_chunk_chars = 420

    def flush_buf(end_line: int) -> None:
        nonlocal buf_lines, buf_chars
        if not buf_lines:
            return
        raw = "\n".join(buf_lines).strip()
        if raw:
            line_until = until_day
            um = UNTIL_TAG_RE.search(raw)
            if um:
                line_until = um.group(1)
            chunks.append(
                {
                    "section": cur_section,
                    "line_start": buf_start,
                    "line_end": max(buf_start, end_line),
                    "raw_text": raw,
                    "until_day": line_until,
                }
            )
        buf_lines = []
        buf_chars = 0

    for idx in range(body_start, len(all_lines) + 1):
        line = all_lines[idx - 1]
        s = line.strip()
        hm = HEADING_RE.match(s)
        if hm:
            flush_buf(idx - 1)
            cur_section = hm.group(2).strip() or title
            buf_start = idx + 1
            continue
        if not s or s.startswith("<!--"):
            if buf_lines:
                flush_buf(idx - 1)
            buf_start = idx + 1
            continue
        if line_granular and (s.startswith("- ") or (s.startswith("|") and not re.match(r"^\|\s*[:-]+", s))):
            flush_buf(idx - 1)
            line_until = until_day
            um = UNTIL_TAG_RE.search(s)
            if um:
                line_until = um.group(1)
            if not re.match(r"^\|\s*(?:Entity|实体)\s*\|", s, re.I):
                chunks.append(
                    {
                        "section": cur_section,
                        "line_start": idx,
                        "line_end": idx,
                        "raw_text": s,
                        "until_day": line_until,
                    }
                )
            buf_start = idx + 1
            continue

        if not buf_lines:
            buf_start = idx
        buf_lines.append(s)
        buf_chars += len(s) + 1
        if buf_chars >= max_chunk_chars:
            flush_buf(idx)
            buf_start = idx + 1

    flush_buf(len(all_lines))
    return title, until_day, chunks


def _ensure_db(db_path: Path, force: bool = False) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if force and db_path.is_file():
        db_path.unlink(missing_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.executescript(FTS_SCHEMA)
    row = conn.execute("SELECT v FROM meta WHERE k = 'schema_version'").fetchone()
    if row is None or row["v"] != SCHEMA_VERSION:
        with conn:
            conn.executescript(
                "DROP TABLE IF EXISTS chunks_fts; DROP TABLE IF EXISTS chunks; DROP TABLE IF EXISTS files;"
            )
            conn.executescript(FTS_SCHEMA)
            conn.execute(
                "INSERT OR REPLACE INTO meta (k, v) VALUES ('schema_version', ?)",
                (SCHEMA_VERSION,),
            )
    return conn


def sync_index(vault_dir: Path, *, force: bool = False) -> dict[str, Any]:
    """Incrementally synchronize all indexable vault Markdown files into SQLite FTS5."""
    t0 = time.perf_counter()
    db_path = default_fts_path(vault_dir)
    disk_files: dict[str, tuple[Path, int, int]] = {}
    if vault_dir.is_dir():
        for p in sorted(vault_dir.rglob("*.md")):
            try:
                rel = str(p.relative_to(vault_dir)).replace("\\", "/")
            except Exception:
                continue
            if not _is_indexable_note(rel):
                continue
            try:
                st = p.stat()
            except Exception:
                continue
            disk_files[rel] = (p, int(st.st_mtime_ns), int(st.st_size))

    with closing(_ensure_db(db_path, force=force)) as conn:
        existing: dict[str, tuple[int, int]] = {
            r["rel_path"]: (int(r["mtime_ns"]), int(r["size"]))
            for r in conn.execute("SELECT rel_path, mtime_ns, size FROM files").fetchall()
        }

        removed = [rel for rel in existing if rel not in disk_files]
        changed = [
            rel
            for rel, (_, mt, sz) in disk_files.items()
            if force or rel not in existing or existing[rel] != (mt, sz)
        ]

        if removed or changed:
            with conn:
                for rel in removed + changed:
                    old_ids = [
                        r[0]
                        for r in conn.execute(
                            "SELECT chunk_id FROM chunks WHERE rel_path = ?", (rel,)
                        ).fetchall()
                    ]
                    for cid in old_ids:
                        conn.execute(
                            "INSERT INTO chunks_fts(chunks_fts, rowid, tokens) VALUES ('delete', ?, '')",
                            (cid,),
                        )
                    conn.execute("DELETE FROM chunks WHERE rel_path = ?", (rel,))
                    if rel in removed:
                        conn.execute("DELETE FROM files WHERE rel_path = ?", (rel,))

                for rel in changed:
                    p, mt, sz = disk_files[rel]
                    kind, in_arch = _infer_kind(rel)
                    try:
                        title, until_day, chunks = _chunk_markdown(p, rel, kind, in_arch)
                    except Exception:
                        continue
                    conn.execute(
                        "INSERT OR REPLACE INTO files (rel_path, mtime_ns, size, kind, title, until_day, in_archive) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (rel, mt, sz, kind, title, until_day, in_arch),
                    )
                    for ch in chunks:
                        cur = conn.execute(
                            "INSERT INTO chunks (rel_path, kind, title, section, line_start, line_end, raw_text, until_day, in_archive) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                rel,
                                kind,
                                title,
                                ch["section"],
                                ch["line_start"],
                                ch["line_end"],
                                ch["raw_text"],
                                ch["until_day"],
                                in_arch,
                            ),
                        )
                        cid = cur.lastrowid
                        tok_str = tokenize_for_fts(f"{title} {ch['section']} {ch['raw_text']}")
                        conn.execute(
                            "INSERT INTO chunks_fts (rowid, tokens) VALUES (?, ?)",
                            (cid, tok_str),
                        )
                conn.execute(
                    "INSERT OR REPLACE INTO meta (k, v) VALUES ('updated_at', ?)",
                    (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),),
                )

        total_files = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        total_chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "ok": True,
        "db_path": str(db_path),
        "total_files": int(total_files),
        "total_chunks": int(total_chunks),
        "updated_files": len(changed),
        "removed_files": len(removed),
        "elapsed_ms": elapsed_ms,
    }


def _is_expired(until_day: str, today_iso: str) -> bool:
    if not until_day or len(until_day) < 10:
        return False
    return today_iso > until_day[:10]


def search_fts(
    vault_dir: Path,
    query: str,
    *,
    limit: int = 15,
    include_archive: bool = True,
    auto_sync: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run millisecond BM25 + exact-phrase full-text search across the entire Markdown vault."""
    q_raw = (query or "").strip()
    if not q_raw:
        return [], {"total_files": 0, "total_chunks": 0, "elapsed_ms": 0}

    sync_info: dict[str, Any] = {"total_files": 0, "total_chunks": 0, "elapsed_ms": 0}
    if auto_sync:
        sync_info = sync_index(vault_dir, force=False)

    db_path = default_fts_path(vault_dir)
    if not db_path.is_file():
        return [], sync_info

    raw_terms = [t for t in re.split(r"[\s,，、/|]+", q_raw) if t.strip()]
    if not raw_terms:
        raw_terms = [q_raw]

    term_clauses = [c for c in (_query_term_to_fts_clause(t) for t in raw_terms) if c]
    if not term_clauses:
        return [], sync_info

    today_iso = datetime.date.today().isoformat()
    q_low = q_raw.lower()
    raw_terms_low = [t.lower() for t in raw_terms]

    def _run_match(fts_expr: str, mode_label: str) -> list[dict[str, Any]]:
        arch_filter = "" if include_archive else "AND c.in_archive = 0"
        sql = f"""
            SELECT c.chunk_id, c.rel_path, c.kind, c.title, c.section,
                   c.line_start, c.line_end, c.raw_text, c.until_day, c.in_archive,
                   bm25(chunks_fts) AS bm25_score
            FROM chunks_fts
            JOIN chunks c ON c.chunk_id = chunks_fts.rowid
            WHERE chunks_fts MATCH ? {arch_filter}
            ORDER BY bm25_score ASC
            LIMIT ?
        """
        out: list[dict[str, Any]] = []
        with closing(sqlite3.connect(str(db_path), timeout=5.0)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(sql, (fts_expr, max(limit * 3, 30))).fetchall()
        for r in rows:
            if _is_expired(str(r["until_day"] or ""), today_iso):
                continue
            raw_txt = str(r["raw_text"] or "")
            hay = f"{r['title']} {r['section']} {raw_txt}".lower()
            bm = max(0.05, -float(r["bm25_score"] or 0.0))
            boost = KIND_BOOST.get(str(r["kind"]), 1.0)
            if q_low in hay:
                boost *= 1.6
            else:
                term_hits = sum(1 for tl in raw_terms_low if tl in hay)
                if term_hits == len(raw_terms_low):
                    boost *= 1.35
                elif term_hits > 0:
                    boost *= 1.0 + 0.1 * term_hits
            score = round(bm * boost, 3)
            snippet = WHITESPACE_RE.sub(" ", raw_txt).strip()
            if len(snippet) > 220:
                snippet = snippet[:219].rstrip() + "..."
            out.append(
                {
                    "chunk_id": int(r["chunk_id"]),
                    "rel_path": str(r["rel_path"]),
                    "kind": str(r["kind"]),
                    "title": str(r["title"]),
                    "section": str(r["section"]),
                    "line_start": int(r["line_start"]),
                    "line_end": int(r["line_end"]),
                    "snippet": snippet,
                    "in_archive": bool(r["in_archive"]),
                    "score": score,
                    "match_mode": mode_label,
                }
            )
        out.sort(key=lambda x: (-x["score"], x["rel_path"], x["line_start"]))
        return out

    and_expr = " AND ".join(term_clauses)
    hits = _run_match(and_expr, "exact")

    if len(term_clauses) > 1 and len(hits) < 3:
        seen_ids = {h["chunk_id"] for h in hits}
        or_expr = " OR ".join(term_clauses)
        for h in _run_match(or_expr, "partial"):
            if h["chunk_id"] not in seen_ids:
                h["score"] = round(h["score"] * 0.65, 3)
                hits.append(h)
                seen_ids.add(h["chunk_id"])

    per_file: dict[str, int] = {}
    final_hits: list[dict[str, Any]] = []
    for h in hits:
        cnt = per_file.get(h["rel_path"], 0)
        if cnt >= 3:
            continue
        per_file[h["rel_path"]] = cnt + 1
        final_hits.append(h)
        if len(final_hits) >= limit:
            break

    return final_hits, sync_info
