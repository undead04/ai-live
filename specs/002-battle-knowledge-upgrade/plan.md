# Implementation Plan: Nâng cấp Tri thức Tĩnh (Ability, Chỉ số, Chiêu thức) & Nền tảng Team Builder

**Branch**: `002-battle-knowledge-upgrade` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

## Summary

Tách tri thức Pokédex tĩnh thành module dùng chung `src/pokedex_knowledge.py` (Ability miễn nhiễm/kháng/chiến thuật, hiệu ứng `Move`, `stats`/`base_stats`, đánh giá phòng thủ, và `summarize_pokemon_profile()` cho AI Team Builder tương lai), tích hợp vào `ShowdownGame._format_battle()` (`src/showdown_game.py`), và tinh chỉnh `DEFAULT_SYSTEM_PROMPT` (`src/agent.py`) cho model 4B.

## Technical Context

- **Language/Version**: Python 3.13 (`>=3.11`)
- **Dependencies**: Không cài thêm thư viện nào — dùng 100% API sẵn có trong `poke-env==0.17.0` (`GenData.from_gen(9).pokedex`, `Pokemon.ability`, `possible_abilities`, `stats`, `base_stats`, `level`, `damage_multiplier`; `Move.priority`, `boosts`, `self_boost`, `status`, `heal`, `drain`, `recoil`, `side_condition`, `weather`, `terrain`, `self_switch`, `force_switch`, `is_protect_move`).
- **Storage**: Không thay đổi schema SQLite hay JSON memory.
- **Testing**: `tests/test_core.py` (giữ nguyên xanh), `tests/test_battle_knowledge.py` (unit test thuần không cần Showdown server), và chạy lại `tests/test_showdown_e2e.py`.
- **Constraints**:
  - Giữ nguyên tốc độ render 30fps và không chạm `colab_ai_server.py`.
  - Độ dài `Observation.text` ngắn gọn, tiếng Việt rõ nghĩa, dễ đọc cho model 4B.

## Constitution Check

- [x] **I. Tách rời `BaseGame` và `poke_env`**: `src/pokedex_knowledge.py` và `src/showdown_game.py` thuộc tầng adapter Showdown/Pokédex; `src/game.py` và `src/agent.py` tuyệt đối không import `poke_env`.
- [x] **II. Dữ liệu tĩnh tra cứu trực tiếp**: Mọi bảng khắc hệ, Ability, STAB, Speed, hiệu ứng chiêu và profile Pokédex đều tra cứu tất định từ `poke-env`, không lưu trùng vào RAG.
- [x] **III. An toàn hành động & Lazy import**: Không thay đổi contract `LEGAL_ACTIONS` hay lazy import.
- [x] **IV. Non-blocking 30fps**: Các helper trong `src/pokedex_knowledge.py` chỉ tính toán CPU thuần (<1ms), không gọi mạng.
- [x] **V. Đúng phạm vi Spec**: Chỉ tạo/sửa `src/pokedex_knowledge.py`, `src/showdown_game.py`, `src/agent.py`, `tests/test_battle_knowledge.py`, và sinh lại `docs/architecture_map.html`.

## Design Details (Module Changes)

### 1. `src/pokedex_knowledge.py` (Module mới dùng chung cho Battle + Team Builder sau này)
- **Bảng dữ liệu Ability tĩnh**:
  - `ABILITY_TYPE_IMMUNITIES`: `levitate` / `eartheater` → `GROUND`; `flashfire` / `wellbakedbody` → `FIRE`; `waterabsorb` / `stormdrain` / `dryskin` → `WATER`; `voltabsorb` / `lightningrod` / `motordrive` → `ELECTRIC`; `sapsipper` → `GRASS`.
  - `ABILITY_TYPE_RESISTANCES`: `thickfat` → `FIRE`/`ICE` (`0.5`); `heatproof` → `FIRE` (`0.5`); `purifyingsalt` → `GHOST` (`0.5`).
  - `ABILITY_NOTES`: giải thích ngắn tiếng Việt cho các Ability phổ biến (`levitate`, `eartheater`, `flashfire`, `wellbakedbody`, `waterabsorb`, `stormdrain`, `dryskin`, `voltabsorb`, `lightningrod`, `motordrive`, `sapsipper`, `goodasgold`, `thickfat`, `heatproof`, `purifyingsalt`, `intimidate`, `regenerator`, `unaware`, `multiscale`, `disguise`, `sturdy`, `prankster`, `speedboost`, `magicbounce`, `magicguard`, `roughskin`, `ironbarbs`, `protean`, `libero`, `moldbreaker`, `teravolt`, `turboblaze`).
  - `MOLD_BREAKER_ABILITIES = {"moldbreaker", "teravolt", "turboblaze"}`.
- **Các helper dùng chung**:
  - `describe_ability(ability_id: str) -> str`: trả về mô tả ngắn tiếng Việt nếu nằm trong `ABILITY_NOTES`.
  - `effective_move_multiplier(move: Move, attacker: Optional[Pokemon], defender: Optional[Pokemon]) -> Tuple[float, str]`:
    - Xét `defender.damage_multiplier(move)` theo hệ.
    - Xét `defender.ability` (nếu đã lộ hoặc suy luận đơn-ability bởi `poke-env`), kiểm tra xuyên Ability khi `attacker.ability in MOLD_BREAKER_ABILITIES`.
    - Kiểm tra `goodasgold` chặn `MoveCategory.STATUS`, `ABILITY_TYPE_IMMUNITIES` (`0.0`), `ABILITY_TYPE_RESISTANCES` (`* mult`).
    - Nếu `defender.ability is None`, kiểm tra `defender.possible_abilities` để phát hiện Ability miễn nhiễm/kháng tiềm ẩn và trả về cảnh báo (vd: `CẨN THẬN: có thể có levitate`).
  - `fmt_move_effects(mv: Move) -> str`: chuyển `priority`, `is_protect_move`, `boosts`/`self_boost`, `status`, `heal`, `drain`, `recoil`, `side_condition`, `weather`, `terrain`, `self_switch`, `force_switch` sang chuỗi ngắn tiếng Việt.
  - `fmt_stats_brief(mon: Pokemon, is_own: bool) -> str`: ưu tiên `stats` nếu đủ giá trị, fallback `base_stats` + `Lv.{mon.level}` cho địch.
  - `defensive_risk(defender: Pokemon, attacker: Optional[Pokemon]) -> str`: tính hệ số chịu đòn tối đa của `defender` trước hệ của `attacker` (`yếu x2/x4`, `kháng x0.5`, `miễn nhiễm x0`, `x1`).
  - `best_move_summary(mon: Pokemon, opp: Optional[Pokemon]) -> str`: quét chiêu của con dự bị qua `effective_move_multiplier` + STAB để tóm tắt đòn đánh hiệu quả nhất lên địch (`đánh tốt nhất: ...`).
  - `summarize_pokemon_profile(species: str, gen: int = 9) -> str`: dùng `GenData.from_gen(gen).pokedex` + `Pokemon(gen=gen, species=species)` để xuất hồ sơ tóm tắt (hệ, `baseStats`, các Ability kèm `describe_ability`, các hệ yếu x2/x4 và kháng/miễn nhiễm) phục vụ AI Team Builder ở spec sau.

### 2. `src/showdown_game.py`
- Tách `_build_label_map(valid_orders)` xếp toàn bộ `move:...` trước `switch:...` để tránh fallback đổi Pokémon liên tục.
- Import và gọi `describe_ability`, `effective_move_multiplier`, `fmt_move_effects`, `fmt_stats_brief`, `compare_speed`, `defensive_risk`, `best_move_summary` từ `src/pokedex_knowledge.py`.
- Cập nhật `ShowdownGame._format_battle()`:
  - Hiển thị Ability (kèm mô tả ngắn nếu có) của `TA`, và `Ability:` hoặc `Ability khả dĩ:` của `ĐỊCH`.
  - Hiển thị dòng chỉ số `TA` / `ĐỊCH` + so sánh nhanh `Spe` (kèm boost stage).
  - Hiển thị `Nguy cơ từ hệ địch:` cho `TA`; trong `Dự bị:` hiển thị `defensive_risk(mon, opp)` + `best_move_summary(mon, opp)`; trong `Đội địch đã thấy:` bổ sung hệ từng con.
  - Trong `Chiêu khả dụng:`: gắn nhãn `STAB`, kết quả `effective_move_multiplier(...)` (hiển thị rõ `MIỄN NHIỄM DO ABILITY (...)` hoặc `CẨN THẬN: có thể có ...`), và `fmt_move_effects(mv)`.
  - Mục `Terastallize`: nhắc ngắn `(đổi hệ phòng thủ + tăng STAB)` khi `battle.can_tera` là `True`.

### 3. `src/agent.py`
- Cập nhật `DEFAULT_SYSTEM_PROMPT`: thêm nguyên tắc chiến thuật ngắn gọn (đọc Speed, ưu tiên STAB + khắc hệ, tuyệt đối tránh hoặc cân nhắc kỹ chiêu bị cảnh báo miễn nhiễm/Ability, đổi sang Pokémon dự bị `kháng` khi đang `yếu x2/x4`, dùng Status/Protect/Tera đúng mục đích). Giữ nguyên schema JSON đầu ra.

### 4. Tests
- Tạo `tests/test_battle_knowledge.py` kiểm tra toàn bộ logic mới ở trên mà không cần chạy server Showdown.
- Chạy lại `tests/test_core.py` (và `tests/test_showdown_e2e.py` nếu server Showdown đang bật).

## Verification Plan
1. `.venv\Scripts\python -m compileall -q src tests` → exit `0`.
2. `.venv\Scripts\python tests\test_core.py` → `ALL CORE TESTS PASSED!`.
3. `.venv\Scripts\python tests\test_battle_knowledge.py` → toàn bộ unit tests mới pass.
4. Cập nhật bản đồ kiến trúc: `.venv\Scripts\python scripts\gen_map.py`.
