# Implementation Plan: Self-Tuning Tactical Weights (Aria Evolution)

**Branch**: `014-self-tuning-tactical-weights` | **Date**: 2026-12-04 | **Spec**: [spec.md](file:///c:/UIT/Lab/game/ai-live/specs/014-self-tuning-tactical-weights/spec.md)
**Input**: Feature specification from `specs/014-self-tuning-tactical-weights/spec.md`

## Summary

Externalize 10 core Layer-1 tactical scoring parameters from [src/tactical_engine.py](file:///c:/UIT/Lab/game/ai-live/src/tactical_engine.py) into a thread-safe, bounded, checkpointed `TacticalWeightStore` ([src/tactical_weights.py](file:///c:/UIT/Lab/game/ai-live/src/tactical_weights.py)) persisted at `saves/tactical_weights.json`. After each completed battle (or offline batch/trace run), Aria updates weights using reward-correlated telemetry updates (`win/loss` + remaining HP margin), clamps every weight inside safe bounds, and automatically rolls back to the best checkpoint if rolling win rate degrades.

## Technical Context

**Language/Version**: Python 3.12 (`.venv\Scripts\python`)
**Primary Dependencies**: Standard library (`dataclasses`, `json`, `os`, `threading`, `math`) + existing `src/tactical_engine.py` (`poke_env` only inside `ShowdownGame`/`tactical_engine.py`).
**Storage**: Atomic JSON file `saves/tactical_weights.json` (no extra DB tables needed).
**Testing**: Standalone unit test script `tests/test_tactical_weights.py` + existing 10 unit test suites.
**Target Platform**: Windows 11 local runtime + live Showdown / YouTube stream.
**Performance Goals**: `< 1ms` per-turn weight lookup (in-memory dict copy/read, zero disk I/O or LLM calls during turns).

## Constitution Check

- **Principle I (`BaseGame` Decoupling)**: `src/tactical_weights.py` has zero `poke_env` imports. `ShowdownGame` receives an optional `weights_getter` callback; `BaseGame.battle_telemetry()` remains generic.
- **Principle II (Static Mechanics & Layer-1 Minimax)**: Weights parameterize existing deterministic Layer-1 scoring and 2-ply Minimax in `src/tactical_engine.py` — no RAG, no guessing game mechanics.
- **Principle III (Backend-Agnostic LLM & Safe Action Guarantees)**: Unchanged; `GameAgent.decide()` validation and fallback remain intact.
- **Principle IV (Non-Blocking 30fps Streaming & Thread Safety)**: `TacticalWeightStore` uses `threading.RLock` and atomic temp-file + `os.replace` writes; updates occur only post-battle, never during `get_frame()`/`get_audio()` or active turns.
- **Principle V (Spec-Driven Scope Control)**: Follows `spec.md` -> `plan.md` -> `tasks.md` -> `implement`.

## Project Structure

### New Files
- `src/tactical_weights.py`: `DEFAULT_WEIGHTS`, `WEIGHT_BOUNDS`, `TacticalWeightProfile`, `TacticalWeightStore`, `tune_from_trace_file()`.
- `tests/test_tactical_weights.py`: Unit tests for defaults, corruption fallback, bounded updates, rollback, atomic persistence, telemetry integration, and trace tuning.

### Modified Files
- `src/config.py` & `.env.example`: Add `tactical_weights_path` (`TACTICAL_WEIGHTS_PATH`) and `enable_weight_tuning` (`ENABLE_WEIGHT_TUNING`).
- `src/tactical_engine.py`: Accept optional `weights` dict in `analyze_battle_tactics(...)`, read 10 tunable weights from `resolve_weights(weights)`, and return lightweight `action_signals` on `TacticalReport`.
- `src/showdown_game.py`: Accept optional `weights_getter`, pass weights to `analyze_battle_tactics(...)`, accumulate chosen turn signals on `step()`, and include `tactical_signals` + `hp_margin` in `battle_telemetry()`.
- `src/main.py`: Instantiate `TacticalWeightStore`, pass `weights_getter` to `ShowdownGame`, call `record_battle_outcome(...)` in `_finish_battle_and_reset()`, and expose `evolution_gen` / `evolution_win_rate` in preview state.
- `scripts/eval_battles.py`: Support `--tune-weights`, `--weights-path`, and `--tune-from-trace` for offline batch tuning and benchmarking.
