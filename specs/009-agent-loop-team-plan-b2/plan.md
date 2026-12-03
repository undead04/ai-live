# Implementation Plan: Agent Loop Cách A + B2 (`009-agent-loop-team-plan-b2`)

## Architecture Alignment (Constitution Check)

- **Principle I (`BaseGame` Decoupling)**: Thêm method mặc định `set_tactical_context(self, context: Dict[str, Any]) -> None` (no-op) trên `BaseGame` ([src/game.py](../../../src/game.py)). `GameAgent` và `main.py` chỉ truyền dictionary thuần (`win_con`, `sack`, `has_team_plan`) — không import `poke_env`.
- **Principle II (Deterministic Mechanics vs. Tactics)**: Toàn bộ tính toán 2-ply B2 (kiểm tra switch-in dự bị đã lộ của địch, 2-turn KO race, phạt đổi `win_con` chịu đòn nặng) và phát hiện 3 biến cố Re-plan nằm trong `src/tactical_engine.py` và `src/showdown_game.py`.
- **Principle III (Safe Action Guarantees)**: Lỗi JSON khi lập/cập nhật `team_plan` không bao giờ làm hỏng lựa chọn `action` (giữ `team_plan` cũ nếu parse rỗng).

## Module Changes

1. `src/game.py`: Thêm `set_tactical_context(context: Dict[str, Any]) -> None` vào `BaseGame`.
2. `src/tactical_engine.py`:
   - Mở rộng `analyze_battle_tactics(battle, label_map, *, last_action="", win_con=(), sack=())`:
     - Bảo vệ `win_con` khi đang ở hàng dự bị (`-30.0` nếu `sw_max >= 35%` và phản công `< 85%`), ưu tiên `sack` đánh chip khi sắp gục.
     - Thêm `_build_b2_lookahead()`: mô phỏng 2-ply kiểm tra con dự bị địch đã lộ có khả năng vào đỡ chiêu #1 + đe doạ ngược, đánh giá kèo 2 lượt (thắng/thua 2HKO race theo tốc độ), chèn khối `DỰ BÁO 2 LƯỢT (B2):` vào `summary_text`, và kích hoạt `should_think` nếu có switch-in phản đòn rõ rệt.
3. `src/showdown_game.py`:
   - Implement `set_tactical_context()`, lưu `_win_con`, `_sack`, `_has_team_plan`, `_reported_broken_wincon`, `_seen_opp_for_plan`, `_endgame_replanned` (reset theo `battle_tag` / `reset()`).
   - Phát hiện 3 biến cố Re-plan trong `observe()` và gắn `needs_replan`, `replan_reason` vào `Observation.info`.
4. `src/agent.py`, `src/trace.py`, `src/main.py`, `scripts/eval_battles.py`:
   - `AgentMemory.team_plan` (persist/reset theo episode), `session_turns[-2:]` trong `_build_messages()`.
   - `GameAgent.decide(..., needs_replan=False, replan_reason="")`: khóa `team_plan` mặc định, chỉ mở khóa ghi khi `needs_replan` hoặc `not self.memory.team_plan`.
   - `AgentTraceLogger.log_turn()` ghi thêm `has_team_plan`, `needs_replan`, `replan_reason`.
   - `src/main.py` và `scripts/eval_battles.py` đồng bộ `game.set_tactical_context(...)` mỗi lượt và khi `start_episode()`.
5. `docs/` & `README.md`: Cập nhật `workflows.md`, `agent-and-memory.md`, `game-environments.md`, `data-models.md`, `README.md`, chạy `scripts/gen_map.py`.
6. `tests/test_agent_loop_b2.py`: Unit tests cho Cách A + 3 biến cố Re-plan + Cách B2 + bảo vệ `win_con`.
