# Tasks: Self-Tuning Tactical Weights (Aria Evolution)

**Input**: Design documents from `specs/014-self-tuning-tactical-weights/`
**Prerequisites**: [spec.md](file:///c:/UIT/Lab/game/ai-live/specs/014-self-tuning-tactical-weights/spec.md), [plan.md](file:///c:/UIT/Lab/game/ai-live/specs/014-self-tuning-tactical-weights/plan.md)

## Phase 1: Core Weight Store & Tuner

- [x] T001 Create `src/tactical_weights.py` with `DEFAULT_WEIGHTS`, `WEIGHT_BOUNDS`, `TacticalWeightStore` (thread-safe load/save, bounded episodic reward update, rolling win-rate checkpoint & automatic rollback, and `tune_from_trace_file()`).
- [x] T002 Add `tactical_weights_path` and `enable_weight_tuning` to `src/config.py` and `.env.example`.

## Phase 2: Layer-1 & Adapter Integration

- [x] T003 Update `src/tactical_engine.py` (`TacticalReport.action_signals` and `analyze_battle_tactics(..., weights=...)`) to use tunable weights while preserving exact default behavior when `weights=None`.
- [x] T004 Update `src/showdown_game.py` to accept `weights_getter`, pass weights into `analyze_battle_tactics`, accumulate chosen action signals per battle, and return `tactical_signals` + `hp_margin` in `battle_telemetry()`.

## Phase 3: Live Loop & Offline Batch CLI

- [x] T005 Wire `TacticalWeightStore` into `src/main.py` (startup log, `weights_getter`, post-battle `record_battle_outcome`, and preview state `evolution_gen` / `evolution_win_rate`).
- [x] T006 Wire `--tune-weights`, `--weights-path`, and `--tune-from-trace` into `scripts/eval_battles.py`.

## Phase 4: Verification

- [x] T007 Create `tests/test_tactical_weights.py` covering defaults, corrupted file fallback, clamping bounds, automatic rollback, persistence across restarts, `TacticalEngine` weight sensitivity, and `tune_from_trace_file()`.
- [x] T008 Run `.venv\Scripts\python -m compileall -q src scripts colab_ai_server.py tests` and all 11 unit test suites (`test_tactical_weights.py` + 10 existing suites).
