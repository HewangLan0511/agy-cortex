<p align="center">
  <img src="./assets/hero-banner.svg" alt="Agy Cortex — Local-first AI memory and anti-rigidity governance cortex for Google Antigravity" width="100%" />
</p>

<p align="center">
  <strong>English</strong> · <a href="./README.zh-CN.md">简体中文</a>
</p>

<h1 align="center">Agy Cortex</h1>

<p align="center">
  <em>Keep what models can't learn. Cut rules that make strong models rigid.</em>
</p>

<p align="center">
  Local-first memory and anti-rigidity governance cortex for <strong>Google Antigravity</strong>: zero-blackout cross-session memory (instant <code>98-Inbox</code> search + clean URL/entity retention), exact line-range bookmark recall, a minimal <code>[LOCK] + [CORE]</code> execution baseline, and physically read-only rule audits.
</p>

---

| | |
| :--- | :--- |
| **Native integration** | Google Antigravity (`SessionStart` / `PreInvocation` / `Stop` hooks & Automations) |
| **Storage** | Plain local Markdown + Git (**Obsidian-compatible**, human-editable) |
| **Runtime** | **Python 3.10+ standard library by default** · No daemon · No persistent MCP overhead *(optional local ONNX packages for offline semantic recall)* |
| **Portable materials** | `[LOCK] + [CORE]` anti-rigidity Tier 0 prompt baseline, `rule-self-audit.md`, & Tier 0/1/2 skill-layering templates *(portable to Claude Code, Cursor, Codex)* |

> *Previously `agy-hippocampus` (v1–v2) and `night-index` (v3.0) — renamed to **Agy Cortex (`v4.0.0`)** to reflect its real scope (local memory + anti-rigidity execution governance), with **100% backward compatibility** for existing `~/NightIndex` / `~/AgyMemory` vaults and `$NIGHT_INDEX_*` / `$AGY_*` environment variables.*

---

## What's Fixed in `v4.0.0` (Why Upgrade?)

If you used an earlier version (`agy-hippocampus` or `night-index v3.0`), `v4.0.0` fixes three real-world failure modes discovered in daily production use:

1. **Eliminates the 0–24h Memory Blackout (Immediate Visibility)**  
   Previously, fresh conversations stayed invisible to `search` and `PreInvocation` until nightly consolidation ran, and 2–24h working memory blindly truncated to the last 70 chars — dropping URLs and product entities from earlier in the thread. Now:
   - `Stop` captures clean, query/fragment-stripped public URLs (including `BROWSER_HOST_FACTS` visited origins) alongside denoised turns.
   - `SessionStart` 48h working memory preserves **topic anchor + latest progress + salient entities + clean URLs** (960-char budget).
   - `PreInvocation` Tier 1 now also scans `01-Profile/preferences.md`, and Tier 2 checks **0–7d `98-Inbox/`** directly for fresh entities/URLs.
   - `memory_tool.py search` searches **long-term notes + recent 14d `98-Inbox/` + optional semantic index** together, and prints an explicit `[coverage]` watermark (*"a miss only reflects the searched scope, not proof of absence"*).
2. **Anti-Rigidity Prompt Architecture (`[LOCK]` + `[CORE]` Dynamic 5-Check)**  
   Replaces stacked procedural rules (such as mechanical *"stop after 2 stalls"* caps and overlapping checklists) in `templates/GEMINI.tier0.example.md` with two sharp blocks: immutable **`[LOCK]` hard safety boundaries** + a single **`[CORE]` Goal Accountability · Dynamic 5-Check** (Goal / Parallel Paths & Tools / Verifiable Fact vs. True Intent Gap / Cost vs. ROI / Leftovers & Real Verification).
3. **Stops Skill Manuals from Hijacking Control**  
   Explicitly separates **skill playbooks** (how to run a tool) from **main-agent judgment** (switching channels or searching local logs before asking the user). Updates `references/rule-self-audit.md` with explicit diagnostics for premature bounce-back and skill control-flow overreach.

---

## Why Agy Cortex?

Most coding-agent setups only know how to **add**: every mistake adds another paragraph to global rules, every new project bloats the system prompt, and heavy memory plugins dump thousands of tokens of raw passages into every turn — turning strong models into timid box-checkers that bounce solvable questions back to the user.

**Agy Cortex** is built around three disciplined principles:

1. **Remember private ground truth — immediately, with zero blackouts**  
   Capture what no model can infer from pretraining (machine quirks, proxy/sandbox boundaries, URLs, collaborator workflows, project history). Make fresh sessions immediately searchable before nightly sleep, and let nightly curation focus on distillation and cleanup.
2. **Recall by reference (Bookmarks, Not Wall-of-Text Dumps)**  
   For recent `98-Inbox` clues, offline semantic matches, and explicit `[[wikilink]]` neighbors, Agy Cortex injects **1-line directory bookmarks with exact `#Lstart-Lend` ranges** so the main model decides whether to call `read_file`:
   ```text
   [Agy Cortex · Reference Bookmarks (Titles, Line Ranges & 7d Inbox Cues; miss != absent)]
   - [recent 7d inbox] Recent session #a1b2c3d4 (2026-12-31 11:40) matched 'Figma' — Handed off mockups | URL: https://figma.com/file/demo (98-Inbox/2026-12-31/a1b2c3d4.jsonl#L1)
   - [semantic] Auth Token Lifecycle — clock skew margin (02-Projects/auth.md#L42-L58)
   - [1-hop wikilink] Proxy Retry Pitfall (03-Decisions/README.md#L12-L19)
   ```
   The `Stop` hook settles whether each bookmark was opened: opened cues stay sharp, while cues ignored 3 times in a row cool down automatically for 30 days.
3. **Keep hard boundaries locked, and audit everything else out of the way (`LOCK / CORE / FLEX`)**  
   - **`LOCK`**: Safety boundaries and irreversible-loss protection — never weakened or deleted.
   - **`CORE`**: Unified goal-accountability & dynamic path-switching loop — never degraded into rigid checklists.
   - **`PACT` / `FLEX`** *(optional / legacy)*: Explicit personal contracts (`PACT`) and temporary workflow crutches (`FLEX`, the primary target for evidence-backed retirement under the **Fire-Hydrant Rule: *zero triggers ≠ useless***).

---

## How It Compares

| Dimension | Cloud / Vector-DB MCP Memory | Static Monolithic Rules (`GEMINI.md` / `CLAUDE.md`) | **Agy Cortex (`v4.0`)** |
| :--- | :--- | :--- | :--- |
| **Dependencies & Runtime** | Vector DB + background service + MCP server | None (static text) | **Python stdlib by default**, no daemon, no MCP server required |
| **Always-On Context Cost** | Persistent MCP tool schemas + injected chunks | Grows unbounded over months | **Locked `00-Core.md` (≤ 800 chars)** + deterministic **Top-5 `00-Radar.md`** |
| **0–24h Fresh Visibility** | Depends on indexing latency | Manual edits | **Instant `98-Inbox` search + 7d bookmark cues + clean URL/entity retention** |
| **Semantic Recall Style** | Dumps multi-paragraph chunks into prompt | Manual grep / full-file reads | **1-line `#Lstart-Lend` bookmarks** + 3-layer reversible feedback loop |
| **When Models Upgrade** | Old notes keep piling up | Old crutches cause rigid bounce-backs | **`[LOCK] + [CORE]` minimal baseline + physically read-only rule review** |
| **Data Ownership** | Opaque database / cloud vendor | Single flat file | **100% plain Obsidian Markdown + local Git** |

---

## Architecture Overview

<p align="center">
  <img src="./assets/architecture.svg" alt="Agy Cortex Three-Cadence Architecture" width="100%" />
</p>

### Key Mechanisms Under the Hood

- **Anti-Bloat Dual-Card Surface Memory (`00-Core.md` + `00-Radar.md`)**: `00-Core.md` is locked at ≤ 800 characters and off-limits to automated jobs; `00-Radar.md` is deterministically rebuilt by `memory_tool.py build-radar --top 5`. Projects beyond Top 5 stay shelved in `02-Projects/` and resurface automatically on mention. *(100% backward compatible with legacy `00-Impressions.md`.)*
- **User-Approved Core-Card Growth ("AI Listens, Script Accounts")**: Observed recurring preferences go into `01-Profile/core-candidates.json` (auto-rendered to `core-candidates.md`). Promotion from `observing` to `ready` strictly requires **≥ 2 distinct days AND ≥ 2 distinct sessions**, with 21-day single-hit expiry, 60-day dismissal cooldown, 7-day quiet snooze if ignored, and `core-check` 800-char enforcement.
- **Zero-Blackout Capture & 48h Live Working Memory**: Per-conversation sharded `98-Inbox/YYYY-MM-DD/<convId8>.jsonl` captures denoised turns + clean query-stripped URLs (including `BROWSER_HOST_FACTS`). `SessionStart` injects topic anchors, latest progress, entities, and URLs within 960 chars; `PreInvocation` performs stat-only delta sync with **0 injection / 0 disk writes** during steady-state tool loops (`invocationNum > 0`) to preserve KV cache, and recovers the current window's last 2 user turns after `/compact`.
- **Two-Tier Recall & 3-Layer Reversible Feedback Loop**:
  - **Tier 1 (0ms Direct Match)**: High-precision YAML `aliases` / `keywords`, `03-Decisions/README.md`, and `01-Profile/preferences.md` matching with generic-word guards and per-note `suppress_triggers`.
  - **Tier 2 (Reference Bookmarks Only)**: Immediate 0–7d `98-Inbox` entity/quoted-term cues + optional offline BYOM section-level semantic recall + pure-SQLite (<2ms) explicit `[[wikilink]]` 1-hop neighbors locked to canonical `sec_idx=0`.
  - **3-Layer Correction**: (1) Implicit `Stop`-hook hit/miss settlement (3 consecutive misses → 30-day soft cooldown); (2) Explicit plain-text rules in `01-Profile/flashback-rules.json` (`fb-mute-trigger`, `fb-mute-edge`, `fb-ban-query`, `fb-unmute`); (3) Weekly `fb-report` hygiene audit.
- **Shared-Process Disposable-Artifact Sentinel**: Reuses the existing `Stop` hook process (no extra process spawn) after inbox capture and cursor advance to inspect `<artifactDirectoryPath>/scratch/_disposable/` (never traverses symlinks or Windows NTFS junctions; clears stale signatures when empty). Emits a single reminder on clean stop (`NO_TOOL_CALL`, `not continuationActive`) to move throwaway screenshots/probes to the OS Trash / Recycle Bin. Never auto-deletes; opt out via `AGY_CORTEX_DISPOSABLE_SENTINEL=0`.
- **Separated Write vs. Physically Read-Only Weekly Review**: Weekly memory maintenance writes a compact evidence digest (`04-Daily/weekly-evidence-YYYY-WXX.md`) without accessing `GEMINI.md`; a second, **strictly read-only** automation reads only `GEMINI.md`, `references/rule-self-audit.md`, and `04-Daily/` (zero write or shell grants) to propose ≤ 3 evidenced simplifications.
- **Subagent Isolation, `until` Expiry & Strict Fail-Open**: Read-only SQLite protobuf probe skips background subagents and Swarm workers; notes (`until: YYYY-MM-DD`) and decision bullets (`[until:YYYY-MM-DD]`) retire automatically after their date without deleting files; atomic `os.replace` writes and top-level fail-open guards ensure chats are never blocked.

---

## Quick Start

### 1. Fresh Install (Google Antigravity)

Requires **Python 3.10+** and **Google Antigravity**.

```bash
git clone https://github.com/HewangLan0511/agy-cortex.git
cd agy-cortex

# Pure-copy install into ~/.gemini/config/plugins/agy-cortex
# and seed your Obsidian vault at ~/AgyCortex (non-destructive)
python scripts/install.py
```

Custom vault path (optional):

```bash
# Override via --vault or $AGY_CORTEX_VAULT (legacy $NIGHT_INDEX_VAULT / $AGY_MEMORY_VAULT still work)
python scripts/install.py --vault ~/Documents/AgyCortex
```

Open your vault folder directly in **Obsidian** to browse, edit, and graph-view all memories as plain Markdown.

### 2. Seamless Upgrade from `night-index` or `agy-hippocampus` (Zero Data Loss)

Your existing `~/NightIndex` or `~/AgyMemory` vault and `$NIGHT_INDEX_*` / `$AGY_*` environment variables continue working automatically without moving any files. Pass `--cleanup-legacy` to remove old plugin directories so hooks do not fire twice:

```bash
git clone https://github.com/HewangLan0511/agy-cortex.git
cd agy-cortex
python scripts/install.py --cleanup-legacy
```

Then update your global `~/.gemini/config/GEMINI.md` baseline using `templates/GEMINI.tier0.example.md` (switching to the minimal `[LOCK]` + `[CORE]` Dynamic 5-Check) and reload/reopen Antigravity.

### 3. Optional: Enable Offline Semantic Recall (Bring Your Own ONNX Model)

Core features run on Python's standard library alone — no model binaries are bundled in this repository. To add fuzzy natural-language semantic recall and 1-hop bookmark associations:

1. **Install optional local CPU packages**:
   ```bash
   pip install numpy onnxruntime tokenizers
   ```
2. **Download a lightweight ONNX embedding model** (containing `model.onnx` or `onnx/model_quantized.onnx` + `tokenizer.json`):
   - **English**: `Xenova/bge-small-en-v1.5` (~33 MB quantized)
   - **Chinese**: `Xenova/bge-small-zh-v1.5` (~24 MB quantized)
   - **Multilingual**: `Xenova/multilingual-e5-small` (~118 MB quantized)
3. **Place model files** in `~/.gemini/config/plugins/agy-cortex/models/` **or** set `AGY_CORTEX_EMBED_MODEL_DIR` *(legacy `NIGHT_INDEX_EMBED_MODEL_DIR` / `AGY_EMBED_MODEL_DIR` also work)*.
   - Optional overrides: `AGY_CORTEX_EMBED_QUERY_PREFIX` and `AGY_CORTEX_EMBED_POOLING` (`cls` or `mean`, auto-detected for `bge`/`e5`).
4. **Build the derived index** (stored under `98-Inbox/runtime/semantic_index.sqlite`, excluded from Git & backups, incrementally refreshed by `build-radar`):
   ```bash
   python ~/.gemini/config/plugins/agy-cortex/scripts/memory_tool.py index-build
   python ~/.gemini/config/plugins/agy-cortex/scripts/memory_tool.py index-status
   ```
   If the model folder or packages are absent, Agy Cortex silently falls back to stdlib keyword/alias + live `98-Inbox` mode.

### 4. Uninstall

```bash
python scripts/install.py --uninstall
```

> Uninstalling removes only `~/.gemini/config/plugins/agy-cortex`. Your Obsidian vault is **never deleted**.

---

## Recommended Antigravity Automations (Separated Permissions)

Starter configs are bundled under `templates/` (and copied into your plugin directory on install):

1. **Nightly Memory Curation (Daily 23:00)**
   > Activate the `agy-cortex` skill: run `memory_tool.py inbox-dump`, extract **private local ground truth** (environment/tool quirks, collaborator URLs, personal preferences, corrections, and project progress — skip generic coding advice) into `01-Profile/`, `02-Projects/` (with `summary` & `aliases`), and `03-Decisions/` without touching `00-Core.md`. Log recurring habits via `candidate-record`, run `candidate-gc` and `build-radar --top 5`, write `04-Daily/YYYY-MM-DD.md`, then run `inbox-clear`, `commit`, and `pack-backup`.
2. **Job A · Weekly Memory Review (`templates/weekly-memory-review-sidecar.example.json`, Sunday 23:20)** — *Vault write access only; NO access to `GEMINI.md`.*  
   Runs `decay` (dry-run only — never auto-archives unconfirmed projects), `candidate-gc`, `candidate-list --status ready`, and `fb-report --days 7`; writes a concise weekly evidence digest to `04-Daily/weekly-evidence-YYYY-WXX.md`; finishes with `build-radar --top 5`, `core-check`, and `commit`.
3. **Job B · Weekly Rule Review (`templates/weekly-rule-audit-sidecar.example.json`, Sunday 23:40)** — *Strictly read-only; zero `write_file`, `edit_file`, or shell command grants.*  
   Reads only `~/.gemini/config/GEMINI.md`, `references/rule-self-audit.md`, and `04-Daily/` (past 7–30 days of daily notes and weekly evidence digests). Enforces `LOCK / CORE / PACT / FLEX` locks, anti-rigidity diagnostics, and the Fire-Hydrant Rule; stays silent if no evidenced issue exists, or emits ≤ 3 proposals for item-by-item user approval.

---

## Porting the Design to Claude Code, Cursor, or Codex

Agy Cortex's hooks (`SessionStart`, `PreInvocation`, `Stop`), SQLite subagent/checkpoint probes, and Automation sidecars are **natively built for Google Antigravity**. However, the core architecture and standalone assets can be ported directly to other coding agents:

- **Ready to use as-is on any agent**:
  - The Obsidian dual-card vault layout (`vault-template/`) and `scripts/memory_tool.py` CLI (`init`, unified `search`, `recall`, `build-radar`, `candidate-*`, `fb-*`, `decay`, `commit`, `pack-backup`)
  - `templates/GEMINI.tier0.example.md` — minimal `[LOCK]` + `[CORE]` Dynamic 5-Check baseline (drop straight into `CLAUDE.md`, `.cursor/rules`, or `AGENTS.md`)
  - `references/rule-self-audit.md` — complete anti-rigidity rule-review specification
  - `templates/skills-index.example.md` — Tier 2 cold-shelf skill catalog pattern
- **Requires host-specific hook adaptation**:
  - Translating `scripts/session_start.py`, `scripts/pre_invocation.py`, and `scripts/stop_capture.py` to your target harness's hook stdin/stdout schema and transcript format.

---

## Vault Layout & CLI Reference

<details>
<summary><strong>Vault directory layout</strong> (click to expand)</summary>

```text
~/AgyCortex/ (or $AGY_CORTEX_VAULT / legacy ~/NightIndex or ~/AgyMemory)
├── 00-Core.md                         # Locked core card (<= 800 chars, user-approved only)
├── 00-Radar.md                        # Auto-generated Top-5 active project radar
├── 01-Profile/
│   ├── preferences.md                 # Detailed environment & collaborator endpoints (pinned, Tier-1 scanned)
│   ├── core-candidates.json           # Source of truth for core-card growth accounting
│   ├── core-candidates.md             # Auto-rendered human-readable observation pool
│   └── flashback-rules.json           # Plain-text, reversible recall correction rules
├── 02-Projects/                       # Active project notes (with summary & colloquial aliases)
├── 03-Decisions/
│   └── README.md                      # Cross-project architectural decisions & pitfalls (pinned)
├── 04-Daily/                          # Nightly logs & weekly-evidence-YYYY-WXX.md digests
├── 98-Inbox/                          # Sharded Stop-hook captures (with clean URLs) + runtime shards
│   ├── YYYY-MM-DD/<convId8>.jsonl
│   ├── runtime/<convId>.json
│   └── processed/
└── 99-Archive/                        # Confirmed cold memories (searchable & auto-revivable)
```

</details>

<details>
<summary><strong>CLI commands (<code>scripts/memory_tool.py</code>)</strong> (click to expand)</summary>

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
python scripts/memory_tool.py search "keyword or phrase"    # Unified search: notes + 14d 98-Inbox + semantic (--no-inbox / --inbox-days N / --lexical)
python scripts/memory_tool.py recall "fuzzy clue"           # Semantic recall + 1-hop associations
python scripts/memory_tool.py index-build [--force]         # Build/refresh optional local ONNX semantic index
python scripts/memory_tool.py index-status                  # Check optional model & index cache status
python scripts/memory_tool.py fb-mute-trigger <rel> <word>  # Suppress a noisy trigger for one note
python scripts/memory_tool.py fb-mute-edge <src> <dst>      # Mute a 1-hop wikilink edge without editing MD
python scripts/memory_tool.py fb-ban-query <rel> "<phrase>" # Add a semantic negative anchor for a note
python scripts/memory_tool.py fb-rules                      # List explicit recall correction rules
python scripts/memory_tool.py fb-unmute <rule_id>           # Undo any correction rule by ID
python scripts/memory_tool.py fb-report --days 7            # Weekly recall hygiene report
python scripts/memory_tool.py fb-reset-stats                # Reset implicit cooldown stats
python scripts/memory_tool.py rank                          # Show effective heat table
python scripts/memory_tool.py touch "99-Archive/foo.md"     # Refresh recency (2x auto-revives)
python scripts/memory_tool.py decay                         # Dry-run half-life decay check
python scripts/memory_tool.py inbox-dump                    # View pending flat/sharded 98-Inbox
python scripts/memory_tool.py inbox-clear                   # Move processed inbox to processed/
python scripts/memory_tool.py commit "memo: sync"           # Commit local Git snapshot
python scripts/memory_tool.py pack-backup                   # Create zip backup (+ GEMINI.md)
```

</details>

---

## Development & Tests

```bash
python -m unittest discover -s tests -v
```

---

## Credits & License

Hook state-machine patterns (read-only SQLite subagent/checkpoint detection, single-shot recall deduplication, and sharded fail-open runtime) were inspired by [SparkBubble/agy-soul](https://github.com/SparkBubble/agy-soul).

Released under the [MIT License](./LICENSE).
