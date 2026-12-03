# Module: LLM Backends (`llm.py`, `colab_ai_server.py`)

Nhóm module này trừu tượng hóa mọi phương thức suy luận LLM/Vision-LLM và cung cấp bộ phân tích JSON chịu lỗi cao.

---

## 1. [src/llm.py](../../../src/llm.py)
- **`BaseLLMClient`**: Lớp cơ sở thống nhất trả về `LLMResult(text, model, used_thinking, usage)`.
- **Các implementation**:
  - **`MockLLMClient`**: Tạo phản hồi giả lập tức thời theo heuristic đơn giản, dùng khi chạy `--mock` để test luồng game/stream không cần GPU.
  - **`RemoteColabClient`**: Gửi HTTP `POST /chat` (kèm `tier="fast"` hoặc `"smart"`) tới Google Colab tunnel URL (`--colab-url`).
  - **`VLLMOpenAIClient`**: Gọi API chuẩn OpenAI `/v1/chat/completions`, hỗ trợ tách endpoint `fast` (`vllm_api_url`) và `smart` (`vllm_smart_api_url`), giới hạn ngân sách Thinking qua `THINKING_MAX_TOKENS` (mặc định `480`) và tự fallback sang non-thinking nếu `<think>` làm rỗng `content`.
  - **`TransformersQwenClient`**: Chạy mô hình `Qwen/Qwen3.5-4B` trực tiếp trên GPU cục bộ; lazy-import `torch`, `transformers`, `qwen_vl_utils` để tránh lỗi thiếu thư viện trên máy CPU.
- **Tiện ích xử lý dữ liệu**:
  - `image_to_data_url()` / `_data_url_to_image()`: Mã hóa/giải mã ảnh PIL sang PNG base64 cho thông điệp multimodal.
  - `parse_json_loose()`: Tự động loại bỏ thẻ `<think>...</think>`, markdown code fence (````json ... ````) và khôi phục JSON bị cắt cụt ở cuối.

---

## 2. [colab_ai_server.py](../../../colab_ai_server.py) & [colab_ai_server.ipynb](../../../colab_ai_server.ipynb)
- **vLLM + FastAPI Server**: Chạy trên Google Colab GPU:
  - Mặc định dùng **`Qwen/Qwen3.5-9B`** (`--quantization fp8`, `--max-model-len 6144`) trên GPU VRAM cao (L4/A100); tự động lùi về **`Qwen/Qwen3.5-4B`** (FP16) nếu chạy trên T4 16GB (trừ khi bật `FORCE_MODEL = True`).
  - **Google Drive Cache** (`USE_DRIVE_CACHE = True`): Lưu trọng số vào `/content/drive/MyDrive/ai-live-models` và copy sang SSD `/content/models/` ở các lần chạy sau.
  - **Logging & Tunnel**: Ghi toàn bộ log vào `/content/logs/` (`vllm.log`, `fastapi.log`, `tunnel.log`), in `[Chat]` latency/tokens trực tiếp, và mở public URL qua `cloudflared` (fallback `localhost.run`).
- **Endpoints**:
  - `GET /health`: Kiểm tra trạng thái sẵn sàng của model (`loading`, `ok`, `error`).
  - `POST /chat`: Nhận `ChatRequest` (`messages`, `json_mode`, `enable_thinking`, `max_tokens`, `tier`), điều phối qua `VLLMOpenAIClient` (nếu cấu hình `VLLM_API_URL`) hoặc `TransformersQwenClient`.
