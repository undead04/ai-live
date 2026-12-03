---
description: "Checklist triển khai Spec 006 — Trace Chuẩn Hóa, DoD & Verify AI Agent"
---

# Tasks: Trace Chuẩn Hóa, DoD & Xác Minh Tự Động AI Agent (006)

**Input**: [spec.md](spec.md), [plan.md](plan.md)
**Trạng thái**: Đã hoàn tất & kiểm thử.

---

## Phase 1: Module Trace & Observability cốt lõi — `US1`, `US2`

- [x] T001 [US1] Tạo `src/trace.py` (`AgentTraceLogger` chuẩn stdlib, no-op khi không có path, ghi JSONL `session_start`, `turn`, `battle_end`)
- [x] T002 [US2] Cập nhật `src/agent.py`: thêm `used_fallback` & `retrieved_rules` vào `AgentDecision`, thêm `last_reflection_lessons` vào `GameAgent`
- [x] T003 [US1] Cập nhật `src/config.py` (`trace_path` / `AI_TRACE_PATH`) và `src/main.py` (`--trace` và ghi trace `session_start`/`turn`/`battle_end`)

## Phase 2: Verifier & Nâng cấp Eval Runner — `US1`, `US3`

- [x] T004 [US3] Tạo `scripts/verify_agent.py` với `verify_run()` và CLI chấm 9 DoD gates + báo lỗi vi phạm cụ thể
- [x] T005 [US1][US3] Cập nhật `scripts/eval_battles.py` dùng `AgentTraceLogger`, `decision.used_fallback`, và thêm cờ `--verify`

## Phase 3: Kiểm thử, Tài liệu DoD & Verification Gates — `US1`, `US2`, `US3`, `US4`

- [x] T006 [US1][US2][US3] Tạo `tests/test_agent_trace_verify.py` kiểm tra decision flags, JSONL trace logger & no-op, và các gate Pass/Fail của `verify_agent.py`
- [x] T007 [P] [US4] Tạo `docs/architecture/dod-ai-agent.md` và `docs/architecture/decisions/ADR-007-agent-trace-and-dod-verification.md`; cập nhật `README.md`, `data-models.md`, `tech-stack.md`, `modules/{agent-and-memory,streaming-pipeline}.md`
- [x] T008 Chạy toàn bộ verification gates (`compileall`, 6 bộ unit test, smoke test `eval_battles.py --verify`, `verify_agent.py`, `gen_map.py`) và cập nhật trạng thái Spec 006
