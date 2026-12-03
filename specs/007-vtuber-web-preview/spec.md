# Feature Specification: Web Broadcast Preview & Reactive PNGTuber HUD

**Feature Branch**: `007-vtuber-web-preview`

**Created**: 2026-12-01

**Status**: Implemented (đã kiểm thử qua 7 bộ test đơn vị và kiểm tra trực quan trên trình duyệt tại `http://localhost:8080`)

**Input**: Nâng cấp giao diện xem trước (`LivePreviewServer`) thành sân khấu YouTube Broadcast 16:9 60fps bằng HTML/CSS/JS, tích hợp model AI VTuber PNGTuber 4 biểu cảm (`idle`, `thinking`, `hype`, `panic`) đứng bên phải, Bong bóng suy nghĩ kiểu Manga phía trên đầu VTuber, phụ đề phát ngôn YouTube highlight từ khóa, toast thông báo sự kiện (`LỘ BÀI ĐỊCH`, `AI HỌC BÀI MỚI`, `CHIẾN THẮNG`), và Demo Sandbox để test trực tiếp.

## User Scenarios & Testing

### User Story 1 - Sân khấu YouTube Broadcast 16:9 & Chế độ OBS (Priority: P1)

Là người quay video YouTube / livestream, tôi muốn truy cập `http://localhost:8080` là thấy ngay khung hình 16:9 sắc nét với màn hình game bên trái (~66%), cột VTuber bên phải (~34%), phím tắt `T` / `?obs=1` để ẩn thanh điều khiển cho OBS Browser Source, và bảng Demo Sandbox (`D`) để bấm thử mọi biểu cảm/toast ngay cả khi chưa vào trận.

**Independent Test**: `GET /` trả về HTML sân khấu 16:9 dùng `/game.mjpg`, `/static/styles.css`, `/static/app.js`; `GET /legacy` vẫn giữ nguyên bản xem MJPEG 720p cũ.

**Acceptance Scenarios**:
1. **Given** `LivePreviewServer` đang chạy, **When** mở `/` trên trình duyệt hoặc `/?obs=1` trong OBS, **Then** tải đầy đủ HTML/CSS/JS offline (không cần CDN ngoài), hiển thị luồng game `/game.mjpg` và ẩn thanh điều khiển khi `?obs=1` hoặc nhấn `T`.
2. **Given** người dùng nhấn `D` hoặc nút Demo, **When** chọn các nút trạng thái/toast mẫu, **Then** giao diện cập nhật tức thì để quay/kiểm tra từng hiệu ứng.

---

### User Story 2 - Bộ sprite PNGTuber 4 biểu cảm nền trong suốt (Priority: P1)

Là người quay video, tôi muốn có sẵn 4 ảnh anime AI VTuber nền trong suốt (`assets/vtuber/{idle,thinking,hype,panic}.png`) đồng nhất cùng một nhân vật, tự động đổi biểu cảm và chuyển động nhún/thở/nói ở 60fps, đồng thời có thể tự thay file ảnh PNG khác cùng tên bất cứ lúc nào.

**Independent Test**: `assets/vtuber/{idle,thinking,hype,panic}.png` tồn tại ở định dạng RGBA có alpha trong suốt, `GET /assets/vtuber/idle.png` trả về 200 PNG, và `infer_vtuber_mood()` trả đúng `"thinking"`, `"panic"`, `"hype"`, `"idle"` theo ngữ cảnh.

**Acceptance Scenarios**:
1. **Given** trạng thái `THINKING` hoặc `DEEP-THINK`, **When** cập nhật state, **Then** `infer_vtuber_mood()` trả `"thinking"`, nhân vật đổi sang sprite `thinking.png` kèm hiệu ứng nghiêng suy tư.
2. **Given** HP phe ta thấp (`<= 29%`), `yếu x4`, `bị hạ gục`, hoặc thua trận, **When** cập nhật state, **Then** chuyển sang `panic.png`; khi có `x2`/`x4`/`TERA` hoặc thắng trận, chuyển sang `hype.png`.
3. **Given** người dùng xóa hoặc chưa có file PNG trong `assets/vtuber/`, **When** mở Web Preview, **Then** hiển thị avatar SVG dự phòng mà không bị vỡ bố cục.

---

### User Story 3 - Bong bóng suy nghĩ Manga, Phụ đề YouTube & Toast sự kiện (Priority: P1)

Là người xem video, tôi muốn thấy tiến trình suy luận của AI trực quan qua 2 lớp: (1) **Bong bóng suy nghĩ kiểu Manga** trên đầu VTuber (hiện sóng não & các manh mối đang cân nhắc lúc `THINKING`, hiện mục tiêu & nước đi gần đây lúc `PLAYING`), (2) **Phụ đề kiểu YouTube** ở đáy màn hình game có hiệu ứng gõ chữ + tô màu từ khóa (`x2`/`x4`, `STAB`, `MIỄN NHIỄM`, `TERA`), và (3) **Toast nổi** khi địch lộ Item/Ability hoặc AI học được bài học mới.

**Independent Test**: `update_state()` và `push_toast()` cập nhật `/api/state` đúng JSON; trình duyệt hiển thị bong bóng suy nghĩ, phụ đề highlight từ khóa, và toast tự ẩn sau 4.5s.

**Acceptance Scenarios**:
1. **Given** `think_worker` chuẩn bị gọi `agent.decide()`, **When** đẩy state `THINKING` kèm `thinking_cues`, **Then** bong bóng suy nghĩ hiện ngay sóng não và manh mối trận đấu trong lúc chờ LLM.
2. **Given** `ShowdownGame.battle_log()` có dòng mới chứa `"lộ Item "` hoặc `"lộ Ability "`, **When** `main.py` đồng bộ state, **Then** đẩy toast `🔍 LỘ BÀI ĐỊCH` lên góc màn hình game.
3. **Given** trận đấu kết thúc và AI rút ra bài học phản tư mới, **When** `_finish_battle_and_reset()` chạy, **Then** đẩy toast `🧠 AI HỌC BÀI MỚI!` và kết quả trận đấu.

---

### User Story 4 - Tương thích ngược & An toàn đường dẫn (Priority: P2)

Là lập trình viên, tôi muốn giữ nguyên chữ ký `LivePreviewServer(width, height, port=8080)`, giữ `/stream.mjpg` hoạt động như cũ cho `test_core.py` và người dùng cũ, chặn hoàn toàn path traversal ở `/static/` và `/assets/vtuber/`, và giữ `src/preview.py` không import `poke_env`.

**Independent Test**: `GET /assets/vtuber/../../pyproject.toml` trả về 404; toàn bộ 6 suite test cũ không cần sửa vẫn pass.

---

### Edge Cases & Ràng buộc

- Không phụ thuộc CDN ngoài (font/icon/CSS/JS thuần nội bộ) để mở preview offline ổn định khi quay video.
- `src/renderer.py` giữ nguyên pipeline 720p30 cho `FFmpegStreamer` (RTMP / MP4).
- Nếu thiếu file trong `assets/vtuber/`, HTML/JS tự fallback sang SVG avatar mà không văng lỗi console.
