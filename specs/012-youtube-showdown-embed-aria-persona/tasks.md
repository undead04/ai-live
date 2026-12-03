---
description: "Checklist triển khai Spec 012 — YouTube Minimalist Preview, Showdown Embed & Aria Persona"
---

# Tasks: YouTube-Ready Minimalist Preview, Official Pokémon Showdown Embed, & Aria VTuber Persona (012)

**Input**: [spec.md](spec.md), [plan.md](plan.md)
**Trạng thái**: Đã hoàn tất code & kiểm thử đơn vị/HTTP (webview browser chưa gắn để chụp ảnh trực tiếp).

---

## Phase 1: Nhân vật Aria & System Prompt — `US3`

- [x] T001 [US3] Tạo `src/persona.py` định nghĩa `CharacterPersona`, `ARIA_PERSONA`, `DEFAULT_PERSONA` (tên, tính cách, cách xưng hô, lời chào/thắng/thua, `build_system_prompt()`)
- [x] T002 [US3] Cập nhật `src/agent.py` dùng `DEFAULT_PERSONA.build_system_prompt()` cho `DEFAULT_SYSTEM_PROMPT` và cập nhật `src/llm.py` (`MockLLMClient._SAMPLE_THOUGHTS`) theo giọng Aria

## Phase 2: Luồng Protocol Pokémon Showdown — `US1`

- [x] T003 [US1] Thêm `BaseGame.get_battle_protocol()` và phát sinh Showdown protocol trong `DummyBattleGame` (`src/game.py`)
- [x] T004 [US1] Triển khai `ShowdownGame.get_battle_protocol()` không chặn từ `battle._replay_data` (`src/showdown_game.py`)

## Phase 3: Preview Server, Showdown Stage & Main Wiring — `US1`, `US2`, `US4`

- [x] T005 [US1][US3][US4] Cập nhật `src/preview.py`: thêm `/showdown-stage`, `/api/battle-protocol` (delta + reset), `update_battle_protocol()`, `character_name`, mở rộng từ khóa `infer_vtuber_mood()`
- [x] T006 [US1][US3] Cập nhật `src/main.py`: đồng bộ `DEFAULT_PERSONA` (greeting, win/loss lines, `character_name`) và đẩy `game.get_battle_protocol()` tới `LivePreviewServer`
- [x] T007 [US1][US4] Tạo `src/preview_ui/showdown_stage.html` nhúng client Showdown gốc (`battle.js` + `battle.css`), auto-scale theo viewport và fallback sang `/game.mjpg` khi offline

## Phase 4: Giao diện YouTube 16:9 Tối Giản — `US2`, `US4`

- [x] T008 [US2][US4] Thiết kế lại `src/preview_ui/index.html`, `src/preview_ui/styles.css`, `src/preview_ui/app.js`: bỏ studio bar/header/toast/subtitle đè game, bố cục 78% game trái + 22% cột phải (bong bóng thoại gọn + Aria PNGTuber), giữ hotkey `D`/`M`/`V`/`F`/`R`

## Phase 5: Kiểm thử & Xác minh — `US1`, `US2`, `US3`, `US4`

- [x] T009 [US1][US2][US3][US4] Bổ sung test trong `tests/test_preview_broadcast.py` cho `/showdown-stage`, `/api/battle-protocol`, `DummyBattleGame.get_battle_protocol()`, layout tối giản và `DEFAULT_PERSONA`
- [x] T010 Chạy `compileall`, toàn bộ 11 bộ test đơn vị trong `tests/`, `scripts/gen_map.py`, và kiểm tra HTTP endpoints live (`http://127.0.0.1:8080`, `/api/state`, `/api/battle-protocol`, `/showdown-stage`)
