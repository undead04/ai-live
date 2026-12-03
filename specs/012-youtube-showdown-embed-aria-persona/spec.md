# Feature Specification: YouTube-Ready Minimalist Preview, Official Pokémon Showdown Embed, & Aria VTuber Persona

**Feature Branch**: `012-youtube-showdown-embed-aria-persona`

**Created**: 2026-12-02

**Status**: Implemented (đã qua `compileall`, 11 bộ unit test, và kiểm tra HTTP endpoints live tại `http://localhost:8080`; chưa chụp ảnh qua webview browser do IDE chưa gắn browser window)

**Input**: Nâng cấp `http://localhost:8080` thành màn hình phát sóng YouTube tối giản 16:9 dùng trực tiếp cho OBS Browser Source: bên trái (~78%) nhúng trực tiếp giao diện trận đấu Pokémon Showdown thật (`battle.js` + `battle.css`) qua luồng protocol thời gian thực, bên phải (~22%) chỉ giữ cột nhỏ chứa bong bóng thoại và nhân vật AI VTuber **Aria**, đồng thời tách module `src/persona.py` định nghĩa đầy đủ tên, tính cách, cách xưng hô và cập nhật `DEFAULT_SYSTEM_PROMPT`.

## User Scenarios & Testing

### User Story 1 - Nhúng giao diện trận đấu Pokémon Showdown thật (Priority: P1)

Là người xem / quay livestream YouTube, tôi muốn khung game bên trái hiển thị trực tiếp sân đấu Pokémon Showdown nguyên bản (sprite động, thanh HP mượt, hiệu ứng tung chiêu, nền sân đấu và nhật ký trận) thay vì thẻ vẽ PIL đơn giản, hoạt động cho cả `ShowdownGame` lẫn `DummyBattleGame` (`--mock`).

**Independent Test**: `GET /showdown-stage` trả về 200 HTML có nạp `battle.js` và poll `/api/battle-protocol`; `GET /api/battle-protocol?battle_id=...&since=...` trả về đúng delta dòng protocol từ `BaseGame.get_battle_protocol()`.

**Acceptance Scenarios**:
1. **Given** `ShowdownGame` hoặc `DummyBattleGame` đang chạy, **When** `LivePreviewServer` nhận protocol qua `update_battle_protocol()`, **Then** `/api/battle-protocol` trả danh sách dòng protocol chuẩn Showdown (`|player|`, `|switch|`, `|move|`, `|turn|`, `|win|`) và chỉ trả phần mới khi client gửi `since` trùng `battle_id`.
2. **Given** chuyển sang trận đấu mới (`battle_id` thay đổi), **When** `/showdown-stage` poll `/api/battle-protocol`, **Then** backend trả `"reset": true` và frontend khởi tạo lại `new Battle(...)` sạch sẽ theo góc nhìn `player_side`.

---

### User Story 2 - Bố cục YouTube 16:9 tối giản: Game lớn trái + Cột VTuber nhỏ phải (Priority: P1)

Là người quay OBS / livestream YouTube, tôi muốn truy cập `http://localhost:8080` là thấy ngay màn hình phát sóng sạch 16:9: bỏ toàn bộ thanh công cụ trên cùng, header telemetry, toast nổi và phụ đề đè lên game; chỉ còn khung game bên trái (~78%) và cột nhỏ bên phải (~22%) gồm bong bóng thoại gọn phía trên và nhân vật Aria PNGTuber ở dưới.

**Independent Test**: `GET /` trả về HTML chứa `showdown-frame`, `vtuber-column`, `speech-bubble`, và không chứa `studio-bar` hay `broadcast-header`.

**Acceptance Scenarios**:
1. **Given** mở `http://localhost:8080` ở tỷ lệ 16:9 (1280×720 hoặc 1920×1080), **When** tải trang, **Then** khung game chiếm trọn ~78% bên trái không bị chữ/toast che khuất, cột phải ~22% hiển thị bong bóng thoại tiếng Việt + Aria PNGTuber 4 biểu cảm (`idle`, `thinking`, `hype`, `panic`).
2. **Given** người dùng cần test biểu cảm khi chưa vào trận, **When** nhấn phím `D`, **Then** Demo Sandbox drawer mở tạm để test 4 trạng thái và đóng lại sạch sẽ khi quay lại live.

---

### User Story 3 - Nhân vật VTuber Aria & System Prompt giàu cá tính (Priority: P1)

Là chủ kênh YouTube, tôi muốn AI có nhân vật rõ ràng tên **Aria** (gamer girl năng động, tự tin, hay gáy nhẹ khi outplay, hoảng dễ thương khi HP thấp, cay cú dễ thương khi thua, xưng `"mình"` / `"Aria"`, gọi người xem là `"cả nhà"` / `"mấy bạn"`) được tích hợp vào `DEFAULT_SYSTEM_PROMPT` mà vẫn giữ nguyên 100% kỷ luật chiến thuật Tầng 1 và JSON schema `"thought"` / `"action"`.

**Independent Test**: `DEFAULT_PERSONA` (`src/persona.py`) cung cấp `build_system_prompt()` chứa tên `"Aria"`, đại từ `"cả nhà"`, playbook Tầng 1, và định dạng JSON `thought` + `action`; `src/agent.py`, `src/main.py`, `src/preview.py`, và `src/llm.py` (`MockLLMClient`) đồng bộ lời chào/thắng/thua/bình luận theo giọng Aria.

---

### User Story 4 - Fallback Offline & Tương thích ngược (Priority: P2)

Khi máy mất mạng không tải được script/sprite từ `play.pokemonshowdown.com` hoặc người dùng nhấn phím `V`, khung game tự động lùi về luồng `/game.mjpg` cục bộ; các route cũ (`/legacy`, `/stream.mjpg`, `/game.mjpg`, `/api/state`, `/assets/vtuber/*`) và chặn path traversal vẫn hoạt động nguyên vẹn.

---

### Edge Cases & Ràng buộc

- Giữ nguyên nguyên tắc I của Constitution: `src/game.py` (`BaseGame`) và `src/preview.py` không import `poke_env`.
- `get_battle_protocol()` phải non-blocking (chỉ đọc snapshot dưới lock, không chờ I/O mạng).
- Giữ nguyên chữ ký `LivePreviewServer(width, height, port=8080)` và toàn bộ bài test hiện có trong `tests/`.

---

## Post-Implementation Sync Updates (2026-12-03)

- **7 biểu cảm VTuber Aria & Anti-Repetition Persona (`src/persona.py`, `src/preview.py`, `src/preview_ui/`)**:
  - Mở rộng từ 4 lên **7 mood** (`idle`, `thinking`, `hype`, `panic`, `smug`, `salty`, `ko`) kèm fallback sprite an toàn (`smug->hype`, `salty->panic`, `ko->panic`).
  - Tinh chỉnh `ARIA_PERSONA` theo phong cách YouTuber tự nhiên hơn (tự xưng `"tui"`/`"bổn AI"`, gọi khán giả `"cả nhà"`/`"mấy ông"`/`"mấy bạn"`/`"chat"`), chống lặp văn mẫu, đặt `"action"` lên đầu JSON schema và gỡ bỏ khóa cứng cấm switch 2 lượt liền trong playbook.
- **Khung sân đấu Showdown Full-Width (ẩn `.battle-log`)**:
  - Trong `src/preview_ui/showdown_stage.html`: giữ `<div class="battle-log"></div>` ẩn bằng `display: none !important;` trong DOM để `window.Battle` không lỗi, đồng thời cho `#arena-pane` chiếm `100%` chiều rộng và scale theo `window.innerWidth` để sân đấu hiển thị to rõ trên OBS/YouTube.
- **Đồng bộ 2 chiều Preview ↔ Backend & Nhịp phụ đề**:
  - `showdown_stage.html` gửi `viewer_battle_id`, `viewer_ended`, `viewer_busy` qua `/api/battle-protocol`; bỏ cutoff sớm `1600ms`/`4500ms` ở overlay kết trận và làm dịu `syncAnimationSpeed()` (`backlog > 6 -> 140ms`, `backlog > 12 -> 60ms`).
  - `src/main.py` đồng bộ nhịp chuyển lượt theo `viewer_busy` (`viewer_turn_sync_timeout_sec`) + thời gian đọc phụ đề (`min_subtitle_read_sec`) và chờ `viewer_ended && !viewer_busy` trước khi đếm ngược `post_battle_delay_sec`; `app.js` thêm hàng đợi `pendingThought` (`MIN_SUBTITLE_DWELL_MS = 1400`).
- **Tên nhân vật Showdown (`AriaBot`) & Dọn phòng cũ**:
  - `ShowdownGame` dùng tên mặc định `AriaBot` (đối thủ `RivalBotXX`) và dọn sạch các phòng cũ tồn đọng lúc startup/close.
