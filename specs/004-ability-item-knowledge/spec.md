# Feature Specification: Kiến Thức Ability & Vật Phẩm Hai Tầng (Two-Tier Ability & Item Knowledge)

**Feature Branch**: `004-ability-item-knowledge`

**Created**: 2026-12-01

**Status**: Implemented (đã kiểm thử qua `test_core.py`, `test_battle_knowledge.py`, `test_kb_anti_poisoning.py`, và `test_ability_item_knowledge.py`)

**Input**: Bổ sung kiến thức Ability phủ 100% và kiến thức Held Item theo mô hình 2 tầng (Tầng 1: mô tả văn bản lấy từ dữ liệu Pokémon Showdown + ghi chú tiếng Việt; Tầng 2: rule tính toán toán học cho tốc độ, miễn nhiễm và tiếp đất).

## User Scenarios & Testing

### User Story 1 - Phủ 100% mô tả Ability từ Showdown (Priority: P1)

Là người vận hành AI, tôi muốn mọi Ability hiển thị cho LLM (Ability của ta, Ability đã lộ của địch, và danh sách `possible_abilities` của địch) luôn có giải thích tác dụng: ưu tiên ghi chú tiếng Việt nếu có, nếu không sẽ lấy `shortDesc` chuẩn từ Showdown, không bao giờ để trống mô tả với một Ability hợp lệ.

**Why this priority**: `poke-env` (`GenData`) không có bảng dữ liệu `abilities`; trước đây chỉ ~33 Ability trong `ABILITY_NOTES` có mô tả, các Ability còn lại bị bỏ trống khiến LLM thiếu thông tin chiến thuật.

**Independent Test**: `describe_ability("levitate")` trả về ghi chú tiếng Việt cũ, còn `describe_ability("swiftswim")` (không có trong `ABILITY_NOTES`) trả về mô tả tiếng Anh hợp lệ từ Showdown (`Speed` / `Rain`).

**Acceptance Scenarios**:
1. **Given** một Ability có trong `ABILITY_NOTES` (vd: `levitate`), **When** gọi `describe_ability("levitate")`, **Then** trả về ghi chú tiếng Việt ngắn gọn.
2. **Given** một Ability hợp lệ không có trong `ABILITY_NOTES` (vd: `swiftswim`), **When** gọi `describe_ability("swiftswim")`, **Then** trả về `shortDesc` từ dữ liệu Showdown đã xuất (cắt gọn tối đa 110 ký tự trên một dòng).
3. **Given** trạng thái trận đấu có `me.ability`, `opp.ability`, hoặc `opp.possible_abilities`, **When** `_format_battle()` tạo prompt, **Then** mỗi Ability đã biết đều kèm mô tả trong ngoặc đơn.

---

### User Story 2 - Hiển thị & Mô tả Held Item cho cả Ta và Địch (Priority: P1)

Là người vận hành AI, tôi muốn LLM thấy cả vật phẩm (Item) của Pokémon phe ta lẫn Item đã lộ của Pokémon địch kèm mô tả tác dụng (ưu tiên tiếng Việt cho các item chiến thuật phổ biến, fallback `shortDesc` Showdown), và tự động bỏ qua nếu item chưa rõ (`unknown_item`) hoặc không có item.

**Why this priority**: Hiện tại `_format_battle()` chỉ in thô `Item: {me.item}` cho phe ta mà không giải thích tác dụng, và hoàn toàn bỏ qua Item đã lộ của đối thủ (`Air Balloon`, `Choice Scarf`, `Rocky Helmet`, `Leftovers`, ...).

**Independent Test**: `describe_item("choicescarf")` trả về ghi chú tiếng Việt, `describe_item("metronome")` trả về `shortDesc` Showdown, và `describe_item("unknown_item")` / `describe_item("")` trả về `""`.

**Acceptance Scenarios**:
1. **Given** Pokémon giữ item chiến thuật trong `ITEM_NOTES` (vd: `choicescarf`), **When** gọi `describe_item("choicescarf")`, **Then** trả về ghi chú tiếng Việt.
2. **Given** Pokémon giữ item ngoài `ITEM_NOTES` (vd: `metronome`), **When** gọi `describe_item("metronome")`, **Then** trả về `shortDesc` từ Showdown.
3. **Given** Pokémon chưa lộ item (`"unknown_item"`) hoặc không có item (`""` / `None`), **When** kiểm tra qua `known_item(mon)` / `describe_item()`, **Then** trả về `""` và không in dòng Item thừa vào prompt.
4. **Given** Pokémon địch đã lộ item (vd: `airballoon`), **When** `_format_battle()` tạo prompt, **Then** dòng thông tin `ĐỊCH` hiển thị `| Item: airballoon (...)`.

---

### User Story 3 - Tính toán Tốc độ theo Item (`Choice Scarf`, `Iron Ball`) (Priority: P1)

Là người vận hành AI, tôi muốn hàm `compare_speed()` tự động nhân hệ số tốc độ từ vật phẩm (`Choice Scarf` ×1.5, `Iron Ball` ×0.5) khi item đã biết, và ghi chú rõ item ảnh hưởng tốc độ vào dòng kết quả.

**Why this priority**: Trong Pokémon Showdown, `Choice Scarf` làm thay đổi hoàn toàn thứ tự đánh trước — nếu chỉ so Base Speed sẽ khiến AI phán đoán sai lượt hạ gục.

**Independent Test**: Hai Pokémon có cùng Base Speed, khi phe ta giữ `choicescarf`, `compare_speed()` kết luận `"Ta có lợi thế"` và ghi chú `"choicescarf"`; khi giữ `ironball`, tốc độ bị giảm một nửa (`x0.5`).

**Acceptance Scenarios**:
1. **Given** hai Pokémon ngang Base Speed và phe ta giữ `choicescarf`, **When** gọi `compare_speed(me, opp)`, **Then** kết quả báo `"Ta có lợi thế"` và kèm thông tin `choicescarf x1.5`.
2. **Given** Pokémon giữ `ironball`, **When** gọi `compare_speed()`, **Then** tốc độ hiệu dụng bị nhân `0.5` và kèm thông tin `ironball x0.5`.
3. **Given** cả hai bên không giữ item tăng/giảm tốc độ (hoặc item chưa lộ), **When** gọi `compare_speed()`, **Then** chuỗi đầu ra giữ nguyên hoàn toàn định dạng cũ.

---

### User Story 4 - Miễn nhiễm hệ từ Item (`Air Balloon`) & Hiệu ứng Tiếp đất (`Iron Ball`) (Priority: P1)

Là người vận hành AI, tôi muốn `effective_move_multiplier()` và `defensive_risk()` nhận biết `Air Balloon` giúp miễn nhiễm đòn `GROUND`, không bị xuyên bởi `Mold Breaker` (vì là Item chứ không phải Ability), và ngược lại `Iron Ball` ép Pokémon tiếp đất (hủy miễn nhiễm `GROUND` từ `Levitate` và `Air Balloon`).

**Why this priority**: AI tung `Earthquake` vào Pokémon đang cầm `Air Balloon` sẽ mất trắng một lượt; ngược lại nếu địch mang `Iron Ball`, Pokémon có `Levitate` vẫn bị đánh trúng bởi `GROUND`.

**Independent Test**: Garchomp cầm `airballoon` nhận `Earthquake` (kể cả từ `Excadrill` có `Mold Breaker`) trả về `0.0` kèm `"MIỄN NHIỄM DO ITEM"`; Rotom-Wash (`Levitate`) cầm `ironball` nhận `Earthquake` trả về hệ số `> 0`.

**Acceptance Scenarios**:
1. **Given** hậu vệ giữ `airballoon`, **When** bị tấn công bằng chiêu hệ `GROUND`, **Then** `effective_move_multiplier()` trả về `(0.0, "MIỄN NHIỄM DO ITEM (airballoon)")` ngay cả khi phe công có `Mold Breaker`.
2. **Given** hậu vệ giữ `airballoon`, **When** gọi `defensive_risk(defender, ground_attacker)`, **Then** hệ `GROUND` được tính là miễn nhiễm (`0.0`), không báo yếu `GROUND`.
3. **Given** hậu vệ có Ability `levitate` nhưng giữ `ironball`, **When** bị tấn công bằng chiêu `GROUND`, **Then** miễn nhiễm `GROUND` bị vô hiệu, hệ số trả về theo bảng hệ bình thường (`> 0`).

---

### User Story 5 - Script xuất dữ liệu lặp lại được & Fallback an toàn khi thiếu JSON (Priority: P2)

Là lập trình viên, tôi muốn có script Python xuất `abilities.json` và `items.json` từ repo `pokemon-showdown` local để commit sẵn vào repo; runtime chính không cần Node.js hay thư mục Showdown, và nếu file JSON bị thiếu thì hệ thống tự fallback về ghi chú tiếng Việt mà không crash.

**Why this priority**: Đảm bảo môi trường chạy local/CI/Colab nhẹ nhàng không phụ thuộc Node.js, đồng thời có thể cập nhật dữ liệu Showdown bất cứ lúc nào chỉ bằng một lệnh.

**Independent Test**: Chạy `scripts/export_showdown_text.py` xuất ra `data/showdown/abilities.json` (~322 mục) và `items.json` (~587 mục); khi trỏ `_DATA_DIR` tới thư mục không tồn tại, `describe_ability("swiftswim")` trả về `""` không ném exception.

**Acceptance Scenarios**:
1. **Given** repo `pokemon-showdown` đã build có `dist/data/text/{abilities,items}.js`, **When** chạy `scripts/export_showdown_text.py`, **Then** ghi thành công `data/showdown/abilities.json` và `data/showdown/items.json` UTF-8 chuẩn.
2. **Given** thiếu file JSON trong `data/showdown/`, **When** gọi `describe_ability()` hoặc `describe_item()`, **Then** trả về ghi chú tiếng Việt (nếu có) hoặc `""`, tuyệt đối không crash.

---

### Edge Cases & Ràng buộc

- Giữ nguyên chữ ký hàm và định dạng đầu ra cũ của `describe_ability`, `effective_move_multiplier`, `compare_speed`, `defensive_risk` để toàn bộ test hiện có trong `tests/test_battle_knowledge.py` pass không cần sửa.
- `poke-env` dùng `"unknown_item"` (`GenData.UNKNOWN_ITEM`) làm giá trị mặc định cho item chưa lộ của đối thủ; phải chuẩn hóa và coi `"unknown_item"`, `""`, `None` là chưa có item.
- Một số mục trong dữ liệu Showdown chỉ có `desc` mà không có `shortDesc` → lấy `shortDesc || desc || ""`. Bỏ qua các sub-object theo gen cũ (`gen3`, `gen4`, ...), chỉ lấy cấp cao nhất (Gen 9).
- Trong test unit, `Pokemon.item` của `poke-env` có thể là read-only property; cần hỗ trợ/kiểm tra gán `_item` nếu property không có setter.
