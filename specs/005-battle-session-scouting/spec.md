# Feature Specification: Phiên Theo Trận & Sổ Trinh Sát Đối Thủ (Battle Session & Opponent Scouting)

**Feature Branch**: `005-battle-session-scouting`

**Created**: 2026-12-01

**Status**: Implemented (đã kiểm thử qua `test_core.py`, `test_battle_knowledge.py`, `test_kb_anti_poisoning.py`, `test_ability_item_knowledge.py`, `test_battle_session_scouting.py`, và `test_showdown_e2e.py`)

**Input**: Nâng cấp vòng đời bộ nhớ ngắn hạn thành **1 trận = 1 session**, bổ sung **Sổ Trinh Sát Đối Thủ** (ghi nhận chiêu/Ability/Item đã lộ + tra cứu set khả dĩ từ dữ liệu Gen 9 Random Battle + ước lượng mối đe dọa), mở rộng nhật ký diễn biến toàn trận, và bổ sung bước tổng kết sau trận có bảng `pending_lessons` cho trận thua để học tích lũy an toàn.

## User Scenarios & Testing

### User Story 1 - 1 trận đấu = 1 session (Priority: P1)

Là người vận hành AI, tôi muốn bộ nhớ ngắn hạn (`session_turns`, `session_summary`, `history`, `current_subgoal`) được reset sạch mỗi khi bắt đầu trận đấu mới, và khi khởi động lại ứng dụng không bị rò rỉ các lượt của trận cũ sang trận mới.

**Why this priority**: Hiện tại khi qua trận mới hoặc khởi động lại app từ `saves/ai_memory.json`, mục tiêu và lịch sử lượt cũ vẫn còn nguyên, khiến AI nhầm lẫn đối thủ và chiến thuật giữa các trận.

**Independent Test**: `agent.start_episode("battle-2")` xóa sạch `session_turns`, `session_summary`, `history`, `current_subgoal`, `_episode_lessons`, `_episode_retrieved_ids` nhưng giữ nguyên `grand_goal`, `lessons`, `step_count`. `AgentMemory.to_dict()` / `from_dict()` lưu và khôi phục đúng `episode_id`.

**Acceptance Scenarios**:
1. **Given** agent vừa kết thúc trận cũ với đầy `session_turns`, `history`, `current_subgoal`, **When** sang trận mới có `battle_tag` khác và gọi `start_episode(battle_tag)`, **Then** toàn bộ các trường ngắn hạn của phiên được xóa sạch, `episode_id` được cập nhật mới, còn `grand_goal`, `lessons`, `step_count` vẫn giữ nguyên.
2. **Given** file `saves/ai_memory.json` có `episode_id` của lần chạy trước, **When** mở lại app và vào trận mới (`battle_tag` khác), **Then** `think_worker` phát hiện khác `episode_id` và tự động gọi `start_episode()` trước khi quyết định nước đi đầu tiên.

---

### User Story 2 - Sổ Trinh Sát Đối Thủ & Ước Lượng Chiến Lực (Priority: P1)

Là người vận hành AI, tôi muốn prompt mỗi lượt hiển thị `SỔ TRINH SÁT ĐỊCH:` liệt kê đầy đủ từng Pokémon địch đã thấy: trạng thái HP, Ability đã lộ, Item đã lộ (hoặc đã mất), các chiêu đã lộ, stats, mức độ đe dọa đối với Pokémon ta đang đứng sân, cùng thông tin set khả dĩ của Gen 9 Random Battle (vai trò, chiêu chưa lộ có thể có, Ability/Tera khả dĩ).

**Why this priority**: Trước đây `Đội địch đã thấy` chỉ in mỗi tên loài + hệ + % HP, khiến AI quên mất Ability/Item/chiêu của Pokémon địch vừa rút về và không ước lượng được chiến lực/chiêu ẩn của đối phương.

**Independent Test**: `scout_line(garchomp, my_active, is_active=False, randbats=True)` in đầy đủ Item/Ability đã lộ, không lặp lại chiêu đã lộ trong phần `Chiêu có thể`, và khi thiếu file JSON `randbats_gen9_sets.json` vẫn hoạt động không lỗi.

**Acceptance Scenarios**:
1. **Given** Pokémon địch đã lộ chiêu `earthquake`, Ability `roughskin`, Item `choicescarf`, **When** gọi `format_scouting_sheet()`, **Then** dòng trinh sát hiển thị đầy đủ các thông tin đã lộ đó ngay cả khi Pokémon đó đang ở ghế dự bị, và `earthquake` không bị lặp lại trong `Chiêu có thể`.
2. **Given** thể thức là `gen9randombattle` và loài Pokémon có trong `randbats_gen9_sets.json`, **When** Pokémon chưa lộ đủ 4 chiêu, **Then** hiển thị `Set khả dĩ`, tối đa 8 `Chiêu có thể`, `Ability khả dĩ`, `Tera`.
3. **Given** thiếu file `data/showdown/randbats_gen9_sets.json`, **When** gọi `scout_line()`, **Then** bỏ qua phần `Set khả dĩ` một cách an toàn, không crash.

---

### User Story 3 - Nhật ký diễn biến toàn trận gọn & đầy đủ (Priority: P1)

Là người vận hành AI, tôi muốn hệ thống ghi nhận toàn bộ diễn biến quan trọng suốt cả trận đấu (đổi Pokémon, mất HP, lộ Ability/Item/chiêu mới, Pokémon mất/dùng hết Item, bị hạ gục bên ta lẫn bên địch) để hiển thị cho AI trong trận và dùng làm đầu vào tổng kết cuối trận.

**Why this priority**: `_last_events` cũ chỉ giữ 4 dòng và `session_summary` 260 ký tự bị cắt cụt rất nhanh ở các trận dài 30–70 lượt.

**Independent Test**: `diff_opponent_reveals(prev, curr)` sinh đủ sự kiện cho loài mới, Ability mới, Item mới, mất Item, chiêu mới, và hạ gục; `BaseGame.battle_log()` trả về chuỗi nhật ký toàn trận.

**Acceptance Scenarios**:
1. **Given** đối thủ tung Pokémon mới, dùng chiêu mới, lộ Ability/Item hoặc tiêu thụ/mất Item, **When** cập nhật snapshot trận, **Then** `_battle_log` (tối đa 80 dòng gắn nhãn lượt `T{turn}:`) ghi lại đầy đủ sự kiện theo thứ tự.
2. **Given** trận đang diễn ra, **When** `_format_battle()` dựng prompt, **Then** hiển thị `Diễn biến trận (mới nhất cuối):` tối đa 12 mục gần nhất, và `ShowdownGame.battle_log()` trả về toàn bộ nhật ký trận.

---

### User Story 4 - Tổng kết cuối trận & Bảng `pending_lessons` cho trận thua (Priority: P1)

Là người vận hành AI, tôi muốn sau khi kết thúc mỗi trận đấu, AI đọc nhật ký trận để tự rút ra tối đa 2 bài học chiến thuật tổng kết; nếu thắng thì ghi vào `rules` (và thăng hạng bài học trùng từ `pending_lessons` với `+0.5` điểm), còn nếu thua thì lưu tạm vào bảng `pending_lessons` (không đưa vào RAG cho tới khi được trận thắng xác nhận).

**Why this priority**: Trong Spec 003, việc bỏ qua hoàn toàn bài học ở trận thua làm KB đứng yên khi tỷ lệ thắng còn thấp; dùng `pending_lessons` giúp tích lũy giả thuyết từ trận thua mà vẫn giữ kho `rules` sạch 100%, không nhiễm độc RAG.

**Independent Test**: Bài học từ trận thua đi vào `pending_lessons` (không tăng `kb.count()`, không được `retrieve()` kéo ra); khi một trận thắng sau đó xuất hiện bài học tương đồng, dòng pending bị xóa và bài học trong `rules` được cộng `+0.5` (tổng `2.5`).

**Acceptance Scenarios**:
1. **Given** trận kết thúc thua (`won=False`), **When** `learn_from_result(summary, won=False, battle_log=...)` chạy, **Then** phản tư sinh tối đa 2 bài học chiến thuật (đã qua `_is_type_chart_claim`), lưu vào `pending_lessons`, không chèn vào `rules`, `kb.count()` không đổi.
2. **Given** trong `pending_lessons` đã có bài học tương đồng với bài học vừa rút ra ở một trận thắng (`won=True`), **When** `learn_from_result()` xử lý trận thắng đó, **Then** bài học được lưu vào `rules` với `score=2.0`, `promote_if_pending()` xóa dòng pending và cộng `+0.5` để thành `score=2.5`.
3. **Given** LLM trả về chuỗi lỗi khi phản tư cuối trận, **When** `_reflect_on_battle()` chạy, **Then** bắt ngoại lệ an toàn, không làm crash luồng trận đấu.

---

### Edge Cases & Ràng buộc

- Toàn bộ bài test hiện có trong [test_kb_anti_poisoning.py](../../tests/test_kb_anti_poisoning.py) và [test_battle_knowledge.py](../../tests/test_battle_knowledge.py) phải tiếp tục pass mà **không cần chỉnh sửa**.
- `BaseGame` (`src/game.py`) và `GameAgent` (`src/agent.py`) tiếp tục không import `poke_env` hay `src/battle_scouting.py`.
- Chữ ký `learn_from_result(summary, won, battle_log="")` giữ giá trị mặc định `battle_log=""` để tương thích ngược với code/test gọi 2 tham số.
- `clear_lessons()` xóa cả `pending_lessons`, nhưng giá trị trả về vẫn chỉ đếm số dòng `kind='lesson'` đã xóa trong `rules`.
