# Feature Specification: Trace Chuẩn Hóa, DoD & Xác Minh Tự Động AI Agent (Agent Trace, DoD & Verify)

**Feature Branch**: `006-agent-trace-dod-verify`

**Created**: 2026-12-01

**Status**: Implemented (đã kiểm thử qua 6 bộ test đơn vị và `eval_battles.py --verify` / `verify_agent.py`)

**Input**: Chuẩn hóa cơ chế ghi trace JSONL thống nhất cho cả `src/main.py` lẫn `scripts/eval_battles.py`, bổ sung cờ quan sát quyết định (`used_fallback`, `retrieved_rules`, `last_reflection_lessons`), ban hành tài liệu DoD chính thức cho AI Agent, và xây dựng công cụ xác minh tự động `scripts/verify_agent.py`.

## User Scenarios & Testing

### User Story 1 - Ghi Trace JSONL thống nhất cho cả Livestream & Eval (Priority: P1)

Là người vận hành AI, tôi muốn một module ghi trace dùng chung (`src/trace.py`) có thể bật qua `--trace <path>` (hoặc biến môi trường `AI_TRACE_PATH`) ở cả `src/main.py` lẫn `scripts/eval_battles.py`, ghi các sự kiện chuẩn hóa (`session_start`, `turn`, `battle_end`), và tự động tắt (no-op) khi không truyền đường dẫn.

**Why this priority**: Trước đây `src/main.py` không lưu trace còn `eval_battles.py` tự ghi một định dạng đơn giản chưa đầy đủ để debug sâu từng lượt.

**Independent Test**: `AgentTraceLogger(None)` là no-op (`enabled is False`); khi truyền đường dẫn file, ghi `session_start`, `turn`, `battle_end` tạo ra 3 dòng JSON hợp lệ chứa đầy đủ các trường chuẩn.

**Acceptance Scenarios**:
1. **Given** không cấu hình `--trace` / `AI_TRACE_PATH`, **When** khởi tạo `AgentTraceLogger()`, **Then** `enabled is False` và không tạo file hay phát sinh overhead.
2. **Given** truyền `--trace path.jsonl` vào `src/main.py` hoặc `scripts/eval_battles.py`, **When** chạy qua 1 trận đấu, **Then** file JSONL chứa đủ `session_start`, từng `turn`, và `battle_end`.

---

### User Story 2 - Quan sát sâu quyết định AI (`used_fallback`, `retrieved_rules`, `reflection`) (Priority: P1)

Là người kiểm thử AI, tôi muốn `AgentDecision` ghi nhận rõ lượt nào phải fallback (`used_fallback`), các quy tắc RAG nào đã được nạp (`retrieved_rules`), và `GameAgent` lưu `last_reflection_lessons` để trace phản ánh chính xác hành vi thực tế của mô hình.

**Why this priority**: Việc đoán fallback từ bên ngoài bằng cách parse lại `raw` dễ lệch với logic khớp hành động của `GameAgent`, và thiếu `retrieved_rules` / `reflection_lessons` thì không đánh giá được chất lượng RAG & tự học.

**Independent Test**: JSON hợp lệ cho `used_fallback=False` kèm danh sách `retrieved_rules`; JSON rác hoặc action không hợp lệ cho `used_fallback=True`.

**Acceptance Scenarios**:
1. **Given** LLM trả về JSON khớp một hành động trong `legal_actions`, **When** `GameAgent.decide()` chạy, **Then** `decision.used_fallback is False` và `decision.retrieved_rules` chứa đúng các dòng KB đã truy xuất.
2. **Given** LLM trả về JSON lỗi hoặc tên chiêu không hợp lệ, **When** `GameAgent.decide()` fallback về `legal_actions[0]`, **Then** `decision.used_fallback is True`.
3. **Given** `learn_from_result()` chạy xong phản tư, **When** kiểm tra `agent.last_reflection_lessons`, **Then** chứa đúng các bài học hợp lệ vừa rút ra.

---

### User Story 3 - Xác minh DoD tự động bằng `scripts/verify_agent.py` (Priority: P1)

Là người đánh giá chất lượng AI, tôi muốn có công cụ `scripts/verify_agent.py` đọc file `trace.jsonl` và SQLite KB để kiểm tra tự động toàn bộ các ngưỡng DoD (số trận tối thiểu, tách session, tỷ lệ fallback, tỷ lệ lặp `switch:` tự nguyện, latency p95, độ phủ Sổ Trinh Sát, nhật ký trận, win-rate, và vệ sinh KB), in rõ `[PASS]`/`[FAIL]` kèm các lượt/dòng vi phạm cụ thể và trả về exit code `0` hoặc `1`.

**Why this priority**: In bảng thống kê không thôi chưa đủ để chặn một bản chạy lỗi; cần gate tự động trả mã thoát `0/1` (và cờ `--verify` tích hợp ngay trong `eval_battles.py`) trước khi chạy eval 20–50 trận trên GPU.

**Independent Test**: `verify_run()` trả `passed=True` với trace & DB sạch; trả `passed=False` khi tỷ lệ fallback cao, có chuỗi đổi Pokémon liên tiếp không bắt buộc, thiếu `SỔ TRINH SÁT ĐỊCH` trên Showdown, hoặc có dòng bài học nhiễm độc trong KB.

**Acceptance Scenarios**:
1. **Given** file trace và KB sạch đạt mọi ngưỡng, **When** chạy `verify_agent.py`, **Then** trả exit code `0` và toàn bộ gate `[PASS]`.
2. **Given** trace có >= 2 lượt `switch:` liên tiếp khi `legal_actions` vẫn có chiêu đánh (`move:*`), **When** vượt ngưỡng `max_switch_loop_rate`, **Then** gate `switch_loop_rate` báo `[FAIL]` và liệt kê lượt vi phạm (còn đổi bắt buộc sau khi ngất không bị tính lỗi).
3. **Given** DB có bài học nhắc sai bảng khắc hệ hoặc log thắng/thua nằm trong `rules`, **When** chạy `verify_agent.py --db ...`, **Then** gate `kb_hygiene` báo `[FAIL]` và in dòng nhiễm độc.

---

### User Story 4 - Tài liệu DoD chính thức cho AI Agent (Priority: P2)

Là thành viên dự án, tôi muốn có tài liệu chính thức định nghĩa rõ **Definition of Done (DoD)** cho AI Agent (tiêu chuẩn code, tiêu chuẩn trace runtime, tiêu chuẩn tự học & vệ sinh KB, và quy trình 2 bước Trace-Verify → Full-Eval).

**Independent Test**: Tài liệu `docs/architecture/dod-ai-agent.md` và `ADR-007` đầy đủ, có liên kết từ `docs/architecture/README.md`.

---

### Edge Cases & Ràng buộc

- Giữ nguyên tương thích ngược cho `AgentDecision` (các tham số mới đều có giá trị mặc định) và toàn bộ test hiện có (`test_core.py`, `test_battle_knowledge.py`, `test_kb_anti_poisoning.py`, `test_ability_item_knowledge.py`, `test_battle_session_scouting.py`).
- `src/trace.py` chỉ dùng thư viện chuẩn Python, tuyệt đối không import `poke_env`.
- Đổi Pokémon bắt buộc (khi trong `legal_actions` không có `move:*`) không bị tính là lỗi lặp `switch:`.
