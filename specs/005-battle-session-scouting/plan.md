# Implementation Plan: Phiên Theo Trận & Sổ Trinh Sát Đối Thủ (005)

**Branch**: `005-battle-session-scouting` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

## Summary

Nâng cấp hệ thống theo 4 trục đồng bộ:
1. **Phiên theo trận (`1 trận = 1 session`)**: Thêm `episode_id` vào `AgentMemory`, thêm `GameAgent.start_episode(episode_id)` để reset sạch trí nhớ ngắn hạn khi sang `battle_tag` mới (kể cả khi mở lại app), nâng trần `session_summary` lên `600` ký tự, và đồng bộ trong `src/main.py::think_worker`.
2. **Sổ Trinh Sát Đối Thủ (`src/battle_scouting.py`)**: Mở rộng `scripts/export_showdown_text.py` xuất thêm `data/showdown/randbats_gen9_sets.json` (509 loài từ Showdown); tạo module `src/battle_scouting.py` tổng hợp trạng thái từng Pokémon địch đã thấy (Ability/Item/chiêu đã lộ, stats, mối đe dọa, set Gen 9 Random Battle khả dĩ) và tính diff sự kiện lộ thông tin.
3. **Nhật ký diễn biến toàn trận**: Thêm `BaseGame.battle_log()`, gắn `battle_tag` vào `DummyBattleGame.observe()`, duy trì `_battle_log` (tối đa 80 dòng gắn nhãn `T{turn}:`) trong `ShowdownGame` và đưa 12 dòng cuối vào prompt thay cho `Diễn biến gần đây`.
4. **Phản tư cuối trận & `pending_lessons`**: Thêm `_reflect_on_battle()` vào `GameAgent.learn_from_result()`, thêm bảng `pending_lessons` (không tham gia RAG) và các hàm `record_pending_lesson()`, `promote_if_pending()`, `count_pending()` vào `SelfLearningKnowledgeBase`.

## Technical Context

- **Language/Version**: Python 3.13 (`>=3.11`)
- **Dependencies**: Không cài thêm gói Python nào; dùng `json` chuẩn đọc `data/random-battles/gen9/sets.json` trong `scripts/export_showdown_text.py`.
- **Static Data**: `data/showdown/randbats_gen9_sets.json` (509 loài Gen 9 Random Battle).
- **Database Schema**: Thêm bảng `pending_lessons` vào `saves/knowledge.db` qua `CREATE TABLE IF NOT EXISTS` (tương thích ngược).
- **Testing**: `test_core.py`, `test_battle_knowledge.py`, `test_kb_anti_poisoning.py` (giữ nguyên), `test_ability_item_knowledge.py`, và test mới `test_battle_session_scouting.py`.

## Constitution Check

- [x] **I. Tách rời `BaseGame` và `poke_env`**: `src/battle_scouting.py` chỉ được import bởi `src/showdown_game.py`; `src/game.py`, `src/agent.py`, `src/main.py` hoàn toàn độc lập với `poke_env`.
- [x] **II. Dữ liệu tĩnh vs Tự học**: Hồ sơ trinh sát, diff lộ chiêu/Item/Ability và set `gen9randombattle` đều tra cứu tất định; KB tự học chỉ nhận chiến thuật qua bộ lọc `_is_type_chart_claim` và cơ chế `pending_lessons`.
- [x] **III. An toàn hành động & Lazy import**: `_reflect_on_battle()` bọc `try/except`, trả về `[]` nếu JSON lỗi hoặc mất kết nối LLM.
- [x] **IV. Non-blocking 30fps**: `randbats_gen9_sets.json` được cache qua `@functools.lru_cache`; `ShowdownGame` giữ lock an toàn cho `_battle_log` và `_opp_snap`.
- [x] **V. Đúng phạm vi Spec**: Tuân thủ đúng thiết kế trong kế hoạch Spec 005.

## Design Details

### 1. `scripts/export_showdown_text.py` & `data/showdown/randbats_gen9_sets.json`
- Đọc `<showdown-dir>/data/random-battles/gen9/sets.json` bằng `json`, ghi sang `data/showdown/randbats_gen9_sets.json` (`ensure_ascii=False`, `sort_keys=True`, `indent=1`).
- Nếu file nguồn không tồn tại thì in cảnh báo và vẫn xuất `abilities.json`, `items.json` bình thường.

### 2. `src/battle_scouting.py`
- `_load_randbats_sets()` dùng `@functools.lru_cache(maxsize=2)`, trả về `{}` nếu thiếu/lỗi file.
- `randbats_info(species)` tra theo `_norm_id(species)`, fallback qua `GenData.from_gen(9).pokedex[id].get("baseSpecies")` chuẩn hóa; trả về `roles`, `moves` (đã chuẩn hóa, không trùng), `abilities`, `tera`, `level`.
- `scout_line(mon, my_active, is_active, randbats)` và `format_scouting_sheet(opponent_team, opp_active, my_active, randbats)` xuất khối `SỔ TRINH SÁT ĐỊCH:` (con trên sân đứng đầu, tiếp theo các con còn lại).
- `snapshot_opponent_team(team)` và `diff_opponent_reveals(prev, curr)` ghi nhận loài mới, Ability mới, Item mới, Item bị mất/tiêu thụ, chiêu mới, và bị hạ gục.

### 3. `src/game.py` & `src/showdown_game.py`
- `BaseGame.battle_log() -> str` mặc định `""`; `DummyBattleGame.observe()` gắn `"battle_tag": f"dummy-{self.battle_count}"` và `DummyBattleGame.battle_log()` trả về `self.last_log`.
- `ShowdownGame`: thêm `_battle_log` (cap 80), `_opp_snap`, `_my_fainted`; reset cả 3 khi đổi `battle_tag` và trong `reset()`; bổ sung `battle_log()`; cập nhật `_format_battle()` dùng `format_scouting_sheet()` và 12 dòng cuối của `_battle_log`.

### 4. `src/knowledge.py`, `src/agent.py`, `src/main.py`
- `SelfLearningKnowledgeBase`: thêm bảng `pending_lessons`, cùng `record_pending_lesson()`, `promote_if_pending()`, `count_pending()`; `clear_lessons()` dọn cả `pending_lessons` nhưng vẫn trả về đúng số dòng đã xóa từ `rules`.
- `GameAgent`: `AgentMemory` thêm `episode_id`, trần `session_summary` nâng lên `600`; thêm `start_episode(episode_id)`, `_reflect_on_battle(summary, won, battle_log)`, cập nhật `learn_from_result()` hỗ trợ cả thắng (lưu `rules` + `promote_if_pending` `+0.5`) và thua (`record_pending_lesson`); cập nhật `DEFAULT_SYSTEM_PROMPT` nhắc đọc `SỔ TRINH SÁT ĐỊCH`.
- `src/main.py`: phát hiện `battle_tag` mới trong `think_worker` để gọi `agent.start_episode(ep)` và xóa `recent_actions`; truyền `battle_log=game.battle_log()` vào `agent.learn_from_result()`.

### 5. Tests & Docs
- `tests/test_battle_session_scouting.py` kiểm tra đủ 7 nhóm kịch bản (session reset, pending & promote +0.5, reflection lọc khắc hệ & fallback lỗi JSON, scouting & randbats, diff reveals, thiếu JSON fallback, `DummyBattleGame` battle_tag & `battle_log`).
- Tạo `docs/architecture/decisions/ADR-006-battle-session-and-scouting.md` và cập nhật `data-models.md`, `tech-stack.md`, `modules/{agent-and-memory,game-environments,streaming-pipeline}.md`, `README.md`.

## Verification Plan
1. `.venv\Scripts\python scripts\export_showdown_text.py` → 322 abilities, 587 items, 509 randbats species.
2. `.venv\Scripts\python -m compileall -q src colab_ai_server.py tests scripts` → exit `0`.
3. `.venv\Scripts\python tests\test_core.py` → pass.
4. `.venv\Scripts\python tests\test_battle_knowledge.py` → pass.
5. `.venv\Scripts\python tests\test_kb_anti_poisoning.py` → pass (không sửa file test).
6. `.venv\Scripts\python tests\test_ability_item_knowledge.py` → pass.
7. `.venv\Scripts\python tests\test_battle_session_scouting.py` → pass.
8. `.venv\Scripts\python tests\test_showdown_e2e.py` (nếu cổng `8000` đang lắng nghe) + smoke check `--game showdown --mock`.
9. `.venv\Scripts\python scripts\gen_map.py` → cập nhật `docs/architecture_map.html`.
