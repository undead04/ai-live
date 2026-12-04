# ADR-008: Web Broadcast Preview 16:9 & Reactive PNGTuber HUD

- **Trạng thái**: Accepted
- **Ngày**: 2026-12-01
- **Phạm vi**: `src/preview.py`, `src/preview_ui/*`, `src/main.py`, `assets/vtuber/*`, `scripts/prepare_vtuber_assets.py`

## Bối cảnh
Giao diện xem trước cũ chỉ nhúng một ảnh MJPEG 720p vẽ bằng Pillow (`src/renderer.py`), thiếu nhân vật VTuber, chuyển động mượt 60fps và không đủ hấp dẫn khi quay video đăng YouTube hay thu OBS.

## Quyết định
1. **Giữ `src/renderer.py` cho RTMP/MP4, nâng cấp `src/preview.py` thành Web Broadcast Studio 60fps**:
   - Phục vụ bộ giao diện HTML/CSS/JS thuần (zero-CDN, chạy offline) tại [src/preview_ui/](../../../src/preview_ui/index.html) trên route `/`, tách luồng game sắc nét `/game.mjpg` và dữ liệu JSON `/api/state`.
   - Hỗ trợ chế độ OBS sạch (`?obs=1` hoặc phím `T`), Demo Sandbox (`D`) để test hiệu ứng bất cứ lúc nào, và giữ `/legacy` + `/stream.mjpg` để tương thích ngược hoàn toàn.
2. **PNGTuber 4 biểu cảm tách nền trong suốt (`assets/vtuber/*.png`)**:
   - Dùng `scripts/prepare_vtuber_assets.py` chuẩn hóa nền cho 7 biểu cảm (`idle`, `thinking`, `hype`, `panic`, `smug`, `salty`, `ko`) chuẩn `768×768` RGBA; suy luận biểu cảm tức thì trong `infer_vtuber_mood()` hoặc từ `commentary.mood` (không phụ thuộc `poke_env`).
   - Nếu thiếu file PNG, giao diện tự fallback sang avatar SVG dự phòng.
3. **Thể hiện suy nghĩ AI theo 2 nhịp & Toast sự kiện**:
   - **Bong bóng suy nghĩ kiểu Manga** trên đầu VTuber hiển thị sóng não và `thinking_cues` khi `THINKING`, chuyển sang mục tiêu & nước đi gần đây khi `PLAYING`.
   - **Phụ đề kiểu YouTube** có hiệu ứng gõ chữ + highlight từ khóa (`x2`, `x4`, `STAB`, `MIỄN NHIỄM`, `TERA`) kích hoạt chuyển động nói cho VTuber.
   - **Toast nổi** thông báo lộ bài địch (`🔍 LỘ BÀI ĐỊCH`), bài học mới (`🧠 AI HỌC BÀI MỚI!`) và kết quả trận.

## Hệ quả
- **Tích cực**: Quay OBS / trình duyệt 60fps mượt hơn hẳn Pillow, có nhân vật VTuber biểu cảm sống động và truyền tải rõ ràng lý do AI chọn chiêu cho khán giả YouTube.
- **Đánh đổi**: Pipeline đẩy thẳng RTMP/MP4 (`FFmpegStreamer`) vẫn dùng khung hình 720p30 từ `StreamRenderer`.
