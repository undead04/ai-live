# Implementation Plan: Kiến Thức Ability & Vật Phẩm Hai Tầng (004)

**Branch**: `004-ability-item-knowledge` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

## Summary

Triển khai kiến thức Ability và Held Item theo kiến trúc 2 tầng:
1. **Tầng 1 (Mô tả văn bản — phủ 100%)**: Tạo script `scripts/export_showdown_text.py` trích xuất toàn bộ `AbilitiesText` (~322) và `ItemsText` (~587) từ `pokemon-showdown/dist/data/text/*.js` sang `data/showdown/{abilities,items}.json` (commit vào repo để runtime không cần Node.js). `describe_ability()` và `describe_item()` ưu tiên ghi chú tiếng Việt trong `ABILITY_NOTES` / `ITEM_NOTES`, sau đó fallback sang `shortDesc` của Showdown (cắt gọn 110 ký tự), và trả về `""` nếu không có dữ liệu hoặc thiếu file JSON.
2. **Tầng 2 (Rule tính toán toán học)**: Bổ sung `ITEM_SPEED_MULT` (`choicescarf`: 1.5, `ironball`: 0.5), `ITEM_TYPE_IMMUNITIES` (`airballoon`: `"GROUND"`), và `GROUNDING_ITEMS` (`ironball`) vào `src/pokedex_knowledge.py` để tính chính xác trong `effective_move_multiplier()`, `defensive_risk()`, và `compare_speed()`. Cập nhật `src/showdown_game.py::_format_battle()` để hiển thị mô tả Item của cả phe ta và phe địch (khi đã lộ).

## Technical Context

- **Language/Version**: Python 3.13 (`>=3.11`)
- **Dependencies**: Không cài thêm gói Python nào; chỉ dùng Node.js (đã có sẵn v26) khi chạy script export `scripts/export_showdown_text.py`.
- **Static Data**: `data/showdown/abilities.json` & `data/showdown/items.json` (UTF-8, ~322 abilities, ~587 items).
- **Testing**: `tests/test_core.py`, `tests/test_battle_knowledge.py`, `tests/test_kb_anti_poisoning.py`, và test mới `tests/test_ability_item_knowledge.py`.
- **Constraints**: Giữ nguyên chữ ký và đầu ra tương thích ngược của các hàm cũ; không chạm `src/agent.py`, `src/knowledge.py`, `src/renderer.py`, `colab_ai_server.py`.

## Constitution Check

- [x] **I. Tách rời `BaseGame` và `poke_env`**: Thay đổi chỉ nằm trong `src/pokedex_knowledge.py` và `src/showdown_game.py`, giữ nguyên sự tách biệt giữa `BaseGame` (`src/game.py`) và các module agent/streaming.
- [x] **II. Dữ liệu tĩnh vs Tự học**: Toàn bộ mô tả Ability/Item và hệ số Speed/Immunity được tra cứu tất định (deterministic lookup), tuyệt đối không đẩy vào RAG tự học.
- [x] **III. An toàn hành động & Lazy import**: Không thay đổi contract `LEGAL_ACTIONS` hay LLM dependencies.
- [x] **IV. Non-blocking 30fps**: Dữ liệu JSON được cache qua `@functools.lru_cache` một lần trong bộ nhớ, tra cứu O(1), không I/O lặp lại trong `_format_battle`.
- [x] **V. Đúng phạm vi Spec**: Chỉ tạo/sửa các file nằm trong phạm vi spec 004 (`scripts/export_showdown_text.py`, `data/showdown/*`, `src/pokedex_knowledge.py`, `src/showdown_game.py`, `tests/test_ability_item_knowledge.py`, và cập nhật tài liệu kiến trúc liên quan).

## Design Details

### 1. `scripts/export_showdown_text.py`
- Tham số CLI (`argparse`):
  - `--showdown-dir`: mặc định `Path(__file__).resolve().parents[1].parent / "pokemon-showdown"`.
  - `--out-dir`: mặc định `<repo>/data/showdown`.
- Kiểm tra sự tồn tại của `dist/data/text/abilities.js` và `dist/data/text/items.js`; nếu thiếu thì báo lỗi rõ ràng hướng dẫn chạy `node build` trong repo Showdown.
- Gọi `node -e` qua `subprocess.run(..., capture_output=True, text=True, encoding="utf-8", check=True)` để đọc `AbilitiesText` và `ItemsText`, trích `{id: {"name": e.name || id, "shortDesc": e.shortDesc || e.desc || ""}}` ở cấp top-level (Gen 9).
- Ghi `abilities.json` và `items.json` (`ensure_ascii=False`, `sort_keys=True`, `indent=1`), in số lượng đã xuất.

### 2. `src/pokedex_knowledge.py`
- `_DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "showdown"`
- `@functools.lru_cache(maxsize=4)` `_load_text_db(kind: str) -> Dict[str, Dict[str, str]]`: đọc `{kind}.json`, trả về `{}` nếu thiếu file hoặc JSON lỗi.
- `_truncate(text: str, max_len: int = 110) -> str`: gộp khoảng trắng thành 1 dòng, cắt ở `max_len` với dấu `"…"` nếu dài hơn.
- `describe_ability(ability_id: Optional[str]) -> str`: ưu tiên `ABILITY_NOTES`, fallback `_load_text_db("abilities")[aid]["shortDesc"]` qua `_truncate`, ngược lại `""`.
- `ITEM_NOTES`: ghi chú tiếng Việt cho ~23 item chiến thuật phổ biến (`choicescarf`, `choiceband`, `choicespecs`, `leftovers`, `lifeorb`, `focussash`, `assaultvest`, `eviolite`, `heavydutyboots`, `rockyhelmet`, `airballoon`, `sitrusberry`, `lumberry`, `blacksludge`, `expertbelt`, `weaknesspolicy`, `boosterenergy`, `ironball`, `flameorb`, `toxicorb`, `lightclay`, `redcard`, `ejectbutton`).
- `known_item(mon: Optional[Pokemon]) -> str`: trả về `_norm_id(mon.item)`, hoặc `""` nếu là `None`, `""`, hoặc `"unknownitem"` / `"unknown_item"`.
- `describe_item(item_id: Optional[str]) -> str`: trả về `""` nếu rỗng hoặc `"unknownitem"`; ưu tiên `ITEM_NOTES`, fallback `_load_text_db("items")[iid]["shortDesc"]` qua `_truncate`, ngược lại `""`.
- Bảng Tier-2:
  - `ITEM_SPEED_MULT = {"choicescarf": 1.5, "ironball": 0.5}`
  - `ITEM_TYPE_IMMUNITIES = {"airballoon": "GROUND"}`
  - `GROUNDING_ITEMS = {"ironball"}`
- `effective_move_multiplier(move, attacker, defender)`:
  - Trong nhánh đòn tấn công: kiểm tra `def_item = known_item(defender)`, `is_grounded = def_item in GROUNDING_ITEMS`.
  - Nếu `mtype == "GROUND"` và `is_grounded`: bỏ qua miễn nhiễm `GROUND` từ `airballoon` và từ Ability (`levitate`, ...), trả về hệ số bảng hệ thuần (kèm ghi chú tiếp đất nếu cần).
  - Nếu không tiếp đất và `ITEM_TYPE_IMMUNITIES.get(def_item) == mtype`: trả về `(0.0, f"MIỄN NHIỄM DO ITEM ({def_item})")` (không bị `Mold Breaker` xuyên).
  - Sau đó mới chạy logic Ability cũ.
- `defensive_risk(defender, attacker)`: áp dụng cùng quy tắc `airballoon` và `ironball` cho từng hệ của `attacker`.
- `compare_speed(me, opp)`: nhân tốc độ hiệu dụng với `ITEM_SPEED_MULT.get(known_item(mon), 1.0)`. Giữ nguyên chuỗi gốc `"Tốc độ: ... (Base Spe X vs Y)"`, nếu có item tác động tốc độ thì nối thêm `" | Item: ..."`.

### 3. `src/showdown_game.py`
- Trong `_format_battle()`:
  - Phe ta: thay `if me.item:` bằng `me_item = known_item(me)`; nếu có thì in `Item: {me_item} ({describe_item(me_item)})` (hoặc `Item: {me_item}` nếu không có mô tả).
  - Phe địch: kiểm tra `opp_item = known_item(opp)`; nếu có thì nối thêm ` | Item: {opp_item} ({note})` sau phần Ability.

### 4. Tests & Docs
- `tests/test_ability_item_knowledge.py`: kiểm tra đầy đủ US1–US5 (bao gồm fallback thiếu JSON, Mold Breaker không xuyên Air Balloon, Iron Ball phá Levitate/Air Balloon).
- Tài liệu `docs/architecture/`:
  - Thêm `docs/architecture/decisions/ADR-005-two-tier-ability-item-knowledge.md`.
  - Cập nhật `docs/architecture/modules/game-environments.md` & `docs/architecture/tech-stack.md`.
  - Sửa mô tả cũ về Spec 003 trong `docs/architecture/data-models.md` §5, `docs/architecture/decisions/ADR-004-sqlite-fts5-knowledge-base.md`, `docs/architecture/modules/agent-and-memory.md` (trùng bài học chỉ tăng `uses`, không cộng `+0.4` vào `score`; bài học giữa trận chỉ lưu khi thắng).

## Verification Plan
1. `.venv\Scripts\python scripts\export_showdown_text.py` → xuất ~322 abilities & ~587 items vào `data/showdown/`.
2. `.venv\Scripts\python -m compileall -q src colab_ai_server.py tests scripts` → exit `0`.
3. `.venv\Scripts\python tests\test_core.py` → pass.
4. `.venv\Scripts\python tests\test_battle_knowledge.py` → pass.
5. `.venv\Scripts\python tests\test_kb_anti_poisoning.py` → pass.
6. `.venv\Scripts\python tests\test_ability_item_knowledge.py` → pass.
7. `.venv\Scripts\python scripts\gen_map.py` → cập nhật `docs/architecture_map.html`.
