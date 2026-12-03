# Tasks: `010-compact-memory-team-status`

- [x] T001 Create Spec Kit blueprint (`spec.md`, `plan.md`, `tasks.md`) under `specs/010-compact-memory-team-status/`
- [x] T002 Drop `current_subgoal` from prompt & compact `session_turns` in `src/agent.py`; update HUD notes fallback in `src/main.py`
- [x] T003 Compact `scout_line()` in `src/battle_scouting.py` (1-line `[NGẤT]`, deduplicate active foe, 5 predicted moves for bench)
- [x] T004 Upgrade own-team reserve status (`Dự bị đội ta (còn X/Y sống):` with Status/Item/Ability & fainted list) in `src/showdown_game.py`
- [x] T005 Update `README.md` and `docs/architecture/` (`workflows.md`, `agent-and-memory.md`, `game-environments.md`, `data-models.md`) and regenerate `docs/architecture_map.html`
- [x] T006 Create `tests/test_compact_memory_team_status.py` and run full verification gates (`compileall`, all 10 unit test suites, and Showdown E2E)
