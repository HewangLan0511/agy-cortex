<p align="center">
  <img src="./assets/hero-banner.svg" alt="Night Index — Local-first memory and read-only rule review for Google Antigravity" width="100%" />
</p>

<p align="center">
  <strong>English</strong> · <a href="./README.zh-CN.md">简体中文</a>
</p>

<h1 align="center">Night Index</h1>

<p align="center">
  <em>Keep what models can't learn. Rethink what they no longer need.</em>
</p>

<p align="center">
  Local-first memory for <strong>Google Antigravity</strong> that carries project context across sessions, recalls notes by exact line-range bookmarks, and runs physically read-only reviews to retire outdated workflow rules.
</p>

---

| | |
| :--- | :--- |
| **Native integration** | Google Antigravity (`SessionStart` / `PreInvocation` / `Stop` hooks & Automations) |
| **Storage** | Plain local Markdown + Git (**Obsidian-compatible**, human-editable) |
| **Runtime** | **Python 3.10+ standard library by default** · No daemon · No persistent MCP overhead *(optional local ONNX packages for offline semantic recall)* |
| **Portable materials** | `LOCK / PACT / FLEX` rule-review spec & Tier 0/1/2 skill-layering templates *(portable to Claude Code, Cursor, Codex)* |

> *Previously `agy-hippocampus` — renamed to **Night Index** in `v3.0.0` with full backward compatibility for existing `~/AgyMemory` vaults and `$AGY_MEMORY_VAULT` / `$AGY_*` environment variables.*

---

## Why Night Index?

Most coding-agent setups only know how to **add**: every mistake adds another paragraph to your global rules, every new project bloats your system prompt, and heavy memory layers dump thousands of tokens of raw passages into every turn. Three model upgrades later, you are still paying token and latency taxes for workarounds stronger models no longer need.

**Night Index** is built around three simple ideas:

1. **Remember selectively (Private Ground Truth First)**  
   Keep what no model can infer from pretraining: local machine quirks, proxy/sandbox boundaries, project history, and explicit user corrections. Skip generic coding advice that next-generation models already internalize.
2. **Recall by reference (Bookmarks, Not Wall-of-Text Dumps)**  
   A model doesn't need 2,000 words of history to decide whether a note matters. For semantic matches and `[[wikilink]]` neighbors, Night Index injects a **1-line directory bookmark with exact `#Lstart-Lend` line ranges** — letting the main model decide whether to call `read_file` or ignore it:
   ```text
   [Night Index · Reference Bookmarks (Titles & Line Ranges Only — Ignore If Irrelevant)]
   - [semantic] Auth Token Lifecycle — clock skew margin (02-Projects/auth.md#L42-L58)
   - [1-hop wikilink] Proxy Retry Pitfall (03-Decisions/README.md#L12-L19)
   ```
   The `Stop` hook tracks whether each bookmark was actually opened: opened cues stay sharp, while cues ignored 3 times in a row cool down automatically for 30 days.
3. **Review old rules without weakening safety (`LOCK / PACT / FLEX`)**  
   Every global rule carries an orthogonal mutability lock:
   - **`LOCK`**: Safety boundaries and irreversible-loss protection — never weakened or deleted.
   - **`PACT`**: Explicit user preferences and workflow contracts — intent never altered.
   - **`FLEX`**: Temporary workflow crutches — the **only** tier eligible for retirement proposals, backed by objective evidence from execution logs and a strict **Fire-Hydrant Rule (*zero triggers ≠ useless*)**.

---

## How It Compares

| Dimension | Cloud / Vector-DB MCP Memory | Static Monolithic Rules (`GEMINI.md` / `CLAUDE.md`) | **Night Index (`v3.0`)** |
| :--- | :--- | :--- | :--- |
| **Dependencies & Runtime** | Vector DB + background service + MCP server | None (static text) | **Python stdlib by default**, no daemon, no MCP server required |
| **Always-On Context Cost** | Persistent MCP tool schemas + injected chunks | Grows unbounded over months | **Locked `00-Core.md` (≤ 800 chars)** + deterministic **Top-5 `00-Radar.md`** |
| **Semantic Recall Style** | Dumps multi-paragraph chunks into prompt | Manual grep / full-file reads | **1-line `#Lstart-Lend` bookmarks** + 3-layer reversible feedback loop |
| **Cross-Window Continuity** | Depends on remote sync / polling | None | **48h progressive working memory** + stat-gated live delta sync + `/compact` self-heal |
| **When Models Upgrade** | Old notes keep piling up | Old workarounds silently slow down stronger models | **Separated, physically read-only rule review** flags obsolete `FLEX` rules on evidence |
| **Data Ownership** | Opaque database / cloud vendor | Single flat file | **100% plain Obsidian Markdown + local Git** |

---

## Architecture Overview

<p align="center">
  <img src="./assets/architecture.svg" alt="Night Index Three-Cadence Architecture" width="100%" />
</p>

### Key Mechanisms Under the Hood

- **Anti-Bloat Dual-Card Surface Memory (`00-Core.md` + `00-Radar.md`)**: `00-Core.md` is locked at ≤ 800 characters and off-limits to automated jobs; `00-Radar.md` is deterministically rebuilt by `memory_tool.py build-radar --top 5`. Projects beyond Top 5 stay shelved in `02-Projects/` and resurface automatically on mention. *(100% backward compatible with legacy `00-Impressions.md`.)*
- **User-Approved Core-Card Growth ("AI Listens, Script Accounts")**: Observed recurring preferences go into `01-Profile/core-candidates.json` (auto-rendered to `core-candidates.md`). Promotion from `observing` to `ready` strictly requires **≥ 2 distinct days AND ≥ 2 distinct sessions**, with 21-day single-hit expiry, 60-day dismissal cooldown, 7-day quiet snooze if ignored, and `core-check` 800-char enforcement.
- **Forward Session Capture & 48h Live Working Memory**: Per-conversation sharded `98-Inbox/YYYY-MM-DD/<convId8>.jsonl` eliminates multi-window write races. `SessionStart` injects progressive-resolution cross-window activity (`<2h` detailed, `2–24h` compact, `24–48h` fallback within 700 chars); `PreInvocation` performs stat-only delta sync with **0 injection / 0 disk writes** during steady-state tool loops (`invocationNum > 0`) to preserve KV cache, and recovers the current window's last 2 user turns after `/compact`.
- **Two-Tier Recall & 3-Layer Reversible Feedback Loop**:
  - **Tier 1 (0ms Direct Match)**: High-precision YAML `aliases` / `keywords` & decision-bullet matching with generic-word guards and per-note `suppress_triggers`.
  - **Tier 2 (Reference Bookmarks Only)**: Optional offline BYOM section-level semantic recall (chitchat-filtered, calibrated cosine/margin/lift gates) + pure-SQLite (<2ms) explicit `[[wikilink]]` 1-hop neighbors locked to canonical `sec_idx=0`.
  - **3-Layer Correction**: (1) Implicit `Stop`-hook hit/miss settlement (3 consecutive misses → 30-day soft cooldown); (2) Explicit plain-text rules in `01-Profile/flashback-rules.json` (`fb-mute-trigger`, `fb-mute-edge`, `fb-ban-query`, `fb-unmute`); (3) Weekly `fb-report` hygiene audit.
- **Shared-Process Disposable-Artifact Sentinel**: Reuses the existing `Stop` hook process (no extra process spawn) after inbox capture and cursor advance to inspect `<artifactDirectoryPath>/scratch/_disposable/` (never traverses symlinks or Windows NTFS junctions; clears stale signatures when empty). Emits a single reminder on clean stop (`NO_TOOL_CALL`, `not continuationActive`) to move throwaway screenshots/probes to the OS Trash / Recycle Bin. Never auto-deletes; opt out via `NIGHT_INDEX_DISPOSABLE_SENTINEL=0`.
- **Separated Write vs. Physically Read-Only Weekly Review**: Weekly memory maintenance writes a compact evidence digest (`04-Daily/weekly-evidence-YYYY-WXX.md`) without accessing `GEMINI.md`; a second, **strictly read-only** automation reads only `GEMINI.md`, `references/rule-self-audit.md`, and `04-Daily/` (zero write or shell grants) to propose ≤ 3 evidenced `FLEX` simplifications.
- **Subagent Isolation, `until` Expiry & Strict Fail-Open**: Read-only SQLite protobuf probe skips background subagents and Swarm workers; notes (`until: YYYY-MM-DD`) and decision bullets (`[until:YYYY-MM-DD]`) retire automatically after their date without deleting files; atomic `os.replace` writes and top-level fail-open guards ensure chats are never blocked.

---

## Quick Start

### 1. Install (Google Antigravity)

Requires **Python 3.10+** and **Google Antigravity**.

```bash
git clone https://github.com/HewangLan0511/night-index.git
cd night-index

# Pure-copy install into ~/.gemini/config/plugins/night-index
# and seed your Obsidian vault at ~/NightIndex (non-destructive)
python scripts/install.py
```

Custom vault path (optional):

```bash
# Override via --vault or $NIGHT_INDEX_VAULT (legacy $AGY_MEMORY_VAULT is still honored)
python scripts/install.py --vault ~/Documents/NightIndex
```

Open `~/NightIndex` directly in **Obsidian** to browse, edit, and graph-view all memories as plain Markdown.

#### Migrating from `agy-hippocampus` (v2.x)?

Your existing `~/AgyMemory` vault and `$AGY_MEMORY_VAULT` / `$AGY_*` variables continue working automatically without moving any files. To switch plugin directories cleanly and avoid duplicate hooks:

```bash
python scripts/install.py --cleanup-legacy
```

### 2. Optional: Enable Offline Semantic Recall (Bring Your Own ONNX Model)

Core features run on Python's standard library alone — no model binaries are bundled in this repository. To add fuzzy natural-language semantic recall and 1-hop bookmark associations:

1. **Install optional local CPU packages**:
   ```bash
   pip install numpy onnxruntime tokenizers
   ```
2. **Download a lightweight ONNX embedding model** (containing `model.onnx` or `onnx/model_quantized.onnx` + `tokenizer.json`):
   - **English**: `Xenova/bge-small-en-v1.5` (~33 MB quantized)
   - **Chinese**: `Xenova/bge-small-zh-v1.5` (~24 MB quantized)
   - **Multilingual**: `Xenova/multilingual-e5-small` (~118 MB quantized)
3. **Place model files** in `~/.gemini/config/plugins/night-index/models/` **or** set `NIGHT_INDEX_EMBED_MODEL_DIR` *(legacy `AGY_EMBED_MODEL_DIR` also works)*.
   - Optional overrides: `NIGHT_INDEX_EMBED_QUERY_PREFIX` and `NIGHT_INDEX_EMBED_POOLING` (`cls` or `mean`, auto-detected for `bge`/`e5`).
4. **Build the derived index** (stored under `98-Inbox/runtime/semantic_index.sqlite`, excluded from Git & backups, incrementally refreshed by `build-radar`):
   ```bash
   python ~/.gemini/config/plugins/night-index/scripts/memory_tool.py index-build
   python ~/.gemini/config/plugins/night-index/scripts/memory_tool.py index-status
   ```
   If the model folder or packages are absent, Night Index silently falls back to stdlib keyword/alias mode.

### 3. Uninstall

```bash
python scripts/install.py --uninstall
```

> Uninstalling removes only `~/.gemini/config/plugins/night-index`. Your Obsidian vault is **never deleted**.

---

## Recommended Antigravity Automations (Separated Permissions)

Starter configs are bundled under `templates/` (and copied into your plugin directory on install):

1. **Nightly Memory Curation (Daily 23:00)**
   > Activate the `night-index` skill: run `memory_tool.py inbox-dump`, extract **private local ground truth** (environment/tool quirks, personal preferences, corrections, and project progress — skip generic coding advice) into `01-Profile/`, `02-Projects/` (with `summary` & `aliases`), and `03-Decisions/` without touching `00-Core.md`. Log recurring habits via `candidate-record`, run `candidate-gc` and `build-radar --top 5`, write `04-Daily/YYYY-MM-DD.md`, then run `inbox-clear`, `commit`, and `pack-backup`.
2. **Job A · Weekly Memory Review (`templates/weekly-memory-review-sidecar.example.json`, Sunday 23:20)** — *Vault write access only; NO access to `GEMINI.md`.*  
   Runs `decay` (dry-run only — never auto-archives unconfirmed projects), `candidate-gc`, `candidate-list --status ready`, and `fb-report --days 7`; writes a concise weekly evidence digest to `04-Daily/weekly-evidence-YYYY-WXX.md`; finishes with `build-radar --top 5`, `core-check`, and `commit`.
3. **Job B · Weekly Rule Review (`templates/weekly-rule-audit-sidecar.example.json`, Sunday 23:40)** — *Strictly read-only; zero `write_file`, `edit_file`, or shell command grants.*  
   Reads only `~/.gemini/config/GEMINI.md`, `references/rule-self-audit.md`, and `04-Daily/` (past 7–30 days of daily notes and weekly evidence digests). Enforces `LOCK / PACT / FLEX` locks and the Fire-Hydrant Rule; stays silent if no evidenced issue exists, or emits ≤ 3 proposals for item-by-item user approval.

---

## Porting the Design to Claude Code, Cursor, or Codex

Night Index's hooks (`SessionStart`, `PreInvocation`, `Stop`), SQLite subagent/checkpoint probes, and Automation sidecars are **natively built for Google Antigravity**. However, the core architecture and standalone assets can be ported directly to other coding agents:

- **Ready to use as-is on any agent**:
  - The Obsidian dual-card vault layout (`vault-template/`) and `scripts/memory_tool.py` CLI (`init`, `search`, `recall`, `build-radar`, `candidate-*`, `fb-*`, `decay`, `commit`, `pack-backup`)
  - `references/rule-self-audit.md` — the complete `LOCK / PACT / FLEX` rule-review specification (works identically on `CLAUDE.md`, `.cursor/rules`, or `AGENTS.md`)
  - `templates/GEMINI.tier0.example.md` — Tier 0 baseline rule template with protection locks
  - `templates/skills-index.example.md` — Tier 2 cold-shelf skill catalog pattern
- **Requires host-specific hook adaptation**:
  - Translating `scripts/session_start.py`, `scripts/pre_invocation.py`, and `scripts/stop_capture.py` to your target harness's hook stdin/stdout schema and transcript format.

---

## Vault Layout & CLI Reference

<details>
<summary><strong>Vault directory layout</strong> (click to expand)</summary>

```text
~/NightIndex/ (or $NIGHT_INDEX_VAULT / legacy $AGY_MEMORY_VAULT)
├── 00-Core.md                         # Locked core card (<= 800 chars, user-approved only)
├── 00-Radar.md                        # Auto-generated Top-5 active project radar
├── 01-Profile/
│   ├── preferences.md                 # Detailed environment & coding habits (pinned)
│   ├── core-candidates.json           # Source of truth for core-card growth accounting
│   ├── core-candidates.md             # Auto-rendered human-readable observation pool
│   └── flashback-rules.json           # Plain-text, reversible recall correction rules
├── 02-Projects/                       # Active project notes (with summary & colloquial aliases)
├── 03-Decisions/
│   └── README.md                      # Cross-project architectural decisions & pitfalls (pinned)
├── 04-Daily/                          # Nightly logs & weekly-evidence-YYYY-WXX.md digests
├── 98-Inbox/                          # Sharded Stop-hook captures + per-conv runtime shards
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
python scripts/memory_tool.py search "keyword or phrase"    # Hybrid keyword + optional semantic search (--lexical for keyword-only)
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
