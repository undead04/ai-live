# Feature Specification: Agent Loop Cách A + B2 (Persistent Team Plan, Event-Triggered Re-plan & 2-Ply Lookahead)

**Feature Branch**: `009-agent-loop-team-plan-b2`

**Created**: 2026-12-01

**Status**: In Progress

**Input**: Triển khai kiến trúc Agent Loop kết hợp **Cách A (`team_plan` ghim suốt trận + chỉ cập nhật khi có biến cố)** với **Cách B2 (Tầng 1 mô phỏng kịch bản 2 lượt / đọc con dự bị địch có thể vào đỡ)** và tinh gọn Short-term Memory (`session_turns[-2:]`).

## User Scenarios & Testing

### User Story 1 - Lập `team_plan` đầu trận & Khóa mặc định qua các lượt (Cách A) (Priority: P1)

Là AI Agent, ở lượt đầu tiên của trận đấu (khi `team_plan` còn trống), tôi muốn phân tích đội hình 6 Pokémon của mình và con mở màn của địch để chốt 1 `team_plan` (`win_con`, `pivot_support`, `sack`, `strategy`), sau đó **khóa cứng** `team_plan` này ở các lượt bình thường để không bị ghi đè xoành xoạch như `subgoal`.

**Independent Test**: `GameAgent.decide(..., needs_replan=True)` ở Turn 1 lưu `memory.team_plan`; ở Turn 2 với `needs_replan=False`, kể cả khi LLM trả về `"team_plan"` khác, `memory.team_plan` vẫn giữ nguyên bản đã khóa.

### User Story 2 - Mở khóa Re-plan theo 3 biến cố thực tế (Priority: P1)

Là `ShowdownGame`, tôi muốn tự động phát hiện 3 biến cố chiến thuật lớn để gắn cờ `needs_replan=True`:
1. Con `win_con` vừa bị hạ gục (`fainted`) hoặc tụt xuống `< 20% HP`.
2. Địch lộ thêm Pokémon mới có nguy cơ khắc chế nặng `win_con` (đánh siêu hiệu quả `>= 2x`, có Ability `unaware`, hoặc chỉ số tổng cao).
3. Chuyển sang giai đoạn Endgame (`turn >= 8` và đội còn `<= 2` Pokémon sống).

**Independent Test**: Khi mô phỏng `win_con` bị hạ gục hoặc đối thủ lộ con khắc hệ `win_con`, `ShowdownGame` đặt `needs_replan=True` kèm `replan_reason` tương ứng trong `Observation.info`.

### User Story 3 - Tầng 1 Dự báo 2 lượt B2 & Bảo vệ `win_con` (Priority: P1)

Là `tactical_engine.py`, tôi muốn tính thêm kịch bản **2-ply (Cách B2)** cho các nước đánh hàng đầu: kiểm tra xem trong các Pokémon dự bị đã lộ của địch có con nào vào đỡ dễ (`<= 25%` HP) và đe doạ ngược (`>= 45%` HP) không, đánh giá thắng/thua kèo 2 lượt dựa theo tốc độ, và trừ điểm các pha đổi `win_con` ra chịu đòn nặng (`>= 35%` HP) khi không lấy được OHKO ngay.

**Independent Test**: Khi đối thủ có con dự bị đã lộ kháng chiêu top 1 và đe doạ ngược mạnh, `TacticalReport.summary_text` xuất khối `DỰ BÁO 2 LƯỢT (B2):` và cảnh báo; khi `win_con` đứng dự bị đối mặt đòn nặng `>= 35%`, điểm `switch:<win_con>` bị phạt mạnh.

### User Story 4 - Tinh gọn Memory & Cập nhật Docs (Priority: P2)

Là người phát triển, tôi muốn giảm `session_turns` đưa vào prompt từ 4 lượt xuống 2 lượt gần nhất (vì `team_plan` + `SỔ TRINH SÁT ĐỊCH` đã tóm gọn đầy đủ bối cảnh), ghi `needs_replan`/`has_team_plan` vào trace, và cập nhật đầy đủ `README.md`, `workflows.md`, `agent-and-memory.md`, `game-environments.md`, `data-models.md`.

## Edge Cases & Constraints

- Giữ `BaseGame` (`src/game.py`) và `GameAgent` (`src/agent.py`) hoàn toàn độc lập với `poke_env` (Constitution Principle I); đồng bộ `team_plan` qua `BaseGame.set_tactical_context(context: Dict[str, Any])`.
- Giữ tương thích ngược 100% cho mọi chữ ký hàm và unit test cũ (`test_core.py`..`test_tactical_engine.py`).
