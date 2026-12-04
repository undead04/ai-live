# Module: Agent, Deep RL & Stats (`agent.py`, `tactical_nn.py`, `knowledge.py`, `trace.py`)

Nhóm module này điều phối quá trình ra quyết định (Dual-Stream + Deep RL), quản lý bộ nhớ ngắn hạn theo phiên, lưu lịch sử thắng/thua và ghi trace JSONL.

---

## 1. [src/agent.py](../../../src/agent.py)
- **`AgentMemory`**: Quản lý ngữ cảnh ngắn hạn theo từng trận (`1 trận = 1 session`, lưu tại `saves/ai_memory.json`):
  - `grand_goal`, `episode_id` (`battle_tag` hiện tại), và `current_subgoal` (giữ tương thích ngược/HUD, không nhồi vào prompt).
  - `team_plan` và `team_plan_version`: Kế hoạch cả trận (`win_con`, `pivot_support`, `sack`, `strategy`), được khóa mặc định sau Lượt 1 và chỉ mở lại khi `needs_replan=True`.
  - `session_turns` (lưu tối đa 16 lượt dạng siêu gọn `"Lượt N: chọn <action>"` + `{"action", "reason"}`, nén lượt cũ vào `session_summary` tối đa 900 ký tự).
  - `history` (tối đa 24 nước đi; đưa 8 nước gần nhất vào prompt).
- **`GameAgent`**:
  - **`start_episode(episode_id)`**: Reset sạch `session_turns`, `session_summary`, `history`, `current_subgoal`, `team_plan`, `team_plan_version`, và `_commentary_turns` khi bắt đầu trận đấu mới.
  - **`decide(..., max_retries=2, fallback_action=None) -> AgentDecision`**:
    1. Lắp ghép prompt gồm `BATTLE_SYSTEM_PROMPT` (Stream 1 thuần chiến thuật, đặt `"action"` và `"reason"` trước `"analysis"`), `team_plan`, `session_summary`, `history[-8:]`, `Observation.text` và `LEGAL_ACTIONS`.
    2. Kiểm chứng đầu ra qua `_validate_decision_payload()` (`_match_legal_action` hỗ trợ tự ghép prefix `move:`/`switch:`, kiểm tra `reason`/`thought` tiếng Việt không rỗng/không dính CJK, và `team_plan` khi Re-plan); lỗi sẽ retry tối đa 2 lần với feedback cụ thể trước khi dùng `fallback_action` Tầng 1 (`recommended_action`).
  - **`commentate(action, reason, turn_events, battle_snapshot, event_tag) -> CommentaryResult`**: Chạy song song ở Stream 2 để sinh lời bình luận VTuber tiếng Anh (`thought`), phụ đề tiếng Việt (`subtitle_vi`) và `mood` (`idle`, `thinking`, `hype`, `panic`, `smug`, `salty`, `ko`).
  - **`learn_from_result(summary, won, battle_log="")`**: Lưu kết quả thắng/thua vào `BattleStatsStore`.

---

## 2. [src/tactical_nn.py](../../../src/tactical_nn.py)
- **`TacticalNeuralPolicy`**: Mạng Residual Actor-Critic PyTorch (`lazy-import torch`, `hidden_dim = 96`) chạy trên `ACTION_FEATURE_DIM = 38` đặc trưng từ Tầng 1:
  - **`evaluate_actions()` / `select_action()`**: Cộng phần bù bị giới hạn `[-45, +45]` lên `base_score` cố định của Tầng 1 và ước lượng giá trị thế cờ `V(s) ∈ [-1, 1]` (kích hoạt cảnh báo `DL Critic` khi `V(s) < -0.35`).
  - **`record_episode()`**: Tính discounted returns (`gamma=0.98`), lưu vào Replay Buffer (`maxlen=256`), cập nhật bằng **PPO-Clip** (`clip_eps=0.2`), tự động rollback theo domain về `window_best_state_dict` nếu win-rate cửa sổ 20 trận tụt > 15%, và lưu nguyên tử tại `saves/tactical_nn.pt`.

---

## 3. [src/knowledge.py](../../../src/knowledge.py)
- **`BattleStatsStore`**: Lưu lịch sử các trận đấu đã hoàn thành (`battles` table tại `saves/knowledge.db`) với `record_battle()`, `get_battle_stats()` (`total`, `wins`, `losses`, `win_rate`), và `count()`.

---

## 4. [src/trace.py](../../../src/trace.py)
- **`AgentTraceLogger`**: Ghi trace JSONL (`session_start`, `turn` kèm `retry_count` & `validation_errors`, `battle_end` kèm `hp_margin`) đồng bộ theo thread (`threading.Lock`) cho cả `src/main.py` và `scripts/eval_battles.py`; tự động là no-op khi không cấu hình đường dẫn trace.
