# Feature Specification: Core AI Đấu Pokémon & Showdown Singles (v1)

**Feature Branch**: `001-core-showdown-v1` (đã merge vào `main` tại commit `65548cd`)

**Created**: 2026-12-01

**Status**: Implemented (Singles `gen9randombattle` hoàn tất; Doubles/VGC để ở spec tiếp theo)

**Input**: Tái cấu trúc `ai-live` từ bot chơi Pokémon RPG giả lập sang core đấu Pokémon chiến thuật (hướng tới Pokémon Champions), kết nối Pokémon Showdown qua `poke-env` và giữ nguyên pipeline livestream 720p30.

## User Scenarios & Testing

### User Story 1 - Vận hành Core AI + Kho Tri Thức Tự Học không phụ thuộc game cụ thể (Priority: P1) ✅ Đã xong

Là người phát triển, tôi muốn tách toàn bộ phần suy luận LLM, trí nhớ ngắn hạn và kho tri thức SQLite FTS5 ra khỏi logic giả lập GameBoy cũ, để có thể gắn bất kỳ môi trường đấu Pokémon nào qua một interface chung.

**Independent Test**: Chạy `.venv\Scripts\python tests\test_core.py` (kiểm tra KB, JSON parser, 30 lượt đấu với `DummyBattleGame` + `MockLLMClient`, fallback khi LLM trả rác, và kích thước khung hình `StreamRenderer`).

**Acceptance Scenarios**:
1. **Given** `DummyBattleGame` và `MockLLMClient`, **When** chạy 30 lượt liên tiếp, **Then** mọi hành động AI chọn đều nằm trong `legal_actions` và hệ thống tự reset + học sau kết quả trận đấu (`learn_from_result`).
2. **Given** LLM trả về chuỗi không phải JSON, **When** `GameAgent.decide()` xử lý, **Then** hệ thống fallback an toàn về `legal_actions[0]` mà không crash.
3. **Given** một bài học tương đồng đã tồn tại trong `SelfLearningKnowledgeBase`, **When** gọi `record_lesson()`, **Then** DB không tạo dòng trùng mà cộng điểm tin cậy (`+0.4`, tối đa `10.0`) và tăng `uses`.

---

### User Story 2 - Đấu Pokémon Showdown (Đấu đơn `gen9randombattle`) & Tự tra cứu dữ liệu tĩnh (Priority: P1) ✅ Đã xong

Là người xem/chủ kênh, tôi muốn AI tự đấu với bot (hoặc người thật) trên server Pokémon Showdown local, trong đó các thông số tĩnh (khắc hệ, BP, độ chính xác, PP) được tính chính xác từ engine thay vì AI tự đoán mò.

**Independent Test**: Bật server Showdown local (`scripts/start_showdown.ps1`) rồi chạy `.venv\Scripts\python tests\test_showdown_e2e.py`.

**Acceptance Scenarios**:
1. **Given** server Showdown local chạy ở cổng `8000`, **When** `ShowdownGame(opponent="random")` khởi chạy, **Then** AI tự đăng nhập, đánh trọn ít nhất 1 trận `gen9randombattle` và trả về `result() -> (won, summary)`.
2. **Given** một lượt đấu đang chờ quyết định, **When** gọi `observe()`, **Then** `Observation.text` chứa mục `Chiêu khả dụng:` kèm hệ số khắc hệ (`damage_multiplier`) và `get_frame()` trả về ảnh `640x480` không block mạng.
3. **Given** cấu hình format chứa `doubles` hoặc `vgc`, **When** khởi tạo `ShowdownGame`, **Then** hệ thống báo lỗi `NotImplementedError` rõ ràng bằng tiếng Việt (chưa hỗ trợ ở v1).

---

### User Story 3 - Livestream 720p30 lên Web Preview / YouTube RTMP & Kết nối Colab GPU (Priority: P2) ✅ Đã xong

Là streamer, tôi muốn khung hình trận đấu, mục tiêu, suy nghĩ AI gõ chữ và nước đi gần đây được ghép thành video 1280x720@30fps để xem trước qua trình duyệt (`:8080`) hoặc phát trực tiếp lên YouTube Live, với bộ não LLM chạy cục bộ hoặc gọi sang Colab GPU qua `/chat`.

**Independent Test**: Chạy `$env:STREAM_MODE="dry_run"; $env:ENABLE_PREVIEW="0"; .venv\Scripts\python -m src.main --game showdown --opponent random --mock --max-seconds 60`.

**Acceptance Scenarios**:
1. **Given** chế độ `dry_run` với `--game showdown --mock`, **When** chạy 60 giây, **Then** tiến trình xuất file `.mp4` hợp lệ, lưu `saves/ai_memory.json` và dừng sạch (`Stopped cleanly`).
2. **Given** server Colab đang chạy `colab_ai_server.py`, **When** máy local gọi `RemoteColabClient.chat()`, **Then** giao tiếp qua chuẩn OpenAI messages tại endpoint `POST /chat`.

---

### Edge Cases & Phạm vi ngoài v1

- **Đã xử lý:** Tên tài khoản bot Showdown tự sinh chứa `_` hoặc dài >18 ký tự gây lỗi login → ép tên `AILive<rand4>` / `OppBot<rand4>` (`<= 18` ký tự).
- **Đã xử lý:** `DummyBattleGame` bị gọi song song giữa thread render và `think_worker` → bọc `threading.RLock()`.
- **Ngoài phạm vi v1 (để ở spec tiếp theo):** Đấu đôi / VGC (`DoubleBattle`, chọn 2 hành động + mục tiêu), Team Builder tuỳ chỉnh, và điều khiển game Pokémon Champions thật qua capture màn hình.
