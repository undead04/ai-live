---
description: "Checklist triển khai Spec 002 — Tri thức Tĩnh (Ability, Chỉ số, Chiêu thức), Đổi Pokémon & Nền tảng Team Builder"
---

# Tasks: Nâng cấp Tri thức Tĩnh & Nền tảng Team Builder (002)

**Input**: [spec.md](spec.md), [plan.md](plan.md)
**Trạng thái**: Đã hoàn tất & kiểm thử.

---

## Phase 1: Module tri thức Pokédex dùng chung (`src/pokedex_knowledge.py`) — `US1`, `US2`, `US3`

- [x] T001 [US3] Tạo `src/pokedex_knowledge.py` với bảng `ABILITY_TYPE_IMMUNITIES`, `ABILITY_TYPE_RESISTANCES`, `ABILITY_NOTES`, `MOLD_BREAKER_ABILITIES` và hàm `describe_ability(ability_id)`
- [x] T002 [US3] Cài đặt `effective_move_multiplier(move, attacker, defender)` trong `src/pokedex_knowledge.py` (xét hệ + Ability đã lộ + cảnh báo `possible_abilities` + `goodasgold` + xuyên Ability từ `moldbreaker`/`teravolt`/`turboblaze`)
- [x] T003 [US1][US2] Cài đặt `fmt_move_effects(mv)`, `fmt_stats_brief(mon, is_own)`, `compare_speed(me, opp)`, `defensive_risk(defender, attacker)` và `best_move_summary(mon, opp)` trong `src/pokedex_knowledge.py`
- [x] T004 [US3] Cài đặt `summarize_pokemon_profile(species, gen=9)` trong `src/pokedex_knowledge.py` làm nền tảng tra cứu cho AI Team Builder sau này

## Phase 2: Tích hợp vào Showdown & Prompt (`src/showdown_game.py`, `src/agent.py`) — `US1`, `US2`, `US3`, `US4`

- [x] T005 [US1][US2][US3] Cập nhật `src/showdown_game.py`: thêm `_build_label_map` (xếp `move:` trước `switch:`) và cập nhật `_format_battle()` dùng `src/pokedex_knowledge.py` (Ability/possible_abilities, stats + so sánh Speed, STAB, hiệu ứng chiêu, cảnh báo Ability, rủi ro phòng thủ & đòn tốt nhất trên dự bị, hệ đội địch, gợi ý Tera)
- [x] T006 [US4] Cập nhật `DEFAULT_SYSTEM_PROMPT` trong `src/agent.py` với nguyên tắc chiến thuật ngắn gọn (Speed, STAB/khắc hệ, né Ability miễn nhiễm, đổi con có mục đích & chống đổi 2 lượt liên tiếp, Status/Protect/Tera), giữ nguyên schema JSON

## Phase 3: Kiểm thử & Cập nhật bản đồ (`tests/`, `docs/`)

- [x] T007 [US1][US2][US3] Tạo `tests/test_battle_knowledge.py` kiểm tra `rotomwash` (Levitate vs Earthquake), `bronzong` (cảnh báo possible `levitate`), `gholdengo` (Good as Gold vs Status), `moldbreaker` xuyên Ability, `fmt_move_effects`, `fmt_stats_brief`, `defensive_risk`, `best_move_summary`, `_build_label_map`, `summarize_pokemon_profile`, và case `opp is None`
- [x] T008 Chạy verification gates: `compileall`, `tests/test_core.py`, `tests/test_battle_knowledge.py`, và chạy lại `scripts/gen_map.py` (sinh lại `docs/architecture_map.html`)
