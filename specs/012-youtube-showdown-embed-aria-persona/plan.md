# Implementation Plan: YouTube-Ready Minimalist Preview, Official Pokémon Showdown Embed, & Aria VTuber Persona (012)

**Branch**: `012-youtube-showdown-embed-aria-persona` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

## Summary

Nâng cấp Web Preview (`http://localhost:8080`) thành màn hình phát sóng YouTube/OBS 16:9 tối giản với hai vùng duy nhất: khung game Pokémon Showdown thật (~78% bên trái) qua iframe same-origin `/showdown-stage` nối tới `/api/battle-protocol`, và cột VTuber gọn (~22% bên phải) gồm bong bóng thoại tiếng Việt + Aria PNGTuber 4 biểu cảm; đồng thời tách `src/persona.py` định nghĩa nhân vật **Aria** và cập nhật `DEFAULT_SYSTEM_PROMPT`.

## Technical Context

- **Language/Version**: Python 3.13 + Vanilla HTML5/CSS3/ES6 + official Pokémon Showdown client (`play.pokemonshowdown.com/js/battle.js`, `battle.css`)
- **New Module**: `src/persona.py` (`CharacterPersona`, `ARIA_PERSONA`, `DEFAULT_PERSONA`)
- **HTTP Endpoints (`src/preview.py`)**: `/`, `/showdown-stage`, `/api/battle-protocol`, `/api/state`, `/game.mjpg`, `/stream.mjpg`, `/legacy`, `/static/<file>`, `/assets/vtuber/<file>`
- **Testing**: `tests/test_preview_broadcast.py`, `tests/test_core.py`, toàn bộ bộ unit test hiện có, `compileall`, và kiểm tra trực quan qua `browser` subagent trên `http://localhost:8080`.

## Constitution Check

- [x] **I. Tách rời `BaseGame` và `poke_env`**: `BaseGame` chỉ thêm optional hook `get_battle_protocol() -> Optional[Dict[str, Any]]`; `src/preview.py` và `src/preview_ui/*` không import `poke_env`.
- [x] **II. Dữ liệu tĩnh vs Tự học**: Giữ nguyên KB/tactical engine; `DEFAULT_SYSTEM_PROMPT` giữ đầy đủ Sổ Tay Chiến Thuật Tầng 1.
- [x] **III. An toàn hành động & Lazy import**: Giữ nguyên schema JSON `{"thought", "action"}` và `LEGAL_ACTIONS` validation.
- [x] **IV. Non-blocking 30fps**: `get_battle_protocol()`, `update_battle_protocol()`, `_get_protocol_delta_bytes()` đều dùng lock nhẹ, không I/O mạng trong vòng lặp render.
- [x] **V. Đúng phạm vi Spec**: Chỉ chạm `specs/012-*`, `src/persona.py`, `src/agent.py`, `src/llm.py`, `src/game.py`, `src/showdown_game.py`, `src/preview.py`, `src/main.py`, `src/preview_ui/*`, và `tests/test_preview_broadcast.py`.

## Design Details

1. **Persona (`src/persona.py` -> `src/agent.py`, `src/llm.py`, `src/main.py`, `src/preview.py`)**:
   - `CharacterPersona` dataclass + `ARIA_PERSONA` với giọng gamer girl Gen-Z (tên Aria, xưng `"mình"`/`"Aria"`, gọi viewer `"cả nhà"`/`"mấy bạn"`), giữ nguyên 100% quy tắc chiến thuật Tầng 1 trong `build_system_prompt()`.
2. **Protocol Stream (`src/game.py`, `src/showdown_game.py`)**:
   - `DummyBattleGame` phát sinh chuỗi protocol Gen 9 chuẩn (`|gametype|`, `|player|`, `|switch|`, `|move|`, `|-damage|`, `|faint|`, `|turn|`, `|win|`).
   - `ShowdownGame.get_battle_protocol()` chuyển `battle._replay_data` thành dòng protocol không chặn, tự bổ sung `|win|`/`|tie|` khi trận kết thúc.
3. **Preview Server & Showdown Stage (`src/preview.py`, `src/preview_ui/showdown_stage.html`, `src/main.py`)**:
   - `/api/battle-protocol?battle_id=...&since=...` trả delta lines hoặc `reset: true`.
   - `showdown_stage.html` nạp `battle.css`/`battle.js`, scale mượt `.battle` (640×360) + `.battle-log` tối giản theo chiều cao/rộng iframe, tự fallback sang `/game.mjpg` nếu offline.
4. **Minimalist 16:9 YouTube Layout (`src/preview_ui/{index.html,styles.css,app.js}`)**:
   - Xóa studio bar, header telemetry, toast stack, subtitle đè lên game.
   - Grid `78% 22%`: trái là `#showdown-frame` (nhấn `V` để chuyển `/game.mjpg`), phải là `.speech-bubble` (tên `ARIA`, sóng não, action pill gọn, typewriter tiếng Việt) + `.vtuber-stage` 4 biểu cảm.

## Verification Plan

1. `.venv\Scripts\python -m compileall -q src colab_ai_server.py tests scripts`
2. Chạy toàn bộ unit tests trong `tests/` (kể cả `test_preview_broadcast.py` đã bổ sung test cho `/showdown-stage`, `/api/battle-protocol`, `DummyBattleGame.get_battle_protocol()`, layout mới, và `DEFAULT_PERSONA`).
3. Khởi chạy `.venv\Scripts\python -m src.main --mock` tạm thời và dùng `browser` subagent (`Model="flash"`) kiểm tra trực quan `http://localhost:8080`.
