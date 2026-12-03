# AI Agent Working Guide (`ai-live`)

This project uses **GitHub Spec Kit** (spec-driven execution) to keep changes predictable and scoped.

## 1. Spec-Driven Blueprint (Spec Kit)
- Configuration & templates live in `.specify/` (Constitution: `.specify/memory/constitution.md`) and Antigravity skills live in `.agents/skills/speckit-*/SKILL.md`.
- For every new feature or non-trivial refactor, follow the Spec Kit pipeline rather than editing code ad-hoc:
  1. `/speckit-specify` — define user stories and acceptance criteria (`spec.md`).
  2. `/speckit-plan` — design module changes respecting `.specify/memory/constitution.md` (`plan.md`).
  3. `/speckit-tasks` — break down into an ordered, file-scoped checklist (`tasks.md`).
  4. `/speckit-implement` — execute tasks strictly in scope and run verification gates.

## 2. Repository Conventions
- Keep `BaseGame` (`src/game.py`) decoupled from `poke_env` (`src/showdown_game.py`).
- Run tests with `.venv\Scripts\python tests\test_core.py` (and `tests\test_showdown_e2e.py` when Showdown server is running on port 8000).
