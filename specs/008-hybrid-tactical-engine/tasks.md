# Tasks: `008-hybrid-tactical-engine`

- [x] T001 Create Spec Kit blueprint (`spec.md`, `plan.md`, `tasks.md`) under `specs/008-hybrid-tactical-engine/`
- [x] T002 Expand deterministic Status & Ability flag immunities in `src/pokedex_knowledge.py`
- [x] T003 Create Layer 1 Deterministic Tactical Engine in `src/tactical_engine.py` (Damage Estimator, Threat Estimator, Mega/Z-Move/Tera helpers, Field No-op Guard, Anti-Switch-Loop, Soft Action Masking, Adaptive Thinking trigger)
- [x] T004 Integrate Mega/Z-Move/Tera label mapping and `analyze_battle_tactics()` into `src/showdown_game.py`
- [x] T005 Add `adaptive_thinking` / `always_thinking` config, curated playbook prompt & `_is_garbage_lesson` in `src/config.py` and `src/agent.py`
- [x] T006 Wire `enable_thinking`, `used_thinking`, and `think_reason` through `src/trace.py`, `src/main.py`, and `scripts/eval_battles.py`
- [x] T007 Upgrade `colab_ai_server.py` and `colab_ai_server.ipynb` defaults to `Qwen/Qwen3.5-9B` FP8 (with T4 4B fallback)
- [x] T008 Create `tests/test_tactical_engine.py` and run full verification gates (`compileall`, all unit test suites, notebook syntax check, and E2E if Showdown is live)
