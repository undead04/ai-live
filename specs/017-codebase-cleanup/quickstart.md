# Quickstart: Dead-Code Cleanup and Source Modularization

## Prerequisites

- Use the repository virtual environment at `.venv`.
- Preserve all pre-existing worktree changes; do not reset or restore unrelated files.
- Start the local Pokémon Showdown server only for the optional E2E test.

## Baseline

Before refactoring, compilation and the core, tactical, agent-loop, scouting, guided-output, and prompt-renderer test scripts pass.

## Validate Each Migration Batch

1. Run the focused test files for the moved or removed behavior:
   ```powershell
   .venv\Scripts\python tests\<focused_test>.py
   ```
2. Verify legacy and new import paths:
   ```powershell
   .venv\Scripts\python tests\test_source_compatibility.py
   ```
3. Run core and tactical regressions:
   ```powershell
   .venv\Scripts\python tests\test_core.py
   .venv\Scripts\python tests\test_tactical_engine.py
   ```
4. Compile source, tests, scripts, and the Colab server:
   ```powershell
   .venv\Scripts\python -m compileall -q src colab_ai_server.py tests scripts
   ```
5. When the local Showdown server is available, run:
   ```powershell
   .venv\Scripts\python tests\test_showdown_e2e.py
   ```

## Expected Outcomes

- Imports through retained top-level module paths continue to work.
- Removed symbols and parameters have no unresolved supported callers.
- Supported behavior tests remain and pass.
- Responsibility-oriented modules contain extracted code without duplicating implementations.
- No `src/` Python module exceeds 1,000 lines after the selected extractions.

## Completed Verification

The following focused suites passed after the extraction:

- `test_source_compatibility.py`, `test_core.py`, and `test_tactical_engine.py`
- `test_agent_loop_b2.py`, `test_battle_session_scouting.py`, and `test_compact_memory_team_status.py`
- `test_guided_output.py`, `test_prompt_renderer.py`, `test_prompt_token_benchmark.py`, and `test_agent_trace_verify.py`
- `test_preview_broadcast.py`, `test_battle_knowledge.py`, and `test_ability_item_knowledge.py`
- `.venv\Scripts\python -m compileall -q src colab_ai_server.py tests scripts`

The optional Showdown E2E test was not run because it requires a local server.
