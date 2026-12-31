---
name: agy-cortex
description: Manage a Pull-First, Obsidian-compatible local AI memory & governance cortex (v4.2, default ~/AgyCortex, $AGY_CORTEX_VAULT, or legacy ~/NightIndex / ~/AgyMemory). Activate when actively searching facts/notes/98-Inbox via SQLite FTS5, recording versioned atomic facts in 01-Profile/facts.json, previewing L1 Fact Cues, consolidating sharded 98-Inbox, refreshing 00-Radar.md, or creating portable backups.
---

# Agy Cortex (`agy-cortex` · v4.2)

## Core Architecture: Lossy Display Layer · Lossless Fact Layer · Trustworthy Search Layer
- **L0 (`00-Core.md`, <= 800 chars, locked)**: Stable global contracts & boundaries.
- **L1 Surface Map (`SessionStart` / `/compact`, static-first, whole entries only)**:
  - **Deterministic Fact Cues (<= 600 chars)** built from `01-Profile/facts.json` (`pin` guardrails -> active radar entities -> recent facts; distinguishes `direct` values vs `[!]` `verify` traps so LLM Attention triggers serendipitous recall with zero push-hook noise).
  - **`00-Radar.md` (<= 800 chars)**: Top-5 active projects + compact shelf list of remaining active projects.
  - **48h Working Memory (<= 960 chars)**: Topic anchor + latest progress + entities + clean URLs, marked strictly as historical reference data.
- **L2 Trustworthy Pull Search**: Standard SQLite FTS5 full-text index across `01-Profile/facts.json` (no 3-per-file cap), `preferences.md`, `02-Projects/`, `03-Decisions/`, `04-Daily/`, `99-Archive/`, plus live 14d `98-Inbox/` with strict per-entry timestamp window and unified SQL-level `until` expiry enforcement.

## CLI Commands (`scripts/memory_tool.py`)
```bash
# Initialize vault templates (including authoritative 01-Profile/facts.json + read-only facts.md)
python scripts/memory_tool.py init

# Pull-First full-text search: SQLite FTS5 across facts.json + all Markdown bodies + 14d 98-Inbox
python scripts/memory_tool.py search "<entity, keyword, or multi-term query>"
python scripts/memory_tool.py search "<query>" --inbox-days 30
python scripts/memory_tool.py search "<query>" --no-inbox
python scripts/memory_tool.py fts-build [--force]

# Lossless versioned Atomic Facts Ledger (01-Profile/facts.json -> auto-renders facts.md)
python scripts/memory_tool.py fact-add "Gateway" "8317" --key gateway.port --scope dev --pin
python scripts/memory_tool.py fact-add "Gateway" "8443" --key gateway.port --scope dev --supersedes F001
python scripts/memory_tool.py fact-add "CADExport" "Check STEP unit scaling" --key cad.step_units --mode verify --pin
python scripts/memory_tool.py fact-list [filter] [--history]
python scripts/memory_tool.py fact-cues [--max-chars 600]

# Deterministically rebuild <=800-char 00-Radar.md & sync FTS5, check 00-Core budget
python scripts/memory_tool.py build-radar --top 5
python scripts/memory_tool.py core-check

# Core-card growth observation pool, heat table, dry-run decay, inbox & backups
python scripts/memory_tool.py candidate-list --status active
python scripts/memory_tool.py candidate-record --category engineering --scope global --action add \
  --rule "Prefer uv for new Python projects" --evidence "use uv by default" --session a1b2c3d4
python scripts/memory_tool.py candidate-decide --id engr-123456 --decision promote
python scripts/memory_tool.py candidate-gc
python scripts/memory_tool.py rank
python scripts/memory_tool.py touch "02-Projects/<project>.md"
python scripts/memory_tool.py decay
python scripts/memory_tool.py inbox-dump
python scripts/memory_tool.py inbox-clear
python scripts/memory_tool.py commit "memo: nightly consolidation"
python scripts/memory_tool.py pack-backup
```

## Guardrails & Invariants
- **Verify before asserting**: Run `memory_tool.py search` whenever touching prior configs, decisions, or `[!]` verify-mode cues.
- **Never let weekly LLM automations rewrite `facts.json` originals**: Automated jobs only report expired/duplicate/overflow candidates; updates always append versioned `supersedes` records via `fact-add`.
- **No silent edits to `00-Core.md`, no unconfirmed archival, never hard-delete**.
