# AI Live Constitution

## Core Principles

### I. Game Environment Abstraction (`BaseGame`)
All game environments (`DummyBattleGame`, `ShowdownGame`, and future VGC/Doubles or screen-capture adapters) MUST implement `BaseGame` from `src/game.py`. The agent, renderer, preview server, and FFmpeg streamer (`src/agent.py`, `src/renderer.py`, `src/preview.py`, `src/streamer.py`) MUST remain decoupled from game-specific libraries such as `poke_env`.

### II. Deterministic Mechanics & LLM-Directed Decisions
Deterministic game data (types, effectiveness multipliers, move power, accuracy, PP, stats) and Layer-1 Minimax 2-ply tactical context (`src/tactical_engine.py`, `src/pokedex_knowledge.py`) MUST be computed directly from the game engine and static tables and passed explicitly in `Observation.text` — never guessed via trial-and-error RAG. For every turn with multiple legal actions, the configured LLM MUST make the strategic choice through `GameAgent.decide()`; tactical rankings MUST NOT bypass that decision. A forced single legal action may be executed directly, and malformed or unavailable LLM decisions MUST use a deterministic legal-action fallback. Standalone learned tactical policies and their training loops are out of scope. Match outcomes are recorded cleanly via `BattleStatsStore` (`src/knowledge.py`), while long-horizon strategy relies on Team Plan and Battle Scouting (`src/battle_scouting.py`).

### III. Backend-Agnostic LLM & Safe Action Guarantees
All LLM inference MUST pass through `BaseLLMClient` (`src/llm.py`). `GameAgent.decide()` (`src/agent.py`) MUST validate returned actions against `legal_actions` and fall back deterministically to `legal_actions[0]` on malformed JSON or network failures. Optional GPU/server libraries (`torch`, `transformers`, `fastapi`) MUST remain lazy-imported so local `--mock` and `--colab-url` modes run without heavy dependencies.

### IV. Non-Blocking 30fps Streaming & Thread Safety
`BaseGame.get_frame()` and `BaseGame.get_audio()` MUST never block on network I/O or LLM inference. Game implementations MUST manage their own internal synchronization (`threading.RLock` / `Condition`), and `poke-env` async loops MUST run on `POKE_LOOP` without blocking calls.

### V. Spec-Driven Scope Control
Before modifying architecture or adding features (such as Doubles/VGC or Team Builder), agents MUST follow Spec Kit (`spec.md` → `plan.md` → `tasks.md` under `.specify/` / `specs/`) so edits remain strictly within approved scope.

## Language & UX Standards

- **User-facing & Stream HUD**: Vietnamese (`src/renderer.py`, `src/agent.py` prompts/thoughts, `src/showdown_game.py` battle logs, CLI hints).
- **Code & Documentation**: English docstrings, comments, and identifiers; UTF-8 encoding everywhere.

## Verification Gates

Before considering any task complete:
1. Bytecode compilation passes: `.venv\Scripts\python -m compileall -q src colab_ai_server.py tests`
2. Core test suite passes: `.venv\Scripts\python tests\test_core.py`
3. When Showdown integration is touched, E2E test passes against local Showdown: `.venv\Scripts\python tests\test_showdown_e2e.py`
4. No unintended edits to unrelated modules outside the active task checklist.

## Governance

This constitution supersedes ad-hoc conventions in `ai-live`. Amendments require updating this file with a rationale and bumping the version below.

**Version**: 1.2.0 | **Ratified**: 2026-12-01 | **Last Amended**: 2026-12-05
