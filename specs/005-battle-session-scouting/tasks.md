---
description: "Checklist triển khai Spec 005 — Phiên Theo Trận & Sổ Trinh Sát Đối Thủ"
---

# Tasks: Phiên Theo Trận & Sổ Trinh Sát Đối Thủ (005)

**Input**: [spec.md](spec.md), [plan.md](plan.md)
**Trạng thái**: Đã hoàn tất & kiểm thử.

---

## Phase 1: Xuất dữ liệu Gen 9 Random Battle Sets — `US2`

- [x] T001 [US2] Mở rộng `scripts/export_showdown_text.py` xuất thêm `data/showdown/randbats_gen9_sets.json` từ `data/random-battles/gen9/sets.json` và chạy xuất dữ liệu

## Phase 2: Sổ Trinh Sát Đối Thủ & Nhật ký trận đấu — `US2`, `US3`

- [x] T002 [US2][US3] Tạo `src/battle_scouting.py` với `randbats_info()`, `scout_line()`, `format_scouting_sheet()`, `snapshot_opponent_team()`, `diff_opponent_reveals()`
- [x] T003 [US1][US3] Thêm `BaseGame.battle_log()` và gắn `battle_tag` + `battle_log()` cho `DummyBattleGame` trong `src/game.py`
- [x] T004 [US2][US3] Cập nhật `src/showdown_game.py`: duy trì `_battle_log` (tối đa 80), `_opp_snap`, `_my_fainted`, `battle_log()`, và thay phần hiển thị cũ trong `_format_battle()` bằng `format_scouting_sheet()` + `Diễn biến trận (mới nhất cuối):`

## Phase 3: Phiên theo trận, Phản tư cuối trận & `pending_lessons` — `US1`, `US4`

- [x] T005 [US4] Thêm bảng `pending_lessons` và `record_pending_lesson()`, `promote_if_pending()`, `count_pending()`, cập nhật `clear_lessons()` trong `src/knowledge.py`
- [x] T006 [US1][US4] Cập nhật `src/agent.py`: thêm `episode_id` vào `AgentMemory`, nâng `session_summary` lên 600 ký tự, thêm `start_episode()`, `_reflect_on_battle()`, cập nhật `learn_from_result()` (xử lý cả thắng/thua + pending) và `DEFAULT_SYSTEM_PROMPT`
- [x] T007 [US1][US3] Cập nhật `src/main.py`: tự động gọi `agent.start_episode()` + reset `recent_actions` khi đổi `battle_tag`, và truyền `game.battle_log()` vào `agent.learn_from_result()`

## Phase 4: Kiểm thử, Tài liệu & Verification Gates

- [x] T008 [US1][US2][US3][US4] Tạo `tests/test_battle_session_scouting.py` kiểm thử đủ 7 kịch bản (session reset, pending/promote, reflection, scouting/randbats, diff reveals, fallback thiếu JSON, DummyBattleGame)
- [x] T009 [P] Tạo `docs/architecture/decisions/ADR-006-battle-session-and-scouting.md` và cập nhật `data-models.md`, `tech-stack.md`, `README.md`, `modules/{agent-and-memory,game-environments,streaming-pipeline}.md`
- [x] T010 Chạy toàn bộ verification gates (`export_showdown_text.py`, `compileall`, `test_core.py`, `test_battle_knowledge.py`, `test_kb_anti_poisoning.py`, `test_ability_item_knowledge.py`, `test_battle_session_scouting.py`, `test_showdown_e2e.py` nếu có port 8000, `scripts/gen_map.py`) và cập nhật Spec 005 thành `Implemented`
