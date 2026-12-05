# Tasks: LLM-Only Battle Brain

**Input**: Design documents from `specs/016-llm-only-brain/`
**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `quickstart.md`

## Phase 1: Setup

**Purpose**: Align project governance with the requested decision architecture.

- [x] T001 Update Principle II in `.specify/memory/constitution.md` to make the LLM the strategic decision-maker while retaining deterministic mechanics as context and fallback.

## Phase 2: User Story 1 - LLM Makes Battle Decisions (P1)

**Goal**: Route every decision-bearing turn to the LLM; retain legal validation and forced-action handling.

**Independent Test**: A mock LLM's valid choice is executed even when tactical ranking prefers a different action; malformed output still falls back legally.

- [x] T002 [US1] Add a regression test in `tests/test_core.py` proving a legal LLM choice wins over a different tactical recommendation.
- [x] T003 [US1] Remove the no-LLM decision branch and fast-path action bypass in `src/main.py`; call `GameAgent.decide()` for turns with multiple legal actions and keep the single-legal-action case forced.
- [x] T004 [US1] Remove the `fast_path_action` field and its autonomous fast-path derivation from `src/tactical_engine.py`, retaining legal filtering and `recommended_action` as explanatory/fallback context only.
- [x] T005 [US1] Update `tests/test_tactical_engine.py` and focused tests in `tests/test_core.py` for LLM routing, forced actions, legal-action validation, and fallback behavior.

## Phase 3: User Story 2 - Remove the Separate Learned Policy (P1)

**Goal**: Remove all standalone policy inference, training, telemetry, controls, and saved policy artifacts.

**Independent Test**: Core imports and tests no longer reference a tactical policy; no trainer, model checkpoint, policy CLI flag, or RL trajectory remains.

- [x] T006 [US2] Remove neural-policy construction, model labels/status, post-battle training, and evolution preview fields from `src/main.py`; remove policy injection and trajectory tracking from `src/showdown_game.py`.
- [x] T007 [US2] Remove policy-only action feature vectors, residual scoring hooks, base-score telemetry, and critic annotations from `src/tactical_engine.py`, while preserving deterministic damage/scoring and observation summaries.
- [x] T008 [US2] Remove `use_neural_policy`, `neural_model_path`, and `enable_neural_training` from `src/config.py` and remove corresponding CLI/environment settings from `src/main.py` and `.env.example`.
- [x] T009 [US2] Delete `src/tactical_nn.py`, `tests/test_tactical_nn.py`, `scripts/train_rl.py`, and standalone tactical policy checkpoints under `saves/`.

## Phase 4: User Story 3 - Keep Reliable Tactical Context and LLM Runtime (P1)

**Goal**: Preserve LLM backends and tactical facts while making README, current specs, and architecture documentation agree with the new system.

**Independent Test**: README and architecture docs state that LLM is the only strategic decision-maker; deterministic mechanics and LLM runtime dependencies remain documented accurately.

- [x] T010 [US3] Rewrite the architecture overview and workflows in `README.md` to remove neural/self-play training instructions and describe LLM-directed decisions with tactical context and legal fallback.
- [x] T011 [P] [US3] Update `docs/architecture/README.md`, `docs/architecture/data-models.md`, `docs/architecture/dod-ai-agent.md`, `docs/architecture/tech-stack.md`, `docs/architecture/workflows.md`, and `docs/architecture/modules/agent-and-memory.md` to remove standalone policy and training behavior while retaining LLM runtime dependencies.
- [x] T012 [P] [US3] Update `docs/architecture/modules/game-environments.md`, `docs/architecture/modules/streaming-pipeline.md`, `docs/architecture/decisions/ADR-002-static-mechanics-vs-rag.md`, and `docs/architecture/decisions/ADR-004-sqlite-fts5-knowledge-base.md` to reflect LLM-only strategic decisions.
- [x] T013 [US3] Update specs `003`/`008`, remove retired specs `014`/`015`, and retain `specs/016-llm-only-brain/` as the active removal spec.

## Phase 5: Polish and Verification

**Purpose**: Verify the new decision contract and ensure no active references or generated artifacts remain.

- [x] T015 Run `.venv\Scripts\python -m compileall -q src colab_ai_server.py tests scripts` and `.venv\Scripts\python tests\test_core.py`.
- [x] T016 Run `.venv\Scripts\python tests\test_tactical_engine.py`, `.venv\Scripts\python tests\test_agent_loop_b2.py`, and `.venv\Scripts\python tests\test_ranked_ladder.py`.
- [x] T017 Search runtime, CLI, configuration, tests, current documentation, and generated architecture map for removed policy/training entry points; confirm only removal-spec references remain.
- [x] T018 Update completed task markers in `specs/016-llm-only-brain/tasks.md` after each verified task.

## Dependencies

- T001 precedes implementation because it establishes the governing architecture.
- US1 routing and regression tests (T002-T005) precede removal of policy internals that currently provide the fast path (T006-T009).
- Documentation (T010-T014) follows runtime behavior changes so it describes the final architecture.
- Verification (T015-T017) follows source, test, and documentation updates.
- Suggested story order: US1 -> US2 -> US3.

## Parallel Opportunities

- T011 and T012 can run in parallel after the runtime changes because they edit separate documentation sets.
- T010 and T011/T012 can run in parallel once behavior is stable.

## Implementation Strategy

1. Establish LLM routing with a regression test and keep existing action validation/fallback behavior.
2. Remove standalone policy code, call paths, settings, trainer, tests, and checkpoints.
3. Update current docs/specs and regenerate the architecture map.
4. Run compile, focused tests, core tests, and a final active-reference search.

## Phase 6: Approved Follow-up — Prompt and Action Rendering

**Scope**: Implement Phase 2 from the approved follow-up in `plan.md` only. Do not implement guided schemas, deterministic replan triggers, client configuration, or timeout policy.

- [x] T019 Add prompt-renderer tests for separated full JSON debug state, ordered compact sections, duplicate removal, stable action IDs, and the estimated 1,400-token cap.
- [x] T020 Add tests proving legal actions masked only by tactical heuristics remain selectable with an explanatory note; preserve filtering only for actions not legal under game rules.
- [x] T021 Add the prompt renderer and action-ID mapping; integrate them into `GameAgent` and `ShowdownGame` while retaining the existing raw state for trace/replay.
- [x] T022 Propagate vLLM `usage.prompt_tokens` and the complete `llm_input_debug` payload through `AgentDecision` into JSONL turn traces.
- [x] T023 Run focused renderer, tactical, scouting, trace, and core tests plus bytecode compilation.

**Completion rule**: Mark these tasks complete only after their corresponding tests pass. Phase 4 verification is tracked in Phase 8.

## Phase 7: Approved Follow-up — Guided Decisions and Guardrails

**Scope**: Implement Phase 3 from the approved follow-up. Do not implement Phase 4 benchmarks or eval tooling.

- [x] T024 Add tests for ordered dynamic decision schemas, conditional required `updated_plan`, schema forwarding to vLLM, and valid-action salvage when the plan is invalid.
- [x] T025 Add deterministic replan triggers for first turn, threatened/disabled win-con, new opponent Tera or hard counter, and more than six turns since the last accepted plan; keep failed-plan triggers pending.
- [x] T026 Add switch-loop detection and inject its warning into the rendered battle prompt.
- [x] T027 Configure vLLM structured JSON output, sampling, output limit, and hard timeout; select a safe high-ranked legal fallback when inference fails.
- [x] T028 Run focused guided-output, agent-loop, trace, tactical, core, and compilation checks; update related usage documentation.

**Completion rule**: Mark these tasks complete only after their corresponding tests pass. Phase 4 verification is tracked in Phase 8.

## Phase 8: Approved Follow-up — Verification and Token Benchmark

**Scope**: Implement Phase 4 from the approved follow-up: exercise guided schema/action mapping and malformed/truncated output recovery, verify estimated prompt limits, and benchmark actual prompt-token usage from vLLM. Do not change battle strategy or run multi-battle evaluation.

- [x] T029 Add regression tests for truncated guided JSON action salvage, malformed/invalid action fallback, action-ID mapping, and prompt-budget failure behavior.
- [x] T030 Add a repeatable vLLM prompt-token benchmark that reports actual `usage.prompt_tokens` alongside the lightweight estimate and checks the 1,400-token target.
- [x] T031 Update quickstart and architecture tooling docs with benchmark usage, then run focused Phase 4 tests and compilation.

**Completion rule**: Mark these tasks complete only after tests pass; report separately if live vLLM measurement cannot run because no endpoint is configured.