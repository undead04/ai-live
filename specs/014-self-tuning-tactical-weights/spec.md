# Feature Specification: Self-Tuning Tactical Weights (Aria Evolution)

**Feature Branch**: `014-self-tuning-tactical-weights`

**Created**: 2026-12-04

**Status**: Superseded & Removed (replaced by `015-deep-rl-self-play` — `src/tactical_weights.py`, `tests/test_tactical_weights.py`, and `saves/tactical_weights.json` removed so `TacticalNeuralPolicy` trains over fixed stationary Layer-1 constants)

**Input**: User description: "Cách 1: Tự học trọng số Tầng 1 (Self-Tuning Tactical Weights) — để Aria thật sự tự học và tiến hóa theo kết quả thắng/thua sau các trận đấu mà không làm chậm tốc độ turn và phù hợp cho livestream giải trí."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Automatic Weight Adaptation After Completed Battles (Priority: P1)

As a livestreamer running Aria in Ranked or local battles, I want Aria's Layer-1 tactical decision weights (such as switch penalty, boost preservation, pivot tempo, anti-setup priority, win-con protection, and risk appetite) to be stored externally and automatically adjusted after completed battles based on real match outcomes (win/loss and remaining HP margin), so Aria genuinely improves and adapts her playstyle over time without any extra per-turn delay.

**Why this priority**: This is the core self-learning loop — turning static, hardcoded tactical behavior into an adaptive system driven by real match outcomes while keeping turn execution instantaneous.

**Independent Test**: Run a sequence of battles (or replay simulated battle outcomes with tactical telemetry), verify that tactical weights shift within safe bounds after each learning update, persist across restarts, and can be loaded immediately on the next session.

**Acceptance Scenarios**:

1. **Given** a fresh installation with no saved weight profile, **When** a battle session starts, **Then** the system initializes a default baseline tactical weight profile with generation `0` and uses it without errors.
2. **Given** a completed battle (or batch of battles) with recorded tactical behavior and match outcome (win/loss and HP margin), **When** the post-battle learning step runs, **Then** the tactical weights are updated boundedly, the generation counter increments, and the updated profile is persisted to disk.
3. **Given** a persisted weight profile on disk, **When** the application restarts, **Then** Aria loads the latest evolved weight profile and generation number automatically.

---

### User Story 2 - Safe Bounds, Regression Rollback, and Zero Turn Latency (Priority: P2)

As a livestreamer, I want the self-tuning process to never break Aria's tactical sanity (e.g., drifting into extreme values or losing streaks) and never add latency during live turns, so live matches stay fast (~1.5 minutes per battle) and competitive.

**Why this priority**: Unbounded online updates can cause sudden performance collapse on live stream; guardrails and zero turn-time overhead are essential for production reliability.

**Independent Test**: Feed a synthetic losing streak or out-of-range weight values into the tuner and verify that weights remain clamped within safe min/max bounds and rollback to the best-known checkpoint if win rate degrades significantly over a validation window.

**Acceptance Scenarios**:

1. **Given** repeated updates in one direction, **When** any weight reaches its configured minimum or maximum safe bound, **Then** the system clamps it strictly within that bound.
2. **Given** a newly tuned weight generation whose recent win rate drops below a safety threshold compared to the best checkpoint, **When** the evaluation window completes, **Then** the system automatically restores the best-performing weight checkpoint.
3. **Given** an active turn in battle, **When** tactical scoring runs, **Then** it reads in-memory weights directly with zero extra model calls or disk I/O during the turn.

---

### User Story 3 - Livestream Evolution Visibility & Offline Batch Tuning (Priority: P3)

As a livestreamer and viewer, I want to see Aria's current evolution progress (generation number, total tuned battles, and key tactical trait shifts) in logs/stream metadata, and be able to run an offline batch tuning pass over existing battle traces or local evaluation runs to jump-start a stronger generation before going live.

**Why this priority**: Makes Aria's learning journey visible and entertaining for livestream audiences ("Gen 1 -> Gen 10") while giving the creator a fast way to benchmark improvements.

**Independent Test**: Run the offline evaluation/tuning command on a small batch of battles or trace records and verify it outputs before/after win-rate comparison and updates the saved weight profile cleanly.

**Acceptance Scenarios**:

1. **Given** a live or preview session with evolved weights, **When** Aria starts a session or updates generation, **Then** the current generation and win-rate evolution summary are available in logs and broadcast state.
2. **Given** an offline evaluation/tuning run over multiple battles, **When** the run completes, **Then** a clear summary comparing baseline vs evolved performance is printed and the best weight profile is saved.

---

### Edge Cases

- What happens when the saved weights file is missing, empty, or corrupted? The system MUST gracefully fall back to the default baseline weights without crashing the livestream or battle loop.
- What happens when a battle ends in a draw, disconnect, or error without a valid win/loss outcome? The system MUST skip the weight update for that incomplete battle so bad data does not corrupt the weights.
- What happens when two threads read weights for live battle scoring while a post-battle update writes the new profile? Reads and writes MUST be thread-safe and atomic so live turns never observe half-written profiles.
- What happens if all actions in a turn have identical feature sensitivity? The update step MUST produce zero change (no NaN or division-by-zero errors).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST externalize core Layer-1 tactical scoring parameters (e.g., switch penalty, boost preservation weight, anti-setup bonus, pivot tempo bonus, win-con protection weight, Tera aggression/timing weight, and 2-ply risk aversion) into a structured, persisted weight profile with generation metadata and checkpoints.
- **FR-002**: System MUST record lightweight per-battle tactical telemetry (which tactical signals influenced chosen moves during the battle) alongside the final match outcome (win/loss and remaining HP advantage) without slowing down turn execution.
- **FR-003**: System MUST update the tactical weight profile automatically after every completed battle (or configured batch size of N battles) using a bounded reward-guided update rule (such as episodic bandit / evolution strategy / temporal-difference weight update) so winning patterns are reinforced and losing patterns are adjusted.
- **FR-004**: System MUST enforce strict safe minimum/maximum bounds on every tunable weight and maintain a best-performing checkpoint with automatic rollback if win rate degrades beyond a configurable threshold over a window of battles.
- **FR-005**: System MUST support an optional offline batch tuning/benchmarking workflow that can optimize and compare weight profiles across multiple local evaluation battles or historical trace logs.
- **FR-006**: System MUST expose Aria's evolution status (current generation, tuned battle count, recent win rate, and best checkpoint win rate) cleanly in startup/post-battle logs and broadcast preview state without cluttering the battle arena.
- **FR-007**: System MUST load the latest valid weight profile automatically at startup and fall back safely to baseline defaults if the file is absent or malformed.

### Key Entities

- **TacticalWeightProfile**: Represents Aria's current Layer-1 tactical personality and learned parameters, including named numeric weights, generation number, total tuned battles, recent win-rate window, and best checkpoint reference.
- **BattleTelemetry**: Lightweight per-battle summary capturing aggregated tactical feature activations/decisions across turns paired with the final outcome (win/loss, HP differential, turn count).
- **EvolutionCheckpoint**: Historical snapshot of a weight profile and its measured win rate, used for safe rollback and livestream progress tracking.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Turn decision overhead from reading learned weights remains under 1 millisecond per turn (zero regression to the ~1.5-minute average battle duration).
- **SC-002**: Over a 20+ battle evaluation run, weight updates remain 100% within configured safe bounds with zero NaN, crash, or corrupted profile states.
- **SC-003**: Across controlled local evaluation runs, the self-tuning mechanism either improves win rate over baseline defaults or automatically preserves/rolls back to the highest-performing checkpoint without human intervention.
- **SC-004**: Restarting the application preserves the exact generation number and learned weights from the previous session in 100% of runs.

## Assumptions

- Target battle mode remains single battles (`gen9randombattle` and single-battle formats supported by the existing Layer-1 engine); Doubles/VGC is out of scope.
- Weight updates happen between battles (episodic) rather than mid-turn, ensuring deterministic behavior within a single battle and zero turn-time overhead.
- Existing `saves/` directory conventions are reused for persisting the tactical weight profile (e.g., `saves/tactical_weights.json`), and `BattleStatsStore` remains the store for overall win/loss history.

## Post-Implementation Refinements (2026-12-04)

- Expanded `DEFAULT_WEIGHTS` from 10 to **13 tactical weights** by adding `recovery_stall_scale`, `hazard_status_scale`, and `switch_counter_scale` (backward-compatible with legacy 10-weight profiles).
- Added sparse signal normalization (`SIGNAL_NORM_CAPS` / `normalize_battle_signals()`) so rare per-battle events (Tera, Anti-setup, Boost/Win-Con protection, Repeat switches) are not diluted by battle turn length.
- Added Layer-1 anti-stall/pivot loop breaker (`recent_actions` window) and stronger `sack_set` Win-Con protection in `src/tactical_engine.py`.
- Synchronized online and offline training by logging real `hp_margin` and `tactical_signals` into `battle_end` events in `src/trace.py`, consumed automatically by `tune_from_trace_file()`.
