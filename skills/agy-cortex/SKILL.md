---
name: agy-cortex
description: Manage a Pull-First, Obsidian-compatible cross-project memory & governance cortex (default ~/AgyCortex, $AGY_CORTEX_VAULT, or legacy ~/NightIndex / ~/AgyMemory). Activate when actively searching past facts, URLs, project details, or recent 98-Inbox via SQLite FTS5, recording atomic facts or preference candidates, consolidating sharded 98-Inbox, refreshing 00-Radar.md, or creating portable vault backups.
---

# Agy Cortex (`agy-cortex` · v4.1 · Pull-First)

## Core Philosophy: Pull > Push
Automatic per-turn flashback guessing creates noise when loose and misses real facts when tight. Agy Cortex keeps the surface layer ultra-thin (`00-Core.md` + `00-Radar.md` shelf directory + 48h working memory) and gives the agent a fast, zero-dependency **SQLite FTS5 full-text + `98-Inbox` search CLI** to pull exact `#Lstart-Lend` lines on demand.

## Vault Structure (`~/AgyCortex`, `$AGY_CORTEX_VAULT`, or legacy `~/NightIndex` / `~/AgyMemory`)
- `00-Core.md`: Locked core card (hard cap <= 800 chars). Auto-loaded on `SessionStart` and `/compact`. Nightly/weekly consolidations must NEVER overwrite it.
- `00-Radar.md`: Deterministically generated Top-5 active project radar + compact shelf directory of all remaining active projects (`memory_tool.py build-radar --top 5`).
- `01-Profile/facts.md`: **Atomic Facts & Entity Ledger** (1 fact per line — collaborators, URLs, local ports/paths, tool quirks; highest FTS5 ranking boost).
- `01-Profile/preferences.md`: Detailed environment, coding habits, and aesthetic preferences (`pinned: true`).
- `01-Profile/core-candidates.json` (+ auto-rendered `core-candidates.md`): Deterministic observation pool for user-approved core-card growth (`>= 2 distinct days AND >= 2 distinct sessions`).
- `02-Projects/<project>.md`: Active project notes with YAML frontmatter (`summary`, `aliases`, `last_touched`, `status`, optional `until: YYYY-MM-DD`).
- `03-Decisions/README.md`: Cross-project architectural decisions and pitfall logs (`pinned: true`, supports inline `[until:YYYY-MM-DD]`).
- `04-Daily/YYYY-MM-DD.md` & `04-Daily/weekly-evidence-YYYY-WXX.md`: Nightly consolidation logs and weekly evidence digests (all indexed by FTS5!).
- `98-Inbox/YYYY-MM-DD/<convId8>.jsonl`: Per-conversation sharded denoised snippets + clean query-stripped URLs captured by `Stop` (immediately searchable by `memory_tool.py search` before nightly sleep).
- `99-Archive/`: Cold memories demoted only after user confirmation (still indexed & searchable; touching twice auto-revives).

## CLI Commands (`scripts/memory_tool.py`)
```bash
# Initialize dual-card + atomic facts vault templates (non-destructive)
python scripts/memory_tool.py init

# Pull-First full-text search: SQLite FTS5 across ALL vault Markdown bodies + recent 14d 98-Inbox
# Automatically syncs modified files in milliseconds and prints exact #Lstart-Lend ranges + [coverage]
python scripts/memory_tool.py search "<entity, keyword, or multi-term query>"
python scripts/memory_tool.py search "<query>" --inbox-days 30
python scripts/memory_tool.py search "<query>" --no-inbox
python scripts/memory_tool.py fts-build [--force]

# Atomic Facts & Entity Ledger (01-Profile/facts.md — 1 fact per line)
python scripts/memory_tool.py fact-add "StagingPortal" "Dashboard at https://staging.example.org/console (built-in browser)" --category endpoint
python scripts/memory_tool.py fact-list [filter]

# Deterministically rebuild Top-5 + shelf directory radar & sync FTS5, check 00-Core budget
python scripts/memory_tool.py build-radar --top 5
python scripts/memory_tool.py core-check

# Core-card growth observation pool (AI listens, script accounts)
python scripts/memory_tool.py candidate-list --status active
python scripts/memory_tool.py candidate-record --category engineering --scope global --action add \
  --rule "Prefer uv for new Python projects" --evidence "use uv by default" --session a1b2c3d4
python scripts/memory_tool.py candidate-decide --id engr-123456 --decision promote   # or dismiss / snooze
python scripts/memory_tool.py candidate-gc

# Heat table, recency touch (2x revives archive), dry-run decay
python scripts/memory_tool.py rank
python scripts/memory_tool.py touch "02-Projects/<project>.md"
python scripts/memory_tool.py decay
python scripts/memory_tool.py decay --apply

# Inspect and archive pending 98-Inbox items, Git snapshot & portable zip backup
python scripts/memory_tool.py inbox-dump
python scripts/memory_tool.py inbox-clear
python scripts/memory_tool.py commit "memo: nightly consolidation"
python scripts/memory_tool.py pack-backup
```

## Guardrails & Invariants
- **Actively pull, never assume absence**: Never wait for hooks to push memories; run `memory_tool.py search` whenever referencing past people, URLs, decisions, or project details.
- **No silent edits to `00-Core.md`**: Record habits in `core-candidates.json` first; engrave only after explicit user confirmation (`core-check` <= 800 chars).
- **No unconfirmed cold archival & never hard-delete**: Always run `decay` as dry-run first; demotions go to `99-Archive/` with a Git snapshot.
- **Disposable-artifact sentinel**: Place throwaway screenshots/probe scripts in `<artifactDirectoryPath>/scratch/_disposable/` (opt out via `AGY_CORTEX_DISPOSABLE_SENTINEL=0`).
