# AI Live — Core AI Đấu Pokémon & Livestream YouTube Live

Core gọn nhẹ cho AI tự suy nghĩ bằng LLM/Vision-LLM, tự rút kinh nghiệm qua Knowledge Base (SQLite FTS5) và phát trực tiếp 720p30 lên **YouTube Live** qua `FFmpeg` (hoặc xem trước trên trình duyệt tại `http://localhost:8080`).

## Cấu trúc thư mục
- [src/config.py](src/config.py): Cấu hình stream (`1280x720 @ 30fps`), RTMP YouTube, đường dẫn lưu memory/KB, backend AI.
- [src/llm.py](src/llm.py): Các client LLM thống nhất (`VLLMOpenAIClient`, `TransformersQwenClient`, `RemoteColabClient`, `MockLLMClient`) và parser JSON linh hoạt (`parse_json_loose`).
- [src/knowledge.py](src/knowledge.py): Kho tri thức `SelfLearningKnowledgeBase` dùng SQLite FTS5 để lưu bài học tự rút ra (`record_lesson`), kiến thức cố định (`add_fact`) và cơ chế tăng/giảm điểm tin cậy (`adjust_score`, `reinforce_recent`).
- [src/agent.py](src/agent.py): `GameAgent` và `AgentMemory` quản lý ngữ cảnh lượt đấu, gọi RAG từ KB, chọn hành động hợp lệ từ `LEGAL_ACTIONS` và học sau kết quả trận đấu (`learn_from_result`).
- [src/game.py](src/game.py): Interface `BaseGame` + môi trường mô phỏng `DummyBattleGame` để test vòng lặp đấu Pokémon.
- [src/showdown_game.py](src/showdown_game.py): Adapter `ShowdownGame(BaseGame)` dùng `poke-env` nối Pokémon Showdown (đấu đơn `gen9randombattle`).
- [scripts/start_showdown.ps1](scripts/start_showdown.ps1): Script tự cài đặt & bật server Pokémon Showdown local trên cổng `8000`.
- [src/renderer.py](src/renderer.py): Ghép khung hình trận đấu, mục tiêu, suy nghĩ AI (hiệu ứng gõ chữ) và lịch sử nước đi gần đây thành video 1280x720.
- [src/preview.py](src/preview.py): Web server MJPEG xem live trên trình duyệt.
- [src/streamer.py](src/streamer.py): Pipeline `FFmpeg` đẩy video RGB24 + audio PCM lên YouTube RTMP hoặc xuất `.mp4` khi chạy `dry_run`.
- [src/main.py](src/main.py): Vòng lặp chính kết nối `BaseGame`, `GameAgent`, `StreamRenderer`, `LivePreviewServer` và `FFmpegStreamer`.
- [colab_ai_server.py](colab_ai_server.py) & [colab_ai_server.ipynb](colab_ai_server.ipynb): FastAPI server (`/chat`, `/health`) chạy trên Google Colab GPU.

## Cách chạy nhanh

### 1. Chạy thử không cần GPU (`--mock`)
```bash
uv run python -m src.main --mock
```
Mở `http://localhost:8080` để xem preview trực tiếp. Để test xuất file `.mp4`:
```bash
STREAM_MODE=dry_run ENABLE_PREVIEW=0 uv run python -m src.main --mock --max-seconds 15
```

### 2. Chạy với Pokémon Showdown (local)
1. Mở một terminal riêng và chạy server Showdown local (tự clone vào `c:\UIT\Lab\game\pokemon-showdown` ở lần đầu):
```powershell
powershell -ExecutionPolicy Bypass -File scripts/start_showdown.ps1
```
2. Ở terminal chính, chạy AI đấu với bot trên Showdown (`--mock` hoặc `--colab-url https://<link-colab>`):
```bash
uv run python -m src.main --game showdown --mock
```
3. Tuỳ chọn đối thủ qua `--opponent heuristic|random|maxpower|human` (mặc định `heuristic`):
   - Với `--opponent human`, mở `http://localhost:8000` trên trình duyệt rồi thách đấu tên bot được in ra ở terminal ở thể thức `gen9randombattle`.

### 3. Kết nối với Google Colab GPU (`/chat`)
1. Mở [colab_ai_server.ipynb](colab_ai_server.ipynb) trên Google Colab (GPU T4 hoặc L4), chạy Cell 1 & Cell 2 để lấy Public URL.
2. Trên máy local, chạy:
```bash
uv run python -m src.main --colab-url https://<link-colab-tunnel>
```

## Lộ trình phát triển (Pokémon Champions)
1. **Showdown Adapter (`poke-env`) — Đã xong đấu đơn (`gen9randombattle`)**: [ShowdownGame](src/showdown_game.py) tra cứu chính xác bảng khắc hệ, BP, độ chính xác, PP từ engine Showdown; AI chỉ tập trung suy luận chiến thuật và tự học bài học qua KB.
2. **Bước tiếp theo — Đấu đôi / VGC (thể thức Champions) & Team Builder**: Hỗ trợ `DoubleBattle` (2 Pokémon cùng ra sân, chọn mục tiêu, Protect/Fake Out/Speed control) và nạp team tự chọn.
3. **Mở rộng ra ngoài local**: Thử nghiệm server Showdown public hoặc kết nối Pokémon Champions thật qua capture màn hình + điều khiển thực tế.
