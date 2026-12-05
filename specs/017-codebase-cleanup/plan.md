# Implementation Plan: Dead-Code Cleanup and Source Modularization

**Branch**: `017-codebase-cleanup` | **Date**: 2026-12-05 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/017-codebase-cleanup/spec.md`.

## Summary

Inventory and remove only code contracts proven obsolete, while retaining tests for supported behavior. Reorganize the flat `src/` layout by responsibility and split the largest cohesive modules incrementally. Keep existing import paths working through compatibility facades until repository callers and supported workflows have been migrated.

## Technical Context

**Language/Version**: Python 3.11+ (workspace uses Python 3.13)

**Primary Dependencies**: Existing project dependencies; no new runtime packages planned.

**Storage**: No storage/schema changes.

**Testing**: Direct Python test scripts under `tests/`, `compileall`, focused import checks, and optional Showdown E2E.

**Target Platform**: Windows local runtime and remote Colab/vLLM deployments.

**Project Type**: Python application with CLI, battle adapters, LLM clients, and livestream preview.

**Performance Goals**: No runtime performance regression; import and battle behavior remain equivalent.

**Constraints**: Preserve `BaseGame` decoupling, legal-action validation/fallback, supported LLM backends, lazy optional imports, streaming thread boundaries, and all unrelated worktree changes. Avoid mechanical splitting by line count.

**Scale/Scope**: `src/` and directly coupled imports, tests, scripts, configuration, and documentation. Initial extraction priority is the largest modules (`showdown_game.py`, `tactical_engine.py`); other modules are split only where clear responsibility boundaries justify it.

## Constitution Check

- Principle I — Pass: `BaseGame` stays independent of `poke-env`; game-specific code remains in adapters.
- Principle II — Pass: tactical mechanics and LLM-directed decisions retain current contracts.
- Principle III — Pass: LLM calls stay behind the existing client interface; legal action guarantees are regression-tested.
- Principle IV — Pass: streaming and async boundaries remain unchanged; extract without moving blocking work across those boundaries.
- Principle V — Pass: this feature has a dedicated spec and ordered tasks before implementation.
- Verification gates — Pass: compileall and core tests are required; Showdown E2E runs only when a local server is available.

## Design and Migration Strategy

1. Inventory source modules, functions, parameters, imports, CLI/config settings, and tests. Classify candidates as retained, moved, or removable, and verify dynamic/public use before deletion.
2. Remove only confirmed dead interfaces and tests that solely assert retired behavior. Keep behavioral tests for supported internal functionality, rewriting them to test the supported boundary if needed.
3. Establish responsibility-oriented packages for battle adapters, tactical analysis, decision/agent logic, LLM clients, and presentation/streaming as supported by actual dependency direction.
4. Extract code from the largest cohesive modules in reviewable batches. Keep existing top-level module paths as thin compatibility facades when callers rely on them.
5. Migrate internal callers and tests toward the new package paths only when doing so reduces ambiguity and does not break documented imports.
6. Validate each extraction with focused tests and import checks; finish with compileall, core tests, relevant focused suites, and a remaining-large-file review.

No new dependency, persistent entity, or external service is introduced. There are no independent external API contracts; Python import paths and CLI/configuration settings are the compatibility surfaces.

## Project Structure

### Documentation

```text
specs/017-codebase-cleanup/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
└── tasks.md
```

### Source Code (planned responsibility-oriented layout)

```text
src/
├── agent.py                 # Compatibility facade during agent extraction
├── agent_core/              # Decision orchestration, schemas, memory/actions
├── battle/                  # Showdown adapter and battle-state formatting
├── tactics/                 # Damage, tactical evaluation, report construction
├── llm.py                   # Compatibility facade for supported client imports
├── llm_clients/             # Backend implementations and response parsing
├── presentation/            # Persona and prompt rendering
├── streaming/               # Preview, renderer, subtitles, capture, and output
├── game.py                  # Stable game-environment abstraction
├── config.py
└── main.py                  # CLI and application composition

tests/
├── test_*.py                # Existing behavior tests retained/migrated by contract
└── ...
```

The package names above are an architectural target, not a requirement to move every small module. The exact extraction boundaries and compatibility facades will follow the import graph and focused task batches.

**Structure Decision**: Use Python packages organized by domain/responsibility, extract the two largest modules first, keep stable top-level entry modules as compatibility facades, and avoid moving cohesive smaller files solely for symmetry.

## Complexity Tracking

No constitution violations or new architectural dependencies are introduced. Compatibility facades are temporary migration support, not a second implementation.
