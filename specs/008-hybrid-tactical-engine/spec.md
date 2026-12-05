# Feature Specification: Tầng Chiến Thuật Tất Định Hybrid, Mega/Z-Move, Adaptive Thinking & Qwen3.5-9B

**Feature Branch**: `008-hybrid-tactical-engine`

**Created**: 2026-12-01

**Status**: Implemented; decision routing clarified by `016-llm-only-brain`

**Input**: Nâng cấp kiến trúc Hybrid gồm Tầng 1 tính toán chiến thuật tất định (ước lượng `% HP`, nhận diện OHKO/2HKO, lọc miễn nhiễm/vô hiệu cho cả Status/Ability/Field, hỗ trợ Mega Evolution + Z-Move + Terastallize, chống lặp `switch:`), bật Adaptive Thinking xuyên suốt pipeline, lọc bài học rác khỏi Knowledge Base và nâng cấu hình Colab mặc định lên `Qwen/Qwen3.5-9B` FP8.

## User Scenarios & Testing

### User Story 1 - Bộ lọc Miễn Nhiễm & Vô Hiệu Đầy Đủ + Soft Action Masking (Priority: P1)

Là người vận hành AI, tôi muốn hệ thống phát hiện toàn diện các chiêu chắc chắn vô hiệu (miễn nhiễm hệ/Ability/Item cho cả đòn đánh lẫn chiêu trạng thái, đối thủ đã có trạng thái, bẫy/màn chắn đã đạt giới hạn hoặc đã bật, hồi máu khi HP gần đầy) và tự động ẩn chúng khỏi `LEGAL_ACTIONS` (trừ khi toàn bộ chiêu đều vô hiệu) để LLM không bao giờ chọn nhầm đòn 0%.

**Independent Test**: `effective_move_multiplier()` trả về `0.0` cho `thunderwave` lên Ground/Electric, `willowisp` lên Fire, `toxic` lên Steel/Poison, `spore` lên Grass, `hypervoice` lên Soundproof, `shadowball` lên Bulletproof, `heatwave` lên Wind Rider, `explosion` lên Damp, và đòn không siêu hiệu quả lên Wonder Guard. `analyze_battle_tactics()` loại `earthquake` (vs Levitate) và `stealthrock` (khi sân địch đã có Stealth Rock) khỏi `filtered_legal_actions`.

### User Story 2 - Tầng 1 Ước Lượng Sát Thương, Đe Doạ & Mega/Z-Move/Tera (Priority: P1)

Là người đánh giá chiến thuật, tôi muốn Tầng 1 (`src/tactical_engine.py`) tính ước lượng `% HP` gây ra và nhận vào (`OHKO`/`2HKO`), xếp hạng Top phương án (kèm `+mega`, `+zmove`, `+tera`), phạt lặp `switch:` liên tiếp khi không có lợi thế rõ ràng, và xuất tóm tắt gọn vào `Observation.text` để LLM ra quyết định chiến thuật chính xác.

**Independent Test**: `_build_label_map` tạo nhãn `+mega`, `+zmove`, `+tera` đúng chuẩn (vẫn lọc `dynamax`). `estimate_damage_pct` phản ánh đúng sát thương tăng vọt của Z-Move (`z_move_power`), Mega Evolution (chỉ số/hệ/Ability dạng Mega), và Terastallize (STAB 2.0x khi trùng hệ gốc).

### User Story 3 - Adaptive Thinking, Curated Playbook & Chống Rác KB (Priority: P1)

Là người phát triển AI, tôi muốn bật Adaptive Thinking (`should_think` ở các lượt bước ngoặt: dùng gimmick, kèo sát nút, nguy cơ bị OHKO, hoặc endgame) xuyên suốt `ShowdownGame` → `main.py`/`eval_battles.py` → `GameAgent` → `AgentTraceLogger`, tinh gọn `DEFAULT_SYSTEM_PROMPT` theo kiến trúc Hybrid, và chặn triệt để các `lesson` rác (`"mặc định"`, quá ngắn, ký tự Hán, lời khuyên spam switch).

**Independent Test**: `AgentTraceLogger.log_turn()` ghi `used_thinking` và `think_reason`; `_is_garbage_lesson()` chặn `"mặc định"`, chuỗi `< 15` ký tự, chuỗi chứa CJK, và `"Đổi Pokémon thường xuyên..."` nhưng giữ nguyên bài học hợp lệ.

### User Story 4 - Nâng Cấp Colab Server lên `Qwen/Qwen3.5-9B` FP8 (Priority: P2)

Là người vận hành GPU Colab, tôi muốn cấu hình mặc định của `colab_ai_server.ipynb` và `colab_ai_server.py` sử dụng `Qwen/Qwen3.5-9B` (`--quantization fp8`) trên GPU VRAM cao (L4/A100) với `--max-model-len 6144` cho Thinking mode, và tự động hạ về `Qwen/Qwen3.5-4B` nếu chạy trên T4 16GB (trừ khi bật `FORCE_MODEL = True`).

**Independent Test**: Kiểm tra cấu trúc JSON và cú pháp Python của `colab_ai_server.ipynb`, cùng `compileall` cho `colab_ai_server.py`.

## Edge Cases & Constraints

- Giữ `src/game.py` (`BaseGame`) và `src/agent.py` (`GameAgent`) hoàn toàn độc lập với `poke_env` (Constitution Principle I).
- Giữ nguyên thứ tự khóa mặc định của `_build_label_map` (`move_orders` trước `switch_orders`) để không phá vỡ `tests/test_battle_knowledge.py`.
- Giữ nguyên tiêu đề `SỔ TRINH SÁT ĐỊCH:` trong `ShowdownGame._format_battle()` để đảm bảo `scripts/verify_agent.py` và `tests/test_agent_trace_verify.py` đạt chuẩn DoD.
- Mọi giá trị thiếu trên object `poke_env` trong unit test (`mon.stats is None`, `mon.level is None`, `battle.side_conditions == {}`) đều phải có fallback an toàn.
