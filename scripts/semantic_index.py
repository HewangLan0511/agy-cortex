#!/usr/bin/env python3
"""Optional offline semantic index, explicit [[wikilink]] graph & feedback engine for Agy Cortex (v4.0).

Design principles:
- Markdown vault ($AGY_CORTEX_VAULT, legacy $NIGHT_INDEX_VAULT / $AGY_MEMORY_VAULT, ~/AgyCortex, or existing ~/NightIndex / ~/AgyMemory) remains the sole source of truth.
- Explicit user correction rules live in plain-text JSON (01-Profile/flashback-rules.json),
  so they are Git-versioned, auditable, reversible, and backed up with zero binaries.
- Derived SQLite index lives under 98-Inbox/runtime/semantic_index.sqlite
  (automatically excluded from Git history and portable zip backups), holding section vectors,
  explicit [[wikilink]] edges, compiled negative-anchor vectors, and implicit feedback stats.
- Bring-Your-Own-Model (BYOM): drop any standard ONNX sentence-embedding model
  (model.onnx + tokenizer.json) into $AGY_CORTEX_EMBED_MODEL_DIR (or legacy $NIGHT_INDEX_EMBED_MODEL_DIR / $AGY_EMBED_MODEL_DIR)
  or <plugin>/models/. No model binaries are bundled; no daemon or network access at runtime.
- Section-level chunking (by `##` / `###` headings) tracks exact 1-indexed line ranges
  (`line_start`, `line_end`) and canonical `sec_idx` so wikilinks always point to section 0.
- Strict Fail-Open: missing model, optional packages, or index silently degrades to
  empty results so core Python-stdlib keyword/alias features keep working seamlessly.
- 1-hop association lookup (get_related_entries) is pure read-only SQLite (<2ms)
  and never imports numpy/onnxruntime.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
import time
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "2.3.0"

IMPLICIT_COOLDOWN_STREAK = 3
IMPLICIT_COOLDOWN_DAYS = 30
NEG_ANCHOR_MIN_COSINE = 0.76
NEG_ANCHOR_DOC_MARGIN = 0.06

FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
UNTIL_TAG_RE = re.compile(r"\[until:(\d{4}-\d{2}-\d{2})\]", re.IGNORECASE)
MD_IMG_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
WHITESPACE_RE = re.compile(r"\s+")

GENERIC_TAGS = {
    "project", "projects", "plugin", "plugins", "antigravity", "hippocampus",
    "night-index", "nightindex", "agy-cortex", "agycortex", "cortex",
    "decisions", "decision", "profile", "archive",
    "archived", "task", "note", "notes", "local", "windows", "macos", "linux",
    "python", "node", "git",
}

MAX_NEIGHBORS_PER_DOC = 5
MAX_SNIPPET_CHARS = 420
EMBED_EXCERPT_CHARS = 900
SECTION_MAX_CHARS = 900

INDEX_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS docs (
    entry_id TEXT PRIMARY KEY,
    rel_path TEXT NOT NULL,
    kind TEXT NOT NULL,
    sec_idx INTEGER NOT NULL DEFAULT 0,
    line_start INTEGER NOT NULL DEFAULT 1,
    line_end INTEGER NOT NULL DEFAULT 1,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    snippet TEXT NOT NULL,
    aliases_json TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    links_json TEXT NOT NULL,
    until_day TEXT NOT NULL DEFAULT '',
    in_archive INTEGER NOT NULL DEFAULT 0,
    weight REAL NOT NULL DEFAULT 3.0,
    last_touched TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL,
    embedding BLOB NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS associations (
    src_id TEXT NOT NULL,
    dst_id TEXT NOT NULL,
    strength REAL NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY (src_id, dst_id)
);
CREATE INDEX IF NOT EXISTS idx_assoc_src ON associations(src_id, strength DESC);
CREATE TABLE IF NOT EXISTS negative_anchors (
    rule_id TEXT PRIMARY KEY,
    rel_path TEXT NOT NULL,
    query_text TEXT NOT NULL,
    query_hash TEXT NOT NULL,
    embedding BLOB NOT NULL,
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_neg_rel ON negative_anchors(rel_path);
CREATE TABLE IF NOT EXISTS flashback_stats (
    target_key TEXT PRIMARY KEY,
    channel TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    shown_count INTEGER NOT NULL DEFAULT 0,
    hit_count INTEGER NOT NULL DEFAULT 0,
    miss_count INTEGER NOT NULL DEFAULT 0,
    miss_streak INTEGER NOT NULL DEFAULT 0,
    last_shown TEXT NOT NULL DEFAULT '',
    last_hit TEXT NOT NULL DEFAULT '',
    cooldown_until TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_fb_stats_rel ON flashback_stats(rel_path);
"""


def default_vault_dir() -> Path:
    for var in ("AGY_CORTEX_VAULT", "NIGHT_INDEX_VAULT", "AGY_MEMORY_VAULT"):
        env_vault = os.environ.get(var, "").strip()
        if env_vault:
            return Path(env_vault).expanduser()
    preferred = Path.home() / "AgyCortex"
    if preferred.exists():
        return preferred
    for legacy in (Path.home() / "NightIndex", Path.home() / "AgyMemory"):
        if legacy.exists():
            return legacy
    return preferred


def default_index_path(vault_dir: Path | None = None) -> Path:
    vdir = vault_dir or default_vault_dir()
    return vdir / "98-Inbox" / "runtime" / "semantic_index.sqlite"


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        s = line.strip()
        if not s or s.startswith("#") or ":" not in s:
            continue
        k, v = line.split(":", 1)
        meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    return meta, text[m.end() :]


def clean_list_field(raw: str) -> list[str]:
    if not raw:
        return []
    inner = raw.strip().strip("[]")
    return [p.strip().strip('"').strip("'") for p in re.split(r"[,，]", inner) if p.strip()]


def parse_until_date(raw: str | None) -> str:
    if not raw:
        return ""
    s = raw.strip()[:10]
    try:
        return datetime.date.fromisoformat(s).isoformat()
    except ValueError:
        return ""


def is_expired(until_day: str | None, today: datetime.date | None = None) -> bool:
    """Return True if until_day is set and strictly earlier than today (valid through until_day)."""
    cleaned = parse_until_date(until_day)
    if not cleaned:
        return False
    ref = today or datetime.date.today()
    return ref.isoformat() > cleaned


def _clean_markdown_text(raw: str, max_len: int) -> str:
    text = MD_IMG_RE.sub("", raw or "")
    text = MD_LINK_RE.sub(r"\1", text)
    text = WIKILINK_RE.sub(r"\1", text)
    text = text.replace("**", "").replace("`", "")
    text = re.sub(r"(?m)^\s*#+\s*", "", text)
    text = WHITESPACE_RE.sub(" ", text).strip()
    if len(text) > max_len:
        text = text[: max(1, max_len - 1)].rstrip() + "..."
    return text


def _summarize_body_snippet(body: str, max_chars: int = MAX_SNIPPET_CHARS) -> str:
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


def _find_onnx_pair(directory: Path) -> tuple[Path, Path] | None:
    """Find (model_onnx, tokenizer_json) in flat or HuggingFace onnx/ layout."""
    tok = directory / "tokenizer.json"
    if not tok.is_file():
        return None
    for rel in ("model.onnx", "model_quantized.onnx", "onnx/model_quantized.onnx", "onnx/model.onnx"):
        candidate = directory / rel
        if candidate.is_file():
            return candidate, tok
    return None


def resolve_model_paths() -> tuple[Path, Path, Path] | None:
    """Locate user-supplied ONNX embedding model directory (read-only).

    Search order:
    1. $AGY_CORTEX_EMBED_MODEL_DIR (or legacy $NIGHT_INDEX_EMBED_MODEL_DIR / $AGY_EMBED_MODEL_DIR)
    2. <plugin_root>/models/
    Returns (model_dir, model_onnx_path, tokenizer_json_path) or None.
    """
    candidates: list[Path] = []
    for var in ("AGY_CORTEX_EMBED_MODEL_DIR", "NIGHT_INDEX_EMBED_MODEL_DIR", "AGY_EMBED_MODEL_DIR"):
        env_dir = os.environ.get(var, "").strip()
        if env_dir:
            candidates.append(Path(env_dir).expanduser())
            break
    candidates.append(Path(__file__).resolve().parent.parent / "models")

    for d in candidates:
        try:
            if not d.is_dir():
                continue
            pair = _find_onnx_pair(d)
            if pair is not None:
                return d, pair[0], pair[1]
        except Exception:
            continue
    return None


def resolve_query_prefix(model_dir: Path | None) -> str:
    """Resolve optional retrieval query prefix via $AGY_CORTEX_EMBED_QUERY_PREFIX (or legacy vars) or model heuristics."""
    for var in ("AGY_CORTEX_EMBED_QUERY_PREFIX", "NIGHT_INDEX_EMBED_QUERY_PREFIX", "AGY_EMBED_QUERY_PREFIX"):
        if var in os.environ:
            return os.environ[var]
    if model_dir is None:
        return ""
    hint = str(model_dir).lower()
    if "bge" in hint:
        if "zh" in hint or "chinese" in hint:
            return "为这个句子生成表示以用于检索相关文章："
        return "Represent this sentence for searching relevant passages: "
    if "e5" in hint:
        return "query: "
    return ""


def resolve_pooling(model_dir: Path | None) -> str:
    """Resolve pooling mode ('cls' or 'mean') via $AGY_CORTEX_EMBED_POOLING (or legacy vars) or model heuristics."""
    for var in ("AGY_CORTEX_EMBED_POOLING", "NIGHT_INDEX_EMBED_POOLING", "AGY_EMBED_POOLING"):
        env_pool = os.environ.get(var, "").strip().lower()
        if env_pool in ("cls", "mean"):
            return env_pool
    if model_dir is not None:
        hint = str(model_dir).lower()
        if any(k in hint for k in ("e5", "minilm", "mpnet", "gte")):
            return "mean"
    return "cls"


def _model_signature(model_onnx: Path, pooling: str) -> str:
    try:
        st = model_onnx.stat()
        return f"{model_onnx.name}:{st.st_size}:{int(st.st_mtime)}:{pooling}"
    except Exception:
        return f"{model_onnx.name}:{pooling}"


@lru_cache(maxsize=2)
def _load_encoder(model_dir_str: str, model_onnx_str: str, tokenizer_str: str):
    model_dir = Path(model_dir_str)
    deps_dir = model_dir / "deps"
    if deps_dir.is_dir():
        deps_str = str(deps_dir)
        if deps_str not in sys.path:
            sys.path.insert(0, deps_str)

    import numpy as np  # noqa: F401
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file(tokenizer_str)
    tok.enable_truncation(max_length=512)
    tok.enable_padding(pad_id=0, pad_token="[PAD]")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 3
    opts.inter_op_num_threads = 1
    opts.log_severity_level = 3
    sess = ort.InferenceSession(model_onnx_str, opts, providers=["CPUExecutionProvider"])
    return tok, sess


def embed_texts(texts: list[str], resolved: tuple[Path, Path, Path] | None = None) -> list[bytes]:
    """Encode texts one-by-one (avoiding dynamic-quant batch drift) into L2-normalized <f4 blobs."""
    if not texts:
        return []
    model_info = resolved or resolve_model_paths()
    if model_info is None:
        raise RuntimeError("Local ONNX embedding model not configured")
    mdir, model_onnx, tok_path = model_info
    pooling = resolve_pooling(mdir)
    tok, sess = _load_encoder(str(mdir.resolve()), str(model_onnx.resolve()), str(tok_path.resolve()))
    import numpy as np

    input_names = [item.name for item in sess.get_inputs()]
    output_name = sess.get_outputs()[0].name
    field_map = {
        "input_ids": "ids",
        "attention_mask": "attention_mask",
        "token_type_ids": "type_ids",
    }
    blobs: list[bytes] = []
    for text in texts:
        enc = tok.encode(text)
        feed = {
            name: np.asarray([getattr(enc, field_map[name])], dtype=np.int64)
            for name in input_names
            if name in field_map
        }
        out = sess.run([output_name], feed)[0]
        if out.ndim == 3:
            if pooling == "mean":
                mask = np.asarray(enc.attention_mask, dtype=np.float32)[:, None]
                vec = (out[0] * mask).sum(axis=0) / max(float(mask.sum()), 1e-9)
            else:
                vec = out[0, 0, :]
        else:
            vec = out[0]
        norm = float(np.linalg.norm(vec))
        unit = (vec / max(norm, 1e-9)).astype("<f4")
        blobs.append(unit.tobytes())
    return blobs


def _cosine_blob(a: bytes, b: bytes) -> float:
    import numpy as np

    va = np.frombuffer(a, dtype="<f4")
    vb = np.frombuffer(b, dtype="<f4")
    if va.shape != vb.shape or va.size == 0:
        return 0.0
    return float(va @ vb)


def _extract_wikilinks(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for m in WIKILINK_RE.finditer(text or ""):
        target = m.group(1).strip().replace("\\", "/")
        if target and target not in seen:
            seen.add(target)
            found.append(target)
    return found


def _norm_rel(path_str: str) -> str:
    return (path_str or "").strip().replace("\\", "/").lstrip("./")


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
        except Exception:
            pass


def _rules_path(vault_dir: Path | None = None) -> Path:
    return (vault_dir or default_vault_dir()) / "01-Profile" / "flashback-rules.json"


def load_flashback_rules(vault_dir: Path | None = None) -> dict[str, Any]:
    """Load plain-text explicit correction rules from 01-Profile/flashback-rules.json."""
    default: dict[str, Any] = {
        "version": 1,
        "updated_at": "",
        "suppress_triggers": [],
        "mute_edges": [],
        "negative_anchors": [],
    }
    p = _rules_path(vault_dir)
    if not p.is_file():
        return default
    try:
        data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
        if not isinstance(data, dict):
            return default
        for k in ("suppress_triggers", "mute_edges", "negative_anchors"):
            if not isinstance(data.get(k), list):
                data[k] = []
        data.setdefault("version", 1)
        data.setdefault("updated_at", "")
        return data
    except Exception:
        return default


def save_flashback_rules(rules: dict[str, Any], vault_dir: Path | None = None) -> Path:
    rules = dict(rules)
    rules["version"] = 1
    rules["updated_at"] = datetime.date.today().isoformat()
    p = _rules_path(vault_dir)
    _atomic_write_json(p, rules)
    return p


def get_suppressed_triggers_map(vault_dir: Path | None = None) -> dict[str, set[str]]:
    """Map rel_path (or '*') -> set of lowercased suppressed triggers."""
    rules = load_flashback_rules(vault_dir)
    mapping: dict[str, set[str]] = {}
    for item in rules.get("suppress_triggers", []):
        if not isinstance(item, dict):
            continue
        rel = _norm_rel(str(item.get("rel_path") or "*")) or "*"
        trig = str(item.get("trigger") or "").strip().lower()
        if trig:
            mapping.setdefault(rel.lower(), set()).add(trig)
    return mapping


def get_muted_edges_set(vault_dir: Path | None = None) -> set[tuple[str, str]]:
    """Return set of (src_rel_lower_or_star, dst_rel_lower) muted wikilink edges."""
    rules = load_flashback_rules(vault_dir)
    muted: set[tuple[str, str]] = set()
    for item in rules.get("mute_edges", []):
        if not isinstance(item, dict):
            continue
        src = _norm_rel(str(item.get("src_rel") or "*")).lower() or "*"
        dst = _norm_rel(str(item.get("dst_rel") or "")).lower()
        if dst:
            muted.add((src, dst))
    return muted


def add_suppress_trigger(
    rel_path: str,
    trigger: str,
    *,
    reason: str = "",
    vault_dir: Path | None = None,
) -> dict[str, Any]:
    rel = _norm_rel(rel_path) or "*"
    trig = trigger.strip()
    if not trig:
        raise ValueError("trigger must not be empty")
    rules = load_flashback_rules(vault_dir)
    for item in rules["suppress_triggers"]:
        if _norm_rel(item.get("rel_path", "")).lower() == rel.lower() and item.get("trigger", "").lower() == trig.lower():
            return {"status": "exists", "rule": item}
    rid = "tr-" + hashlib.sha1(f"{rel.lower()}::{trig.lower()}".encode("utf-8")).hexdigest()[:6]
    rec = {
        "id": rid,
        "rel_path": rel,
        "trigger": trig,
        "reason": reason.strip(),
        "created_at": datetime.date.today().isoformat(),
    }
    rules["suppress_triggers"].append(rec)
    save_flashback_rules(rules, vault_dir)
    return {"status": "added", "rule": rec}


def add_mute_edge(
    src_rel: str,
    dst_rel: str,
    *,
    reason: str = "",
    vault_dir: Path | None = None,
) -> dict[str, Any]:
    src = _norm_rel(src_rel) or "*"
    dst = _norm_rel(dst_rel)
    if not dst:
        raise ValueError("dst_rel must not be empty")
    rules = load_flashback_rules(vault_dir)
    for item in rules["mute_edges"]:
        if _norm_rel(item.get("src_rel", "")).lower() == src.lower() and _norm_rel(item.get("dst_rel", "")).lower() == dst.lower():
            return {"status": "exists", "rule": item}
    rid = "ed-" + hashlib.sha1(f"{src.lower()}->{dst.lower()}".encode("utf-8")).hexdigest()[:6]
    rec = {
        "id": rid,
        "src_rel": src,
        "dst_rel": dst,
        "reason": reason.strip(),
        "created_at": datetime.date.today().isoformat(),
    }
    rules["mute_edges"].append(rec)
    save_flashback_rules(rules, vault_dir)
    return {"status": "added", "rule": rec}


def add_negative_anchor(
    rel_path: str,
    query_text: str,
    *,
    reason: str = "",
    vault_dir: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    rel = _norm_rel(rel_path)
    q = WHITESPACE_RE.sub(" ", (query_text or "").strip())
    if not rel or not q:
        raise ValueError("rel_path and query_text must not be empty")
    rules = load_flashback_rules(vault_dir)
    for item in rules["negative_anchors"]:
        if _norm_rel(item.get("rel_path", "")).lower() == rel.lower() and item.get("query", "").strip().lower() == q.lower():
            return {"status": "exists", "rule": item, "synced": False}
    rid = "na-" + hashlib.sha1(f"{rel.lower()}::{q.lower()}".encode("utf-8")).hexdigest()[:6]
    rec = {
        "id": rid,
        "rel_path": rel,
        "query": q,
        "reason": reason.strip(),
        "created_at": datetime.date.today().isoformat(),
    }
    rules["negative_anchors"].append(rec)
    save_flashback_rules(rules, vault_dir)
    synced = False
    try:
        synced = sync_negative_anchors_to_db(vault_dir=vault_dir, db_path=db_path) >= 0
    except Exception:
        synced = False
    return {"status": "added", "rule": rec, "synced": synced}


def remove_flashback_rule(
    rule_id: str,
    *,
    vault_dir: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    rid = (rule_id or "").strip()
    rules = load_flashback_rules(vault_dir)
    removed = None
    bucket_name = ""
    for k in ("suppress_triggers", "mute_edges", "negative_anchors"):
        kept = []
        for item in rules.get(k, []):
            if item.get("id") == rid and removed is None:
                removed = item
                bucket_name = k
                continue
            kept.append(item)
        rules[k] = kept
    if removed is None:
        return {"status": "not_found", "id": rid}
    save_flashback_rules(rules, vault_dir)
    if bucket_name == "negative_anchors":
        try:
            sync_negative_anchors_to_db(vault_dir=vault_dir, db_path=db_path)
        except Exception:
            pass
    return {"status": "removed", "bucket": bucket_name, "rule": removed}


def _sync_negative_anchors_conn(
    db: sqlite3.Connection,
    rules: dict[str, Any],
    model_info: tuple[Path, Path, Path] | None,
) -> int:
    """Sync plain-text negative_anchors rules into SQLite negative_anchors table."""
    anchors = [a for a in rules.get("negative_anchors", []) if isinstance(a, dict) and a.get("id") and a.get("query")]
    active_ids = {str(a["id"]) for a in anchors}
    existing = {
        r["rule_id"]: r["query_hash"]
        for r in db.execute("SELECT rule_id, query_hash FROM negative_anchors")
    }
    stale = [rid for rid in existing if rid not in active_ids]
    if stale:
        db.executemany("DELETE FROM negative_anchors WHERE rule_id = ?", [(x,) for x in stale])

    mdir = model_info[0] if model_info else None
    prefix = resolve_query_prefix(mdir)
    to_encode: list[tuple[dict[str, Any], str, str]] = []
    for a in anchors:
        q = str(a["query"]).strip()
        enc_q = f"{prefix}{q}" if prefix else q
        qh = hashlib.sha256(enc_q.encode("utf-8")).hexdigest()[:16]
        if existing.get(str(a["id"])) != qh:
            to_encode.append((a, qh, enc_q))

    if to_encode:
        if model_info is None:
            return len(existing) - len(stale)
        blobs = embed_texts([enc_q for _, _, enc_q in to_encode], resolved=model_info)
        for (a, qh, _), blob in zip(to_encode, blobs, strict=True):
            db.execute(
                """
                INSERT OR REPLACE INTO negative_anchors
                    (rule_id, rel_path, query_text, query_hash, embedding, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(a["id"]),
                    _norm_rel(str(a.get("rel_path") or "")),
                    str(a["query"]).strip(),
                    qh,
                    blob,
                    str(a.get("created_at") or ""),
                ),
            )
    return len(anchors)


def sync_negative_anchors_to_db(
    *,
    vault_dir: Path | None = None,
    db_path: Path | None = None,
) -> int:
    vdir = vault_dir or default_vault_dir()
    idx_path = db_path or default_index_path(vdir)
    if not idx_path.is_file():
        return -1
    model_info = resolve_model_paths()
    rules = load_flashback_rules(vdir)
    with closing(sqlite3.connect(idx_path, timeout=5.0)) as db:
        db.row_factory = sqlite3.Row
        db.executescript(INDEX_SCHEMA)
        with db:
            return _sync_negative_anchors_conn(db, rules, model_info)


def _split_by_paragraphs_lines(
    heading: str,
    lines: list[tuple[int, str]],
    max_chars: int = SECTION_MAX_CHARS,
) -> list[tuple[str, str, int, int]]:
    """Group (lineno, text) lines into paragraph chunks preserving exact line ranges."""
    paras: list[tuple[int, int, str]] = []
    cur_lines: list[str] = []
    cur_start = 0
    cur_end = 0
    for ln, raw in lines:
        if not raw.strip():
            if cur_lines:
                paras.append((cur_start, cur_end, "\n".join(cur_lines).strip()))
                cur_lines = []
            continue
        if not cur_lines:
            cur_start = ln
        cur_end = ln
        cur_lines.append(raw)
    if cur_lines:
        paras.append((cur_start, cur_end, "\n".join(cur_lines).strip()))
    if not paras:
        return []

    chunks: list[tuple[str, str, int, int]] = []
    buf_texts: list[str] = []
    buf_start = paras[0][0]
    buf_end = paras[0][1]
    buf_len = 0
    for p_start, p_end, p_text in paras:
        if buf_texts and buf_len + len(p_text) + 2 > max_chars:
            chunks.append((heading, "\n\n".join(buf_texts), buf_start, buf_end))
            buf_texts = [p_text]
            buf_start = p_start
            buf_end = p_end
            buf_len = len(p_text)
        else:
            if not buf_texts:
                buf_start = p_start
            buf_end = p_end
            buf_texts.append(p_text)
            buf_len += len(p_text) + 2
    if buf_texts:
        chunks.append((heading, "\n\n".join(buf_texts), buf_start, buf_end))
    if len(chunks) > 1:
        return [
            (f"{h} ({idx + 1})" if h else f"Part {idx + 1}", body, ls, le)
            for idx, (h, body, ls, le) in enumerate(chunks)
        ]
    return chunks


def _split_long_section_lines(
    heading: str,
    lines: list[tuple[int, str]],
    max_chars: int = SECTION_MAX_CHARS,
) -> list[tuple[str, str, int, int]]:
    non_empty = [(ln, s) for ln, s in lines if s.strip()]
    if not non_empty:
        return []
    joined = "\n".join(s for _, s in lines).strip()
    if len(joined) <= max_chars:
        return [(heading, joined, non_empty[0][0], non_empty[-1][0])]

    sub_groups: list[tuple[str, list[tuple[int, str]]]] = []
    cur_h = heading
    cur_lines: list[tuple[int, str]] = []
    found_sub = False
    for ln, raw in lines:
        m = re.match(r"^###\s+(.+?)\s*$", raw)
        if m:
            found_sub = True
            if any(x.strip() for _, x in cur_lines):
                sub_groups.append((cur_h, cur_lines))
            sub_h = m.group(1).strip()
            cur_h = f"{heading} / {sub_h}" if heading else sub_h
            cur_lines = [(ln, raw)]
        else:
            cur_lines.append((ln, raw))
    if any(x.strip() for _, x in cur_lines):
        sub_groups.append((cur_h, cur_lines))

    if found_sub and len(sub_groups) >= 2:
        out: list[tuple[str, str, int, int]] = []
        for g_h, g_lines in sub_groups:
            g_non_empty = [(ln, s) for ln, s in g_lines if s.strip()]
            g_body = "\n".join(s for _, s in g_lines).strip()
            if not g_body:
                continue
            if len(g_body) <= max_chars:
                out.append((g_h, g_body, g_non_empty[0][0], g_non_empty[-1][0]))
            else:
                out.extend(_split_by_paragraphs_lines(g_h, g_lines, max_chars))
        return out

    return _split_by_paragraphs_lines(heading, lines, max_chars)


def _split_markdown_sections_with_lines(
    body: str,
    body_start_line: int = 1,
    max_chars: int = SECTION_MAX_CHARS,
) -> list[tuple[str, str, int, int]]:
    """Split markdown body into (heading, body, line_start, line_end) tuples (1-indexed)."""
    if not (body or "").strip():
        return []
    numbered = [(body_start_line + idx, line) for idx, line in enumerate(body.splitlines())]
    groups: list[tuple[str, list[tuple[int, str]]]] = []
    cur_h = ""
    cur_lines: list[tuple[int, str]] = []
    has_h2 = False

    for ln, raw in numbered:
        m = re.match(r"^##\s+(.+?)\s*$", raw)
        if m:
            has_h2 = True
            if cur_lines:
                groups.append((cur_h, cur_lines))
            cur_h = m.group(1).strip()
            cur_lines = [(ln, raw)]
        else:
            cur_lines.append((ln, raw))
    if cur_lines:
        groups.append((cur_h, cur_lines))

    if not has_h2:
        non_empty = [(ln, s) for ln, s in numbered if s.strip()]
        raw_clean = body.strip()
        if len(raw_clean) > max_chars:
            return _split_by_paragraphs_lines("", numbered, max_chars)
        return [("", raw_clean, non_empty[0][0], non_empty[-1][0])] if non_empty else []

    sections: list[tuple[str, str, int, int]] = []
    for idx, (h, g_lines) in enumerate(groups):
        if idx == 0 and not h:
            intro_lines = [(ln, s) for ln, s in g_lines if not re.match(r"^#\s+.+$", s)]
            intro_text = "\n".join(s for _, s in intro_lines).strip()
            if len(intro_text) >= 40:
                sections.extend(_split_by_paragraphs_lines("Overview", intro_lines, max_chars))
            continue
        content_lines = [(ln, s) for ln, s in g_lines[1:]] if len(g_lines) > 1 else []
        if not any(s.strip() for _, s in content_lines):
            continue
        chunks = _split_long_section_lines(h, content_lines, max_chars)
        if chunks:
            h_ln = g_lines[0][0]
            first_h, first_b, _, first_le = chunks[0]
            chunks[0] = (first_h, first_b, h_ln, first_le)
            sections.extend(chunks)

    if not sections:
        non_empty = [(ln, s) for ln, s in numbered if s.strip()]
        if non_empty:
            return [("", body.strip(), non_empty[0][0], non_empty[-1][0])]
    return sections


def collect_vault_entries(vault_dir: Path | None = None) -> list[dict[str, Any]]:
    """Scan formal Markdown notes (section-chunked with line numbers) and decision bullets."""
    root = vault_dir or default_vault_dir()
    entries: list[dict[str, Any]] = []
    if not root.is_dir():
        return entries

    note_specs: list[tuple[Path, str, int]] = []
    for folder_name, kind, in_archive, skip_names in (
        ("02-Projects", "project", 0, {"readme.md"}),
        ("99-Archive", "archive", 1, {"readme.md"}),
        ("01-Profile", "profile", 0, {"readme.md", "core-candidates.md"}),
    ):
        folder = root / folder_name
        if folder.is_dir():
            for p in sorted(folder.glob("*.md")):
                if p.name.lower() not in skip_names:
                    note_specs.append((p, kind, in_archive))

    for path, kind, in_archive in note_specs:
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        rel = str(path.relative_to(root)).replace("\\", "/")
        fm_m = FRONTMATTER_RE.match(raw)
        body_start_line = (raw[: fm_m.end()].count("\n") + 1) if fm_m else 1
        meta, body = parse_frontmatter(raw)
        base_title = meta.get("title") or path.stem
        aliases = list(dict.fromkeys(clean_list_field(meta.get("aliases", "")) + clean_list_field(meta.get("keywords", ""))))
        tags = list(dict.fromkeys(clean_list_field(meta.get("tags", ""))))
        summary = meta.get("summary", "").strip()
        capability = meta.get("capability", "").strip()
        until_day = parse_until_date(meta.get("until"))
        last_touched = meta.get("last_touched") or meta.get("updated") or ""
        try:
            weight = float(meta.get("weight", "3.0"))
        except ValueError:
            weight = 3.0

        sections = _split_markdown_sections_with_lines(body, body_start_line=body_start_line, max_chars=SECTION_MAX_CHARS)
        if not sections:
            continue
        multi = len(sections) > 1 or bool(sections[0][0])

        for idx, (sec_heading, sec_body, line_start, line_end) in enumerate(sections):
            if not multi and idx == 0:
                entry_id = rel
                entry_title = base_title
            else:
                sec_hash = hashlib.sha1(f"{idx}:{sec_heading}".encode("utf-8")).hexdigest()[:8]
                entry_id = f"{rel}#sec-{sec_hash}"
                entry_title = f"{base_title} · {sec_heading}" if sec_heading else base_title

            snippet = _summarize_body_snippet(sec_body)
            body_clean = _clean_markdown_text(sec_body, EMBED_EXCERPT_CHARS)
            parts = [entry_title]
            if aliases:
                parts.append("Aliases: " + ", ".join(aliases))
            if idx == 0 and summary:
                parts.append("Summary: " + summary)
            if idx == 0 and capability:
                parts.append("Capability: " + capability)
            if body_clean:
                parts.append(body_clean)
            embed_text = ". ".join(parts)
            content_hash = hashlib.sha256(embed_text.encode("utf-8")).hexdigest()[:16]

            entry_summary = (
                summary
                if (idx == 0 and summary)
                else _clean_markdown_text(snippet, 100)
            )
            entries.append(
                {
                    "entry_id": entry_id,
                    "rel_path": rel,
                    "kind": kind,
                    "sec_idx": idx,
                    "line_start": line_start,
                    "line_end": line_end,
                    "title": entry_title,
                    "summary": entry_summary,
                    "snippet": snippet,
                    "aliases": aliases,
                    "tags": tags,
                    "links": _extract_wikilinks(sec_body),
                    "until_day": until_day,
                    "in_archive": in_archive,
                    "weight": weight,
                    "last_touched": last_touched,
                    "embed_text": embed_text,
                    "content_hash": content_hash,
                }
            )

    decisions_path = root / "03-Decisions" / "README.md"
    if decisions_path.is_file():
        try:
            raw = decisions_path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            raw = ""
        rel = str(decisions_path.relative_to(root)).replace("\\", "/")
        fm_m = FRONTMATTER_RE.match(raw)
        body_start_line = (raw[: fm_m.end()].count("\n") + 1) if fm_m else 1
        meta, body = parse_frontmatter(raw)
        for offset, line in enumerate(body.splitlines()):
            lineno = body_start_line + offset
            s = line.strip()
            if not s.startswith("- "):
                continue
            m = re.match(r"-\s+\*\*(.*?)\*\*[：:]\s*(.*)", s)
            if not m:
                continue
            topic = m.group(1)
            bullet_body = m.group(2)
            topic_clean = re.sub(r"^\d{4}-\d{2}-\d{2}\s*\|\s*", "", topic).strip()
            date_m = re.match(r"^(\d{4}-\d{2}-\d{2})", topic.strip())
            date_str = date_m.group(1) if date_m else (meta.get("updated") or "")

            until_m = UNTIL_TAG_RE.search(s)
            until_day = parse_until_date(until_m.group(1)) if until_m else ""

            entry_hash = hashlib.sha1(topic_clean.encode("utf-8")).hexdigest()[:8]
            entry_id = f"{rel}#{entry_hash}"
            snippet = s[:MAX_SNIPPET_CHARS].rstrip() + ("..." if len(s) > MAX_SNIPPET_CHARS else "")
            embed_text = f"{topic_clean}: {_clean_markdown_text(bullet_body, EMBED_EXCERPT_CHARS)}"
            content_hash = hashlib.sha256(embed_text.encode("utf-8")).hexdigest()[:16]

            entries.append(
                {
                    "entry_id": entry_id,
                    "rel_path": rel,
                    "kind": "decision",
                    "sec_idx": offset,
                    "line_start": lineno,
                    "line_end": lineno,
                    "title": topic_clean,
                    "summary": _clean_markdown_text(bullet_body, 100),
                    "snippet": snippet,
                    "aliases": [],
                    "tags": ["decision"],
                    "links": _extract_wikilinks(s),
                    "until_day": until_day,
                    "in_archive": 0,
                    "weight": 4.0,
                    "last_touched": date_str,
                    "embed_text": embed_text,
                    "content_hash": content_hash,
                }
            )

    return entries


def _resolve_wikilink_target(link: str, id_by_rel_no_ext: dict[str, str], id_by_stem: dict[str, str]) -> str | None:
    norm = link.strip().replace("\\", "/")
    if norm.endswith(".md"):
        norm = norm[:-3]
    low = norm.lower()
    if low in id_by_rel_no_ext:
        return id_by_rel_no_ext[low]
    stem = Path(norm).name.lower()
    return id_by_stem.get(stem)


def _rebuild_associations(db: sqlite3.Connection) -> int:
    """Build strictly explicit [[wikilink]] association edges pointing to canonical sec_idx=0."""
    rows = db.execute(
        "SELECT entry_id, rel_path, kind, sec_idx, links_json, embedding "
        "FROM docs ORDER BY rel_path ASC, sec_idx ASC, entry_id ASC"
    ).fetchall()
    if not rows:
        db.execute("DELETE FROM associations")
        return 0

    id_by_rel_no_ext: dict[str, str] = {}
    id_by_stem: dict[str, str] = {}
    emb_by_id: dict[str, bytes] = {}
    rel_by_id: dict[str, str] = {}
    for r in rows:
        eid = r["entry_id"]
        rel = r["rel_path"]
        emb_by_id[eid] = r["embedding"]
        rel_by_id[eid] = rel
        if r["kind"] == "decision":
            continue
        rel_no_ext = rel[:-3] if rel.lower().endswith(".md") else rel
        key_rel = rel_no_ext.lower()
        key_stem = Path(rel).stem.lower()
        if key_rel not in id_by_rel_no_ext:
            id_by_rel_no_ext[key_rel] = eid
        if key_stem not in id_by_stem:
            id_by_stem[key_stem] = eid

    pair_strength: dict[tuple[str, str], float] = {}
    for r in rows:
        src_id = r["entry_id"]
        src_rel = r["rel_path"]
        raw_links = json.loads(r["links_json"] or "[]")
        for lk in raw_links:
            dst_id = _resolve_wikilink_target(str(lk), id_by_rel_no_ext, id_by_stem)
            if not dst_id or dst_id == src_id:
                continue
            if rel_by_id.get(dst_id) == src_rel:
                continue
            cos = _cosine_blob(emb_by_id[src_id], emb_by_id[dst_id]) if emb_by_id[src_id] and emb_by_id[dst_id] else 0.0
            strength = round(max(0.85, cos), 4)
            src_canon = id_by_rel_no_ext.get(
                (src_rel[:-3] if src_rel.lower().endswith(".md") else src_rel).lower(),
                src_id,
            )
            for a, b in ((src_id, dst_id), (dst_id, src_canon)):
                if a == b:
                    continue
                prev = pair_strength.get((a, b), 0.0)
                if strength > prev:
                    pair_strength[(a, b)] = strength

    neighbors: dict[str, list[tuple[float, str]]] = {}
    for (src_id, dst_id), strength in pair_strength.items():
        neighbors.setdefault(src_id, []).append((strength, dst_id))

    db.execute("DELETE FROM associations")
    edges: list[tuple[str, str, float, str]] = []
    for src_id, lst in neighbors.items():
        lst.sort(key=lambda item: (-item[0], item[1]))
        for strength, dst_id in lst[:MAX_NEIGHBORS_PER_DOC]:
            edges.append((src_id, dst_id, strength, "wikilink"))

    db.executemany(
        "INSERT OR REPLACE INTO associations (src_id, dst_id, strength, reason) VALUES (?, ?, ?, ?)",
        edges,
    )
    return len(edges)


def _ensure_docs_schema(db: sqlite3.Connection) -> bool:
    """If existing docs table is missing v2.3 columns, drop and recreate it (preserving flashback_stats)."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(docs)")}
    if cols and not {"sec_idx", "line_start", "line_end"}.issubset(cols):
        db.execute("DROP TABLE IF EXISTS docs")
        db.executescript(INDEX_SCHEMA)
        return True
    return False


def build_index(
    *,
    vault_dir: Path | None = None,
    db_path: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Incrementally (or fully when force=True) build semantic vectors, associations & negative anchors."""
    t0 = time.perf_counter()
    vdir = vault_dir or default_vault_dir()
    idx_path = db_path or default_index_path(vdir)
    model_info = resolve_model_paths()
    if model_info is None:
        return {
            "ok": False,
            "reason": "model_not_configured",
            "db_path": str(idx_path),
            "hint": "Optional BYOM semantic recall: place model.onnx + tokenizer.json in <plugin>/models/ or set AGY_EMBED_MODEL_DIR.",
        }

    mdir, model_onnx, _ = model_info
    pooling = resolve_pooling(mdir)
    entries = collect_vault_entries(vdir)
    rules = load_flashback_rules(vdir)
    sig = _model_signature(model_onnx, pooling)
    idx_path.parent.mkdir(parents=True, exist_ok=True)
    now = time.time()

    with closing(sqlite3.connect(idx_path, timeout=10.0)) as db:
        db.row_factory = sqlite3.Row
        db.executescript(INDEX_SCHEMA)
        schema_migrated = _ensure_docs_schema(db)
        with db:
            db.execute("BEGIN IMMEDIATE")
            prev_sig_row = db.execute("SELECT v FROM meta WHERE k = 'model_sig'").fetchone()
            prev_ver_row = db.execute("SELECT v FROM meta WHERE k = 'schema_version'").fetchone()
            model_changed = (
                force
                or schema_migrated
                or not prev_sig_row
                or prev_sig_row["v"] != sig
                or not prev_ver_row
                or prev_ver_row["v"] != SCHEMA_VERSION
            )

            existing_hashes: dict[str, str] = {}
            if not model_changed:
                for r in db.execute("SELECT entry_id, content_hash FROM docs"):
                    existing_hashes[r["entry_id"]] = r["content_hash"]

            active_ids = {e["entry_id"] for e in entries}
            stale_ids = [
                r["entry_id"]
                for r in db.execute("SELECT entry_id FROM docs")
                if r["entry_id"] not in active_ids
            ]
            if stale_ids:
                db.executemany("DELETE FROM docs WHERE entry_id = ?", [(x,) for x in stale_ids])

            to_encode = [
                e for e in entries if model_changed or existing_hashes.get(e["entry_id"]) != e["content_hash"]
            ]

            blobs = embed_texts([e["embed_text"] for e in to_encode], resolved=model_info) if to_encode else []
            for entry, blob in zip(to_encode, blobs, strict=True):
                db.execute(
                    """
                    INSERT OR REPLACE INTO docs (
                        entry_id, rel_path, kind, sec_idx, line_start, line_end,
                        title, summary, snippet, aliases_json, tags_json, links_json,
                        until_day, in_archive, weight, last_touched, content_hash, embedding, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry["entry_id"],
                        entry["rel_path"],
                        entry["kind"],
                        entry["sec_idx"],
                        entry["line_start"],
                        entry["line_end"],
                        entry["title"],
                        entry["summary"],
                        entry["snippet"],
                        json.dumps(entry["aliases"], ensure_ascii=False),
                        json.dumps(entry["tags"], ensure_ascii=False),
                        json.dumps(entry["links"], ensure_ascii=False),
                        entry["until_day"],
                        entry["in_archive"],
                        entry["weight"],
                        entry["last_touched"],
                        entry["content_hash"],
                        blob,
                        now,
                    ),
                )

            to_encode_ids = {e["entry_id"] for e in to_encode}
            for entry in entries:
                if entry["entry_id"] in to_encode_ids:
                    continue
                db.execute(
                    """
                    UPDATE docs SET
                        sec_idx = ?, line_start = ?, line_end = ?,
                        until_day = ?, in_archive = ?, weight = ?, last_touched = ?,
                        tags_json = ?, links_json = ?, summary = ?, snippet = ?
                    WHERE entry_id = ?
                    """,
                    (
                        entry["sec_idx"],
                        entry["line_start"],
                        entry["line_end"],
                        entry["until_day"],
                        entry["in_archive"],
                        entry["weight"],
                        entry["last_touched"],
                        json.dumps(entry["tags"], ensure_ascii=False),
                        json.dumps(entry["links"], ensure_ascii=False),
                        entry["summary"],
                        entry["snippet"],
                        entry["entry_id"],
                    ),
                )

            edge_count = _rebuild_associations(db)
            neg_count = _sync_negative_anchors_conn(db, rules, model_info)
            db.execute("INSERT OR REPLACE INTO meta VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
            db.execute("INSERT OR REPLACE INTO meta VALUES ('model_sig', ?)", (sig,))
            db.execute("INSERT OR REPLACE INTO meta VALUES ('model_dir', ?)", (str(mdir),))
            db.execute("INSERT OR REPLACE INTO meta VALUES ('built_at', ?)", (datetime.datetime.now().isoformat(timespec="seconds"),))

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "ok": True,
        "db_path": str(idx_path),
        "model_dir": str(mdir),
        "pooling": pooling,
        "total_docs": len(entries),
        "encoded": len(to_encode),
        "removed": len(stale_ids),
        "edges": edge_count,
        "negative_anchors": neg_count,
        "force": model_changed,
        "elapsed_ms": elapsed_ms,
    }


def _open_readonly(db_path: Path) -> sqlite3.Connection | None:
    if not db_path.is_file():
        return None
    try:
        uri = f"{db_path.resolve().as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=0.2)
        conn.row_factory = sqlite3.Row
        return conn
    except Exception:
        return None


def index_status(
    *,
    vault_dir: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Read-only status check of optional local model, semantic index cache, rules & stats."""
    vdir = vault_dir or default_vault_dir()
    idx_path = db_path or default_index_path(vdir)
    model_info = resolve_model_paths()
    mdir = model_info[0] if model_info else None
    rules = load_flashback_rules(vdir)
    info: dict[str, Any] = {
        "model_available": model_info is not None,
        "model_dir": str(mdir) if mdir else "",
        "pooling": resolve_pooling(mdir) if mdir else "",
        "query_prefix": resolve_query_prefix(mdir) if mdir else "",
        "index_exists": idx_path.is_file(),
        "db_path": str(idx_path),
        "docs": 0,
        "edges": 0,
        "negative_anchors": 0,
        "feedback_stats": 0,
        "rules": {
            "suppress_triggers": len(rules.get("suppress_triggers", [])),
            "mute_edges": len(rules.get("mute_edges", [])),
            "negative_anchors": len(rules.get("negative_anchors", [])),
        },
        "built_at": "",
        "stale_or_new": 0,
    }
    conn = _open_readonly(idx_path)
    if conn is None:
        return info
    try:
        with closing(conn) as db:
            meta = {r["k"]: r["v"] for r in db.execute("SELECT k, v FROM meta")}
            info["built_at"] = meta.get("built_at", "")
            info["schema_version"] = meta.get("schema_version", "")
            rows = db.execute("SELECT entry_id, content_hash FROM docs").fetchall()
            info["docs"] = len(rows)
            info["edges"] = db.execute("SELECT count(*) FROM associations").fetchone()[0]
            try:
                info["negative_anchors"] = db.execute("SELECT count(*) FROM negative_anchors").fetchone()[0]
            except Exception:
                pass
            try:
                info["feedback_stats"] = db.execute("SELECT count(*) FROM flashback_stats").fetchone()[0]
            except Exception:
                pass
            stored_hashes = {r["entry_id"]: r["content_hash"] for r in rows}
            current = collect_vault_entries(vdir)
            stale = sum(1 for e in current if stored_hashes.get(e["entry_id"]) != e["content_hash"])
            removed = sum(1 for eid in stored_hashes if eid not in {e["entry_id"] for e in current})
            info["stale_or_new"] = stale + removed
    except Exception:
        pass
    return info


def _load_stats_map_conn(db: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    try:
        for r in db.execute("SELECT * FROM flashback_stats"):
            stats[r["target_key"]] = dict(r)
    except Exception:
        pass
    return stats


def _load_neg_anchors_conn(db: sqlite3.Connection) -> dict[str, list[bytes]]:
    by_rel: dict[str, list[bytes]] = {}
    try:
        for r in db.execute("SELECT rel_path, embedding FROM negative_anchors"):
            rel = _norm_rel(r["rel_path"]).lower()
            if rel and r["embedding"]:
                by_rel.setdefault(rel, []).append(r["embedding"])
    except Exception:
        pass
    return by_rel


def semantic_search(
    query: str,
    *,
    top_k: int = 5,
    min_cosine: float = 0.42,
    include_archive: bool = True,
    exclude_ids: set[str] | None = None,
    dedupe_by_file: bool = False,
    max_per_file: int = 2,
    apply_feedback: bool = False,
    vault_dir: Path | None = None,
    db_path: Path | None = None,
    today: datetime.date | None = None,
    use_query_prefix: bool = True,
) -> list[dict[str, Any]]:
    """Offline vector search against prebuilt read-only SQLite index. Strict Fail-Open."""
    q = (query or "").strip()
    if len(q) < 4:
        return []
    vdir = vault_dir or default_vault_dir()
    idx_path = db_path or default_index_path(vdir)
    conn = _open_readonly(idx_path)
    if conn is None:
        return []

    model_info = resolve_model_paths()
    if model_info is None:
        conn.close()
        return []

    stats_map: dict[str, dict[str, Any]] = {}
    neg_by_rel: dict[str, list[bytes]] = {}
    try:
        with closing(conn) as db:
            sql = "SELECT * FROM docs"
            if not include_archive:
                sql += " WHERE in_archive = 0"
            rows = db.execute(sql).fetchall()
            if apply_feedback:
                stats_map = _load_stats_map_conn(db)
                neg_by_rel = _load_neg_anchors_conn(db)
    except Exception:
        return []

    if not rows:
        return []

    ref_day = today or datetime.date.today()
    today_iso = ref_day.isoformat()
    active_rows = [r for r in rows if not is_expired(r["until_day"], ref_day)]
    if not active_rows:
        return []

    prefix = resolve_query_prefix(model_info[0]) if use_query_prefix else ""
    encoded_query = f"{prefix}{q}" if prefix else q
    try:
        q_blob = embed_texts([encoded_query], resolved=model_info)[0]
    except Exception:
        return []

    import numpy as np

    q_vec = np.frombuffer(q_blob, dtype="<f4")

    neg_max_by_rel: dict[str, float] = {}
    if apply_feedback and neg_by_rel:
        for rel_low, blobs in neg_by_rel.items():
            best_neg = 0.0
            for nb in blobs:
                nv = np.frombuffer(nb, dtype="<f4")
                if nv.shape == q_vec.shape:
                    sc = float(q_vec @ nv)
                    if sc > best_neg:
                        best_neg = sc
            if best_neg > 0.0:
                neg_max_by_rel[rel_low] = best_neg

    all_scored: list[tuple[float, float, sqlite3.Row]] = []
    for r in active_rows:
        doc_vec = np.frombuffer(r["embedding"], dtype="<f4")
        if doc_vec.shape != q_vec.shape:
            continue
        cos = float(q_vec @ doc_vec)
        rank_score = cos * (0.97 if r["in_archive"] else 1.0)
        if apply_feedback:
            rel_low = _norm_rel(r["rel_path"]).lower()
            stat_key = f"semantic:{r['entry_id'].lower()}" if r["kind"] == "decision" else f"semantic:{rel_low}"
            st = stats_map.get(stat_key)
            if st:
                streak = int(st.get("miss_streak") or 0)
                if streak == 1:
                    rank_score -= 0.015
                elif streak >= 2:
                    rank_score -= 0.035
        all_scored.append((rank_score, cos, r))

    all_scored.sort(key=lambda item: (-item[0], item[2]["entry_id"]))

    distinct_file_scores: list[tuple[str, float]] = []
    seen_files_rank: set[str] = set()
    for rank_score, cos, r in all_scored:
        fp = r["rel_path"] if r["kind"] != "decision" else r["entry_id"]
        if fp not in seen_files_rank:
            seen_files_rank.add(fp)
            distinct_file_scores.append((fp, rank_score))

    if len(distinct_file_scores) >= 6:
        tail = [s for _, s in distinct_file_scores[5:15]]
        noise_floor = tail[len(tail) // 2]
    elif distinct_file_scores:
        noise_floor = distinct_file_scores[-1][1]
    else:
        noise_floor = 0.0

    file_margin_map: dict[str, float] = {}
    for i, (fp, sc) in enumerate(distinct_file_scores):
        nxt = distinct_file_scores[i + 1][1] if (i + 1) < len(distinct_file_scores) else 0.0
        file_margin_map[fp] = round(sc - nxt, 3)

    excl = exclude_ids or set()
    excl_rels = {_norm_rel(a).lower() for a in excl if "#" not in a and a.lower().endswith(".md")}
    file_counts: dict[str, int] = {}
    results: list[dict[str, Any]] = []
    for idx, (rank_score, cos, r) in enumerate(all_scored):
        if cos < min_cosine:
            continue
        if r["entry_id"] in excl:
            continue
        rel_norm = _norm_rel(r["rel_path"])
        rel_low = rel_norm.lower()
        if r["kind"] != "decision" and rel_low in excl_rels:
            continue
        if apply_feedback:
            neg_sim = neg_max_by_rel.get(rel_low, 0.0)
            if neg_sim >= NEG_ANCHOR_MIN_COSINE and neg_sim >= (cos - NEG_ANCHOR_DOC_MARGIN):
                continue
            stat_key = f"semantic:{r['entry_id'].lower()}" if r["kind"] == "decision" else f"semantic:{rel_low}"
            st = stats_map.get(stat_key)
            if st:
                cool = str(st.get("cooldown_until") or "").strip()
                if cool and cool > today_iso:
                    continue
        if dedupe_by_file and r["kind"] != "decision":
            rp = r["rel_path"]
            if file_counts.get(rp, 0) >= max_per_file:
                continue
            file_counts[rp] = file_counts.get(rp, 0) + 1
        next_rank = all_scored[idx + 1][0] if (idx + 1) < len(all_scored) else 0.0
        margin = round(rank_score - next_rank, 3)
        fp_key = r["rel_path"] if r["kind"] != "decision" else r["entry_id"]
        f_margin = file_margin_map.get(fp_key, margin)
        lift = round(rank_score - noise_floor, 3)
        r_keys = r.keys()
        results.append(
            {
                "entry_id": r["entry_id"],
                "rel_path": rel_norm,
                "kind": r["kind"],
                "sec_idx": int(r["sec_idx"]) if "sec_idx" in r_keys else 0,
                "line_start": int(r["line_start"]) if "line_start" in r_keys else 1,
                "line_end": int(r["line_end"]) if "line_end" in r_keys else 1,
                "title": r["title"],
                "summary": r["summary"],
                "snippet": r["snippet"],
                "in_archive": bool(r["in_archive"]),
                "until_day": r["until_day"],
                "cosine": round(cos, 3),
                "margin": margin,
                "file_margin": f_margin,
                "lift": lift,
                "score": round(rank_score, 3),
            }
        )
        if len(results) >= max(1, top_k):
            break
    return results


def get_related_entries(
    anchor_ids: list[str],
    *,
    exclude_ids: set[str] | None = None,
    max_items: int = 1,
    min_strength: float = 0.64,
    reasons: tuple[str, ...] | None = None,
    include_archive: bool = True,
    apply_feedback: bool = False,
    vault_dir: Path | None = None,
    db_path: Path | None = None,
    today: datetime.date | None = None,
) -> list[dict[str, Any]]:
    """Pure SQLite 1-hop association lookup (<2ms, never imports ONNX/NumPy). Strict Fail-Open."""
    if not anchor_ids or max_items <= 0:
        return []
    vdir = vault_dir or default_vault_dir()
    idx_path = db_path or default_index_path(vdir)
    conn = _open_readonly(idx_path)
    if conn is None:
        return []

    excl = set(exclude_ids or set()) | set(anchor_ids)
    excl_rels = {_norm_rel(a).lower() for a in excl if "#" not in a and a.lower().endswith(".md")}
    ref_day = today or datetime.date.today()
    today_iso = ref_day.isoformat()
    muted_edges = get_muted_edges_set(vdir) if apply_feedback else set()
    found: list[dict[str, Any]] = []

    reason_clause = ""
    reason_params: tuple[str, ...] = ()
    if reasons:
        placeholders = ",".join("?" for _ in reasons)
        reason_clause = f" AND a.reason IN ({placeholders})"
        reason_params = tuple(reasons)

    try:
        with closing(conn) as db:
            stats_map = _load_stats_map_conn(db) if apply_feedback else {}
            cols = {r[1] for r in db.execute("PRAGMA table_info(docs)")}
            has_lines = {"line_start", "line_end", "sec_idx"}.issubset(cols)
            line_select = ", d.line_start, d.line_end" if has_lines else ""
            sec_order = "ORDER BY sec_idx ASC, entry_id ASC" if has_lines else "ORDER BY entry_id ASC"

            for anchor in anchor_ids:
                if len(found) >= max_items:
                    break
                anchor_row = db.execute(
                    "SELECT title, rel_path FROM docs WHERE entry_id = ?", (anchor,)
                ).fetchone()
                if anchor_row:
                    src_ids = [anchor]
                    anchor_title = anchor_row["title"].split(" · ")[0]
                    anchor_rel = _norm_rel(anchor_row["rel_path"])
                elif "#" not in anchor:
                    sec_rows = db.execute(
                        f"SELECT entry_id, title, rel_path FROM docs WHERE rel_path = ? {sec_order}",
                        (_norm_rel(anchor),),
                    ).fetchall()
                    if not sec_rows:
                        continue
                    src_ids = [sr["entry_id"] for sr in sec_rows]
                    anchor_title = sec_rows[0]["title"].split(" · ")[0]
                    anchor_rel = _norm_rel(anchor)
                else:
                    continue

                src_ph = ",".join("?" for _ in src_ids)
                rows = db.execute(
                    f"""
                    SELECT a.dst_id, a.strength, a.reason,
                           d.rel_path, d.kind, d.title, d.summary, d.snippet, d.until_day, d.in_archive{line_select}
                    FROM associations a
                    JOIN docs d ON d.entry_id = a.dst_id
                    WHERE a.src_id IN ({src_ph}) AND a.strength >= ?{reason_clause}
                    ORDER BY a.strength DESC
                    LIMIT 12
                    """,
                    (*src_ids, min_strength, *reason_params),
                ).fetchall()

                for r in rows:
                    if len(found) >= max_items:
                        break
                    dst_id = r["dst_id"]
                    dst_rel = _norm_rel(r["rel_path"])
                    dst_rel_low = dst_rel.lower()
                    src_rel_low = anchor_rel.lower()
                    if dst_id in excl or dst_rel_low in excl_rels:
                        continue
                    if not include_archive and r["in_archive"]:
                        continue
                    if is_expired(r["until_day"], ref_day):
                        continue
                    if anchor_rel and dst_rel_low == src_rel_low:
                        continue
                    if apply_feedback:
                        if (src_rel_low, dst_rel_low) in muted_edges or ("*", dst_rel_low) in muted_edges:
                            continue
                        edge_key = f"wikilink:{src_rel_low}->{dst_rel_low}"
                        st = stats_map.get(edge_key)
                        if st:
                            cool = str(st.get("cooldown_until") or "").strip()
                            if cool and cool > today_iso:
                                continue
                    excl.add(dst_id)
                    excl_rels.add(dst_rel_low)
                    r_keys = r.keys()
                    found.append(
                        {
                            "entry_id": dst_id,
                            "rel_path": dst_rel,
                            "kind": r["kind"],
                            "line_start": int(r["line_start"]) if "line_start" in r_keys else 1,
                            "line_end": int(r["line_end"]) if "line_end" in r_keys else 1,
                            "title": r["title"],
                            "summary": r["summary"],
                            "snippet": r["snippet"],
                            "in_archive": bool(r["in_archive"]),
                            "strength": round(float(r["strength"]), 3),
                            "reason": r["reason"],
                            "anchor_id": anchor,
                            "anchor_rel": anchor_rel,
                            "anchor_title": anchor_title,
                        }
                    )
    except Exception:
        return []
    return found


def settle_bookmark_feedback(
    settled_items: list[dict[str, Any]],
    *,
    vault_dir: Path | None = None,
    db_path: Path | None = None,
    today: datetime.date | None = None,
) -> int:
    """Record shown + hit/miss outcome for soft bookmarks (called from Stop hook).

    Each item: {"target_key", "channel", "rel_path", "title", "opened": bool}.
    Consecutive misses >= IMPLICIT_COOLDOWN_STREAK trigger a soft 30-day cooldown.
    """
    if not settled_items:
        return 0
    vdir = vault_dir or default_vault_dir()
    idx_path = db_path or default_index_path(vdir)
    if not idx_path.is_file():
        return 0
    ref_day = today or datetime.date.today()
    today_iso = ref_day.isoformat()
    cool_iso = (ref_day + datetime.timedelta(days=IMPLICIT_COOLDOWN_DAYS)).isoformat()

    updated = 0
    try:
        with closing(sqlite3.connect(idx_path, timeout=2.0)) as db:
            db.row_factory = sqlite3.Row
            db.executescript(INDEX_SCHEMA)
            with db:
                for it in settled_items:
                    tkey = str(it.get("target_key") or "").strip().lower()
                    if not tkey:
                        continue
                    channel = str(it.get("channel") or "semantic").strip()
                    rel = _norm_rel(str(it.get("rel_path") or ""))
                    title = str(it.get("title") or rel)[:80]
                    opened = bool(it.get("opened"))

                    row = db.execute(
                        "SELECT shown_count, hit_count, miss_count, miss_streak, last_hit, cooldown_until "
                        "FROM flashback_stats WHERE target_key = ?",
                        (tkey,),
                    ).fetchone()
                    shown = (int(row["shown_count"]) if row else 0) + 1
                    hits = int(row["hit_count"]) if row else 0
                    misses = int(row["miss_count"]) if row else 0
                    streak = int(row["miss_streak"]) if row else 0
                    last_hit = str(row["last_hit"]) if row else ""
                    cooldown = str(row["cooldown_until"]) if row else ""

                    if opened:
                        hits += 1
                        streak = 0
                        last_hit = today_iso
                        cooldown = ""
                    else:
                        misses += 1
                        streak += 1
                        if streak >= IMPLICIT_COOLDOWN_STREAK:
                            cooldown = cool_iso

                    db.execute(
                        """
                        INSERT OR REPLACE INTO flashback_stats (
                            target_key, channel, rel_path, title,
                            shown_count, hit_count, miss_count, miss_streak,
                            last_shown, last_hit, cooldown_until
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (tkey, channel, rel, title, shown, hits, misses, streak, today_iso, last_hit, cooldown),
                    )
                    updated += 1
    except Exception:
        return updated
    return updated


def get_flashback_report(
    *,
    days: int = 7,
    vault_dir: Path | None = None,
    db_path: Path | None = None,
    today: datetime.date | None = None,
) -> dict[str, Any]:
    """Generate weekly flashback hygiene report: noisy candidates, cooled items, top hits."""
    vdir = vault_dir or default_vault_dir()
    idx_path = db_path or default_index_path(vdir)
    ref_day = today or datetime.date.today()
    today_iso = ref_day.isoformat()
    cutoff_iso = (ref_day - datetime.timedelta(days=max(1, days))).isoformat()
    rules = load_flashback_rules(vdir)

    report: dict[str, Any] = {
        "as_of": today_iso,
        "window_days": days,
        "total_tracked": 0,
        "noisy_candidates": [],
        "in_cooldown": [],
        "top_useful": [],
        "rules_summary": {
            "suppress_triggers": len(rules.get("suppress_triggers", [])),
            "mute_edges": len(rules.get("mute_edges", [])),
            "negative_anchors": len(rules.get("negative_anchors", [])),
        },
    }
    conn = _open_readonly(idx_path)
    if conn is None:
        return report
    try:
        with closing(conn) as db:
            rows = [dict(r) for r in db.execute("SELECT * FROM flashback_stats ORDER BY shown_count DESC")]
            report["total_tracked"] = len(rows)
            for r in rows:
                cool = str(r.get("cooldown_until") or "")
                if cool and cool > today_iso:
                    report["in_cooldown"].append(r)
                if r.get("last_shown", "") >= cutoff_iso and r["miss_count"] >= 2 and r["hit_count"] == 0:
                    report["noisy_candidates"].append(r)
                if r["hit_count"] >= 1:
                    report["top_useful"].append(r)
            report["noisy_candidates"].sort(key=lambda x: (-x["miss_count"], -x["miss_streak"]))
            report["top_useful"].sort(key=lambda x: (-x["hit_count"], x["miss_count"]))
            report["noisy_candidates"] = report["noisy_candidates"][:10]
            report["top_useful"] = report["top_useful"][:10]
    except Exception:
        pass
    return report


def reset_flashback_stats(
    target_key: str | None = None,
    *,
    vault_dir: Path | None = None,
    db_path: Path | None = None,
) -> int:
    """Clear implicit flashback stats/cooldowns (all or matching a specific target_key/rel_path)."""
    vdir = vault_dir or default_vault_dir()
    idx_path = db_path or default_index_path(vdir)
    if not idx_path.is_file():
        return 0
    with closing(sqlite3.connect(idx_path, timeout=5.0)) as db:
        db.executescript(INDEX_SCHEMA)
        with db:
            if target_key:
                tk = target_key.strip().lower()
                cur = db.execute(
                    "DELETE FROM flashback_stats WHERE lower(target_key) = ? OR lower(rel_path) = ?",
                    (tk, _norm_rel(tk)),
                )
                return cur.rowcount
            cur = db.execute("DELETE FROM flashback_stats")
            return cur.rowcount


if __name__ == "__main__":
    force_flag = "--force" in sys.argv[1:]
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(build_index(force=force_flag), ensure_ascii=False, indent=2))
