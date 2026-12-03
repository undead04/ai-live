# Definition of Done (DoD) — AI Agent & Tự Học

Tài liệu quy định tiêu chuẩn **Definition of Done (DoD)** cho AI Agent trong `ai-live`, kết hợp giữa **Code Verification Gates** (tĩnh/unit) và **Runtime Trace Verification Gates** ([scripts/verify_agent.py](../../scripts/verify_agent.py)).

---

## 1. Tầng 1 — Code Verification Gates (trước khi chạy thực chiến)

Áp dụng theo [Constitution](../../.specify/memory/constitution.md):
1. Biên dịch bytecode không lỗi: `.venv\Scripts\python -m compileall -q src colab_ai_server.py tests scripts`.
2. Toàn bộ suite unit test pass:
   - `tests/test_core.py`
   - `tests/test_battle_knowledge.py`
   - `tests/test_kb_anti_poisoning.py`
   - `tests/test_ability_item_knowledge.py`
   - `tests/test_battle_session_scouting.py`
   - `tests/test_agent_trace_verify.py`
3. E2E Showdown (`tests/test_showdown_e2e.py`) pass khi server Showdown chạy ở cổng `8000`.

---

## 2. Tầng 2 — Runtime Trace & DoD Verification Gates (`scripts/verify_agent.py`)

Mỗi đợt chạy kiểm chứng (Trace-Verify hoặc Eval) xuất log chuẩn hóa qua `AgentTraceLogger` ([src/trace.py](../../src/trace.py)) và phải đạt đồng thời **9 cổng kiểm tra**:

| Gate | Ngưỡng chuẩn | Ý nghĩa |
| :--- | :--- | :--- |
| `min_battles` | `>= N` trận hoàn thành | Đảm bảo batch eval chạy đủ số trận không treo/đứt giữa chừng |
| `session_isolation` | `session_starts >= battles` và `unique(episode_id) == battles` | Đảm bảo **1 trận = 1 session**, không rò rỉ trí nhớ giữa các trận |
| `fallback_rate` | `<= 15%` (`--max-fallback-rate 0.15`) | Tỷ lệ LLM trả về JSON lỗi hoặc chiêu không hợp lệ phải thấp |
| `switch_loop_rate` | `<= 15%` (`--max-switch-loop-rate 0.15`) | Tỷ lệ đổi Pokémon tự nguyện liên tiếp (khi vẫn có `move:*`) không được lặp vô nghĩa |
| `p95_latency_ms` | `<= 15,000 ms` | Độ trễ 95th percentile mỗi lượt đủ nhanh cho livestream / eval |
| `scouting_coverage` | `100%` trận Showdown | Mọi trận Showdown đều nhận được `SỔ TRINH SÁT ĐỊCH:` trong prompt |
| `battle_log_capture` | `100%` trận có `log_lines > 0` | Nhật ký toàn trận được ghi đủ để phản tư cuối trận |
| `win_rate` | Tuỳ cấu hình `--min-win-rate` | Khuyến nghị tham chiếu: `>= 50%` vs `random`, theo dõi xu hướng tăng giữa nửa đầu và nửa sau vs `heuristic` |
| `kb_hygiene` | `0` dòng nhiễm độc | Không có câu khắc hệ (`_is_type_chart_claim`) hay log `"Thắng trận:"/"Thua trận:"` lọt vào `rules` hay `pending_lessons` |

---

## 3. Quy trình 2 bước trước khi Eval lớn trên GPU (Colab / vLLM)

### Bước 1: Trace & DoD Verify nhanh (2 trận)
```powershell
.venv\Scripts\python scripts\eval_battles.py --game showdown --opponent random --battles 2 --reset-kb --colab-url https://<link-colab> --trace saves\verify_trace.jsonl --verify
```
- Nếu trả về exit code `0` (`Overall DoD Verdict: PASSED`) → hệ thống & prompt đã đạt chuẩn.
- Nếu trả về exit code `1` → kiểm tra mục `Sample Offending Turns` / `Poisoned KB Rows` hoặc chạy lại chi tiết với `scripts\verify_agent.py --trace saves\verify_trace.jsonl --db saves\eval_knowledge.db --json`.

### Bước 2: Full Eval đo khả năng tự học (20 trận)
```powershell
.venv\Scripts\python scripts\eval_battles.py --game showdown --opponent heuristic --battles 20 --reset-kb --colab-url https://<link-colab> --trace saves\eval_20.jsonl --verify
```

### Bật Trace khi chạy Livestream chính (`src/main.py`)
```powershell
.venv\Scripts\python -m src.main --game showdown --colab-url https://<link-colab> --trace saves\live_trace.jsonl
```
Sau buổi stream, kiểm tra lại bất kỳ lúc nào bằng:
```powershell
.venv\Scripts\python scripts\verify_agent.py --trace saves\live_trace.jsonl --db saves\knowledge.db
```
