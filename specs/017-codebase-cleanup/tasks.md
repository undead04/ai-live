# Tasks: Dead-Code Cleanup and Source Modularization

**Input**: Design documents from `specs/017-codebase-cleanup/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `quickstart.md`

**Tests**: Regression and compatibility tests are included because preserving supported behavior and import contracts is explicit in the feature requirements.

## Phase 1: Setup

**Purpose**: Establish a safe baseline and capture exact dependency/contract evidence before editing source.

- [X] T001 Record module sizes, direct import paths, function references, dynamic access, CLI/config use, and current test commands in `specs/017-codebase-cleanup/research.md`.
- [X] T002 Run baseline compileall plus core, tactical, agent-loop, scouting, guided-output, and renderer tests; record results in `specs/017-codebase-cleanup/quickstart.md`.

## Phase 2: Foundational Compatibility Tests

**Purpose**: Lock down currently supported top-level imports before moving implementations.

- [X] T003 Add import-contract tests for `src.agent`, `src.llm`, `src.showdown_game`, `src.tactical_engine`, and `src.prompt_renderer` in `tests/test_source_compatibility.py`.

## Phase 3: User Story 1 - Navigate by Responsibility (Priority: P1) — MVP

**Goal**: Split the largest cohesive battle and tactical modules into responsibility-based packages while preserving their existing module APIs.

**Independent Test**: Existing tests and new import-contract tests pass through both the old import paths and the extracted module paths; neither selected module remains a monolithic implementation.

### Tests for User Story 1

- [X] T004 [US1] Add equivalence checks for the tactical data contracts and old/new public import paths; retain behavior coverage in `tests/test_tactical_engine.py`.
- [X] T005 [US1] Add equivalence checks for Showdown protocol, formatting, lifecycle, and adapter import paths; retain adapter behavior coverage in `tests/test_core.py` and `tests/test_agent_loop_b2.py`.

### Implementation for User Story 1

- [X] T006 [US1] Create responsibility-based tactical modules for shared models, damage calculation, and action analysis under `src/tactics/`; retain `src/tactical_engine.py` as the compatibility facade.
- [X] T007 [US1] Extract Showdown protocol/configuration/formatting helpers, lifecycle, and the battle observation formatter into focused modules under `src/battle/`; keep `src/showdown_game.py` as the adapter facade and preserve tested helper imports.
- [X] T008 [US1] Update internal imports and module documentation for the new `src/tactics/` and `src/battle/` boundaries without changing battle behavior.

## Phase 4: User Story 2 - Remove Proven Dead Code (Priority: P1)

**Goal**: Remove only functions, parameters, configuration, and tests proven unused or tied solely to retired behavior.

**Independent Test**: Every removed contract has no supported runtime, CLI/configuration, dynamic, script, notebook, documentation, or test reference; retained behavior tests pass.

### Tests for User Story 2

- [X] T009 [US2] Add or adjust focused regression tests in the relevant `tests/test_*.py` files before removing any candidate whose behavior is still supported.

### Implementation for User Story 2

- [X] T010 [US2] Audit suspected unused functions and parameters across `src/`, `tests/`, `scripts/`, `colab_ai_server.py`, notebooks, and docs; record retained/moved/removed decisions in `specs/017-codebase-cleanup/research.md`.
- [X] T011 [US2] Remove only confirmed dead functions, parameters, settings, and dead-only tests in their exact `src/`, `tests/`, `scripts/`, and documentation files; update every affected caller and preserve tests for supported behavior.

## Phase 5: User Story 3 - Preserve Runtime and Import Behavior (Priority: P1)

**Goal**: Ensure callers, entry points, and supported workflows continue to work after extraction and cleanup.

**Independent Test**: Compatibility imports, focused behavior suites, compilation, and core tests pass; no unresolved import/configuration references remain.

### Implementation for User Story 3

- [X] T012 [US3] Migrate internal imports to the new package paths where doing so clarifies ownership, retaining old top-level facades for external and existing callers in `src/`, `tests/`, `scripts/`, and `colab_ai_server.py`.
- [X] T013 [US3] Update architecture and quickstart documentation for the final source package layout and any removed interfaces in `docs/architecture/` and `specs/017-codebase-cleanup/quickstart.md`.

## Phase 6: Polish and Verification

**Purpose**: Verify the full refactor and document any cohesive modules that remain above 1,000 lines.

- [X] T014 Run focused battle, tactical, agent, LLM, renderer, trace, scouting, preview, and import-contract test scripts.
- [X] T015 Run `.venv\Scripts\python -m compileall -q src colab_ai_server.py tests scripts` and `.venv\Scripts\python tests\test_core.py`.
- [X] T016 Recheck imports/references and remaining source file sizes; document remaining large modules and mark completed tasks in `specs/017-codebase-cleanup/research.md` and this file.

## Dependencies and Execution Order

### Phase Dependencies

- Setup (Phase 1) precedes all implementation.
- Foundational compatibility tests (Phase 2) precede module moves.
- User Story 1 creates the package boundaries and compatibility facades.
- User Story 2's global dead-code audit follows structural extraction so searches cover final paths.
- User Story 3 integrates callers/docs after implementation changes.
- Polish (Phase 6) depends on all three stories.

### User Story Dependencies

- US1 (P1) depends on setup and import-contract tests; it is the MVP structural increment.
- US2 (P1) depends on US1 so the dead-code audit sees the final ownership paths.
- US3 (P1) depends on US1 and US2 for final import/config/documentation integration.

### Parallel Opportunities

- T004 and T005 may run in parallel because they add tests in separate modules; coordinate if the shared test files are edited concurrently.
- T006 and T007 may be developed independently after T003, provided they do not edit the same facade or tests simultaneously.
- T014 and T015 are independent validation commands and may run in parallel after implementation is frozen.

## Implementation Strategy

1. Capture the baseline and lock down existing import contracts.
2. Deliver US1 first by extracting the largest modules into focused packages with old-path facades.
3. Perform the repository-wide dead-code audit after extraction; remove only proven dead interfaces and dead-only tests.
4. Migrate internal imports and docs, then run all focused and required verification gates.
5. Defer any further module moves if evidence shows the boundary would introduce excessive coupling; record the reason instead of forcing an arbitrary split.
