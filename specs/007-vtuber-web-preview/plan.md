# Implementation Plan: Web Broadcast Preview & Reactive PNGTuber HUD (007)

**Branch**: `007-vtuber-web-preview` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

## Summary

Nâng cấp `LivePreviewServer` (`src/preview.py`) thành Web Broadcast Studio 16:9 60fps tại `src/preview_ui/{index.html,styles.css,app.js}`, đi kèm bộ 4 sprite PNGTuber tách nền trong suốt tại `assets/vtuber/{idle,thinking,hype,panic}.png` (sinh bằng `image-generator` + xử lý nền bằng `scripts/chroma_key_vtuber.py`), cơ chế truyền `thinking_cues`, `mood`, `/game.mjpg` và event `toasts` từ `src/main.py`.

## Technical Context

- **Language/Version**: Python 3.13 + Vanilla HTML5/CSS3/ES6 (zero external dependencies)
- **Assets**: 4 sprite RGBA `768×768` trong `assets/vtuber/` (`idle.png`, `thinking.png`, `hype.png`, `panic.png`)
- **HTTP Endpoints (`src/preview.py`)**: `/`, `/legacy`, `/static/<file>`, `/assets/vtuber/<file>`, `/api/state`, `/game.mjpg`, `/stream.mjpg`
- **Testing**: 6 bộ test cũ + `tests/test_preview_broadcast.py` + kiểm tra trực quan qua `browser` subagent trên `http://localhost:8080`

## Constitution Check

- [x] **I. Tách rời `BaseGame` và `poke_env`**: `src/preview.py` và `src/preview_ui/*` hoàn toàn không import `poke_env`; `infer_vtuber_mood()` dùng thuần xử lý chuỗi trên `status`, `obs_text`, `thought`.
- [x] **II. Dữ liệu tĩnh vs Tự học**: Không can thiệp vào KB; chỉ hiển thị trực quan bài học và manh mối trinh sát.
- [x] **III. An toàn hành động & Lazy import**: Không thay đổi `BaseLLMClient` hay `LEGAL_ACTIONS`.
- [x] **IV. Non-blocking 30fps**: `update_game_frame()`, `update_state()`, `push_toast()` dùng `threading.Lock` cực nhẹ; không chặn main render loop.
- [x] **V. Đúng phạm vi Spec**: Chỉ đụng `assets/vtuber/*`, `scripts/chroma_key_vtuber.py`, `src/preview_ui/*`, `src/preview.py`, `src/main.py`, `tests/test_preview_broadcast.py`, và tài liệu `docs/architecture/`.

## Design Details

1. **Sprite Pipeline (`scripts/chroma_key_vtuber.py` → `assets/vtuber/*.png`)**:
   - Sinh ảnh anime bust-up trên nền xanh chroma `#00FF00` đồng nhất cùng 1 nhân vật cho 4 biểu cảm (`idle`, `thinking`, `hype`, `panic`).
   - Script `chroma_key_vtuber.py` flood-fill từ viền kết hợp khử ám xanh (green spill suppression) và làm mịn biên alpha, chuẩn hóa `768×768` RGBA.
2. **Web Broadcast UI (`src/preview_ui/`)**:
   - `index.html`, `styles.css`, `app.js` dựng sân khấu 16:9: Left Game Stage (`/game.mjpg` + Toast Stack + YouTube Subtitle có typewriter & keyword highlight), Right VTuber Column (Manga Thought Bubble có sóng não & 2 bong bóng nhỏ + PNGTuber Stage 60fps + Demo Sandbox Drawer phím `D` + OBS mode `?obs=1`/`T`).
3. **Server & Wiring (`src/preview.py`, `src/main.py`)**:
   - `LivePreviewServer`: thêm `update_game_frame()`, `update_state()`, `push_toast()`, `infer_vtuber_mood()`, phục vụ `/api/state`, `/game.mjpg`, `/static/*`, `/assets/vtuber/*`, `/legacy` và chặn path traversal.
   - `src/main.py`: trích `thinking_cues` trước khi gọi `agent.decide()`, đẩy toast khi phát hiện `"lộ Item "`/`"lộ Ability "` trong `battle_log()` hoặc khi AI thắng/thua/học bài mới.
4. **Tests & Docs**:
   - `tests/test_preview_broadcast.py`: test `infer_vtuber_mood()`, test tất cả HTTP routes, JSON state, và path traversal 404.
   - `ADR-008-vtuber-web-broadcast-preview.md` + cập nhật `design-system.md` & `streaming-pipeline.md`.

## Verification Plan
1. Kiểm tra 4 file `assets/vtuber/{idle,thinking,hype,panic}.png` tồn tại, định dạng RGBA có alpha và soi trực quan bằng `read_file`.
2. `.venv\Scripts\python -m compileall -q src colab_ai_server.py tests scripts`
3. Chạy toàn bộ 7 suite test (`test_core`, `test_battle_knowledge`, `test_kb_anti_poisoning`, `test_ability_item_knowledge`, `test_battle_session_scouting`, `test_agent_trace_verify`, `test_preview_broadcast`).
4. Kiểm tra live `http://localhost:8080` bằng `browser` subagent (Model `"flash"`).
5. Chạy `.venv\Scripts\python scripts\gen_map.py`.
