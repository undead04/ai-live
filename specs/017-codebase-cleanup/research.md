# Research: Dead-Code Cleanup and Source Modularization

## Decision 1: Group packages by responsibility and preserve stable import facades

- **Decision**: Move implementation toward domain-oriented packages incrementally, retaining thin old-path modules when repository tools, tests, or documented workflows use those paths.
- **Rationale**: `main.py`, tests, and scripts import multiple `src.*` modules directly. Atomic moves of all modules would create a wide failure surface and make the existing uncommitted changes harder to integrate safely.
- **Alternatives considered**: Move all modules in one change. Rejected because it increases circular-import and merge/regression risk. Keep the flat layout and only rename files. Rejected because it does not deliver responsibility-based navigation.

## Decision 2: Split by cohesion, not line count alone

- **Decision**: Prioritize `showdown_game.py` and `tactical_engine.py`, then split other files only when their functions form distinct responsibilities with limited dependency coupling.
- **Rationale**: The repository has several large modules, but code size alone does not establish a safe boundary. For example, static data tables or tightly coupled mechanics should not be fragmented mechanically.
- **Alternatives considered**: Enforce a hard maximum line count on every module. Rejected because it encourages arbitrary extraction and increases cross-module coupling.

## Decision 3: Confirm dead-code candidates against all supported entry points

- **Decision**: Search call sites, imports, dynamic lookup/registration, CLI and environment configuration, serialization, tests, scripts, notebooks, and docs before removing a candidate. Delete tests only when they cover a retired behavior or dead-only interface.
- **Rationale**: Text-search-only reachability is insufficient for Python applications with dynamic imports, monkeypatching, and integration entry points. Tests may protect supported behavior even when the implementation function is internal.
- **Alternatives considered**: Treat every function called only by tests as dead. Rejected because that would remove useful behavioral coverage and violate the preservation requirement.

## Decision 4: Validate with the repository's existing test workflow

- **Decision**: Use the direct Python test scripts, focused suites after each extraction, bytecode compilation, and optional local Showdown E2E.
- **Rationale**: The project currently uses standalone test scripts and project-specific local environment commands; no new test framework is needed for this refactor.
- **Alternatives considered**: Add static-analysis or test dependencies as part of cleanup. Rejected because the task does not require new tooling, and dependency changes add unrelated risk.

## Existing Import and Size Evidence

- Top-level project modules are imported directly by `src/main.py`, the battle adapter, and tests/scripts (for example `src.agent`, `src.llm`, `src.game`, and `src.tactical_engine`).
- A baseline Python AST/source scan reports `showdown_game.py` (1,849 lines) and `tactical_engine.py` (1,821 lines) as the largest files, with `agent.py` (912), `main.py` (844), and `preview.py` (656) as secondary candidates. Windows `Get-Content | Measure-Object -Line` undercounts files containing mixed line endings, so Python `splitlines()` is the consistent counter.
- Existing project tests are executable Python scripts; the constitution requires `compileall` and core tests, with Showdown E2E gated on a running local server.

## Baseline and Candidate Audit

- Baseline `compileall`, `test_core.py`, `test_tactical_engine.py`, `test_agent_loop_b2.py`, `test_battle_session_scouting.py`, `test_guided_output.py`, and `test_prompt_renderer.py` all pass before this refactor.
- Search results confirm direct tests of Showdown helper contracts such as `_build_label_map`, `_hp_pct`, `_extract_protocol_failure_events`, username/server/team validation, and `_fmt_active_effects`. Preserve those contracts and their behavior tests while moving implementation.
- Removed after confirming repository-wide absence of callers: `CharacterPersona.random_win_line` and `random_loss_line` were redundant wrappers around the used pair-returning APIs. `_evaluate_action_minimax_2ply` had an unused `label` parameter and one internal call; the parameter and corresponding argument were removed.
- Other apparent low-reference items are framework hooks/overrides or schema validators (`Player.teampreview`, battle-finished callback, HTTP handler methods, Pydantic validator) and are retained.
- A syntax-tree parameter scan finds unused arguments in abstract/client interface methods and overrides (`BaseGame.step`, `BaseLLMClient.chat` implementations, HTTP `log_message`); these signatures are required for polymorphism/protocol compatibility and are retained.
- No confirmed obsolete test-only behavior was found in the baseline scan. Keep tests that validate supported helper behavior even when their functions are internal.

## Completed Extraction and Verification

- `src/tactical_engine.py` is now a compatibility facade over `src/tactics/`: `models.py` owns shared dataclasses, `damage.py` owns damage/speed calculations, `evaluation.py` owns hazard/minimax helpers, and `analysis.py` owns battle scoring and team-role analysis.
- `src/showdown_game.py` is now a compatibility facade over `src/battle/`. The package separates adapter lifecycle (`game.py`, `lifecycle.py`), observation rendering, protocol parsing, server/team setup, order mapping, player bridge, and formatting helpers.
- Internal battle modules import the new tactical modules directly; `src/main.py` still uses the legacy Showdown facade as a supported entry point. The facade and domain paths are covered by `tests/test_source_compatibility.py`.
- The existing forced-switch regression now patches `src.battle.game.POKE_LOOP`, the module that owns `ShowdownGame.step()`, rather than the old facade.
- Source modules above 1,000 lines after extraction: none. `src/battle/game.py` is 836 lines; `src/tactical_engine.py` is a 61-line facade.
- Confirmed removals: the two persona line wrappers and the unused minimax parameter. No behavior-only tests were deleted.
- Compilation and the focused compatibility, core, tactical, agent-loop, scouting, guided-output, prompt-renderer, prompt-token benchmark, trace, preview, compact-memory, battle-knowledge, and ability/item suites pass. Showdown E2E remains optional and was not run because it requires a running local server.
