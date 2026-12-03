---
description: "Checklist triển khai Spec 004 — Kiến thức Ability & Item hai tầng"
---

# Tasks: Kiến Thức Ability & Vật Phẩm Hai Tầng (004)

**Input**: [spec.md](spec.md), [plan.md](plan.md)
**Trạng thái**: Đã hoàn tất & kiểm thử.

---

## Phase 1: Xuất dữ liệu tĩnh từ Pokémon Showdown — `US5`

- [x] T001 [US5] Tạo script `scripts/export_showdown_text.py` xuất `AbilitiesText` & `ItemsText` từ `pokemon-showdown/dist/data/text/` ra `data/showdown/abilities.json` và `data/showdown/items.json`
- [x] T002 [US5] Chạy `scripts/export_showdown_text.py` để tạo `data/showdown/abilities.json` và `data/showdown/items.json`

## Phase 2: Tầng 1 & Tầng 2 trong `src/pokedex_knowledge.py` — `US1`, `US2`, `US3`, `US4`, `US5`

- [x] T003 [US1][US2][US5] Thêm `_load_text_db()` (có `lru_cache` và fallback khi thiếu file), `_truncate()`, `ITEM_NOTES`, `known_item()`, `describe_item()`, và cập nhật `describe_ability()` trong `src/pokedex_knowledge.py`
- [x] T004 [US3][US4] Thêm `ITEM_SPEED_MULT`, `ITEM_TYPE_IMMUNITIES`, `GROUNDING_ITEMS` và cập nhật `effective_move_multiplier()`, `defensive_risk()`, `compare_speed()` trong `src/pokedex_knowledge.py`

## Phase 3: Hiển thị Item trong `src/showdown_game.py` — `US1`, `US2`

- [x] T005 [US1][US2] Cập nhật `_format_battle()` trong `src/showdown_game.py` để dùng `known_item()` và `describe_item()` cho cả Pokémon phe ta lẫn Pokémon địch đã lộ item

## Phase 4: Kiểm thử & Tài liệu kiến trúc (`tests/`, `docs/`)

- [x] T006 [US1][US2][US3][US4][US5] Tạo `tests/test_ability_item_knowledge.py` kiểm tra toàn bộ hành vi Ability fallback, Item fallback, Choice Scarf / Iron Ball speed, Air Balloon / Iron Ball grounding, Mold Breaker vs Item, và thiếu JSON không crash
- [x] T007 [P] Tạo `docs/architecture/decisions/ADR-005-two-tier-ability-item-knowledge.md` và cập nhật `docs/architecture/modules/game-environments.md`, `docs/architecture/tech-stack.md`, cùng chỉnh lại mô tả Spec 003 trong `data-models.md`, `ADR-004`, `agent-and-memory.md`
- [x] T008 Chạy verification gates (`export_showdown_text.py`, `compileall`, `test_core.py`, `test_battle_knowledge.py`, `test_kb_anti_poisoning.py`, `test_ability_item_knowledge.py`, `scripts/gen_map.py`) và cập nhật trạng thái Spec 004
