# Feature Specification: Dead-Code Cleanup and Source Modularization

**Feature Branch**: `017-codebase-cleanup`

**Created**: 2026-12-05

**Status**: Draft

**Input**: User request to remove unused functions, parameters, and tests, then reorganize the flat and difficult-to-read source tree into clear responsibility-based packages.

## Clarifications

### Session 2026-12-05

- Q: How should the source tree be reorganized? → A: Organize by package/domain, split large files incrementally, and preserve compatible imports.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Navigate the Source by Responsibility (Priority: P1)

As a maintainer, I want related code grouped by its responsibility and oversized modules split into focused files, so I can locate and understand behavior without reading very large, flat modules.

**Why this priority**: Readability and navigability are the main structural outcomes requested.

**Independent Test**: Inspect the resulting package layout and verify that the largest modules selected for refactoring have clear responsibilities and their existing behavior remains covered.

**Acceptance Scenarios**:

1. **Given** a feature area such as battle decisions, game adapters, LLM clients, or streaming, **When** a maintainer browses the source tree, **Then** related implementation is grouped under a responsibility-based package.
2. **Given** a large module selected for splitting, **When** its responsibilities are extracted, **Then** each resulting module has a focused purpose and no behavior is lost.
3. **Given** existing documented or internal import paths, **When** callers use those paths after reorganization, **Then** supported imports continue to work or are updated consistently throughout the repository.

---

### User Story 2 - Remove Proven Dead Code (Priority: P1)

As a maintainer, I want functions, parameters, and tests that exist only for retired or unused behavior removed, so the active codebase is easier to maintain without losing tests for supported behavior.

**Why this priority**: Unused interfaces and obsolete tests add noise and make it harder to distinguish supported behavior.

**Independent Test**: For each removed symbol or parameter, verify there are no remaining runtime, CLI, configuration, documentation, or test references; run the affected tests.

**Acceptance Scenarios**:

1. **Given** a function or parameter with no production use and no supported public contract, **When** it is confirmed unused, **Then** it is removed along with tests that only exercise that dead interface.
2. **Given** a test-only helper that verifies still-supported behavior, **When** the helper is not used by production code, **Then** the behavioral test is retained or rewritten against the supported public boundary rather than deleted solely due to the helper's call graph.
3. **Given** a function, parameter, or setting with active callers, **When** cleanup is performed, **Then** it is preserved or migrated with all callers updated and behavior verified.

---

### User Story 3 - Keep the Application Working Through Refactoring (Priority: P1)

As a user of the battle agent, I want the source reorganization and cleanup to preserve runtime behavior, so the application, tests, and documented workflows keep working.

**Why this priority**: A cleaner layout has no value if imports, battle decisions, or supported workflows regress.

**Independent Test**: Run compilation and the relevant core, tactical, agent, LLM, rendering, and integration tests after each coherent extraction.

**Acceptance Scenarios**:

1. **Given** the reorganized source packages, **When** core modules are imported and tests run, **Then** imports resolve without circular-import regressions.
2. **Given** supported CLI/configuration options, **When** unused ones are removed, **Then** active options remain documented and behave as before.
3. **Given** a refactored large module, **When** its existing behavior tests run, **Then** they pass against the new module boundaries.

### Edge Cases

- A function referenced only by tests may still represent supported behavior; remove its test only when the behavior itself is retired, not just because its implementation is internal.
- Dynamic imports, plugin registration, serialization, command-line flags, and environment-variable access may not be discoverable through simple text search; inspect these before declaring a symbol unused.
- A module may exceed 1,000 lines because it contains cohesive tables or generated/static data; prioritize responsibility boundaries and document justified exceptions rather than splitting mechanically.
- Moving modules may break imports outside `src/`, including scripts, tests, and notebooks; update or preserve those paths.
- Existing user changes may overlap files selected for refactoring; preserve and integrate them rather than reverting or overwriting them.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The source tree MUST group implementation by clear responsibility rather than keeping unrelated concerns in a flat top-level layout.
- **FR-002**: Large modules MUST be split incrementally along cohesive responsibilities; extraction MUST preserve behavior and avoid purely line-count-driven fragmentation.
- **FR-003**: A symbol MUST be classified as unused only after checking repository callers, dynamic access patterns, public/import contracts, CLI/configuration entry points, and tests.
- **FR-004**: Functions, parameters, settings, and tests MAY be removed only when their behavior or interface is confirmed retired or unused; tests for supported behavior MUST remain.
- **FR-005**: When an unused parameter is removed, all callers and related configuration/documentation MUST be updated consistently.
- **FR-006**: Existing import paths relied upon by runtime, scripts, tests, notebooks, or documented workflows MUST remain compatible or be migrated together.
- **FR-007**: The refactor MUST preserve game-environment abstraction, LLM action validation/fallback, supported LLM backends, battle mechanics, rendering, and streaming behavior.
- **FR-008**: Each extraction or cleanup batch MUST be validated with focused tests; the final change MUST pass bytecode compilation and the core test suite.
- **FR-009**: The cleanup MUST preserve pre-existing uncommitted changes and MUST NOT include unrelated feature work.

### Key Entities

- **Source responsibility**: A coherent area of application behavior with a clear location in the source tree.
- **Code contract**: A function, parameter, setting, import path, or behavior used by the application, tools, or supported external workflows.
- **Dead code candidate**: A symbol or test provisionally suspected to be unused and requiring caller and contract verification before removal.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Every moved or removed symbol has an explicit caller/contract check, and no removed item has an unresolved production, CLI, configuration, or documented-workflow reference.
- **SC-002**: All files selected for splitting have focused responsibility boundaries; files remaining above 1,000 lines have a documented reason they should not be split in this change.
- **SC-003**: All relevant imports resolve, and the repository's bytecode compilation and core test suite pass after the refactor.
- **SC-004**: Tests for retained supported behavior remain present and pass; tests are deleted only when they cover a retired behavior or dead-only interface.
- **SC-005**: The package layout allows a maintainer to locate the game adapter, tactical analysis, agent, LLM clients, and presentation/streaming responsibilities without searching across unrelated modules.

## Assumptions

- The cleanup is limited to the Python source layout and directly coupled tests, scripts, configuration, and documentation.
- Responsibility-based package boundaries will be chosen from existing code cohesion and dependencies rather than introducing a new framework or runtime abstraction.
- Compatibility imports may be retained temporarily where they reduce risk, then removed only when repository callers and supported external contracts are migrated.
- The refactor will be divided into reviewable batches and will not include a commit unless requested.
