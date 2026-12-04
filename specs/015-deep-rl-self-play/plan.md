# Implementation Plan: Deep RL Policy-Value & No-LLM Self-Play / Ranked Mode

**Branch**: `015-deep-rl-self-play` | **Date**: 2026-12-04 | **Spec**: [spec.md](spec.md)

## Technical Context

- **Runtime**: Python 3.13 (`.venv`), `torch 2.15.0+cpu` (lazy-imported only when neural policy is enabled).
- **Game Server**: Local Pokémon Showdown (`ws://localhost:8000/showdown/websocket`) via `poke_env` async loop (`POKE_LOOP`).
- **Constitution Compliance**:
  - Principle I: `src/game.py` (`BaseGame`) untouched and decoupled from `poke_env` & `torch`.
  - Principle II: Layer-1 deterministic damage + Minimax 2-ply (`src/tactical_engine.py`) remains the foundation and feature extractor.
  - Principle III: `torch` strictly lazy-imported inside `src/tactical_nn.py`; `--mock` and `--colab-url` never load `torch`.
  - Principle IV: Thread-safe `RLock` around `TacticalNeuralPolicy` inference, replay buffer, and atomic `torch.save` writes.

## Module Changes

1. **`src/tactical_engine.py`**:
   - Add `ACTION_FEATURE_DIM = 28` and `action_features: Dict[str, List[float]]` to `TacticalReport`.
   - Extract 10 global battle-state features + 18 per-action features for every non-noop legal move/switch; populate normalized `base_score` and `mm_delta` after 2-ply Minimax.
   - Accept optional duck-typed `nn_policy: Optional[Any] = None` in `analyze_battle_tactics()`; apply residual score adjustments, re-rank, annotate `| NN:±X.X`, and update `recommended_action`.
2. **`src/tactical_nn.py`** *(new)*:
   - Lazy `torch` loader + `_ActorCriticNet` (per-action encoder `28→64→64`, cross-action mean+max pooling `192→64→1` bounded by `tanh * 35.0`, critic head `128→64→1`).
   - `TacticalNeuralPolicy`: thread-safe `score_actions()`, `select_action()`, `clone_frozen_snapshot()`, `record_episode()` (discounted returns + Replay Buffer + PPO-Clip + gradient clipping + auto-rollback to `best_state_dict`), atomic persistence (`saves/tactical_nn.pt`).
3. **`src/config.py`**:
   - Add `no_llm`, `use_neural_policy`, `neural_model_path`, `enable_neural_training`.
4. **`src/showdown_game.py`**:
   - Accept optional `nn_policy` in `__init__`, pass to `analyze_battle_tactics()`, capture per-turn `(actions, features, base_scores, chosen_idx)` into `_battle_rl_steps`, expose in `battle_telemetry()["rl_trajectory"]`, reset cleanly per battle.
5. **`src/main.py`**:
   - Add CLI flags `--no-llm`, `--use-nn`, `--rl-train`, `--rl-only`, `--nn-model`.
   - Bypass LLM client requirement and commentary/decide LLM calls when `config.no_llm` is active; run online `nn_policy.record_episode()` post-battle when `config.enable_neural_training` is active.
6. **`scripts/train_rl.py`** *(new)*:
   - Headless local Showdown Self-Play + mixed bot (`heuristic` / `maxpower`) trainer with multi-worker support, opponent snapshot pool, temperature annealing, periodic deterministic evaluation, and atomic checkpoint saving.
7. **`tests/test_tactical_nn.py`** *(new)*, **`.env.example`**, **`README.md`**, **`specs/014-self-tuning-tactical-weights/spec.md`**:
   - Unit tests for feature extraction, lazy import, PPO updates, rollback, Showdown telemetry integration, plus smoke-run of `scripts/train_rl.py`.
   - Sync documentation and specs.
