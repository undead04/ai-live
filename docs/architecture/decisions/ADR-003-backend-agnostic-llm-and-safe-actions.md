# ADR-003: Trừu tượng hóa LLM (`BaseLLMClient`) & Đảm bảo hành động hợp lệ

- **Trạng thái**: Accepted
- **Ngày**: 2026-12-01
- **Phạm vi**: `src/llm.py`, `src/agent.py`, `colab_ai_server.py`

## Bối cảnh
Quá trình phát triển và vận hành cần chuyển đổi linh hoạt giữa chạy thử không cần GPU (`MockLLMClient`), chạy qua Google Colab tunnel (`RemoteColabClient`), kết nối server vLLM (`VLLMOpenAIClient`) hoặc chạy cục bộ (`TransformersQwenClient`). Ngoài ra, các mô hình nhỏ đôi khi trả về thẻ `<think>`, markdown fence, JSON bị cắt hoặc tên chiêu không khớp chính xác.

## Quyết định
1. Mọi backend suy luận kế thừa `BaseLLMClient` ([src/llm.py](../../../src/llm.py)).
2. Các thư viện nặng (`torch`, `transformers`, `accelerate`, `bitsandbytes`, `qwen_vl_utils`) được **lazy-import** bên trong `TransformersQwenClient` để máy local chạy `--mock` hoặc `--colab-url` không phải cài PyTorch/CUDA.
3. Đầu ra LLM đi qua `parse_json_loose()` để gỡ `<think>`, bỏ markdown fence và khôi phục JSON lỗi.
4. `GameAgent.decide()` ([src/agent.py](../../../src/agent.py)) luôn chạy `_match_legal_action()` so khớp với `obs.legal_actions` và fallback tất định về `legal_actions[0]` nếu LLM trả về rác hoặc gặp lỗi mạng.

## Hệ quả
- **Tích cực**: Vòng lặp trận đấu không bao giờ bị crash bởi lỗi định dạng JSON hoặc mất mạng tạm thời tới Colab/vLLM.
- **Đánh đổi**: Khi fallback về `legal_actions[0]`, nước đi có thể không tối ưu trong lượt bị lỗi kết nối.
