# Tasks: `011-structured-long-term-memory`

- [x] T001 Create Spec Kit blueprint (`spec.md`, `plan.md`, `tasks.md`) under `specs/011-structured-long-term-memory/`
- [x] T002 Add `tag` column migration, tag-prioritized retrieval, and `team_profiles` table/methods in `src/knowledge.py`
- [x] T003 Add `classify_own_team_roles()`, `classify_opponent_archetype()`, and `detect_situation_tags()` in `src/tactical_engine.py`
- [x] T004 Add `BaseGame.battle_telemetry()` in `src/game.py` and track opponent telemetry + role injection in `src/showdown_game.py`
- [x] T005 Add `_contains_pokemon_species()`, `team_plan_history`, tagged Plan-Outcome Reflection, and `team_profiles` wiring in `src/agent.py`, `src/main.py`, and `scripts/eval_battles.py`
- [x] T006 Update `README.md` and `docs/architecture/` (`workflows.md`, `agent-and-memory.md`, `game-environments.md`, `data-models.md`) and regenerate `docs/architecture_map.html`
- [x] T007 Create `tests/test_long_term_memory.py` and run full verification gates (`compileall`, all 11 unit test suites, and Showdown E2E)
