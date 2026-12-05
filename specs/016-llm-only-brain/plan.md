# Implementation Plan: LLM-Only Battle Brain

**Branch**: `016-llm-only-brain` | **Date**: 2026-12-05 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification in `specs/016-llm-only-brain/spec.md`.

## Summary

Remove the separate tactical neural policy and all autonomous decision shortcuts. On turns with multiple legal actions, route the observation and tactical context to `GameAgent.decide()` and validate its action. Preserve deterministic mechanics analysis and use a legal action only as a failure fallback. Keep tensor dependencies that are used solely by the supported local LLM backend.

## Technical Context

**Language/Version**: Python 3.11+ (workspace uses Python 3.13)

**Primary Dependencies**: Existing `poke-env`, Pillow, NumPy, requests, and configured LLM backends; PyTorch/Transformers remain optional for local LLM inference only.

**Storage**: Existing JSON memory, SQLite battle statistics, JSONL trace; remove standalone policy checkpoints and RL trajectory persistence.

**Testing**: `tests/test_core.py`, `tests/test_tactical_engine.py`, focused agent/loop tests, `compileall`, and optional Showdown E2E.

**Target Platform**: Windows local runtime and remote Colab/vLLM LLM deployments.

**Project Type**: Python application with CLI, Showdown game adapter, and livestream preview.

**Performance Goals**: No model inference for forced single-action turns; all decision-bearing turns use the configured LLM with existing asynchronous stream/render behavior retained.

**Constraints**: Keep `BaseGame` decoupled from `poke_env`; keep LLM validation and deterministic legal-action fallback; preserve tactical mechanics and LLM inference backends.

**Scale/Scope**: One battle agent and the existing tests/docs; no new persistent entities or APIs.

## Constitution Check

- Principle I: Pass. `BaseGame` remains untouched and decoupled from `poke_env`.
- Principle II: Pass after amendment. Mechanics and tactical scores remain factual context; LLM selects decision-bearing actions; deterministic fallback is used only when needed.
- Principle III: Pass. LLM inference remains behind `BaseLLMClient`; returned actions remain validated and failure fallback remains legal.
- Principle IV: Pass. Rendering and game frame/audio paths remain non-blocking; existing worker-thread boundaries remain.
- Principle V: Pass. This change uses the Spec Kit artifacts before implementation.

## Project Structure

### Documentation (this feature)

```text
specs/016-llm-only-brain/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
└── tasks.md
```

### Source Code (repository root)

```text
src/
├── agent.py
├── config.py
├── main.py
├── showdown_game.py
└── tactical_engine.py
tests/
├── test_core.py
├── test_tactical_engine.py
└── focused agent/loop tests
scripts/
└── eval_battles.py
README.md
docs/architecture/
```

**Structure Decision**: Modify existing Python modules and tests only. Remove the standalone policy module, its dedicated tests/trainer, and saved policy checkpoints. No new runtime module or external contract is needed.

## Complexity Tracking

No constitution violations or additional architectural layers are introduced.

## Approved Follow-up: LLM Input and Output Refactor

This follow-up extends the battle-input pipeline without restoring the removed RL policy. Keep `[HEUR #k]` as the tactical advisor label and add `advisor_tags: list[str]` to action candidates. Target vLLM first through its OpenAI-compatible `json_schema` response format; add Pydantic v2 as a runtime dependency when the schema phase begins, with no Ollama client in this scope.

- **Phase 1 — State facts (authorized now):** Add own-active `tera_type`, preserve 1 HP as at least 1%, show estimated opponent Speed bounds with `UNCERTAIN` when a hidden Choice Scarf is possible, expose move priority, entry-hazard damage/death-on-switch, and up to five ranked Randbats move candidates. Do not write protocol parsers for toxic/protect/substitute counters.
- **Phase 2 — Prompt/action rendering:** Separate complete JSON debug state from a deduplicated flat Markdown prompt; map legal actions to short IDs, retain predictably poor actions with explanations, and fit sections under 1,400 estimated tokens. Log actual vLLM `usage.prompt_tokens` in trace.
- **Phase 3 — Guided decisions and guardrails:** Build dynamic Pydantic schemas without `should_update_plan`, ordering `threat_analysis`, `candidate_comparison`, `action_id`, then required `updated_plan` only when `REPLAN_TRIGGER=YES`. Triggers: turn 1; win-con faints, falls below 30% HP, or gets a critical status; opponent reveals Tera or a new hard counter; or over 6 turns since the last plan update. If the plan is invalid/missing but the action is valid, execute the action and retain the prior plan/trigger. Add switch-loop detection, vLLM settings (temperature 0.15–0.25, 8–10s timeout, ~450 max tokens), and safe fallback to `[HEUR #1]` (prefer a switch without lethal entry hazards).
- **Phase 4 — Verification:** Test schema/action mapping, malformed/truncated output behavior, and prompt token budgets; provide a live vLLM benchmark for actual prompt-token usage. Regression tests and benchmark tooling are implemented; live measurements require a configured endpoint.

Phases 1–4 implementation and offline verification are complete. Live Phase 4 token measurements remain pending a configured vLLM endpoint.
