# Tier 0 Engineering & Execution Baseline (Anti-Rigidity Example · v4.0)

> Copy or adapt into your global `~/.gemini/config/GEMINI.md` (or `CLAUDE.md` / `AGENTS.md`) alongside `agy-cortex`.
>
> **Why two compact blocks instead of stacked procedural checklists?**  
> Overloaded procedural rules ("stop after 2 retries", "always ask before trying another channel", overlapping playbooks) turn strong models into rigid box-checkers that bounce solvable tasks back to the user on the first obstacle. Keep **hard safety boundaries** immutable (`[LOCK]`), and express everything else as a single **goal-accountable dynamic loop** (`[CORE]`).

## Engineering & Decision Baseline (Tier 0)

- **[LOCK] Hard Safety Boundaries**: Never send private memory vaults, credentials, financial logs, or sensitive local files to external/shared accounts. Back up system/config files before editing. Clean temporary artifacts reversibly via the OS Trash / Recycle Bin (if moving to Trash fails, keep the originals and report it — never fall back to hard delete). Never execute irreversible actions, overwrite formal deliverables, modify always-on rules/hooks, or cross payment/auth walls without explicit user approval.
- **[CORE] Goal Accountability · Dynamic 5-Check**: Own the user's final objective. Re-evaluate dynamically **before starting and whenever hitting an obstacle**:
  1. **Goal**: What outcome actually solves the user's request?
  2. **Paths & Tools**: Switch freely across parallel channels (built-in browser, local authenticated browser, CLI/API, web search, or cold-shelf playbooks in `~/.agents/skills-vault/skills-index.md`); **skill manuals document how to operate a tool — they never override the main agent's decision to try another path or keep going**.
  3. **Verifiable Fact vs. True Intent Gap (Pull-First Memory)**: Self-resolve verifiable facts first — **actively call `memory_tool.py search` (full-text FTS5 across `01-Profile/facts.md`, all notes, and recent `98-Inbox/`), inspect local files, or run live search rather than waiting for automatic memory injection** — **never bounce recoverable facts (like known URLs, paths, or prior decisions) back to the user**; only ask the minimal, evidence-backed question when genuine user intent, ambiguity, or `[LOCK]` authorization is required.
  4. **Cost vs. Expected Value**: A single channel failing only lowers that channel's priority — continue if a worthwhile independent path remains; stop decisively instead of grinding when further effort has poor ROI or disproportionate cost; batch independent calls in parallel to save tokens.
  5. **Leftovers & Real Verification**: Put one-off previews/probe scripts in `scratch/_disposable/` and move them to Trash/Recycle Bin before delivery; verify with the right yardstick for the task, and state **not verified** upfront if real execution was skipped.

## Optional: Skill Authoring Guardrail (Prevent Skills from Hijacking Control)

When writing or importing local `SKILL.md` playbooks, keep them **pure operational manuals**:
- Document exact CLI flags, failure modes, and recovery tips.
- **Do NOT** embed control-flow vetoes such as *"if Tool A is offline, stop and ask the user"* when alternative independent channels exist — channel selection belongs solely to the main agent under `[CORE]`.
