# Rule Self-Audit & Anti-Rigidity Contract (On-Demand · 0 Persistent Tokens · v4.0)

> **When to read**: Load on demand during weekly review automation, after major model upgrades, or when the user explicitly requests a rule audit. Never inject this full contract into always-on prompts.
>
> **Guiding principle**: *Keep what models can't learn. Guard what you can't afford to break. Strip away rules that make strong models rigid or push solvable work back to the user.*

---

## 1. Purpose & Authority Boundary

Periodically identify rules or skill clauses that needlessly constrain stronger models, induce premature "bounce-back to user" behavior, waste turns, or contradict each other, while strictly protecting safety guardrails and explicit user contracts.

- **Advisory only**: The auditor may diagnose and propose changes, but must **never** autonomously edit, disable, or downgrade any rule or hook.
- **Separated write vs. read-only boundary**: Split weekly maintenance into two independent automations so the auditor never holds write grants:
  1. **Weekly Memory Review (`templates/weekly-memory-review-sidecar.example.json`)**: Holds vault write access (`memory_tool.py`, `02-Projects/`, `04-Daily/`), runs `decay` (dry-run), `candidate-gc`, and `fb-report --days 7`, and writes a concise friction & hygiene summary to `04-Daily/weekly-evidence-YYYY-WXX.md`. It does **not** request access to `GEMINI.md`.
  2. **Weekly Rule Review (`templates/weekly-rule-audit-sidecar.example.json`)**: Strictly **physically read-only** — zero `write_file`, zero `edit_file`, and zero mutating shell commands. It receives `read_file` access **only** to `~/.gemini/config/GEMINI.md`, `references/rule-self-audit.md`, and the vault's `04-Daily/` evidence logs (the past 7–30 days of daily notes and weekly evidence digests), then emits <= 3 evidenced prescriptions in its conversation output for user approval.

---

## 2. Orthogonal Protection Locks (`LOCK` / `CORE` + Legacy `PACT` / `FLEX`)

Classify every rule clause by mutability, completely orthogonal to loading tier (`Tier 0 / 1 / 2`):

| Lock | Scope | Examples | Audit Permission |
| :--- | :--- | :--- | :--- |
| **`LOCK`** | Hard safety boundaries & irreversible-loss protection | Privacy isolation, no hard delete, backup before config edits, formal deliverable protection, no unauthorized rule edits, payment/auth gates | **Audit gaps and conflicts only. Never propose deleting or weakening.** |
| **`CORE`** | Unified goal-accountability & dynamic decision loop (v4.0) | Dynamic 5-check (goal, parallel path switching, fact-vs-intent gate, cost/ROI stop-loss, leftovers & real verification) | May suggest tightening ambiguous wording or removing contradictions with skills. **Never convert back into rigid step-by-step bureaucracy or weaken goal accountability.** |
| **`PACT`** *(optional / legacy)* | Explicit user personal contracts & preferences | Persona tone, directory conventions (`scratch/_disposable/`), collaboration & approval boundaries | May suggest equivalent wording compression. **Never alter intent.** |
| **`FLEX`** *(optional / legacy)* | Temporary workflow crutches for model limits or efficiency | Fixed retry caps ("stop after 2 stalls"), mandatory static pre-checks, verbose skill descriptions, micro-optimizations | **Primary target for delete, relax, or merge proposals.** |

### Three Anti-Accidental-Deletion Invariants
1. **Untagged defaults to protected**: Never infer a missing tag as `FLEX`.
2. **Safety overrides mistagging**: Any clause governing privacy, permissions, irreversible operations, or formal deliverables is treated as `LOCK` even if tagged `FLEX`.
3. **Zero triggers ≠ useless (Fire-Hydrant Rule)**: A rule that never fired in 30 days proves only low sample count, never redundancy. Only the user may downgrade a lock tier.

---

## 3. Trigger Cadence & Audit Scope

- **Cadence**: Run as a dedicated, strictly read-only weekly automation right after weekly memory review writes `04-Daily/weekly-evidence-YYYY-WXX.md` (inspecting the past 7 days of `04-Daily/` notes and weekly evidence digests, looking back up to 30 days when needed), plus on-demand runs after major model upgrades, major rule overhauls, or explicit user requests. Stay silent when no evidenced issue exists.
- **Scope**: Tier 0 always-on rules (`GEMINI.md`), Tier 1 active skill `description` lines (checking for control-flow overreach where a skill tells the main agent to stop/ask), and overlap between text rules and deterministic hooks (e.g., `scratch/_disposable/` sentinel).

---

## 4. Diagnostic Signals & Evidence Bar

| Signal | Valid Verifiable Evidence | Invalid Grounds (Forbidden) |
| :--- | :--- | :--- |
| **Premature bounce-back / rigidity** | A rule or skill clause caused the agent to stop on one failed channel and ask the user for recoverable facts (URLs, paths, logs) instead of switching channels or searching `98-Inbox/` | Agent genuinely lacked user intent or `[LOCK]` permission |
| **Skill control-flow overreach** | A skill manual instructed "stop and ask user" on tool failure, contradicting `[CORE]` parallel path switching | Skill merely documented its own tool prerequisite |
| **Forced detour** | A rule required an extra call/step whose output was unused, and omitting it yields an equivalent result | Task merely felt slow |
| **Rule conflict** | One task hit mutually exclusive clauses, causing backtracking, repeated confirmations, or wrong aborts | Two clauses merely read differently |
| **Duplicate guard** | A deterministic hook's observed behavior covers the same condition including failure/edge branches | A similarly named hook merely exists |
| **Over-constraint** | Similar tasks repeatedly hit friction from a rigid flow where a shorter verified path exists | Model claims "I already know how to do this now" |
| **User correction** | User explicitly flagged a fixed step as redundant or obstructive | User occasionally asked to go faster |

### Minimum Prescription Bar (at least ONE required)
1. **Two independent tasks** exhibited the same attributable failure/friction.
2. **One explicit user correction** clearly linked to a specific clause and behavior.
3. **One reproducible A/B verification** on a real task showing equivalent or better outcome without the constraint.

*Zero hits, model self-assessment, a model version bump alone, or clause length alone never justify a deletion proposal. Model upgrades only trigger re-inspection.*

---

## 5. Cross-Model Blind Review (Optional, Major Upgrades Only)

To break self-review blind spots on major model generations or large cleanups, you may send a **whitelist-abstracted rule skeleton** to an independent second model:

- **Keep**: obligation strength, priority, lock tag (`LOCK`/`CORE`/`PACT`/`FLEX`), trigger conditions, exceptions, reversibility, and rule-to-rule / rule-to-hook dependencies:
  ```yaml
  R01: {lock: FLEX, when: CHANNEL_ERROR, require: STOP_AND_ASK_USER}
  R02: {lock: CORE, when: OBSTACLE, require: SWITCH_PARALLEL_CHANNEL_IF_ROI_POSITIVE}
  H01: {when: CLEAN_STOP_NONEMPTY_DISPOSABLE, action: REMIND_RECYCLE}
  ```
- **Strip completely**: user names, identities, real file paths, repo/project names, raw transcripts, personal memory, credentials, and identifying business facts. If a clause cannot be safely abstracted, keep it local and do not export it.
- **No leading conclusions**: Ask the second model independently for conflicts and minimal counterexamples, then verify every claim against local execution logs.

---

## 6. Prescription Format & Rollback

Emit **at most 3 prescriptions** per cycle, ranked by real impact (0 is a healthy outcome):

> **`<Rule ID & Lock>` | `<Original text>` | `<Log evidence & impact>` | `<Action: Delete / Relax / Merge>` | `<Proposed replacement>` | `<Risk & retained safeguard>`**

Apply changes only after item-by-item user approval. Always create a backup / Git snapshot before editing, verify retained safeguards afterward, and keep rollback trivial.

---

## 7. Explicit Anti-Bureaucracy Non-Goals

To avoid replacing prompt bloat with an audit bureaucracy, intentionally **do NOT build**:
- Rule health composite scores
- Per-rule real-time hit counters
- Fixed weekly cross-model blind audits
- Separate "audit suspicion backlog" databases
- Mandatory weekly optimization quotas (which incentivize fabricated findings)

This audit contract itself is subject to simplification and retirement.
