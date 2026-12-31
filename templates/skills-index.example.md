# Tier 2 Cold-Shelf Skill Catalog (Example)

> Store this file outside Antigravity's auto-scanned skill roots (e.g., `~/.agents/skills-vault/skills-index.md`) so shelved skills incur **0 persistent prompt tokens**.
>
> **Hybrid Layering Philosophy (Tier 0 / Tier 1 / Tier 2)**:
> - **Tier 0 (Always-on Rules)**: Keep hard safety boundaries (`[LOCK]`) and a single goal-accountable dynamic 5-check (`[CORE]`, ~150–220 words) in `GEMINI.md` so core discipline never depends on skill triggering.
> - **Tier 1 (Active `<skills>`, ~5–8 entries)**: Keep only skills with **high miss-cost or high autonomous-discovery need** (tools the agent must proactively recall even when the user never mentions the tool name), with compact 25–45 char descriptions. Keep every `SKILL.md` a **pure operational manual** — never embed control-flow vetoes that tell the main agent to stop instead of trying another path. *Note: if an external CLI hard-binds a skill's original directory, keep it in place and compress its `description` instead of moving it.*
> - **Tier 2 (Cold Shelf, this catalog)**: Move heavy, low-frequency, or redundant playbooks here. Keep only a 1-line summary and absolute path — never duplicate detailed rules from `SKILL.md` (single source of truth).

| Skill | When to load (scope & boundary) | `SKILL.md` path | Original location (for 1-step restore) |
| :--- | :--- | :--- | :--- |
| `deep-engineering-playbook` | Multi-module refactors, complex cross-agent escalations, or full verification matrices beyond Tier 0 baseline | `~/.agents/skills-vault/deep-engineering-playbook/SKILL.md` | `~/.agents/skills/deep-engineering-playbook` |
| `heavy-slide-deck-pipeline` | Full branded PPTX authoring or narrated slide-video pipelines (prefer lightweight scripts for quick study decks) | `~/.agents/skills-vault/heavy-slide-deck-pipeline/SKILL.md` | `~/.agents/skills/heavy-slide-deck-pipeline` |
| `media-workflow-template` | Low-frequency image/video prompt and upload workflows | `~/.agents/skills-vault/media-workflow-template/SKILL.md` | `~/.gemini/config/skills/media-workflow-template` |
