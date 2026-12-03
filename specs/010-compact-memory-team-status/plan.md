# Implementation Plan: Compact Memory & Team Status (`010-compact-memory-team-status`)

## Architecture Alignment (Constitution Check)

- **Principle I (`BaseGame` Decoupling)**: `src/agent.py` và `src/main.py` vẫn hoàn toàn không phụ thuộc `poke_env`. Toàn bộ logic format `SỔ TRINH SÁT ĐỊCH` và `Dự bị đội ta` nằm ở `src/battle_scouting.py` và `src/showdown_game.py`.
- **Principle II (Deterministic Mechanics vs. Tactics)**: Item, Ability, Status của Pokémon dự bị đội ta và trạng thái sống/ngất của cả 2 đội được đọc trực tiếp từ object `poke_env`.
- **Principle III (Safe Action Guarantees)**: `DEFAULT_SYSTEM_PROMPT` giữ cấu trúc JSON an toàn, `parse_json_loose()` và `_match_legal_action()` không thay đổi.

## Module Changes

1. `src/agent.py`:
   - Bỏ `"subgoal"` khỏi template JSON trong `DEFAULT_SYSTEM_PROMPT` và khỏi prompt hints (`replan_active`, `enable_thinking`).
   - Bỏ `Mục tiêu trước mắt:` khỏi `_build_messages()`.
   - Trong `_record_turn()`: đổi `compact_user` thành `f"Lượt {self.memory.step_count + 1}: chọn {decision.action}"` (vẫn giữ `if decision.subgoal:` để tương thích ngược).
2. `src/main.py`:
   - HUD `subgoal` / `notes` ưu tiên `agent.memory.team_plan.get("strategy") or agent.memory.current_subgoal or agent.memory.grand_goal`.
3. `src/battle_scouting.py`:
   - `scout_line()`: trả ngay `f"{mon.species} ({_fmt_types(mon)}) [NGẤT]"` nếu `mon.fainted`; bỏ mô tả dài và `fmt_stats_brief`; chỉ in `Đe doạ ta:`/`Ta đánh:` khi `not is_active`; giới hạn `Chiêu có thể` `[:5]` cho dự bị (`[:8]` cho active).
4. `src/showdown_game.py`:
   - Trong `_format_battle()`: nâng cấp dòng `Dự bị` thành `Dự bị đội ta (còn X/Y sống): ...` kèm `TT:`, `Item:`, `Ab:`, `risk`, `best_move` và `| Đã ngất: ...`.
5. `README.md` & `docs/architecture/`: Cập nhật đồng bộ và chạy `scripts/gen_map.py`.
6. `tests/test_compact_memory_team_status.py` (NEW): Test đầy đủ cho cả 3 User Stories.
