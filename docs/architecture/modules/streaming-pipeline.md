# Module: Streaming Pipeline (`main.py`, `config.py`, `renderer.py`, `preview.py`, `web_capture.py`, `subtitles.py`, `streamer.py`)

Nhóm module này chịu trách nhiệm điều phối vòng lặp 30fps, dựng hình HUD 1280×720, phục vụ xem trước trên trình duyệt, chụp Web Studio, xuất phụ đề `.srt` và đẩy video lên YouTube Live.

---

## 1. [src/config.py](../../../src/config.py)
- **`StreamConfig`**: Dataclass đọc toàn bộ cấu hình từ biến môi trường (`STREAM_MODE`, `YOUTUBE_STREAM_KEY`, `GAME_BACKEND`, `COLAB_API_URL`, `PREVIEW_PORT`, `CAPTURE_WEB_PREVIEW`, `POST_BATTLE_DELAY_SEC`, `NO_LLM`, `USE_NEURAL_POLICY`, `NEURAL_MODEL_PATH`, `ENABLE_NEURAL_TRAINING`, `SUBTITLE_VI_PATH`, `AI_MEMORY_PATH`, `AI_KNOWLEDGE_DB_PATH`, v.v.).

## 2. [src/main.py](../../../src/main.py)
- Điểm vào CLI (`python -m src.main`) với các cờ `--mock`, `--game dummy|showdown`, `--opponent`, `--server`, `--colab-url`, `--no-llm`, `--use-nn`, `--rl-train`, `--rl-only`, `--thinking`, `--no-thinking`, `--mode`, `--output`, `--subtitle-vi`, `--max-seconds`, `--trace`.
- Khởi tạo `StreamConfig`, `BaseGame`, `BattleStatsStore`, `TacticalNeuralPolicy` (nếu bật `--use-nn`/`--rl-train`), `BaseLLMClient`, `GameAgent`, `AgentTraceLogger`, `StreamRenderer`, `LivePreviewServer`, `BrowserPreviewCapture`, `SubtitleExporter`, `FFmpegStreamer`.
- Vòng lặp chính duy trì tốc độ khung hình `30fps`, chạy `think_worker` ở thread nền (Smart Router: `--no-llm` / `fast_path_action` / `agent.decide()`, cập nhật `rl_trajectory` nếu bật `--rl-train`, bắn bình luận Stream 2 bất đồng bộ, chờ hoạt ảnh kết trận rồi mới `reset()`).

## 3. [src/renderer.py](../../../src/renderer.py)
- **`StreamRenderer`**: Ghép khung hình game (`640×480`) cùng tiêu đề, badge `LIVE`, thẻ suy nghĩ AI, mục tiêu chiến thuật, lịch sử nước đi và thanh telemetry thành ảnh RGB `1280×720`.

## 4. [src/preview.py](../../../src/preview.py) & [src/preview_ui/](../../../src/preview_ui/index.html)
- **`LivePreviewServer`**: HTTP server đa luồng (`_ReusableThreadingHTTPServer`) chạy mặc định tại `http://localhost:8080`, phục vụ **YouTube 16:9 Live Preview**:
  - `/` (`src/preview_ui/{index.html,styles.css,app.js}`): Bố cục 2 cột — trái (`78%`) nhúng `showdown_stage.html`, phải (`22%`) chứa bóng thoại Aria (hàng đợi `pendingThought` giữ nhịp đọc phụ đề) + PNGTuber 7 biểu cảm.
  - `/showdown-stage` (`src/preview_ui/showdown_stage.html`): Nhúng `battle.js` full khung sân đấu (ẩn hoàn toàn `.battle-log`, phóng to `#arena-pane` 100%), poll `/api/battle-protocol` gửi kèm `viewer_battle_id`, `viewer_ended`, `viewer_busy`, tự điều tiết tốc độ animation nhẹ nhàng (`syncAnimationSpeed`) và chỉ bật overlay thắng/thua khi hết queue.
  - `/game.mjpg`, `/api/state`, `/api/battle-protocol`: Luồng MJPEG fallback, trạng thái Aria và delta Showdown protocol + trạng thái transition kết trận.
  - `/assets/vtuber/<mood>.png`: Bộ sprite PNGTuber 7 biểu cảm (`idle`, `thinking`, `hype`, `panic`, `smug`, `salty`, `ko`, có SVG fallback).
  - `/legacy` & `/stream.mjpg`: Giữ nguyên bản xem MJPEG 720p từ `StreamRenderer` để tương thích ngược (chặn path traversal ở `/static/` và `/assets/vtuber/`).

## 5. [src/streamer.py](../../../src/streamer.py)
- **`FFmpegStreamer`**: Tìm binary `ffmpeg` (hệ thống hoặc `imageio-ffmpeg`), mở tiến trình con nhận raw `rgb24` video qua `stdin` và `s16le` stereo audio qua local TCP socket (`127.0.0.1:<port>`). Hỗ trợ 2 chế độ xuất:
  - `rtmp`: Đẩy trực tiếp tới `rtmp://a.rtmp.youtube.com/live2/<key>`.
  - `dry_run`: Ghi ra file `.mp4` cục bộ (`output_preview.mp4`) để kiểm thử.
