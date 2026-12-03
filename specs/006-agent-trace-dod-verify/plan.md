# Implementation Plan: Trace Chuẩn Hóa, DoD & Xác Minh Tự Động AI Agent (006)

**Branch**: `006-agent-trace-dod-verify` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

## Summary

Hoàn thiện hạ tầng Trace – DoD – Verify cho AI Agent:
1. Tạo `src/trace.py` (`AgentTraceLogger`) chỉ dùng stdlib Python, xuất JSONL chuẩn hóa (`session_start`, `turn`, `battle_end`).
2. Mở rộng nhẹ `AgentDecision` (`used_fallback`, `retrieved_rules`) và `GameAgent` (`last_reflection_lessons`) trong `src/agent.py`, giữ nguyên tương thích ngược.
3. Tích hợp `--trace` / `AI_TRACE_PATH` vào `src/config.py` và `src/main.py`.
4. Xây dựng `scripts/verify_agent.py` (hàm `verify_run()` + CLI `--trace`, `--db`, các ngưỡng DoD, `--json`, mã thoát `0/1`) và nâng cấp `scripts/eval_battles.py` dùng `AgentTraceLogger` + cờ `--verify`.
5. Ban hành tài liệu `docs/architecture/dod-ai-agent.md`, `ADR-007` và cập nhật các file tài liệu kiến trúc liên quan.

## Technical Context

- **Language/Version**: Python 3.13 (`>=3.11`)
- **Dependencies**: Thuần stdlib Python cho `src/trace.py` và `scripts/verify_agent.py` (`json`, `sqlite3`, `pathlib`, `threading`, `time`).
- **Testing**: Toàn bộ bộ test cũ + test mới `tests/test_agent_trace_verify.py` + smoke test `eval_battles.py --verify`.

## Constitution Check

- [x] **I. Tách rời `BaseGame` và `poke_env`**: `src/trace.py` và `scripts/verify_agent.py` hoàn toàn không phụ thuộc `poke_env`.
- [x] **II. Dữ liệu tĩnh vs Tự học**: Gate `kb_hygiene` kiểm tra tự động mọi dòng `rules` (`kind='lesson'`) và `pending_lessons` qua `_is_type_chart_claim()` và lọc log rác.
- [x] **III. An toàn hành động & Lazy import**: `AgentDecision.used_fallback` phản ánh trực tiếp cả 2 nhánh fallback tất định về `legal_actions[0]`.
- [x] **IV. Non-blocking 30fps**: `AgentTraceLogger` chạy trên `think_worker`, thread-safe qua `threading.Lock`, và là no-op hoàn toàn khi không bật trace.
- [x] **V. Đúng phạm vi Spec**: Chỉ tạo/sửa các file được liệt kê trong kế hoạch Spec 006.

## Design Details

### 1. `src/trace.py`
- `AgentTraceLogger(path: Optional[str] = None, mode: str = "a")`:
  - `enabled` property; no-op khi `path` rỗng/None.
  - `log_session_start(episode_id, game, opponent="", battle_idx=None)`
  - `log_turn(*, episode_id, turn_idx, obs_text, legal_actions, decision, latency_ms, battle_idx=None)`
  - `log_battle_end(*, episode_id, won, summary, turns, fallbacks, has_scouting, battle_log, rules_lessons, pending_lessons, duration_sec, battle_idx=None, reflection_lessons=None)`
  - `close()`

### 2. `src/agent.py`, `src/config.py`, `src/main.py`
- `src/agent.py`: thêm `used_fallback: bool = False`, `retrieved_rules: List[str] = field(default_factory=list)` vào `AgentDecision`; thêm `last_reflection_lessons` vào `GameAgent`.
- `src/config.py`: thêm `trace_path` (`AI_TRACE_PATH`).
- `src/main.py`: thêm `--trace`, khởi tạo `AgentTraceLogger(config.trace_path, mode="a")`, ghi `session_start`, `turn`, `battle_end`, đóng logger trong `finally:`.

### 3. `scripts/verify_agent.py` & `scripts/eval_battles.py`
- `scripts/verify_agent.py`: `verify_run()` chấm 9 gates (`min_battles`, `session_isolation`, `fallback_rate`, `switch_loop_rate`, `p95_latency_ms`, `scouting_coverage`, `battle_log_capture`, `win_rate`, `kb_hygiene`), xuất tối đa 5 mẫu vi phạm (`offending_turns`, `poisoned_kb_rows`).
- `scripts/eval_battles.py`: dùng `AgentTraceLogger(args.trace, mode="w")`, dùng trực tiếp `decision.used_fallback`, thêm cờ `--verify` tự động chạy `verify_run()`.

### 4. Tests & Docs
- `tests/test_agent_trace_verify.py` kiểm tra `used_fallback` / `retrieved_rules`, `AgentTraceLogger` (no-op & JSONL schema), và toàn bộ gate Pass/Fail của `verify_run()`.
- `docs/architecture/dod-ai-agent.md`, `docs/architecture/decisions/ADR-007-agent-trace-and-dod-verification.md`, cập nhật `README.md`, `data-models.md`, `tech-stack.md`, `modules/{agent-and-memory,streaming-pipeline}.md`.

## Verification Plan
1. `.venv\Scripts\python -m compileall -q src colab_ai_server.py tests scripts`
2. Chạy đủ 6 suite unit test (`test_core`, `test_battle_knowledge`, `test_kb_anti_poisoning`, `test_ability_item_knowledge`, `test_battle_session_scouting`, `test_agent_trace_verify`).
3. Smoke test `eval_battles.py --game dummy --mock --battles 3 --reset-kb --verify` + `verify_agent.py`.
4. Smoke test Showdown nếu cổng `8000` đang mở.
5. Chạy `.venv\Scripts\python scripts\gen_map.py`.
