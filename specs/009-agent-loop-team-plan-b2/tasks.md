# Tasks: `009-agent-loop-team-plan-b2`

- [x] T001 Create Spec Kit blueprint (`spec.md`, `plan.md`, `tasks.md`) under `specs/009-agent-loop-team-plan-b2/`
- [x] T002 Add `BaseGame.set_tactical_context()` in `src/game.py`
- [x] T003 Add Option B2 2-ply lookahead & `win_con`/`sack` protection in `src/tactical_engine.py`
- [x] T004 Implement event-triggered Re-plan detection (3 triggers) & `set_tactical_context()` in `src/showdown_game.py`
- [x] T005 Add `AgentMemory.team_plan`, locking/re-plan logic & `session_turns[-2:]` in `src/agent.py`
- [x] T006 Wire `needs_replan`, `replan_reason`, and `set_tactical_context` in `src/trace.py`, `src/main.py`, and `scripts/eval_battles.py`
- [x] T007 Update `README.md` and `docs/architecture/` (`workflows.md`, `agent-and-memory.md`, `game-environments.md`, `data-models.md`) and regenerate `docs/architecture_map.html`
- [x] T008 Create `tests/test_agent_loop_b2.py` and run full verification gates (`compileall`, all 9 unit test suites, and Showdown E2E if port 8000 is open)
