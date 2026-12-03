# Implementation Plan: Structured Long-Term Memory (`011-structured-long-term-memory`)

## Architecture Alignment (Constitution Check)

- **Principle I (`BaseGame` Decoupling)**: Thêm `battle_telemetry() -> Dict[str, Any]` mặc định trả `{}` trên `BaseGame` ([src/game.py](../../../src/game.py)). `GameAgent` và `SelfLearningKnowledgeBase` chỉ làm việc với chuỗi/dict thuần (`situation_tags`, `opp_archetype`, `telemetry`), không import `poke_env`.
- **Principle II (Deterministic Mechanics vs. Self-Learning)**: Phân loại vai trò đội ta (`classify_own_team_roles`), phân loại kiểu team địch (`classify_opponent_archetype`), đếm telemetry đối thủ, và tag tình huống (`detect_situation_tags`) chạy tất định trong `src/tactical_engine.py` / `src/showdown_game.py`.
- **Principle III (Safe Action & Anti-Poisoning)**: Không sinh `"lesson"` giữa trận trong prompt mặc định; lọc tên loài Pokémon (`_contains_pokemon_species`) để ép bài học tổng quát hóa theo vai trò/cơ chế.

## Module Changes

1. `src/knowledge.py`: Thêm cột `tag` (có migration `ALTER TABLE`) vào `rules` và `pending_lessons`; lọc ưu tiên `tags` trong `retrieve_with_ids()`; thêm bảng `team_profiles` + `record_team_profile()`, `get_team_profile()`, `format_team_profile()`.
2. `src/tactical_engine.py`: Thêm `classify_own_team_roles()`, `classify_opponent_archetype()`, `detect_situation_tags()`.
3. `src/game.py` & `src/showdown_game.py`: Thêm `battle_telemetry()`, theo dõi số liệu đối thủ theo trận (`_opp_turns`, `_opp_switches`, `_opp_tactical_moves`, `_opp_tera_turn`), nhúng `classify_own_team_roles()` khi `needs_replan=True`, gắn `situation_tags` & `opp_archetype` vào `Observation.info`.
4. `src/agent.py`, `src/main.py`, `scripts/eval_battles.py`: Thêm `_contains_pokemon_species()`, `team_plan_history`, truyền `tags` + `opp_archetype` vào `decide()`, nâng cấp Plan-Outcome Reflection (`{"lessons": [{"tag": ..., "content": ...}]}`), truyền `telemetry` vào `learn_from_result()`.
5. `README.md` & `docs/architecture/`: Cập nhật đồng bộ và chạy `scripts/gen_map.py`.
6. `tests/test_long_term_memory.py` (NEW): Test migration, tag retrieval, `team_profiles`, `classify_own_team_roles`, `classify_opponent_archetype`, `_contains_pokemon_species`, và Plan-Outcome Reflection.
