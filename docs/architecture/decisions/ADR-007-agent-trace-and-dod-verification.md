# ADR-007: Chuẩn hóa Trace JSONL & Xác minh DoD tự động cho AI Agent

- **Trạng thái**: Accepted
- **Ngày**: 2026-12-01
- **Phạm vi**: `src/trace.py`, `src/agent.py`, `src/config.py`, `src/main.py`, `scripts/eval_battles.py`, `scripts/verify_agent.py`

## Bối cảnh
Sau khi xây dựng `eval_battles.py`, việc ghi trace mới chỉ nằm cục bộ trong script eval, luồng chính `src/main.py` chưa ghi được trace để debug livestream, và việc đánh giá đạt chuẩn (DoD) mới dừng ở in bảng thông tin chứ chưa có cổng kiểm tra tự động trả về mã thoát `0/1`.

## Quyết định
1. **Tách `AgentTraceLogger` vào [src/trace.py](../../../src/trace.py)**: Chỉ dùng stdlib Python (không phụ thuộc `poke_env`), hoạt động dạng no-op không tốn chi phí khi không truyền `--trace` / `AI_TRACE_PATH`, và ghi JSONL thống nhất (`session_start`, `turn`, `battle_end`) cho cả `src/main.py` lẫn `scripts/eval_battles.py`.
2. **Đẩy cờ quan sát vào `AgentDecision` & `GameAgent`**: Thêm `used_fallback` và `retrieved_rules` vào `AgentDecision`, cùng `last_reflection_lessons` vào `GameAgent` để tránh phải parse lại JSON thô bên ngoài.
3. **Tạo [scripts/verify_agent.py](../../../scripts/verify_agent.py) & [dod-ai-agent.md](../dod-ai-agent.md)**: Chấm 9 cổng DoD định lượng (từ `session_isolation`, `fallback_rate`, `switch_loop_rate` có phân biệt ép đổi khi ngất, tới `kb_hygiene` kiểm tra `_is_type_chart_claim`), tích hợp thẳng vào cờ `--verify` của `eval_battles.py`.

## Hệ quả
- **Tích cực**: Trước khi chạy batch Eval 20–50 trận trên GPU Colab, chỉ cần chạy 2 trận `--verify` là phát hiện ngay lỗi prompt, lỗi JSON fallback, lỗi lặp `switch:` hoặc nhiễm độc KB.
- **Đánh đổi**: Khi bật `--trace`, mỗi lượt ghi thêm một dòng JSON (~1–2KB) xuống đĩa; ở chế độ bình thường không truyền `--trace`, chi phí bằng `0`.
