# Feature Specification: Long-Term Memory Có Cấu Trúc, Team Profiles & Plan-Outcome Reflection

**Feature Branch**: `011-structured-long-term-memory`

**Created**: 2026-12-02

**Status**: Superseded (SQLite FTS5 `rules`/`pending_lessons`/`team_profiles` simplified to `BattleStatsStore` in `src/knowledge.py`; active Layer-1 role classification & `team_plan` retained)

**Input**: Nâng cấp kho tri thức dài hạn (`saves/knowledge.db`) với phân loại nhãn tình huống (`team_plan`, `hazard`, `setup`, `choice`, `stall`, `endgame`, `general`), bảng thống kê `team_profiles` theo kiểu đội hình địch (`setup_offense`, `hazard_stall`, `choice_pivot`, `balanced`), bộ phân loại vai trò 6 Pokémon đội ta đối chiếu team địch khi lập/cập nhật `team_plan`, `team_plan_history` + Plan-Outcome Reflection cuối trận, và bộ lọc chống bài học dính tên loài Pokémon riêng lẻ.

## User Scenarios & Testing

### User Story 1 - KB Gắn Nhãn Tình Huống & Lọc Truy Xuất Chuẩn Xác (Priority: P1)

Là AI Agent, tôi muốn mỗi bài học trong `rules` và `pending_lessons` được gắn nhãn `tag` rõ ràng (`team_plan`, `hazard`, `setup`, `choice`, `stall`, `endgame`, `general`) và `retrieve_with_ids(..., tags=...)` ưu tiên lọc theo đúng tình huống đang diễn ra trên sân (đặc biệt ưu tiên `team_plan` ở Lượt 1 hoặc khi Re-plan).

**Independent Test**: DB cũ chưa có cột `tag` được migrate an toàn; `retrieve_with_ids("battle", "...", limit=4, tags=["team_plan"])` trả về bài học nhãn `team_plan` trước các bài học khác.

### User Story 2 - Hồ Sơ Kiểu Đội Hình Địch (`team_profiles`) Bằng Số Liệu Thực (Priority: P1)

Là hệ thống tự học, tôi muốn thống kê hành vi đối thủ (tỷ lệ đổi Pokémon, tỷ lệ đánh Setup/Status/Bẫy, lượt bật Tera TB) theo **kiểu đội hình địch (`archetype`)** thay vì theo tên tài khoản ngẫu nhiên, và chèn 1 dòng tóm tắt `HỒ SƠ KIỂU TEAM ĐỊCH` vào prompt khi đã tích lũy đủ trận.

**Independent Test**: `classify_opponent_archetype()` phân loại chính xác `setup_offense`, `hazard_stall`, `choice_pivot`, `balanced`; `record_team_profile()` + `format_team_profile(min_battles=2)` xuất 1 dòng thống kê chuẩn sau >= 2 trận.

### User Story 3 - Phân Loại Vai Trò Đội Ta Đối Chiếu Địch Khi Lập/Cập Nhật `team_plan` (Priority: P1)

Là AI Agent, khi lập `team_plan` ở Lượt 1 hoặc khi Re-plan giữa trận (`needs_replan=True`), tôi muốn nhận khối `PHÂN TÍCH VAI TRÒ ĐỘI TA (LẬP PLAN):` gắn vai trò (`[Sweeper/Setup]`, `[Hazard/Phá bẫy]`, `[Tank/Pivot]`, `[YẾU - KHÔNG LÀM WIN-CON]`) cho từng con còn sống và đối chiếu kèo khắc/đe doạ với các con địch đã lộ.

**Independent Test**: `classify_own_team_roles(battle)` gắn đúng nhãn vai trò và chỉ rõ `khắc:` / `bị đe doạ:` theo team địch đã lộ.

### User Story 4 - `team_plan_history`, Plan-Outcome Reflection & Chặn Tên Loài (Priority: P1)

Là nhà phát triển, tôi muốn lưu lại chuỗi `team_plan_history` (`v1 -> v2 -> ...`) trong trận để `_reflect_on_battle()` đánh giá cả kế hoạch ban đầu lẫn các lần Re-plan, bỏ `"lesson"` khỏi JSON mặc định từng lượt, và chặn mọi bài học dính tên loài Pokémon cụ thể (`_contains_pokemon_species()`).

**Independent Test**: `_contains_pokemon_species("Luôn giữ Blissey làm lá bài cuối cùng.")` bị chặn, trong khi bài học theo vai trò (`Sweeper`, `Tank`, `Hazard`) được giữ nguyên; `learn_from_result(..., telemetry=...)` cập nhật đồng thời `rules`/`pending_lessons` và `team_profiles`.

## Edge Cases & Constraints

- Giữ `src/game.py`, `src/agent.py`, `src/knowledge.py` hoàn toàn độc lập với `poke_env` (Constitution Principle I).
- Giữ tương thích ngược 100% cho tất cả unit test cũ (`test_core.py`..`test_compact_memory_team_status.py`).
- Migration cột `tag` trên DB SQLite có sẵn phải an toàn (không làm mất `rules` / `pending_lessons` / `battles` cũ).
