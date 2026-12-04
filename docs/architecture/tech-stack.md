# Tech Stack — Công nghệ & Hạ tầng

Tài liệu liệt kê toàn bộ công nghệ, thư viện và dịch vụ ngoài được sử dụng trong `ai-live` (đối chiếu từ [pyproject.toml](../../pyproject.toml) và mã nguồn `src/`).

---

## 1. Runtime & Quản lý gói

| Thành phần | Phiên bản / Cấu hình | Vai trò |
| :--- | :--- | :--- |
| **Python** | `>= 3.11` | Ngôn ngữ chính cho toàn bộ core, agent, renderer và server |
| **uv** | `pyproject.toml` (`package = false`) | Quản lý môi trường ảo `.venv` và khóa phiên bản (`uv.lock`) |

---

## 2. Thư viện Core (Local / CPU)

Các thư viện bắt buộc khi chạy ở máy local (`--mock` hoặc `--colab-url`):

| Gói | Phiên bản | Module sử dụng | Mục đích |
| :--- | :--- | :--- | :--- |
| **Pillow** | `>= 10.0.0` | `src/game.py`, `src/showdown_game.py`, `src/renderer.py`, `src/preview.py`, `src/llm.py` | Vẽ khung hình game, render HUD 1280×720, mã hóa JPEG/PNG |
| **NumPy** | `>= 1.26.0` | `src/renderer.py`, `src/streamer.py` | Tạo nền gradient/lưới cyber-gaming nhanh bằng vector hóa, xử lý buffer audio/video |
| **Requests** | `>= 2.31.0` | `src/llm.py` | Gọi HTTP API tới `RemoteColabClient` (`/chat`) và `VLLMOpenAIClient` (`/v1/chat/completions`) |
| **imageio-ffmpeg** | `>= 0.5.1` | `src/streamer.py` | Cung cấp binary `ffmpeg` dự phòng nếu máy không cài sẵn trong `PATH` |
| **poke-env** | `>= 0.17.0` | `src/showdown_game.py`, `src/pokedex_knowledge.py` | Giao tiếp WebSocket với Pokémon Showdown và tra cứu `GenData` (khắc hệ, move, stats, ability) |
| **sqlite3** (stdlib) | Built-in | `src/knowledge.py` | Lưu lịch sử thắng/thua (`BattleStatsStore` tại `saves/knowledge.db`) |

---

## 3. Stack AI / Deep RL / GPU Tùy chọn

Các thư viện nặng được **lazy-import** trong `TacticalNeuralPolicy` (`src/tactical_nn.py`), `TransformersQwenClient` (`src/llm.py`) và `colab_ai_server.py` để máy local chạy `--mock` hoặc `--colab-url` không cần GPU hay tải PyTorch khi chưa bật Deep RL (`--use-nn` / `scripts/train_rl.py`):

| Gói | Phiên bản | Vai trò |
| :--- | :--- | :--- |
| **PyTorch** | `>= 2.2.0` | Chạy `TacticalNeuralPolicy` (PPO-Clip Residual Actor-Critic trên CPU/CUDA) và `TransformersQwenClient` |
| **Transformers** | `>= 4.49.0` | Nạp và chạy mô hình Vision-LLM (`Qwen/Qwen3.5-4B` mặc định) |
| **Accelerate** & **bitsandbytes** | `>= 0.30.0`, `>= 0.43.0` | Phân bổ thiết bị `device_map` và lượng tử hóa 4-bit/8-bit |
| **qwen-vl-utils** | `>= 0.0.8` | Tiền xử lý ảnh đầu vào (`MAX_VISION_PIXELS = 320 * 288`) cho dòng Qwen-VL |
| **FastAPI** & **Uvicorn** & **Pydantic** | `>= 0.115.0`, `>= 0.32.0`, `>= 2.9.0` | Cung cấp HTTP server `/chat` và `/health` trong `colab_ai_server.py` |
| **vLLM** (OpenAI-compatible) | Tùy chọn ngoài | Phục vụ LLM tốc độ cao qua `VLLMOpenAIClient` (hỗ trợ 2 tier `fast` và `smart`) |

---

## 4. Dịch vụ ngoài & Giao thức

| Dịch vụ / Giao thức | Cổng / Endpoint mặc định | Vai trò |
| :--- | :--- | :--- |
| **Pokémon Showdown (Node.js)** | `ws://localhost:8000/showdown/websocket` | Server đấu Pokémon local (cài và khởi chạy qua [scripts/start_showdown.ps1](../../scripts/start_showdown.ps1)) |
| **MJPEG Live Preview** | `http://localhost:8080` | Xem trước stream trực tiếp trên trình duyệt (`src/preview.py`) |
| **YouTube Live RTMP** | `rtmp://a.rtmp.youtube.com/live2/<key>` | Đẩy luồng H.264/AAC 720p30 lên YouTube Live (`src/streamer.py`) |

---

## 5. Công cụ phát triển & Đặc tả

- **Dữ liệu văn bản & Set Showdown (`data/showdown/`)**: `abilities.json`, `items.json`, và `randbats_gen9_sets.json` (509 loài Gen 9 Random Battle) được xuất sẵn từ clone `pokemon-showdown` qua [scripts/export_showdown_text.py](../../scripts/export_showdown_text.py) (chỉ cần Node.js lúc chạy script export; runtime chính không phụ thuộc Node.js).
- **Spec Kit** (`.specify/`, `.agents/skills/speckit-*`): Quy trình đặc tả → thiết kế → chia task → triển khai (`spec.md` → `plan.md` → `tasks.md`).
- **AST Dependency Mapper** ([scripts/gen_map.py](../../scripts/gen_map.py)): Phân tích tĩnh mã nguồn `src/` bằng module `ast` để xuất bản đồ tương tác [docs/architecture_map.html](../architecture_map.html).
- **Deep RL Self-Play Trainer** ([scripts/train_rl.py](../../scripts/train_rl.py)): Huấn luyện `TacticalNeuralPolicy` bằng Self-Play + `heuristic` + `maxpower` trên Showdown local.
- **VTuber Asset Prep** ([scripts/prepare_vtuber_assets.py](../../scripts/prepare_vtuber_assets.py)): Chuẩn hóa bộ sprite PNGTuber 768×768 RGBA nền trong suốt.
- **Eval & DoD Verification (`scripts/`)**: [scripts/eval_battles.py](../../scripts/eval_battles.py) chạy đánh giá nhiều trận headless; [scripts/verify_agent.py](../../scripts/verify_agent.py) kiểm tra tự động DoD trên JSONL trace.
- **Test Suite** (`tests/`): `test_core.py`, `test_ability_item_knowledge.py`, `test_agent_loop_b2.py`, `test_agent_trace_verify.py`, `test_battle_knowledge.py`, `test_battle_session_scouting.py`, `test_compact_memory_team_status.py`, `test_preview_broadcast.py`, `test_ranked_ladder.py`, `test_tactical_engine.py`, `test_tactical_nn.py`, `test_showdown_e2e.py`.
