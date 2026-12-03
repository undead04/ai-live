# ADR-005: Kiến thức Ability & Item hai tầng (Showdown Text + Rule toán học)

- **Trạng thái**: Accepted
- **Ngày**: 2026-12-01
- **Phạm vi**: `scripts/export_showdown_text.py`, `data/showdown/*.json`, `src/pokedex_knowledge.py`, `src/showdown_game.py`

## Bối cảnh
`poke_env.data.GenData` chỉ cung cấp `pokedex`, `moves`, `natures`, `learnset` và `type_chart`, **không có** dữ liệu `abilities` hay `items`. Trước đây `src/pokedex_knowledge.py` chỉ có ~33 Ability viết tay trong `ABILITY_NOTES` và hoàn toàn thiếu giải thích/tính toán cho Held Item (`Choice Scarf`, `Air Balloon`, `Iron Ball`, ...).

## Quyết định
Áp dụng kiến trúc 2 tầng cho cả Ability và Item:
1. **Tầng 1 — Mô tả văn bản phủ 100% (`data/showdown/{abilities,items}.json`)**:
   - Dùng [scripts/export_showdown_text.py](../../../scripts/export_showdown_text.py) trích xuất toàn bộ `AbilitiesText` (~322) và `ItemsText` (~587) từ repo `pokemon-showdown` local ra JSON UTF-8 commit sẵn trong repo.
   - `describe_ability()` và `describe_item()` ưu tiên trả về ghi chú tiếng Việt ngắn gọn (`ABILITY_NOTES` / `ITEM_NOTES`) nếu có, ngược lại tự động fallback sang `shortDesc` từ Showdown JSON; nếu thiếu file JSON thì trả về `""` không crash.
2. **Tầng 2 — Rule tính toán tất định trong Python**:
   - `ITEM_SPEED_MULT`: `choicescarf` (`×1.5`), `ironball` (`×0.5`) tích hợp vào `compare_speed()`.
   - `ITEM_TYPE_IMMUNITIES`: `airballoon` miễn nhiễm `GROUND` trong `effective_move_multiplier()` và `defensive_risk()` (không bị `Mold Breaker` xuyên).
   - `GROUNDING_ITEMS`: `ironball` ép tiếp đất, hủy miễn nhiễm `GROUND` từ `Levitate` và `Air Balloon`.

## Hệ quả
- **Tích cực**: Phủ 100% mô tả Ability & Item cho LLM đọc mà runtime không cần Node.js hay clone Showdown; các biến số chiến thuật quan trọng (`Choice Scarf`, `Air Balloon`, `Iron Ball`) được tính toán chính xác bằng Python.
- **Đánh đổi**: Khi Showdown cập nhật gen/item mới, cần chạy lại `scripts/export_showdown_text.py` để làm mới `data/showdown/*.json`.
