# AI Live — AI Chơi Game & Phát YouTube Live 100% trên Google Colab Pro

Dự án MVP cho phép AI tự chơi game GBA/GameBoy (`mGBA Libretro` cho `.gba` và `PyBoy` cho `.gb`/`.gbc`), tự suy nghĩ bằng Vision-LLM (`Qwen2.5-VL-7B`), hiển thị suy nghĩ bằng chữ tiếng Việt (hiệu ứng gõ chữ RPG), kèm âm thanh game và bắn thẳng RTMP lên **YouTube Live** thông qua `FFmpeg`.

Laptop của bạn **không cần mở OBS hay chạy game**, hoàn toàn rảnh để làm việc khác.

## Cấu trúc thư mục
- [src/config.py](src/config.py): Cấu hình độ phân giải (`1280x720 @ 30fps`), RTMP YouTube, model AI, đường dẫn lưu save.
- [src/agent.py](src/agent.py): Vision-LLM Agent (`Qwen2.5-VL-7B-Instruct` 4-bit) + **Anti-Stuck Detector** + `MockAIAgent` để test không cần GPU.
- [src/renderer.py](src/renderer.py): Ghép màn hình GameBoy, khung mục tiêu, khung suy nghĩ AI (typewriter) và lịch sử nút bấm.
- [src/streamer.py](src/streamer.py): Pipeline `FFmpeg` đẩy video RGB24 + audio PCM lên YouTube RTMP (hoặc xuất `.mp4` khi chạy `dry_run`).
- [src/main.py](src/main.py): Vòng lặp chính bất đồng bộ (AI suy nghĩ ở thread riêng để stream luôn giữ đều 30fps) + tự động lưu save lên Google Drive mỗi 3 phút.
- [colab_launcher.ipynb](colab_launcher.ipynb): Notebook chạy trực tiếp trên Google Colab Pro.

## Cách chạy trên Google Colab Pro
1. Upload toàn bộ thư mục này lên Google Colab (hoặc push lên GitHub rồi `git clone` trong Colab).
2. Mở [colab_launcher.ipynb](colab_launcher.ipynb), chọn Runtime **GPU (T4 hoặc L4)**.
3. Chạy Cell 1 & Cell 2 để cài đặt thư viện và mount Google Drive.
4. Copy file ROM `.gba` (hoặc `.gb`/`.gbc`) hợp pháp của bạn vào thư mục `MyDrive/ai-live/roms/pokemon_emerald.gba`.
5. Vào **YouTube Studio -> Phát trực tiếp (Go Live)** để lấy **Stream Key**.
6. Chạy Cell 3, dán Stream Key vào ô nhập (ẩn) và xem AI tự chơi trực tiếp trên kênh YouTube của bạn!
