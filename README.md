# `agy-hippocampus`

English · **[简体中文](./README.zh-CN.md)**

A **zero-dependency, local-first, Obsidian-compatible long-term memory & lightweight agent governance hub (v2.4)** for **Google Antigravity**, built around one core principle:

> *Memory stores what no model can guess; guardrails prevent mistakes you cannot afford; self-audit retires constraints you no longer need.*

It unifies human-inspired memory consolidation (*Forward Session Capture -> Progressive 48h Working Memory -> Anti-Bloat Dual Cards -> Core-Card Growth Pool -> Two-Tier Bookmark Flashbacks + 3-Layer Feedback Loop -> Private-Truth-First Sleep Consolidation*) with **zero-extra-process disposable-artifact guardrails**, **Tier 0/1/2 skill layering templates**, and **physically read-only `LOCK / PACT / FLEX` rule self-audit**.

---

## Why `agy-hippocampus` v2.4?

- **Zero External Dependencies by Default & Zero Persistent MCP Overhead**: Core features use pure Python 3.10+ standard library (`sqlite3`, `json`, `zipfile`, `pathlib`). No vector DB, no background daemon, no external LLM API keys, and zero permanent MCP tool token bloat.
- **Anti-Bloat Dual-Card Surface Memory (`00-Core.md` + `00-Radar.md`)**:
  - **`00-Core.md` (Locked, Hard Cap <= 800 chars)**: Stable identity, environment, hard preferences, and distilled capabilities. Nightly/weekly automations are strictly forbidden from rewriting it, eliminating prompt drift and bloat.
  - **`00-Radar.md` (Deterministic Top-5 Active Projects)**: Rebuilt by `memory_tool.py build-radar --top 5`. Projects beyond Top 5 stay safely shelved in `02-Projects/` without bloating the system prompt and surface automatically when mentioned.
  - *100% backward compatible*: existing v1 vaults using `00-Impressions.md` keep working automatically until migrated.
- **Deterministic Core-Card Growth System ("AI Listens, Script Accounts")**:
  - Observed habits/preferences are logged to `01-Profile/core-candidates.json` (with auto-rendered `core-candidates.md`) via `memory_tool.py candidate-record` across 4 categories (`expression`, `debugging`, `engineering`, `collaboration`), distinguishing `global` vs `project` scope and `add` vs `revise` actions.
  - **Anti-spam promotion gate**: Requires **>= 2 distinct days AND >= 2 distinct sessions** to promote from `observing` to `ready`, with automatic 21-day single-hit expiry, 60-day dismissal cooldown, 7-day quiet snooze if ignored, 15-item active cap, and 800-char `core-check` enforcement.
- **Forward Data Flow & 48h Live Cross-Session Working Memory**:
  - **Sharded Inbox (`98-Inbox/YYYY-MM-DD/<convId8>.jsonl`)**: `Stop` hook captures denoised turns per conversation shard, eliminating concurrent multi-window write races.
  - **Progressive Temporal Resolution**: `SessionStart` loads the last 48h of other windows' activity (seamless across nightly `98-Inbox/processed/` rotation) — `< 2h` detailed (user-centric), `2–24h` compact one-liner, `24–48h` brief fallback within a 700-char budget.
  - **Parallel-Window Live Delta Sync**: `PreInvocation` uses a lightweight stat-only mtime check to incrementally sync new turns from other open windows with **0 injection / 0 disk writes** when nothing changed or during steady-state tool loops (`invocationNum > 0`).
  - **`/compact` Self-Healing + Self-Turn Recovery**: Automatically detects context compaction checkpoints, re-anchors `00-Core.md` + `00-Radar.md`, and recovers the current session's last 2 user turns.
- **Two-Tier Subconscious Bookmark Flashback & 3-Layer Reversible Feedback Loop (v2.3)**:
  - **Tier 1 (0ms, Hard Hits)**: High-precision keyword & colloquial `aliases` matching from YAML frontmatter (with generic single-word guards and per-note `suppress_triggers`), injecting concise snippets.
  - **Tier 2 (Directory Bookmarks Only — Never Dumps Body Text)**: Optional BYOM offline section-level semantic matches (chitchat-filtered, calibrated cosine/margin/lift gates) and pure-SQLite (<2ms) explicit `[[wikilink]]` 1-hop neighbors (canonical `sec_idx=0` so wikilinks never jump to random middle sections) are injected strictly as **1-line bookmarks with exact `#Lstart-Lend` line ranges**. The main model decides whether to call `read_file` or ignore.
  - **3-Layer Closed-Loop Correction**: (1) **Implicit feedback** — `Stop` hook scans `read_file`/`memory_tool.py` tool calls to reinforce opened bookmarks and apply a gentle 30-day cooldown after 3 consecutive misses; (2) **Explicit reversible rules** stored in plain-text `01-Profile/flashback-rules.json` (`fb-mute-trigger`, `fb-mute-edge`, `fb-ban-query`, `fb-unmute`); (3) **Weekly hygiene report** via `fb-report`.
  - **Temporary `until` Expiry**: Add `until: YYYY-MM-DD` to note frontmatter or `[until:YYYY-MM-DD]` to decision bullets so time-boxed items automatically retire from radar and flashbacks after that date (files are never deleted).
- **Subagent & Swarm Isolation + Strict Fail-Open**: Read-only SQLite protobuf probe skips background subagents / Swarm workers across all three hooks; atomic `os.replace` writes and top-level fail-open guards ensure normal chats are never blocked.
- **No Unconfirmed Cold Archival**: `decay` defaults to dry-run and explicitly guards against moving active projects to `99-Archive/` without user approval.
- **Unified Lightweight Governance Hub (New in v2.4 — Zero Extra Processes, Zero Persistent Token Tax)**:
  - **Deterministic `scratch/_disposable/` Sentinel**: Reuses the existing `Stop` hook process (zero extra process spawns) after inbox capture and cursor advance. Safely scans `<artifactDirectoryPath>/scratch/_disposable/` (never traverses symlinks or Windows NTFS junctions; always clears stale signatures when empty/missing), and emits a single gentle reminder per unique file set on clean stop (`NO_TOOL_CALL`, `not continuationActive`) to move throwaway previews/probes to the OS Trash / Recycle Bin. Never auto-deletes; opt out via `AGY_DISPOSABLE_SENTINEL=0`.
  - **On-Demand `LOCK / PACT / FLEX` Rule Self-Audit (`references/rule-self-audit.md`)**: Loaded only during weekly review or major model upgrades (0 always-on tokens). Separates rules by orthogonal protection locks (`LOCK` safety boundaries never weakened, `PACT` user contracts never altered in intent, only `FLEX` workflow crutches eligible for deletion/relaxation), enforces a strict **zero-trigger ≠ useless** ("fire-hydrant") rule and objective log-evidence bar, supports whitelist-abstracted cross-model blind review, caps output at <= 3 prescriptions, and ships a least-privilege **physically read-only** automation template (`templates/weekly-audit-sidecar.example.json`).
  - **Tier 0 / Tier 1 / Tier 2 Hybrid Skill Layering Templates (`templates/`)**: Decouples universal governance (`GEMINI.tier0.example.md`: silent 5-question check, `scratch/_disposable/`, approval boundary) from active high-miss-cost tool skills (Tier 1, compact 25–45 char descriptions) and zero-token cold-shelf playbooks (`skills-index.example.md`), keeping autonomous tool discovery sharp without prompt bloat.
  - **Private-Truth-First Consolidation**: Nightly consolidation explicitly focuses on local ground truth no model can infer (environment quirks, tool failure modes, personal boundaries & corrections) rather than hoarding generic coding advice that stronger models already internalize.

---

## Quick Start

### 1. Install

Requires **Python 3.10+** and **Google Antigravity**.

```bash
git clone https://github.com/HewangLan0511/agy-hippocampus.git
cd agy-hippocampus

# Pure-copy install into ~/.gemini/config/plugins/agy-hippocampus
# and seed your Obsidian vault at ~/AgyMemory (non-destructive)
python scripts/install.py
```

Custom vault path (optional):

```bash
# Set AGY_MEMORY_VAULT in your environment, e.g. D:\MyMemory or ~/Documents/AgyMemory
python scripts/install.py --vault ~/Documents/AgyMemory
```

Open your vault folder (`~/AgyMemory`) directly in **Obsidian** to browse, edit, and graph-view all memories as plain Markdown.

### 2. Optional: Enable Offline Semantic Recall & 1-Hop Associations (Bring Your Own Model)

The plugin works 100% out of the box with zero third-party packages. No model binaries are bundled in this repository — if you want fuzzy natural-language semantic recall and 1-hop associations, pick any lightweight ONNX sentence-embedding model for your language:

1. **Install the optional local inference packages**:
   ```bash
   pip install numpy onnxruntime tokenizers
   ```
2. **Download your preferred ONNX embedding model** (needs `model.onnx` or `onnx/model_quantized.onnx` + `tokenizer.json`):
   - **Chinese**: `Xenova/bge-small-zh-v1.5` (~24 MB quantized)
   - **English**: `Xenova/bge-small-en-v1.5` (~33 MB quantized)
   - **Multilingual**: `Xenova/multilingual-e5-small` (~118 MB quantized)
3. **Place the model files** in `~/.gemini/config/plugins/agy-hippocampus/models/` **or** point `AGY_EMBED_MODEL_DIR` to your model folder.
   - Optional overrides: `AGY_EMBED_QUERY_PREFIX` (auto-detected for `bge`/`e5` by default) and `AGY_EMBED_POOLING` (`cls` or `mean`, auto-detected).
4. **Build the derived index** (stored inside `98-Inbox/runtime/semantic_index.sqlite`, automatically excluded from Git and backups, and incrementally refreshed by `build-radar`):
   ```bash
   python ~/.gemini/config/plugins/agy-hippocampus/scripts/memory_tool.py index-build
   python ~/.gemini/config/plugins/agy-hippocampus/scripts/memory_tool.py index-status
   ```
   If the model folder is ever removed, `agy-hippocampus` silently falls back to zero-dependency keyword/alias mode.

### 3. Uninstall

```bash
python scripts/install.py --uninstall
```

> Uninstalling only removes `~/.gemini/config/plugins/agy-hippocampus`. Your Obsidian memory vault is **never deleted**.

---

## Vault Layout

```text
~/AgyMemory/ (or $AGY_MEMORY_VAULT)
├── 00-Core.md                         # Locked core card (<= 800 chars, user-approved only)
├── 00-Radar.md                        # Auto-generated Top-5 active project radar
├── 01-Profile/
│   ├── preferences.md                 # Detailed environment & coding habits (pinned)
│   ├── core-candidates.json           # Source of truth for core-card growth accounting
│   ├── core-candidates.md             # Auto-rendered human-readable observation pool
│   └── flashback-rules.json           # Plain-text, reversible flashback correction rules
├── 02-Projects/                       # Active project notes (with summary & colloquial aliases)
├── 03-Decisions/
│   └── README.md                      # Cross-project architectural decisions & pitfalls (pinned)
├── 04-Daily/                          # Nightly sleep-consolidation logs (YYYY-MM-DD.md)
├── 98-Inbox/                          # Sharded Stop-hook captures + per-conv runtime shards
│   ├── YYYY-MM-DD/<convId8>.jsonl
│   ├── runtime/<convId>.json
│   └── processed/
└── 99-Archive/                        # Confirmed cold memories (searchable & auto-revivable)
```

---

## CLI Reference (`scripts/memory_tool.py`)

```bash
python scripts/memory_tool.py init                          # Seed dual-card vault templates
python scripts/memory_tool.py build-radar --top 5           # Rebuild 00-Radar.md deterministically
python scripts/memory_tool.py core-check                    # Verify 00-Core.md <= 800 chars
python scripts/memory_tool.py candidate-list                # List active growth candidates
python scripts/memory_tool.py candidate-record \
  --category engineering --scope global --action add \
  --rule "Prefer uv for new Python projects" \
  --evidence "always use uv" --session a1b2c3d4             # Record/merge an observed habit
python scripts/memory_tool.py candidate-decide \
  --id engr-123456 --decision promote                       # promote / dismiss / snooze
python scripts/memory_tool.py candidate-gc                  # Expire stale observations & cooldowns
python scripts/memory_tool.py search "keyword or phrase"    # Hybrid keyword + optional semantic search (--lexical for keyword-only)
python scripts/memory_tool.py recall "fuzzy clue"           # Semantic recall + 1-hop associations
python scripts/memory_tool.py index-build [--force]         # Build/refresh optional local ONNX semantic index
python scripts/memory_tool.py index-status                  # Check optional model & index cache status
python scripts/memory_tool.py fb-mute-trigger <rel> <word>  # Suppress a noisy trigger for one note
python scripts/memory_tool.py fb-mute-edge <src> <dst>      # Mute a 1-hop wikilink edge without editing MD
python scripts/memory_tool.py fb-ban-query <rel> "<phrase>" # Add a semantic negative anchor for a note
python scripts/memory_tool.py fb-rules                      # List explicit flashback correction rules
python scripts/memory_tool.py fb-unmute <rule_id>           # Undo any correction rule by ID
python scripts/memory_tool.py fb-report --days 7            # Weekly flashback hygiene report
python scripts/memory_tool.py fb-reset-stats                # Reset implicit cooldown stats
python scripts/memory_tool.py rank                          # Show effective heat table
python scripts/memory_tool.py touch "99-Archive/foo.md"     # Refresh recency (2x auto-revives)
python scripts/memory_tool.py decay                         # Dry-run half-life decay check
python scripts/memory_tool.py inbox-dump                    # View pending flat/sharded 98-Inbox
python scripts/memory_tool.py inbox-clear                   # Move processed inbox to processed/
python scripts/memory_tool.py commit "memo: sync"           # Commit local Git snapshot
python scripts/memory_tool.py pack-backup                   # Create zip backup (+ GEMINI.md)
```

---

## Governance Templates & On-Demand Audit (`templates/` & `references/`)

After running `python scripts/install.py`, both `references/` and `templates/` are copied into `~/.gemini/config/plugins/agy-hippocampus/`:

- `references/rule-self-audit.md` — On-demand weekly/upgrade rule self-audit specification (`LOCK / PACT / FLEX` locks, objective evidence bar, whitelist-abstracted blind review, 5 explicit anti-bureaucracy non-goals).
- `templates/GEMINI.tier0.example.md` — De-personalized Tier 0 always-on governance baseline ready to adapt into `~/.gemini/config/GEMINI.md`.
- `templates/skills-index.example.md` — Tier 2 cold-shelf catalog template (keep outside auto-scanned roots, e.g. `~/.agents/skills-vault/skills-index.md`).
- `templates/weekly-audit-sidecar.example.json` — Least-privilege weekly automation config granting only `read_file` to `GEMINI.md` and `references/rule-self-audit.md` (physically blocking unauthorized rule edits).

---

## Recommended Antigravity Automations

Create two scheduled tasks in Antigravity's **Automations** panel (or adapt `templates/weekly-audit-sidecar.example.json`):

1. **Nightly Sleep Consolidation (Daily 23:00)**
   > Activate the `agy-hippocampus` skill: run `memory_tool.py inbox-dump`, consolidate **local private ground truth** (environment/tool quirks, personal preferences, corrections, and project progress — skip generic coding platitudes) by semantic topic into `01-Profile/`, `02-Projects/` (with `summary` & `aliases`), and `03-Decisions/` without modifying `00-Core.md`. Log recurring user habits via `candidate-record`, run `candidate-gc` and `build-radar --top 5`, write `04-Daily/YYYY-MM-DD.md`, then run `inbox-clear`, `commit`, and `pack-backup`.
2. **Weekly Review, Flashback Hygiene & Read-Only Rule Self-Audit (Sunday 23:30)**
   > Activate the `agy-hippocampus` skill: run `memory_tool.py decay` (dry-run only — never auto-archive unconfirmed active projects), `candidate-gc`, `candidate-list --status ready`, and `fb-report --days 7`. Read `references/rule-self-audit.md` and `GEMINI.md` under read-only permission to audit `FLEX` rules against objective evidence (stay silent if none; emit <= 3 prescriptions in the weekly report; never edit rules directly). Finish with `build-radar --top 5`, `core-check`, and `commit`.

---

## Development & Tests

```bash
python -m unittest discover -s tests -v
```

---

## Credits & License

Hook state-machine patterns (read-only SQLite subagent/checkpoint detection, single-shot flashback deduplication, and sharded fail-open runtime) were inspired by [SparkBubble/agy-soul](https://github.com/SparkBubble/agy-soul).

Released under the [MIT License](./LICENSE).
