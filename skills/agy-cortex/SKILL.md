---
name: agy-cortex
description: Manage a local-first, Obsidian-compatible cross-project memory & governance cortex (default ~/AgyCortex, $AGY_CORTEX_VAULT, or legacy $NIGHT_INDEX_VAULT / $AGY_MEMORY_VAULT / ~/NightIndex / ~/AgyMemory). Activate when searching past project details or recent 98-Inbox records, recording preference candidates or decisions, consolidating sharded 98-Inbox, refreshing 00-Radar.md, running half-life decay/archival, auditing flashback noise, or creating portable vault backups.
---

# Agy Cortex (`agy-cortex` · v4.0)

## Vault Structure (`~/AgyCortex`, `$AGY_CORTEX_VAULT`, or legacy `~/NightIndex` / `~/AgyMemory`)
- `00-Core.md`: Locked core card (hard cap <= 800 chars). Auto-loaded on `SessionStart` and `/compact`. Nightly/weekly consolidations must NEVER overwrite it; changes require explicit user approval via the observation pool.
- `00-Radar.md`: Deterministically generated Top-5 active project radar (`memory_tool.py build-radar --top 5`). Do NOT hand-edit; projects beyond Top 5 stay safely shelved in `02-Projects/` and surface automatically via keyword/alias recall.
- `01-Profile/preferences.md`: Detailed environment, collaborator endpoints, coding habits, and aesthetic preferences (`pinned: true`, also scanned by Tier 1 direct recall).
- `01-Profile/core-candidates.json` (+ auto-rendered `core-candidates.md`): Deterministic observation pool for user-approved core-card growth (`observing` -> `ready` after >= 2 distinct days AND >= 2 distinct sessions).
- `01-Profile/flashback-rules.json`: Plain-text, Git-versioned, 100% reversible explicit correction rules for recall (`suppress_triggers`, `mute_edges`, `negative_anchors`).
- `02-Projects/<project>.md`: Active project notes with YAML frontmatter (`summary`, `aliases`, `keywords`, `last_touched`, `capability`, `status`, optional `until: YYYY-MM-DD`).
- `03-Decisions/README.md`: Cross-project architectural decisions and pitfall logs (`pinned: true`, supports inline `[until:YYYY-MM-DD]`).
- `04-Daily/YYYY-MM-DD.md` & `04-Daily/weekly-evidence-YYYY-WXX.md`: Nightly consolidation logs and weekly evidence digests (read-only evidence input for rule review).
- `98-Inbox/YYYY-MM-DD/<convId8>.jsonl`: Per-conversation sharded denoised conversation snippets + clean query-stripped URLs captured by the `Stop` hook (immediately searchable by `memory_tool.py search` and `PreInvocation` before nightly sleep; archived to `98-Inbox/processed/` after consolidation; 100% compatible with legacy flat `*.jsonl`).
- `99-Archive/`: Cold memories demoted only after user confirmation (never hard-deleted; still searchable and auto-revivable).

## CLI Commands (`scripts/memory_tool.py`)
```bash
# Initialize dual-card vault templates (non-destructive)
python scripts/memory_tool.py init

# Unified search across markdown notes + recent 14d 98-Inbox + optional offline semantic index
# Prints explicit [coverage] watermark ("miss != does not exist")
python scripts/memory_tool.py search "<keyword or phrase>"
python scripts/memory_tool.py search "<keyword>" --inbox-days 30
python scripts/memory_tool.py search "<keyword>" --no-inbox --lexical
python scripts/memory_tool.py recall "<natural-language clue>"
python scripts/memory_tool.py rank

# Optional bring-your-own-ONNX semantic index (auto-updated by build-radar; emits INDEX_WARN on errors)
# PreInvocation uses two-tier recall: 0ms direct hits (projects + decisions + preferences)
# + 1-line reference bookmarks (recent 7d 98-Inbox + semantic + wikilinks with #Lstart-Lend).
python scripts/memory_tool.py index-status
python scripts/memory_tool.py index-build [--force]

# 3-layer reversible recall correction & weekly hygiene report
python scripts/memory_tool.py fb-mute-trigger "02-Projects/foo.md" "noisy-word" --reason "false hit"
python scripts/memory_tool.py fb-mute-edge "02-Projects/a.md" "01-Profile/b.md" --reason "mute 1-hop edge"
python scripts/memory_tool.py fb-ban-query "02-Projects/foo.md" "unrelated user phrase" --reason "negative anchor"
python scripts/memory_tool.py fb-rules                      # List explicit correction rules & IDs
python scripts/memory_tool.py fb-unmute <rule_id>           # Remove any rule by ID (100% reversible)
python scripts/memory_tool.py fb-report --days 7            # Weekly hygiene report (noisy / cooled / useful)
python scripts/memory_tool.py fb-reset-stats                # Reset implicit cooldown stats

# Deterministically rebuild Top-5 radar & verify 00-Core.md 800-char budget
python scripts/memory_tool.py build-radar --top 5
python scripts/memory_tool.py core-check

# Core-card growth observation pool (AI listens, script accounts)
python scripts/memory_tool.py candidate-list --status active
python scripts/memory_tool.py candidate-record --category engineering --scope global --action add \
  --rule "Prefer uv for new Python projects" --evidence "use uv by default" --session a1b2c3d4
python scripts/memory_tool.py candidate-decide --id engr-123456 --decision promote   # or dismiss / snooze
python scripts/memory_tool.py candidate-gc

# Refresh last_touched (touching an archived note twice auto-revives it)
python scripts/memory_tool.py touch "02-Projects/<project>.md"

# Preview half-life decay (NEVER pass --apply without explicit user confirmation)
python scripts/memory_tool.py decay
python scripts/memory_tool.py decay --apply

# Inspect and archive pending 98-Inbox items (flat & sharded)
python scripts/memory_tool.py inbox-dump
python scripts/memory_tool.py inbox-clear

# Local Git snapshot & portable zip backup (includes _persona/GEMINI.md by default)
python scripts/memory_tool.py commit "memo: nightly consolidation"
python scripts/memory_tool.py pack-backup
```

## Guardrails & Invariants
- **No silent edits to `00-Core.md`**: Always record observed habits into `core-candidates.json` first; only engrave into `00-Core.md` after user confirmation, and keep `core-check` <= 800 chars.
- **Zero-nagging confirmation**: Surface at most 2 `ready` candidates on matching topics or non-urgent chat; if the user ignores them, immediately run `candidate-decide --decision snooze` (7-day quiet period).
- **No unconfirmed cold archival**: Weekly review runs `memory_tool.py decay` (dry-run) to report stale candidates; never auto-move active projects to `99-Archive/` without user approval.
- **Never hard-delete**: All demotions go to `99-Archive/` with a Git snapshot.
- **Disposable-artifact sentinel & separated read-only rule review (v4.0)**: Put one-off verification screenshots, render previews, and probe scripts in `<artifactDirectoryPath>/scratch/_disposable/` so the shared `Stop` hook reminds once on clean stop to move them to OS Trash / Recycle Bin (disable with `AGY_CORTEX_DISPOSABLE_SENTINEL=0` or legacy `NIGHT_INDEX_DISPOSABLE_SENTINEL=0` / `AGY_DISPOSABLE_SENTINEL=0`). Weekly memory maintenance writes a compact evidence digest into `04-Daily/weekly-evidence-YYYY-WXX.md`; a separate, strictly read-only audit job reads `references/rule-self-audit.md`, `GEMINI.md`, and `04-Daily/` (zero write grants) to propose <= 3 evidenced simplifications without ever auto-editing rules. Starter configs live in `templates/`.
