---
description: "Checklist triển khai Spec 007 — Web Broadcast Preview & Reactive PNGTuber HUD"
---

# Tasks: Web Broadcast Preview & Reactive PNGTuber HUD (007)

**Input**: [spec.md](spec.md), [plan.md](plan.md)
**Trạng thái**: Đã hoàn tất & kiểm thử.

---

## Phase 1: Bộ sprite PNGTuber 4 biểu cảm — `US2`

- [x] T001 [US2] Sinh 4 ảnh anime AI VTuber đồng nhất nhân vật trên nền chroma `#00FF00` (`idle`, `thinking`, `hype`, `panic`) qua `image-generator`
- [x] T002 [US2] Tạo `scripts/chroma_key_vtuber.py` và chạy tách nền xuất `assets/vtuber/{idle,thinking,hype,panic}.png` (768×768 RGBA), kiểm tra trực quan bằng `read_file`

## Phase 2: Giao diện Web Broadcast 16:9 (`src/preview_ui/`) — `US1`, `US3`

- [x] T003 [US1][US3] Tạo `src/preview_ui/index.html`, `src/preview_ui/styles.css`, `src/preview_ui/app.js` (Left Game Stage, Toast Stack, YouTube Subtitle highlight, Manga Thought Bubble, Reactive PNGTuber Stage, OBS `?obs=1`/`T`, Demo Sandbox `D`)

## Phase 3: Backend Preview Server & Wiring (`src/preview.py`, `src/main.py`) — `US1`, `US2`, `US3`, `US4`

- [x] T004 [US1][US2][US4] Nâng cấp `src/preview.py`: thêm `infer_vtuber_mood()`, `update_game_frame()`, `update_state()`, `push_toast()`, các route `/`, `/legacy`, `/static/*`, `/assets/vtuber/*`, `/api/state`, `/game.mjpg`, chặn path traversal
- [x] T005 [US2][US3] Cập nhật `src/main.py`: đẩy `thinking_cues` trước `agent.decide()`, đẩy toast lộ bài địch & bài học mới, đẩy `update_game_frame` và `update_state` trong vòng lặp chính

## Phase 4: Kiểm thử, Tài liệu & Verification Gates — `US1`, `US2`, `US3`, `US4`

- [x] T006 [US1][US2][US4] Tạo `tests/test_preview_broadcast.py` kiểm tra `infer_vtuber_mood()`, tất cả route HTTP, `/api/state`, và chặn path traversal
- [x] T007 [P] Tạo `docs/architecture/decisions/ADR-008-vtuber-web-broadcast-preview.md` và cập nhật `docs/architecture/design-system.md`, `docs/architecture/modules/streaming-pipeline.md`
- [x] T008 Chạy verification gates (`compileall`, 7 bộ test, kiểm tra live `http://localhost:8080` bằng browser subagent, `gen_map.py`) và cập nhật Spec 007 thành `Implemented`
