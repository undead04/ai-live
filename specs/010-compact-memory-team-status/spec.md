# Feature Specification: Tinh Gọn Short-Term Memory, Sổ Trinh Sát Địch & Nâng Cấp Trạng Thái Đội Ta

**Feature Branch**: `010-compact-memory-team-status`

**Created**: 2026-12-01

**Status**: In Progress

**Input**: Triển khai Phương án 2 tinh gọn Short-term Memory (bỏ `current_subgoal` khỏi prompt và JSON mặc định, làm sạch `session_turns` không lặp 180 ký tự observation), thu gọn `SỔ TRINH SÁT ĐỊCH` (1 dòng `[NGẤT]` cho Pokémon địch đã chết, bỏ lặp thông tin với `ĐỊCH:` và `TẦNG 1`), và nâng cấp phần `Dự bị` thành trạng thái đội ta đầy đủ (`còn X/6 sống`, Status, Item, Ability, danh sách đã ngất).

## User Scenarios & Testing

### User Story 1 - Tinh gọn Short-term Memory & Bỏ `current_subgoal` khỏi Prompt (Priority: P1)

Là nhà phát triển, tôi muốn `GameAgent` không còn nhồi `Mục tiêu trước mắt:` (`current_subgoal`) hay yêu cầu trường `"subgoal"` trong JSON mặc định, đồng thời rút gọn `session_turns` về dạng `"Lượt N: chọn <action>"` thay vì cắt 180 ký tự `observation_text` lặp lại, giúp context ngắn gọn và tập trung hơn.

**Independent Test**: `GameAgent._build_messages()` không chứa `"Mục tiêu trước mắt:"` ngay cả khi `memory.current_subgoal` đang có giá trị; `memory.session_turns` ghi `"Lượt N: chọn ..."` không chứa `"Trạng thái:"`.

### User Story 2 - Thu gọn `SỔ TRINH SÁT ĐỊCH` không lặp & tối ưu token (Priority: P1)

Là AI Agent, tôi muốn `SỔ TRINH SÁT ĐỊCH` nén Pokémon địch đã ngất thành 1 cụm ngắn `[NGẤT]`, bỏ lặp `Base Stats` / `Đe doạ ta` / `Ta đánh` cho con đang `[TRÊN SÂN]`, bỏ mô tả tiếng Anh dài dòng của Ability/Item trong sổ trinh sát, và giới hạn `Chiêu có thể` cho con dự bị ở mức tối đa 5 chiêu.

**Independent Test**: `scout_line()` trả về `<species> (<types>) [NGẤT]` cho Pokémon đã fainted; con `[TRÊN SÂN]` không lặp `Base ` hay `Đe doạ ta:`; con dự bị sống giữ `Đe doạ ta:` / `Ta đánh:` và `Chiêu có thể:` `<= 5`.

### User Story 3 - Nâng cấp Trạng thái Đội Ta (`Dự bị đội ta`) (Priority: P1)

Là AI Agent, tôi muốn thấy rõ đội ta còn bao nhiêu Pokémon sống (`còn X/Y sống`), con nào đã ngất (`Đã ngất: ...`), và mỗi con dự bị đang cầm Item gì (`Item:`), có Ability gì (`Ab:`), hay có đang dính trạng thái xấu (`TT:`) để lập `team_plan` và chọn con đổi vào chính xác.

**Independent Test**: `ShowdownGame._format_battle()` xuất dòng `Dự bị đội ta (còn X/Y sống):` có chứa `TT:`, `Item:`, `Ab:` và `Đã ngất:` khi có Pokémon đội ta bị hạ gục.

## Edge Cases & Constraints

- Giữ nguyên thuộc tính `AgentMemory.current_subgoal` và xử lý `decision.subgoal` trong `_record_turn()` để tương thích ngược hoàn toàn với `tests/test_battle_session_scouting.py` và dữ liệu `saves/ai_memory.json` cũ.
- Giữ chữ `"Dự bị"` trong dòng trạng thái dự bị đội ta để tương thích `tests/test_showdown_e2e.py`.
- Giữ `[:8]` chiêu có thể cho con `[TRÊN SÂN]` trong `scout_line()` để không phá vỡ kiểm thử `stealthrock` & `scaleshot` trên Garchomp ở `tests/test_battle_session_scouting.py`.
