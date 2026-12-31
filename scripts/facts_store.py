#!/usr/bin/env python3
"""Lossless versioned atomic facts ledger (`01-Profile/facts.json`) & deterministic L1 Fact Cues.

Design principles (Agy Cortex v4.2):
- Single source of truth: `01-Profile/facts.json` (plain text JSON, 100% Python stdlib).
- Read-only human view: auto-renders `01-Profile/facts.md` on every write for Obsidian/manual browsing.
- Lossless append-only versioning: keyed by `(scope, key)` with unique `id` (`F001`, ...); updates
  append a new version with `supersedes` and mark the prior version `superseded` (history never lost).
- Multi-attribute safety: refuses ambiguous entity-only updates when multiple active keys exist for
  the same entity (prevents accidental cross-attribute overwrite).
- Single unified validity filter (`get_effective_facts`) shared across search, list, and L1 cues:
  expired (`until < today`) and superseded facts never resurface unless `--history` is requested.
- Deterministic L1 `build_fact_cues()` (hard cap <= 600 chars, whole items only, never slices URLs):
  bucketed by `pin` (critical guardrails — warns explicitly on `PIN_OVERFLOW`), active radar entities,
  and recent active facts; distinguishes `mode="direct"` vs `mode="verify"`.
"""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Iterator

URL_SENSITIVE_SUFFIX_RE = re.compile(
    r"(https?://[A-Za-z0-9.-]+(?::\d+)?(?:/[A-Za-z0-9._~:/@!$&+,\;=%-]*)?)[?#][^\s\"'`<>)\]]+",
    re.IGNORECASE,
)
WHITESPACE_RE = re.compile(r"\s+")
SLUG_RE = re.compile(r"[^a-z0-9\u4e00-\u9fff]+")
FACT_ID_RE = re.compile(r"^F(\d+)$", re.IGNORECASE)

DEFAULT_FACT_CUES_CHARS = 600
LOCK_STALE_SEC = 15.0
LOCK_WAIT_SEC = 3.0


def strip_url_queries(text: str) -> str:
    """Strip ?query and #fragment from http(s) URLs to prevent token/secret leakage."""
    if not text:
        return ""
    return URL_SENSITIVE_SUFFIX_RE.sub(r"\1", text)


def facts_json_path(vault_dir: Path) -> Path:
    return vault_dir / "01-Profile" / "facts.json"


def facts_md_path(vault_dir: Path) -> Path:
    return vault_dir / "01-Profile" / "facts.md"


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


@contextlib.contextmanager
def _file_lock(target: Path) -> Iterator[None]:
    """Cross-platform atomic lockfile around read-modify-write cycles."""
    lock_path = target.parent / f".{target.name}.lock"
    target.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + LOCK_WAIT_SEC
    acquired = False
    while time.monotonic() < deadline:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, f"{os.getpid()}:{time.time():.3f}".encode("ascii", errors="ignore"))
            finally:
                os.close(fd)
            acquired = True
            break
        except FileExistsError:
            try:
                if lock_path.exists() and (time.time() - lock_path.stat().st_mtime) > LOCK_STALE_SEC:
                    lock_path.unlink(missing_ok=True)
                    continue
            except Exception:
                pass
            time.sleep(0.03)
        except Exception:
            break
    try:
        yield
    finally:
        if acquired:
            try:
                lock_path.unlink(missing_ok=True)
            except Exception:
                pass


def _slugify(raw: str, fallback: str = "item") -> str:
    s = SLUG_RE.sub("-", (raw or "").strip().lower()).strip("-")
    return s[:36] if s else fallback


def _normalize_until(raw: str | None) -> str:
    s = (raw or "").strip()[:10]
    if not s:
        return ""
    try:
        return datetime.date.fromisoformat(s).isoformat()
    except ValueError:
        return ""


def is_until_expired(until_raw: str | None, today_iso: str | None = None) -> bool:
    cleaned = _normalize_until(until_raw)
    if not cleaned:
        return False
    ref = today_iso or datetime.date.today().isoformat()
    return ref > cleaned


def load_facts_store(vault_dir: Path) -> dict[str, Any]:
    path = facts_json_path(vault_dir)
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(data, dict) and isinstance(data.get("items"), list):
                return data
        except Exception:
            pass
    return {"version": 1, "updated_at": datetime.date.today().isoformat(), "items": []}


def _next_fact_id(items: list[dict[str, Any]]) -> str:
    max_num = 0
    for it in items:
        m = FACT_ID_RE.match(str(it.get("id") or "").strip())
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"F{max_num + 1:03d}"


def get_effective_facts(
    vault_dir: Path,
    *,
    include_history: bool = False,
    today_iso: str | None = None,
) -> list[dict[str, Any]]:
    """Return active non-expired latest facts (or full history when include_history=True)."""
    store = load_facts_store(vault_dir)
    items = [it for it in store.get("items", []) if isinstance(it, dict)]
    if include_history:
        return items

    ref_day = today_iso or datetime.date.today().isoformat()
    superseded_ids: set[str] = set()
    for it in items:
        if str(it.get("status") or "active").lower() != "active":
            continue
        if is_until_expired(str(it.get("until") or ""), ref_day):
            continue
        sup = str(it.get("supersedes") or "").strip().upper()
        if sup:
            superseded_ids.add(sup)

    effective: list[dict[str, Any]] = []
    seen_logic_keys: set[tuple[str, str]] = set()
    for it in reversed(items):
        status = str(it.get("status") or "active").lower()
        fid = str(it.get("id") or "").strip().upper()
        if status != "active" or (fid and fid in superseded_ids):
            continue
        if is_until_expired(str(it.get("until") or ""), ref_day):
            continue
        lk = (
            str(it.get("scope") or "global").strip().lower(),
            str(it.get("key") or fid).strip().lower(),
        )
        if lk in seen_logic_keys:
            continue
        seen_logic_keys.add(lk)
        effective.append(it)
    effective.reverse()
    return effective


def render_facts_markdown(store: dict[str, Any], *, today_iso: str | None = None) -> str:
    """Render read-only human/Obsidian view (`01-Profile/facts.md`) from `facts.json`."""
    ref_day = today_iso or datetime.date.today().isoformat()
    items = [it for it in store.get("items", []) if isinstance(it, dict)]
    superseded_ids = {
        str(it.get("supersedes") or "").strip().upper()
        for it in items
        if str(it.get("status") or "active").lower() == "active"
        and not is_until_expired(str(it.get("until") or ""), ref_day)
        and str(it.get("supersedes") or "").strip()
    }

    active_pin: list[dict[str, Any]] = []
    active_reg: list[dict[str, Any]] = []
    history_items: list[dict[str, Any]] = []

    for it in items:
        fid = str(it.get("id") or "").strip().upper()
        st = str(it.get("status") or "active").lower()
        exp = is_until_expired(str(it.get("until") or ""), ref_day)
        if st != "active" or fid in superseded_ids or exp:
            history_items.append(it)
        elif bool(it.get("pin")):
            active_pin.append(it)
        else:
            active_reg.append(it)

    lines = [
        "---",
        "title: Atomic Facts & Entity Ledger (facts · Read-Only View)",
        f"updated: {store.get('updated_at', ref_day)}",
        "tags: [profile, facts, generated]",
        "---",
        "",
        "# Atomic Facts & Entity Ledger (Read-Only View)",
        "",
        "> Auto-rendered by `memory_tool.py` from authoritative `01-Profile/facts.json`. Do NOT edit by hand.",
        "> Add or append versions via `memory_tool.py fact-add`, and query via `memory_tool.py search`.",
        "",
    ]

    def _fmt(it: dict[str, Any], *, is_hist: bool = False) -> str:
        fid = str(it.get("id") or "")
        ent = str(it.get("entity") or "")
        key = str(it.get("key") or "")
        scope = str(it.get("scope") or "global")
        val = strip_url_queries(str(it.get("value") or ""))
        note = strip_url_queries(str(it.get("note") or ""))
        mode = str(it.get("mode") or "direct")
        until = str(it.get("until") or "")
        sup = str(it.get("supersedes") or "")
        tags = [f"`{fid}`", f"`{scope}/{key}`"]
        if bool(it.get("pin")):
            tags.append("`pin`")
        if mode == "verify":
            tags.append("`verify`")
        if until:
            tags.append(f"`until:{until}`")
        if sup:
            tags.append(f"`supersedes:{sup}`")
        if is_hist:
            st = "expired" if is_until_expired(until, ref_day) else str(it.get("status") or "superseded")
            tags.append(f"`{st}`")
        body = val if not note else f"{val} — {note}"
        return f"- **[{ent}]** {' '.join(tags)}: {body}"

    lines.append(f"## Pinned Critical Facts & Guardrails ({len(active_pin)})")
    if active_pin:
        lines.extend(_fmt(it) for it in active_pin)
    else:
        lines.append("- (None yet)")

    lines.append("")
    lines.append(f"## Other Active Facts ({len(active_reg)})")
    if active_reg:
        lines.extend(_fmt(it) for it in active_reg)
    else:
        lines.append("- (None yet)")

    if history_items:
        lines.append("")
        lines.append(f"## Superseded & Expired History ({len(history_items)}, excluded from default search & L1)")
        lines.extend(_fmt(it, is_hist=True) for it in history_items[-30:])

    return "\n".join(lines).rstrip() + "\n"


def save_facts_store(vault_dir: Path, store: dict[str, Any]) -> None:
    store = dict(store)
    store["version"] = 1
    store["updated_at"] = datetime.date.today().isoformat()
    _atomic_write_text(facts_json_path(vault_dir), json.dumps(store, ensure_ascii=False, indent=2) + "\n")
    _atomic_write_text(facts_md_path(vault_dir), render_facts_markdown(store))


def add_or_update_fact(
    vault_dir: Path,
    *,
    entity: str,
    value: str,
    key: str = "",
    scope: str = "global",
    category: str = "entity",
    note: str = "",
    mode: str = "direct",
    pin: bool | None = None,
    until: str = "",
    supersedes: str = "",
    today_iso: str | None = None,
) -> dict[str, Any]:
    """Append a new fact or versioned update with concurrency lock & ambiguity protection."""
    ent = WHITESPACE_RE.sub(" ", (entity or "").strip())
    val = strip_url_queries(WHITESPACE_RE.sub(" ", (value or "").strip()))
    nt = strip_url_queries(WHITESPACE_RE.sub(" ", (note or "").strip()))
    sc = (scope or "global").strip().lower() or "global"
    cat = (category or "entity").strip() or "entity"
    md = "verify" if str(mode or "").strip().lower() == "verify" else "direct"
    un = _normalize_until(until)
    if until and not un:
        return {"ok": False, "error": f"INVALID_UNTIL_DATE: '{until}' (expected YYYY-MM-DD)"}
    if not ent or not val:
        return {"ok": False, "error": "MISSING_REQUIRED: entity and value are required"}

    ref_day = today_iso or datetime.date.today().isoformat()
    jpath = facts_json_path(vault_dir)

    with _file_lock(jpath):
        store = load_facts_store(vault_dir)
        items: list[dict[str, Any]] = [it for it in store.get("items", []) if isinstance(it, dict)]
        effective = get_effective_facts(vault_dir, include_history=False, today_iso=ref_day)

        target_old: dict[str, Any] | None = None
        final_key = (key or "").strip().lower()
        sup_id = (supersedes or "").strip().upper()

        if sup_id:
            by_id = {str(it.get("id") or "").upper(): it for it in items}
            if sup_id not in by_id:
                return {"ok": False, "error": f"SUPERSEDES_NOT_FOUND: {sup_id}"}
            target_old = by_id[sup_id]
            if not final_key:
                final_key = str(target_old.get("key") or "").strip().lower()
            if not scope or scope == "global":
                sc = str(target_old.get("scope") or sc).strip().lower()
        elif final_key:
            for it in effective:
                if (
                    str(it.get("scope") or "global").strip().lower() == sc
                    and str(it.get("key") or "").strip().lower() == final_key
                ):
                    target_old = it
                    break
        else:
            same_ent = [
                it
                for it in effective
                if str(it.get("entity") or "").strip().lower() == ent.lower()
                and str(it.get("scope") or "global").strip().lower() == sc
            ]
            if len(same_ent) > 1:
                choices = ", ".join(
                    f"{it.get('id')}({it.get('scope')}/{it.get('key')})" for it in same_ent
                )
                return {
                    "ok": False,
                    "error": (
                        f"AMBIGUOUS_ENTITY: '{ent}' has {len(same_ent)} active facts ({choices}). "
                        f"Pass --key <attr_key> to add/update a specific attribute, or --supersedes <id>."
                    ),
                }
            if len(same_ent) == 1:
                existing_one = same_ent[0]
                old_cat = str(existing_one.get("category") or "entity").strip().lower()
                if cat.lower() not in ("entity", "实体") and old_cat not in ("entity", "实体") and cat.lower() != old_cat:
                    final_key = f"{_slugify(ent)}.{_slugify(cat)}"
                else:
                    target_old = existing_one
                    final_key = str(existing_one.get("key") or f"{_slugify(ent)}.{_slugify(cat)}").lower()
            else:
                final_key = f"{_slugify(ent)}.{_slugify(cat)}"

        if not final_key:
            final_key = f"{_slugify(ent)}.{_slugify(cat)}"

        final_pin = bool(pin) if pin is not None else (bool(target_old.get("pin")) if target_old else False)
        final_note = nt if nt else (str(target_old.get("note") or "") if target_old and not note else "")
        final_cat = cat if cat not in ("entity", "实体") or not target_old else str(target_old.get("category") or cat)

        if target_old is not None:
            old_id = str(target_old.get("id") or "").strip().upper()
            if (
                str(target_old.get("status") or "active").lower() == "active"
                and str(target_old.get("entity") or "") == ent
                and str(target_old.get("value") or "") == val
                and str(target_old.get("note") or "") == final_note
                and str(target_old.get("mode") or "direct") == md
                and bool(target_old.get("pin")) == final_pin
                and str(target_old.get("until") or "") == un
            ):
                return {"ok": True, "action": "FACT_UNCHANGED", "item": target_old}

            for it in items:
                if str(it.get("id") or "").strip().upper() == old_id:
                    it["status"] = "superseded"
            sup_ref = old_id
        else:
            sup_ref = ""

        new_id = _next_fact_id(items)
        new_item: dict[str, Any] = {
            "id": new_id,
            "entity": ent,
            "key": final_key,
            "scope": sc,
            "category": final_cat,
            "value": val,
            "note": final_note,
            "mode": md,
            "pin": final_pin,
            "until": un,
            "supersedes": sup_ref,
            "status": "active",
            "created_at": ref_day,
            "updated_at": ref_day,
        }
        items.append(new_item)
        store["items"] = items
        save_facts_store(vault_dir, store)
        action = "FACT_SUPERSEDED" if sup_ref else "FACT_ADDED"
        return {"ok": True, "action": action, "item": new_item, "superseded": sup_ref}


def _extract_radar_terms(vault_dir: Path) -> set[str]:
    radar = vault_dir / "00-Radar.md"
    terms: set[str] = set()
    if not radar.is_file():
        return terms
    try:
        txt = radar.read_text(encoding="utf-8", errors="replace").lower()
        for m in re.findall(r"[a-z0-9][a-z0-9_-]{2,}|[\u4e00-\u9fff]{2,8}", txt):
            terms.add(m)
    except Exception:
        pass
    return terms


def _clean_short_note(note: str, max_len: int) -> str:
    s = strip_url_queries(note).strip()
    if not s:
        return ""
    if len(s) > max_len:
        primary = re.split(r"[（(；;]", s, maxsplit=1)[0].strip()
        if 4 <= len(primary) <= max_len:
            return primary
        s = s[: max_len - 1].rstrip("（( /\\.,;:：，") + "..."
    return s


def _format_cue_line(it: dict[str, Any], *, lang: str = "en") -> str:
    fid = str(it.get("id") or "")
    ent = str(it.get("entity") or "")
    val = strip_url_queries(str(it.get("value") or ""))
    note = strip_url_queries(str(it.get("note") or ""))
    scope = str(it.get("scope") or "global")
    mode = str(it.get("mode") or "direct")
    sc_tag = f"[{scope}] " if scope and scope != "global" else ""

    if mode == "verify":
        hint = _clean_short_note(note or val, 32)
        if lang == "en":
            return f"- [!] {sc_tag}{ent} | {hint} | verify #{fid} before acting"
        return f"- [!] {sc_tag}{ent} | {hint} | 操作前查 #{fid}"

    short_note = _clean_short_note(note, 22)
    if short_note and short_note not in val:
        return f"- {sc_tag}{ent} | {val} ({short_note}) | #{fid}" if lang == "en" else f"- {sc_tag}{ent} | {val}（{short_note}）| #{fid}"
    return f"- {sc_tag}{ent} | {val} | #{fid}"


def build_fact_cues(
    vault_dir: Path,
    *,
    max_chars: int = DEFAULT_FACT_CUES_CHARS,
    lang: str = "en",
    today_iso: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Deterministically build ultra-dense L1 Fact Cues block (<= max_chars, whole entries only)."""
    facts = get_effective_facts(vault_dir, include_history=False, today_iso=today_iso)
    if not facts:
        return "", {"shown": 0, "total": 0, "pin_overflow": 0}

    radar_terms = _extract_radar_terms(vault_dir)
    pinned: list[dict[str, Any]] = []
    radar_linked: list[dict[str, Any]] = []
    recent: list[dict[str, Any]] = []

    for it in facts:
        if bool(it.get("pin")):
            pinned.append(it)
            continue
        ent_low = str(it.get("entity") or "").lower()
        key_low = str(it.get("key") or "").lower()
        linked = any(tok and tok in radar_terms for tok in re.findall(r"[a-z0-9]{3,}|[\u4e00-\u9fff]{2,}", f"{ent_low} {key_low}"))
        if linked:
            radar_linked.append(it)
        else:
            recent.append(it)

    sort_key = lambda x: (str(x.get("updated_at") or ""), str(x.get("id") or ""))
    pinned.sort(key=sort_key, reverse=True)
    radar_linked.sort(key=sort_key, reverse=True)
    recent.sort(key=sort_key, reverse=True)

    ordered = pinned + radar_linked + recent
    header = (
        "## In-Memory Fact Cues (L1 · Direct Anchors & Verify-First Traps)"
        if lang == "en"
        else "## 脑内暗号目录（L1 Fact Cues · 直读入口与高危警报）"
    )

    footer_reserve = 72
    lines: list[str] = [header]
    used = len(header)
    shown = 0
    pin_overflow = 0

    for it in ordered:
        line = _format_cue_line(it, lang=lang)
        projected = used + 1 + len(line)
        if projected + footer_reserve > max_chars:
            if bool(it.get("pin")):
                pin_overflow += 1
            continue
        lines.append(line)
        used = projected
        shown += 1

    omitted = len(ordered) - shown
    if pin_overflow > 0:
        warn = (
            f"- [PIN_OVERFLOW] {pin_overflow} pinned fact(s) exceeded cue budget; run `memory_tool.py fact-list`"
            if lang == "en"
            else f"- [PIN_OVERFLOW] 另有 {pin_overflow} 条置顶事实超预算未展示，请精简或查 `memory_tool.py fact-list`"
        )
        lines.append(warn)
    elif omitted > 0:
        tail = (
            f"> +{omitted} more active fact(s) in ledger; pull via `memory_tool.py search`"
            if lang == "en"
            else f"> 另有 {omitted} 条有效事实收录在库，需用时调用 `memory_tool.py search`"
        )
        lines.append(tail)

    if shown == 0 and pin_overflow == 0:
        return "", {"shown": 0, "total": len(ordered), "pin_overflow": 0}

    return "\n".join(lines), {"shown": shown, "total": len(ordered), "pin_overflow": pin_overflow}
