# Feature Specification: LLM-Only Battle Brain

**Feature Branch**: `016-llm-only-brain`

**Created**: 2026-12-05

**Status**: Implemented

**Input**: User request: Remove the separate Deep Learning decision system and keep the LLM as the sole strategic brain; update specs, docs, and README.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - LLM Makes Battle Decisions (Priority: P1)

As a user running a battle, I want the configured LLM to choose every decision-bearing action using the observation and legal-action list, so no separate policy or heuristic silently makes strategic decisions for it.

**Why this priority**: This defines the requested brain architecture and keeps strategic choices explainable through the existing LLM agent.

**Independent Test**: With multiple legal actions, a mock LLM receives the observation and returns a legal choice; the game executes that choice even when the tactical engine ranks another action first.

**Acceptance Scenarios**:

1. **Given** a turn with multiple legal actions, **When** the agent processes the observation, **Then** the configured LLM is asked to select an action and the result is validated against the legal-action list.
2. **Given** a forced turn with exactly one legal action, **When** the game processes the turn, **Then** it may execute that action without an unnecessary strategic inference.
3. **Given** malformed LLM output or an unavailable LLM backend, **When** a decision is required, **Then** the agent uses the existing deterministic legal-action fallback and records that fallback occurred.

---

### User Story 2 - Remove the Separate Learned Policy (Priority: P1)

As a project maintainer, I want the separate learned tactical policy, its training workflows, and its saved checkpoints removed, so there is no non-LLM model acting as an additional battle brain.

**Why this priority**: Removing the standalone policy and its training lifecycle is the core scope of the request.

**Independent Test**: Search active runtime, CLI, configuration, tests, and current documentation for policy, self-play, and training entry points; none remain, while the main test suite still runs.

**Acceptance Scenarios**:

1. **Given** a fresh checkout, **When** the application starts, **Then** it does not load a separate tactical checkpoint or initialize an online learning loop.
2. **Given** a user inspects available commands and environment settings, **When** they look for the removed training and policy modes, **Then** no active option or trainer is exposed.
3. **Given** the repository's saved policy checkpoints, **When** this change is complete, **Then** those standalone policy artifacts are removed.

---

### User Story 3 - Keep Reliable Tactical Context and LLM Runtime (Priority: P1)

As a battle agent, I want deterministic game-mechanics calculations to remain available as observation context and safe fallback, while retaining the configured LLM backends, so the LLM can reason from accurate battle facts without replacing the game rules.

**Why this priority**: The LLM remains the strategic brain, but damage, immunity, legal-action validation, and fallback behavior must remain reliable.

**Independent Test**: Existing tactical-engine tests continue to validate mechanics and recommendations, and LLM tests continue to cover configured remote, mock, and local inference paths.

**Acceptance Scenarios**:

1. **Given** a battle observation, **When** tactical analysis runs, **Then** it reports deterministic mechanics and ranked context without autonomously selecting a normal action.
2. **Given** an LLM chooses an action that is not legal, **When** the decision is validated, **Then** the game never submits that illegal action.
3. **Given** a local Transformers LLM is enabled, **When** its inference dependencies are installed, **Then** that backend remains available even though standalone tactical training is removed.

## Edge Cases

- A turn with one legal action is forced and does not require an LLM call.
- A turn with multiple legal actions must not bypass the LLM because the tactical engine has a clear top-ranked action.
- Missing or malformed LLM responses must still produce a legal deterministic fallback.
- Old policy checkpoint files must not be loaded or recreated by startup code.
- The local Transformers LLM may require tensor-runtime dependencies; these remain only for LLM inference and are not a standalone policy feature.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: For every turn with more than one legal action, the system MUST request the action decision from the configured LLM.
- **FR-002**: The system MUST validate every LLM-selected action against the current legal-action list and MUST use a legal deterministic fallback if the response is invalid or inference fails.
- **FR-003**: The system MUST preserve deterministic battle-mechanics analysis as factual context and MUST NOT use it to bypass the LLM on decision-bearing turns.
- **FR-004**: The system MUST remove the standalone learned tactical policy, its per-action training features used only by that policy, self-play/online-training workflows, policy configuration, and policy checkpoints.
- **FR-005**: The system MUST remove active CLI and environment controls that disable the LLM in favor of the removed policy or tactical-only decision mode.
- **FR-006**: The system MUST preserve supported LLM inference backends, LLM prompts, commentary, memory, battle statistics, legal-action handling, and livestream behavior.
- **FR-007**: The README, current architecture documentation, and active feature specs MUST describe the LLM as the sole strategic decision-maker and must not advertise removed training or policy functionality.

### Key Entities

- **Battle Observation**: Current battle state, deterministic mechanics context, and legal actions supplied to the decision-maker.
- **LLM Decision**: The selected legal action and explanatory response produced for a decision-bearing turn.
- **Fallback Action**: A deterministic legal action used only when no valid LLM decision can be obtained.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In all tested turns with multiple legal actions, the configured LLM decision path is invoked and its valid action is executed.
- **SC-002**: No tested malformed response or inference failure results in an illegal game action.
- **SC-003**: No active runtime, CLI, environment configuration, test, or current documentation path loads or trains a separate tactical policy.
- **SC-004**: The core suite and bytecode compilation pass after removal, and deterministic mechanics tests remain available.
- **SC-005**: README and architecture documentation consistently identify the LLM as the sole strategic decision-maker.

## Assumptions

- “Remove Deep Learning” means removing the standalone tactical neural policy and its training/self-play system, not removing tensor dependencies required internally by a configured local LLM backend.
- Deterministic Pokémon mechanics and tactical scoring remain because they calculate game facts; they are context for LLM reasoning, not an alternative strategic decision-maker.
- Existing safe legal-action fallback remains enabled for outages and invalid LLM output.
- The already supported remote, mock, and local Transformers LLM backends remain in scope.