# ADR-006: Phiên theo trận (1 trận = 1 session), Sổ Trinh Sát & Phản tư cuối trận

- **Trạng thái**: Accepted
- **Ngày**: 2026-12-01
- **Phạm vi**: `src/battle_scouting.py`, `src/showdown_game.py`, `src/game.py`, `src/agent.py`, `src/knowledge.py`, `src/main.py`, `scripts/export_showdown_text.py`

## Bối cảnh
1. Trí nhớ ngắn hạn (`AgentMemory`) trước đây không được reset giữa các trận đấu và khi khởi động lại app vẫn nạp `session_turns`/`current_subgoal` của trận cũ, gây nhiễu quyết định.
2. `Đội địch đã thấy` chỉ hiển thị tên loài, hệ và % HP, khiến AI quên Ability/Item/chiêu đã lộ khi Pokémon địch rút về và không tận dụng được thông tin set của `gen9randombattle`.
3. `session_summary` 260 ký tự quá ngắn cho trận 30–70 lượt, còn Spec 003 bỏ qua hoàn toàn bài học từ trận thua khiến kho tri thức khó tích lũy khi tỉ lệ thắng còn thấp.

## Quyết định
1. **1 trận = 1 session (`start_episode` + `episode_id`)**: `AgentMemory` lưu `episode_id` (= `battle_tag`); khi `think_worker` thấy `battle_tag` mới (kể cả khi mở lại app), hệ thống gọi `agent.start_episode(ep)` để xóa sạch `session_turns`, `session_summary` (nâng trần lên `600` ký tự), `history`, `current_subgoal` và `recent_actions` trên HUD.
2. **Sổ Trinh Sát Đối Thủ tất định (`src/battle_scouting.py`)**: Tổng hợp trạng thái toàn bộ Pokémon địch đã thấy (HP, Ability/Item/chiêu đã lộ, stats, mối đe dọa) kết hợp set `gen9randombattle` từ [data/showdown/randbats_gen9_sets.json](../../../data/showdown/randbats_gen9_sets.json) (xuất qua `scripts/export_showdown_text.py`), đồng thời giữ nguyên ranh giới tách `poke_env` khỏi `BaseGame`/`GameAgent`.
3. **Nhật ký diễn biến toàn trận (`_battle_log` + `BaseGame.battle_log()`)**: Ghi tối đa 80 sự kiện gắn nhãn `T{turn}:` (đổi quân, mất HP, lộ/mất Item, lộ Ability, chiêu mới, hạ gục), đưa 12 dòng cuối vào prompt và truyền toàn bộ nhật ký vào tổng kết cuối trận.
4. **Phản tư cuối trận & Bảng `pending_lessons`**: Sau mỗi trận, `_reflect_on_battle()` rút tối đa 2 bài học chiến thuật ngắn (đã lọc `_is_type_chart_claim`). Trận thua ghi vào bảng riêng `pending_lessons` (không tham gia `retrieve()`), chỉ được thăng hạng vào `rules` (kèm bonus `+0.5`) qua `promote_if_pending()` khi xuất hiện bài học tương đồng ở một trận thắng.

## Hệ quả
- **Tích cực**: Không còn rò rỉ ngữ cảnh giữa các trận; AI giữ được trí nhớ trinh sát xuyên suốt trận đấu và học tích lũy an toàn từ cả trận thua mà không làm nhiễm độc RAG.
- **Đánh đổi**: Tốn thêm 1 lượt gọi LLM nhẹ (`max_tokens=200`, `tier="fast"`) ở thời điểm kết thúc trận để phản tư tổng kết.
