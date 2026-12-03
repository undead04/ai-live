# Module: Agent & Memory (`agent.py`, `knowledge.py`, `trace.py`)

Nhóm module này điều phối quá trình ra quyết định của AI, quản lý bộ nhớ ngắn hạn theo phiên, kho tri thức tự học dài hạn và ghi trace JSONL.

---

## 1. [src/agent.py](../../../src/agent.py)
- **`AgentMemory`**: Quản lý ngữ cảnh ngắn hạn theo từng trận (`1 trận = 1 session`, lưu tại `saves/ai_memory.json`):
  - `grand_goal`, `episode_id` (`battle_tag` hiện tại), và `current_subgoal` (giữ tương thích ngược/HUD, không nhồi vào prompt).
  - `team_plan`, `team_plan_version`, và `team_plan_history` (lưu tối đa 4 phiên bản `v1..vN` kèm lý do Re-plan để phục vụ Plan-Outcome Reflection cuối trận).
  - `session_turns` (lưu tối đa 16 lượt dạng siêu gọn `"Lượt N: chọn <action>"` + `{"action", "thought"}`, chỉ đưa **2 lượt gần nhất** vào prompt để giữ mạch thoại VTuber; lượt cũ hơn nén vào `session_summary` tối đa 900 ký tự)
  - `history` (tối đa 24 nước đi; đưa 8 nước gần nhất vào prompt)
  - `lessons` (tối đa 5 bài học gần nhất)
- **`GameAgent`**:
  - **`start_episode(episode_id)`**: Reset sạch `session_turns`, `session_summary`, `history`, `current_subgoal`, `team_plan`, `team_plan_version`, `team_plan_history`, `_episode_lessons`, `_episode_retrieved_ids`, `_episode_retrieved_counts` khi bắt đầu trận đấu mới.
  - **`decide(..., max_retries=2, fallback_action=None) -> AgentDecision`**:
    1. Truy xuất tối đa 4 kinh nghiệm qua `retrieve_with_ids(..., tags=eff_tags)` (ưu tiên nhãn tình huống như `team_plan`, `hazard`, `setup`, `choice`, `stall`, `endgame`) và lấy dòng `HỒ SƠ KIỂU TEAM ĐỊCH` qua `format_team_profile(opp_archetype)`.
    2. Lắp ghép prompt gồm `DEFAULT_SYSTEM_PROMPT` (đặt `"action"` trước `"thought"`), `team_plan`, `HỒ SƠ KIỂU TEAM ĐỊCH`, `session_turns[-2:]`, `KINH NGHIỆM ĐÃ HỌC`, `Observation.text` và `LEGAL_ACTIONS`.
    3. Kiểm chứng đầu ra qua `_validate_decision_payload()` (`_match_legal_action` hỗ trợ tự ghép prefix `move:`/`switch:`, kiểm tra `thought` tiếng Việt không rỗng/không dính CJK, và `team_plan` khi Re-plan); lỗi sẽ retry tối đa 2 lần với feedback cụ thể (lượt retry cuối cho phép bỏ qua `team_plan` nếu `action`+`thought` đã chuẩn) và chỉ gọi `_record_turn()` 1 lần duy nhất.
    4. Nếu hết retry vẫn lỗi, dùng `fallback_action` Tầng 1 (`obs.info["recommended_action"]`) trước khi lùi về `legal_actions[0]`, đồng thời ghi nhận `retry_count` và `validation_errors` vào `AgentDecision`.
  - **`_reflect_on_battle_tagged(summary, won, battle_log)`**: Tách riêng chỉ dẫn cho trận `won=True` (rút yếu tố giúp thắng, cấm bịa sụp đổ) và `won=False` (rút sai lầm có thật), lọc qua `_is_type_chart_claim()` (giữ lại bài học cơ chế Ability/Item/Hazard/Speed), `_is_garbage_lesson()` và `_contains_pokemon_species()`.
  - **`learn_from_result(summary, won, battle_log="", telemetry=None)`**: Lưu kết quả vào `battles`, cập nhật `team_profiles`, thưởng/phạt top rule được truy xuất (`±0.5`, giới hạn top-3 tần suất), và ghi bài học vào `rules` (thắng) hoặc `pending_lessons` (thua, tự thăng hạng lên `rules` nếu lặp `losses >= 3`).

---

## 2. [src/knowledge.py](../../../src/knowledge.py)
- **`SelfLearningKnowledgeBase`**: Kho tri thức bền vững dùng `SQLite FTS5` (`saves/knowledge.db`):
  - **Cột `tag` & Migration an toàn**: `rules` và `pending_lessons` đều có cột `tag` (`team_plan`, `hazard`, `setup`, `choice`, `stall`, `endgame`, `general`), tự `ALTER TABLE` với DB cũ.
  - **`add_fact(...)`, `record_lesson(..., tag=...)`, `record_pending_lesson(..., tag=...)`**: Chống trùng lặp qua `_is_similar(threshold=0.65)`; `promote_if_pending()` (ngưỡng `0.42` / `0.30` cùng tag) thăng hạng kèm `+0.5` khi trận thắng xác nhận, hoặc tự động thăng hạng (`score=1.2`) khi bài học thua lặp `losses >= 3`.
  - **`retrieve_with_ids(topic, query_text, limit=4, tags=None)`**: Lọc ưu tiên theo `tags` đang xảy ra trên sân (đặc biệt `team_plan` khi lập/cập nhật kế hoạch), sau đó mới bổ sung bằng `FTS5 BM25` và điểm `score` cao nhất.
  - **`team_profiles` (`record_team_profile`, `get_team_profile`, `format_team_profile`)**: Thống kê số liệu thật của từng kiểu đội hình địch (`setup_offense`, `hazard_stall`, `choice_pivot`, `balanced`).
  - **`reinforce_ids(rule_ids, delta)`**: Cộng/trừ `±0.5` cho `kind='lesson'`; tự động xóa nếu `score <= 0.1`.

---

## 3. [src/trace.py](../../../src/trace.py)
- **`AgentTraceLogger`**: Ghi trace JSONL (`session_start`, `turn` kèm `retry_count` & `validation_errors`, `battle_end`) đồng bộ theo thread (`threading.Lock`) cho cả `src/main.py` và `scripts/eval_battles.py`; tự động là no-op khi không cấu hình đường dẫn trace.
