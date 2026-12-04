# Implementation Plan: AI Ranked Ladder Mode & Clean Showdown Stage

**Branch**: `013-ai-ranked-ladder` | **Date**: 2026-12-04 | **Spec**: [spec.md](file:///c:/UIT/Lab/game/ai-live/specs/013-ai-ranked-ladder/spec.md)

## Summary

Implement Ranked (Ladder) play on official Pokémon Showdown (`ShowdownServerConfiguration`) and local Showdown servers, supporting both Singles Random Battle and custom-team Singles formats (`ConstantTeambuilder` + `teampreview`), with Turn Timer protection, inter-match cooldown, opponent chat isolation, optional max-battles session limits, clean `/cancelsearch` shutdown, and removal of the victory/result overlay on the Web Studio Showdown stage without adding ELO HUD widgets.

## Constitution Alignment

- **I. Game Environment Abstraction (`BaseGame`)**: `src/game.py` remains completely decoupled from `poke_env`. Only two generic, library-agnostic hooks (`is_session_complete()`, `session_error()`) are added to `BaseGame`.
- **II. Static Mechanics Lookup vs. Self-Learning Tactics**: No changes to tactical lookup or KB mechanics; match learning continues via `learn_from_result()`.
- **III. Backend-Agnostic LLM & Safe Action Guarantees**: Turn Timer timeout fallback uses the deterministic tactical `recommended_action` (or first legal action) without changing `BaseLLMClient`.
- **IV. Non-Blocking 30fps Streaming & Thread Safety**: `get_frame()`, `get_audio()`, and `get_battle_protocol()` stay strictly non-blocking; all Showdown WebSocket/ladder calls run on `POKE_LOOP` guarded by `self._lock` / `self._cond`.
- **V. Spec-Driven Scope Control**: All edits stay strictly inside `specs/013-ai-ranked-ladder/`, `src/config.py`, `.env.example`, `src/game.py`, `src/showdown_game.py`, `src/main.py`, `src/preview_ui/showdown_stage.html`, `tests/test_preview_broadcast.py`, and `tests/test_ranked_ladder.py`.

## Module Changes

1. **`src/config.py` & `.env.example`**:
   - Add `showdown_password`, `showdown_team_path`, `showdown_turn_timeout_sec` (default `45.0`), `showdown_ladder_cooldown_sec` (default `5.0`), and `showdown_max_battles` (default `0`).
   - Document ranked env vars in `.env.example`.
2. **`src/game.py`**:
   - Add `is_session_complete(self) -> bool` (default `False`) and `session_error(self) -> str` (default `""`) to `BaseGame`.
3. **`src/showdown_game.py`**:
   - Add `_resolve_server_configuration()`, `_is_official_server_url()`, `_format_requires_team()`, `_load_custom_team()`, and `_select_teampreview_order()`.
   - Update `_LLMBridgePlayer` to handle `teampreview()`, `asyncio.wait_for` Turn Timer fallback in `choose_move()`, and fatal error interception (`|nametaken|`, team rejection/auth `|popup|`) without ever printing passwords or sending/forwarding chat.
   - Update `ShowdownGame` to support `opponent="ladder"`, official/local server resolution, custom team loading, per-battle cooldown, `max_battles` tracking, stale-token turn protection in `observe()`/`step()`, chat filtering in `get_battle_protocol()`, `/cancelsearch` in `close()`, and `is_session_complete()`/`session_error()`.
4. **`src/main.py`**:
   - Pass ranked config fields in `_build_game(config)`.
   - Remove `preview.set_battle_transition({...})` activation from `_finish_battle_and_reset()`.
   - Stop cleanly in `run()` when `game.is_session_complete()` is True (while idle).
   - Add `"ladder"` to `--opponent` and add `--server`, `--team`, `--max-battles`, `--turn-timeout`, `--ladder-cooldown` CLI flags.
5. **`src/preview_ui/showdown_stage.html`**:
   - Remove `#battle-result-overlay` markup, CSS, and JS overlay rendering while keeping `battle.js`, `#waiting-overlay`, `#mjpeg-fallback`, and protocol polling intact.
6. **Tests (`tests/test_ranked_ladder.py`, `tests/test_preview_broadcast.py`)**:
   - Add comprehensive unit tests covering server URL resolution, credential validation, team loading, Team Preview order, Turn Timer fallback + stale token protection, chat filtering, session completion/fatal errors, and clean stage HTML without result overlay or ELO widgets.
