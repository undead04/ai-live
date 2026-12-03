# Implementation Plan: Chống Nhiễm Độc Kho Tri Thức (KB Anti-Poisoning) & Gán Điểm Theo Trận

**Branch**: `003-kb-anti-poisoning` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

## Summary

Loại bỏ vòng lặp tự khuếch đại ảo giác trong `SelfLearningKnowledgeBase` (`src/knowledge.py`), chuyển việc ghi bài học sang cơ chế đệm theo trận và chỉ lưu khi thắng trong `GameAgent` (`src/agent.py`), lọc bỏ câu bịa về bảng khắc hệ, tách log thắng/thua sang bảng `battles` riêng để tính win-rate, và bổ sung cờ `--reset-kb` trong `src/main.py`.

## Technical Context

- **Language/Version**: Python 3.13 (`>=3.11`)
- **Dependencies**: Không cài thêm thư viện nào (SQLite3 + FTS5 chuẩn có sẵn).
- **Storage**: Mở rộng `saves/knowledge.db` thêm bảng `battles` (`CREATE TABLE IF NOT EXISTS` — tương thích ngược).
- **Testing**: `tests/test_core.py`, `tests/test_battle_knowledge.py`, và file test mới `tests/test_kb_anti_poisoning.py`.
- **Constraints**: Không sửa `colab_ai_server.py`, giữ nguyên `retrieve()` backward-compatible.

## Constitution Check

- [x] **I. Tách rời `BaseGame` và `poke_env`**: Không đụng tới `game.py` hay `showdown_game.py`.
- [x] **II. Dữ liệu tĩnh vs Tự học**: Khắc phục đúng nguyên tắc II — cấm KB lưu ảo giác về bảng khắc hệ (đã có `src/pokedex_knowledge.py`), KB chỉ lưu chiến thuật được kiểm chứng bằng kết quả thắng.
- [x] **III. An toàn hành động & Lazy import**: Không thay đổi contract `LEGAL_ACTIONS`.
- [x] **IV. Non-blocking 30fps**: Thao tác SQLite giữ nguyên lock an toàn.
- [x] **V. Đúng phạm vi Spec**: Chỉ chạm `src/knowledge.py`, `src/agent.py`, `src/main.py`, và tests.

## Design Details (Module Changes)

### 1. `src/knowledge.py`
- **`_init_schema()`**: thêm bảng:
  ```sql
  CREATE TABLE IF NOT EXISTS battles (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      topic TEXT NOT NULL,
      won INTEGER NOT NULL,
      summary TEXT NOT NULL,
      step INTEGER NOT NULL DEFAULT 0,
      created_at REAL NOT NULL
  );
  ```
- **`record_lesson(...)`**:
  - Giảm `init_score` của `reflection` từ `3.0` xuống `2.0` (để bài học tệ bị trừ dần và tự xoá sau ~4 trận thua).
  - Khi gặp dòng trùng hoặc tương đồng (`_is_similar >= 0.65`): **chỉ cập nhật `uses = uses + 1, step = ?, updated_at = ?`**, giữ nguyên `score` (không tự cộng `+0.4` nữa).
- **`retrieve_with_ids(topic, query_text, limit=4) -> List[Tuple[int, str]]`**:
  - Trả về cặp `(rule_id, formatted_text)` theo FTS5 `BM25` + `score` (chỉ lấy từ `rules`).
  - Giữ `retrieve(...)` làm wrapper trả về `[txt for _, txt in self.retrieve_with_ids(...)]`.
- **`reinforce_ids(rule_ids, delta)`**:
  - Chỉ điều chỉnh `score` cho các `id` thuộc `kind = 'lesson'` (bỏ qua `kind = 'fact'`), tự xoá nếu `<= 0.1`.
- **`record_battle(topic, won, summary, step=0)`** & **`get_battle_stats(topic="") -> Dict[str, Any]`**:
  - Lưu kết quả trận đấu vào bảng `battles` và trả về `{"total": ..., "wins": ..., "losses": ..., "win_rate": ...}`.
- **`clear_lessons(topic: Optional[str] = None) -> int`**:
  - Xoá các dòng `kind = 'lesson'` (giữ nguyên `kind = 'fact'` và bảng `battles`).

### 2. `src/agent.py`
- **`_is_type_chart_claim(text: str) -> bool`**:
  - Chuẩn hoá thường, đếm số tên hệ Pokémon (tiếng Anh như `fire`, `water`, `grass`, `electric`, `ground`, `flying`, `bug`, `fighting`, `fairy`, `psychic`, `steel`, `dark`, `ghost`, `dragon`, `ice`, `rock`, `poison`, `normal` và tiếng Việt tương ứng `nước`, `lửa`, `đất`, `cỏ`, `điện`, `bay`, `băng`, `đá`, `thép`, `ma`, `rồng`, `tiên`, `độc`).
  - Nếu câu chứa **>= 2 tên hệ** (hoặc >= 1 tên hệ + từ khoá phán xét hệ như `type`, `hệ`, `hủy diệt`, `khắc`, `x2`, `x4`, `mạnh với`, `yếu với`, `vũ khí`), trả về `True` (loại bỏ).
- **`GameAgent`**:
  - Thêm `self._episode_lessons: List[Tuple[str, str]] = []` và `self._episode_retrieved_ids: Set[int] = set()`.
  - Trong `decide()`: dùng `retrieve_with_ids` (fallback `retrieve` nếu KB giả lập không có) và lưu các `rule_id` đã dùng vào `self._episode_retrieved_ids`.
  - Trong `_record_turn()`: nếu `decision.lesson` không rỗng và `not _is_type_chart_claim(decision.lesson)` và `len(self._episode_lessons) < 3`, đệm `(observation_text[:200], decision.lesson)` vào `self._episode_lessons` (chưa ghi vào `knowledge_base`).
  - Trong `learn_from_result(summary, won)`:
    1. Gọi `kb.record_battle(self.topic, won, summary, step=self.memory.step_count)`.
    2. Gọi `kb.reinforce_ids(self._episode_retrieved_ids, 0.5 if won else -0.5)`.
    3. Nếu `won`: ghi tối đa 3 bài học trong `self._episode_lessons` vào `kb.record_lesson(...)` (với `outcome="reflection"`) và cập nhật `memory.lessons`.
    4. Xoá rỗng `self._episode_lessons` và `self._episode_retrieved_ids` cho trận mới.
- **`DEFAULT_SYSTEM_PROMPT`**:
  - Nhấn mạnh để `"lesson": ""` làm mặc định; chỉ ghi 1 bài học ngắn khi có chiến thuật đổi/đọc bài mới thực sự hiệu quả, **tuyệt đối không** viết về hệ khắc hệ.

### 3. `src/main.py`
- Thêm cờ CLI `--reset-kb`: nếu truyền vào, gọi `kb.clear_lessons()` trước khi tạo `GameAgent` và in số bài học đã dọn.
- Khi khởi tạo, nếu có `kb.get_battle_stats()` với `total > 0`, in thêm thông tin win-rate hiện tại ra terminal.

### 4. Tests
- Kiểm tra lại `tests/test_core.py` xem có assertion nào phụ thuộc `+0.4` cũ không, giữ toàn bộ xanh.
- Tạo `tests/test_kb_anti_poisoning.py` test toàn bộ kịch bản chống nhiễm độc.

## Verification Plan
1. `.venv\Scripts\python -m compileall -q src scripts tests` → exit `0`.
2. `.venv\Scripts\python tests\test_core.py` → pass.
3. `.venv\Scripts\python tests\test_battle_knowledge.py` → pass.
4. `.venv\Scripts\python tests\test_kb_anti_poisoning.py` → pass.
5. Regenerate `docs/architecture_map.html` via `scripts/gen_map.py`.
