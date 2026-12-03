# Module: Streaming Pipeline (`main.py`, `config.py`, `renderer.py`, `preview.py`, `streamer.py`)

Nhóm module này chịu trách nhiệm điều phối vòng lặp 30fps, dựng hình HUD 1280×720, phục vụ xem trước trên trình duyệt và đẩy video lên YouTube Live.

---

## 1. [src/config.py](../../../src/config.py)
- **`StreamConfig`**: Dataclass đọc toàn bộ cấu hình từ biến môi trường (`STREAM_MODE`, `YOUTUBE_STREAM_KEY`, `GAME_BACKEND`, `COLAB_API_URL`, `PREVIEW_PORT`, `AI_MEMORY_PATH`, `AI_KNOWLEDGE_DB_PATH`, v.v.).

## 2. [src/main.py](../../../src/main.py)
- Điểm vào CLI (`python -m src.main`) với các cờ `--mock`, `--game dummy|showdown`, `--opponent`, `--colab-url`, `--max-seconds`, `--reset-kb`, `--trace`.
- Khởi tạo `StreamConfig`, `BaseGame`, `SelfLearningKnowledgeBase`, `BaseLLMClient`, `GameAgent`, `AgentTraceLogger`, `StreamRenderer`, `LivePreviewServer`, `FFmpegStreamer`.
- Vòng lặp chính duy trì tốc độ khung hình `30fps`, chạy `think_worker` ở thread nền (tự động phát hiện `battle_tag` mới để gọi `agent.start_episode()` và truyền `game.battle_log()` vào `agent.learn_from_result()` cuối trận), và tự động lưu `AgentMemory` mỗi `180s` (cũng như khi thoát chương trình).

## 3. [src/renderer.py](../../../src/renderer.py)
- **`StreamRenderer`**: Ghép khung hình game (`640×480`) cùng tiêu đề, badge `LIVE`, thẻ suy nghĩ AI (hiệu ứng typewriter 2 ký tự/frame), mục tiêu chiến thuật, lịch sử nước đi và thanh telemetry (`SCENE`, `BRAIN`, `SESSION`, `KB`) thành ảnh RGB `1280×720`.

## 4. [src/preview.py](../../../src/preview.py) & [src/preview_ui/](../../../src/preview_ui/index.html)
- **`LivePreviewServer`**: HTTP server đa luồng (`_ReusableThreadingHTTPServer`) chạy mặc định tại `http://localhost:8080`, phục vụ **Web Broadcast Studio 16:9 60fps** (thân thiện với OBS `?obs=1` / phím `T` và Demo Sandbox phím `D`):
  - `/` (`src/preview_ui/{index.html,styles.css,app.js}`): Sân khấu game + Manga Thought Bubble trên đầu VTuber + Phụ đề YouTube highlight từ khóa + Toast sự kiện.
  - `/game.mjpg`: Luồng MJPEG thô sắc nét của khung hình game (`update_game_frame`).
  - `/api/state`: Trạng thái JSON thời gian thực (`mood`, `thought`, `subgoal`, `thinking_cues`, `wins`/`losses`, `toasts`).
  - `/assets/vtuber/<mood>.png`: Bộ sprite PNGTuber 4 biểu cảm (`idle`, `thinking`, `hype`, `panic`) trong `assets/vtuber/` (tách nền qua [scripts/chroma_key_vtuber.py](../../../scripts/chroma_key_vtuber.py), có SVG fallback).
  - `/legacy` & `/stream.mjpg`: Giữ nguyên bản xem MJPEG 720p từ `StreamRenderer` để tương thích ngược (chặn path traversal ở `/static/` và `/assets/vtuber/`).

## 5. [src/streamer.py](../../../src/streamer.py)
- **`FFmpegStreamer`**: Tìm binary `ffmpeg` (hệ thống hoặc `imageio-ffmpeg`), mở tiến trình con nhận raw `rgb24` video qua `stdin` và `s16le` stereo audio qua local TCP socket (`127.0.0.1:<port>`). Hỗ trợ 2 chế độ xuất:
  - `rtmp`: Đẩy trực tiếp tới `rtmp://a.rtmp.youtube.com/live2/<key>`.
  - `dry_run`: Ghi ra file `.mp4` cục bộ (`output_preview.mp4`) để kiểm thử.
