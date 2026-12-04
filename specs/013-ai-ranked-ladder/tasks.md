# Tasks: AI Ranked Ladder Mode & Clean Showdown Stage

**Input**: Design documents from `specs/013-ai-ranked-ladder/`
**Prerequisites**: [spec.md](file:///c:/UIT/Lab/game/ai-live/specs/013-ai-ranked-ladder/spec.md), [plan.md](file:///c:/UIT/Lab/game/ai-live/specs/013-ai-ranked-ladder/plan.md)

## Phase 1: Config & BaseGame Hooks
- [x] T001 Add ranked ladder configuration fields (`showdown_password`, `showdown_team_path`, `showdown_turn_timeout_sec`, `showdown_ladder_cooldown_sec`, `showdown_max_battles`) in `src/config.py` and document in `.env.example`
- [x] T002 Add `is_session_complete()` and `session_error()` hooks to `BaseGame` in `src/game.py`

## Phase 2: Showdown Ladder, Custom Team & Timer Safety
- [x] T003 Add server resolution, team validation/loading, and Team Preview helpers in `src/showdown_game.py`
- [x] T004 Update `_LLMBridgePlayer` in `src/showdown_game.py` for `teampreview()`, Turn Timer `asyncio.wait_for` fallback, and fatal `|nametaken|` / `|popup|` interception
- [x] T005 Update `ShowdownGame` in `src/showdown_game.py` for `opponent="ladder"`, cooldown, `max_battles`, stale-token `observe()`/`step()`, chat filtering in `get_battle_protocol()`, and `/cancelsearch` in `close()`

## Phase 3: Main Loop, CLI & Clean Web Studio Stage
- [x] T006 Update `src/main.py` (`_build_game`, remove `set_battle_transition` result overlay trigger in `_finish_battle_and_reset`, handle `game.is_session_complete()`, add CLI flags)
- [x] T007 Remove `#battle-result-overlay` CSS/HTML/JS from `src/preview_ui/showdown_stage.html` without adding any ELO HUD widgets

## Phase 4: Tests & Verification Gates
- [x] T008 Add `tests/test_ranked_ladder.py` covering US1–US4 and edge cases, and update `tests/test_preview_broadcast.py` and `tests/test_core.py`
- [x] T009 Run `.venv\Scripts\python -m compileall -q src colab_ai_server.py tests`
- [x] T010 Run `.venv\Scripts\python tests\test_core.py`
- [x] T011 Run `.venv\Scripts\python tests\test_preview_broadcast.py`
- [x] T012 Run `.venv\Scripts\python tests\test_ranked_ladder.py`
