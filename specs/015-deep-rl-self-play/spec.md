# Feature Specification: Deep RL Policy-Value & No-LLM Self-Play / Ranked Mode

**Feature Branch**: `015-deep-rl-self-play`

**Created**: 2026-12-04

**Status**: Implemented

**Input**: User request: "Dùng Deep Learning (PyTorch Policy-Value trên đặc trưng Tầng 1) chạy Self-Play trên server local và chế độ tắt LLM để tự đánh Rank vừa đánh vừa học."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Residual Neural Policy-Value Over Layer-1 Tactical Features (Priority: P1)

As an AI developer running `ai-live` locally on CPU/GPU, I want a compact PyTorch Policy-Value neural network (`TacticalNeuralPolicy`) that operates on structured per-action tactical features extracted from Layer-1 (`src/tactical_engine.py`) and outputs bounded residual score adjustments on top of Layer-1 scores, so the AI learns non-linear tactical synergies while starting at full Layer-1 strength instead of random play.

**Independent Test**: Construct a synthetic battle state, extract 38-dim action features via `analyze_battle_tactics`, run forward scoring and PPO-Clip replay updates on `TacticalNeuralPolicy`, and verify finite gradients, bounded residuals, persistence across restarts, and graceful fallback on missing/corrupted checkpoints.

### User Story 2 - No-LLM Mode (`--no-llm` / `--rl-only`) for Fast Automated Ranked Play & Online Learning (Priority: P1)

As a user running Aria on Pokémon Showdown Ranked (`--opponent ladder`) or local battles without Colab GPU, I want to disable LLM inference completely (`--no-llm` or `--rl-only`) so Layer-1 + `TacticalNeuralPolicy` makes all battle decisions directly in `< 5 ms/turn`, records per-battle trajectories, and performs bounded online learning with Replay Buffer + automatic checkpoint rollback after each battle.

**Independent Test**: Start `ShowdownGame` with `nn_policy` attached, run a full battle without any LLM backend configured, verify `battle_telemetry()["rl_trajectory"]` is captured, and verify `TacticalNeuralPolicy.record_episode()` updates weights safely without blocking.

### User Story 3 - Local Self-Play & Mixed-Bot Pre-Training CLI (`scripts/train_rl.py`) (Priority: P2)

As a user preparing a strong RL checkpoint before going live on Ranked Ladder, I want a headless multi-worker training script (`scripts/train_rl.py`) that runs fast Self-Play (against frozen past checkpoints) mixed with `SimpleHeuristicsPlayer` and `MaxBasePowerPlayer` on local Pokémon Showdown (`localhost:8000`) and saves the best-performing checkpoint to `saves/tactical_nn.pt`.

**Independent Test**: Run `.venv\Scripts\python scripts\train_rl.py --episodes 6 --mode mixed --workers 2` against local Showdown server and verify completed episodes, finite PPO updates, and a valid saved checkpoint on disk.

## Functional Requirements

- **FR-001**: `src/tactical_engine.py` MUST extract a fixed-size normalized per-action feature vector (`ACTION_FEATURE_DIM = 38`) for every legal non-noop action in `TacticalReport.action_features` and optionally accept a duck-typed `nn_policy` to apply residual score adjustments without importing `torch`.
- **FR-002**: `src/tactical_nn.py` MUST lazy-import `torch` (preserving Constitution Principle III) and implement a thread-safe Actor-Critic (`TacticalNeuralPolicy`, `hidden_dim = 96`) with cross-action mean/max pooling, near-zero residual initialization, bounded output clamping (`±45.0`), discounted episode returns, bounded Replay Buffer, PPO-Clip updates, and automatic rollback to `window_best_state_dict` on win-rate regression.
- **FR-003**: `src/config.py` and `src/main.py` MUST support `--no-llm`, `--use-nn`, `--rl-train`, and `--rl-only` (combining all three) so battles and Ranked ladder sessions can run cleanly without Colab/vLLM credentials.
- **FR-004**: `src/showdown_game.py` MUST record per-turn RL trajectories when `nn_policy` is attached and expose them via `battle_telemetry()["rl_trajectory"]` while keeping `BaseGame` (`src/game.py`) decoupled from `poke_env` and `torch`.
- **FR-005**: `scripts/train_rl.py` MUST support `mixed`, `selfplay`, and `heuristic` modes with temperature annealing, periodic frozen self-play opponent snapshots, periodic evaluation vs `heuristic`, and atomic checkpoint saving.

## Success Criteria

- **SC-001**: Importing `src.main`, `src.tactical_engine`, or running `--mock` does NOT import `torch` unless neural policy is explicitly enabled.
- **SC-002**: Per-turn neural scoring adds `< 5 ms` latency on CPU and remains 100% bounded with zero NaN outputs.
- **SC-003**: `scripts/train_rl.py` completes multi-episode mixed self-play + heuristic training cleanly on local Showdown and persists a reloadable checkpoint.
- **SC-004**: All verification gates (`compileall`, `test_tactical_nn.py`, `test_tactical_engine.py`, `test_core.py`, `test_showdown_e2e.py`) pass.

## Smart Router Hybrid & Critic Alarm Refinements (2026-12-04)

- **Normalized PPO Policy Logits**: Normalized `base_scores` per turn inside `TacticalNeuralPolicy._compute_policy_logits()` and adjusted `actor_out` init (`std=0.05`) + Critic loss coefficient (`0.25`) so Actor gradients stay healthy even when Layer-1 base scores differ by 40–80 points.
- **7-Rule Hybrid Smart Router**:
  - Clear `move:` turns (`#1` beats `#2` and best `switch:` by `>= 20.0` points, no `should_think` trigger, no wall/setup crisis, non-gimmick) route directly in `< 1 ms` via `fast_path_action` (`RL-FAST` / `TACTICAL-FAST`).
  - All tactical `switch:` turns, multi-option `force_switch` turns, Wall/Setup crises (`opp_boost_sum >= 1` or heal/stall wall with `best_own_dmg < 45%`), Tera/Z-Move, B2 alerts, close margins, and **DL Critic alarms (`V(s) < -0.35`)** trigger `should_think` and route to LLM while still recording `rl_trajectory` so the neural network learns from LLM's strategic choices.
- **Stationary Layer-1 Baseline**: Removed `TacticalWeightStore` (`src/tactical_weights.py`) so Layer-1 base scores remain strictly stationary for Residual PPO training and online Deep RL updates.
- **Domain-Isolated Rollback & Train/Inference Alignment**: Isolated `TacticalNeuralPolicy` rollback windows by `domain` (`heuristic_eval`, `heuristic_train`, `live:<opponent>`) so local deterministic eval peaks never roll back live/Ladder sessions; unified `_compute_policy_logits()` to normalize `(base_t + residuals)` directly (`max_delta=45.0`) so PPO training matches inference argmax exactly; added Layer-1 over-setup (`+2/+3`) and hopeless `Recover` loop blockers.
- **Group B Feature Expansion (`38-dim`, `hidden_dim=96`)**: Expanded global tactical features from 10 to 20 (team HP diff, unrevealed opponent ratio, own/opponent Tera availability, active status flags, opponent hazards, own/opponent screens, Trick Room/Tailwind) so `TacticalNeuralPolicy` (`ACTION_FEATURE_DIM = 38`, `hidden_dim = 96`) models full-team & field context.
