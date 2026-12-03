---
description: "Checklist triển khai Spec 003 — Chống Nhiễm Độc Kho Tri Thức (KB Anti-Poisoning)"
---

# Tasks: Chống Nhiễm Độc Kho Tri Thức (003)

**Input**: [spec.md](spec.md), [plan.md](plan.md)
**Trạng thái**: Đã hoàn tất & kiểm thử.

---

## Phase 1: Nâng cấp Storage & Scoring trong `src/knowledge.py` — `US1`, `US3`, `US4`

- [x] T001 [US3] Thêm bảng `battles` vào `_init_schema()` cùng `record_battle()` và `get_battle_stats()` trong `src/knowledge.py`
- [x] T002 [US1][US3][US4] Sửa `record_lesson()` bỏ tự cộng `+0.4` khi trùng lặp, hạ `init_score` của `reflection` xuống `2.0`, thêm `retrieve_with_ids()`, `reinforce_ids()`, và `clear_lessons()` trong `src/knowledge.py`

## Phase 2: Bộ đệm theo trận, Bộ lọc khắc hệ & Prompt trong `src/agent.py`, `src/main.py` — `US1`, `US2`, `US3`, `US4`

- [x] T003 [US1][US2][US3] Thêm `_is_type_chart_claim()`, bộ đệm `_episode_lessons` / `_episode_retrieved_ids` trong `GameAgent` và cập nhật `learn_from_result()` chỉ lưu bài học khi thắng + gán điểm theo `rule_id` đã truy xuất trong `src/agent.py`
- [x] T004 [US4] Cập nhật `DEFAULT_SYSTEM_PROMPT` trong `src/agent.py` (mặc định `"lesson": ""`, cấm viết về khắc hệ) và thêm cờ `--reset-kb` + log thống kê thắng/thua trong `src/main.py`

## Phase 3: Kiểm thử & Cập nhật bản đồ (`tests/`, `docs/`)

- [x] T005 [US1][US2][US3][US4] Tạo `tests/test_kb_anti_poisoning.py` kiểm tra: lặp bài học không tăng điểm, trận thua huỷ bài học tạm & trừ điểm `rule_id` đã dùng, trận thắng lưu bài học & cộng điểm, `_is_type_chart_claim()` chặn các câu sai thực tế, `battles` tách biệt khỏi RAG, và `clear_lessons()` giữ nguyên `fact`
- [x] T006 Chạy verification gates: `compileall`, `tests/test_core.py`, `tests/test_battle_knowledge.py`, `tests/test_kb_anti_poisoning.py`, và chạy lại `scripts/gen_map.py`
