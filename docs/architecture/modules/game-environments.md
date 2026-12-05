# Module: Game Environments (`game.py`, `battle/`, `tactics/`, `pokedex_knowledge.py`, `battle_scouting.py`)

Nhóm module này đóng gói toàn bộ logic trò chơi, trinh sát đối thủ và cung cấp giao diện thống nhất cho `GameAgent` và `StreamRenderer`.

---

## 1. [src/game.py](../../../src/game.py)
- **`Observation`**: Dataclass chứa `text`, `legal_actions`, `frame` (`640×480` PIL Image), `done`, `info`.
- **`BaseGame`**: Interface trừu tượng với các phương thức `reset()`, `observe()`, `step(action)`, `get_frame()`, `get_audio()`, `result()`, `battle_log()`, `set_tactical_context(context)`, `battle_telemetry()`, `close()`.
- **`DummyBattleGame(BaseGame)`**: Trình mô phỏng đấu 1v1 nhẹ (`Pikachu` & `Garchomp` vs `Charizard`/`Tyranitar`/`Gyarados`/`Dragonite`) gắn `battle_tag` dạng `dummy-{battle_count}` và `battle_log()`, dùng để test vòng lặp AI + stream mà không cần server Showdown. Dùng `threading.RLock` để đảm bảo `get_frame()` luôn an toàn khi đọc từ main thread.

---

## 2. [src/showdown_game.py](../../../src/showdown_game.py)
- Đây là compatibility facade giữ import path cũ; implementation được chia trong [`src/battle/`](../../../src/battle/).
- **`ShowdownGame(BaseGame)`** (`battle/game.py`): Adapter kết nối server Pokémon Showdown (mặc định `ws://localhost:8000/showdown/websocket`, thể thức `gen9randombattle`).
- **`_LLMBridgePlayer(Player)`** (`battle/player.py`): Subclass của `poke_env.player.Player` chạy trên `POKE_LOOP`; đồng bộ trạng thái trận và chờ quyết định qua `asyncio.Future`.
- **`battle/observation.py`, `battle/lifecycle.py`**: Tách formatter trạng thái và vòng đời session/kết nối; `battle/protocol.py`, `battle/server.py`, `battle/formatting.py`, `battle/orders.py` chứa các helper theo trách nhiệm.
- **Trạng thái đội ta & Nhật ký trận (`_battle_log` & `battle_log()`)**: Hiển thị đầy đủ `Dự bị đội ta (còn X/6 sống):` gồm `TT` (trạng thái xấu), `Item`, `Ab`, `Tera`, utility tags (`Phá bẫy`/`Hồi máu`/`Ưu tiên`), volatile effects (`_fmt_active_effects`: `Leech Seed`, `Substitute`, `Taunt`, `Yawn`, `Perish1-3`, `Destiny Bond`, `Protosynthesis`, `Quark Drive`...), rủi ro phòng thủ, chiêu phản công tốt nhất và `Đã ngất:`; hiển thị thêm trạng thái Tera của địch (`Địch Tera`), `[ĐÃ TERA]`, chiêu địch vừa dùng + `[KHÓA CHOICE!]`, PP chiêu đã lộ của địch, số lớp bẫy (`SPIKES x2`) + số lượt còn lại của sân/màn chắn/thời tiết, số quân địch chưa lộ (`địch còn X/6 sống, Y chưa lộ`), và cờ `[BẮT BUỘC ĐỔI SAU KHI NGẤT]` / `[BỊ KHÓA SÂN - KHÔNG THỂ ĐỔI]`. Trích xuất cả chiêu đối thủ vừa tung ra lẫn sự kiện thất bại/miễn nhiễm/hụt (`_extract_protocol_failure_events`) vào nhật ký và theo dõi `_opp_switched_last_turn`.
- **Dọn phòng cũ & Chống nối tiếp switch giả**: `_cleanup_stale_battles_on_startup()` + `_forfeit_stale_room()` chặn rejoin trận dở trên local Showdown khi khởi động; `close()` chủ động `/forfeit` và `/leave`; `step()` không ghi forced-switch vào `_last_chosen_action`; mặc định tên bot `AriaBot` (đối thủ `RivalBotXX`).
- **Hỗ trợ Gimmick & Event-Triggered Re-plan**: `_build_label_map` sinh nhãn cho chiêu thường, `+mega`, `+zmove`, `+tera` (lọc `dynamax`). `observe()` truyền `opp_just_switched` vào `analyze_battle_tactics()` và gắn `recommended_action` vào `Observation.info`.
- **Đối thủ hỗ trợ**: `heuristic` (`SimpleHeuristicsPlayer`), `random` (`RandomPlayer`), `maxpower` (`MaxBasePowerPlayer`), `human` (chờ người thật thách đấu trên `http://localhost:8000`), hoặc `ladder` (đấu Rank tự động kèm Turn Timer & cooldown).
- **Render khung hình trận đấu**: Tự vẽ bảng HP, hệ Pokémon, trạng thái, hiệu ứng và log tiếng Việt lên ảnh `640×480` để `StreamRenderer` hiển thị.

---

## 3. [src/pokedex_knowledge.py](../../../src/pokedex_knowledge.py)
Cung cấp tri thức cơ chế Pokémon tất định theo mô hình **2 tầng** (không dùng LLM đoán):
- **Tầng 1 — Mô tả phủ 100% (`describe_ability`, `describe_item`, `known_item`)**:
  - Ưu tiên ghi chú tiếng Việt ngắn gọn trong `ABILITY_NOTES` và `ITEM_NOTES`.
  - Fallback tự động sang `shortDesc` chuẩn của Pokémon Showdown từ [data/showdown/abilities.json](../../../data/showdown/abilities.json) và [data/showdown/items.json](../../../data/showdown/items.json) (xuất qua [scripts/export_showdown_text.py](../../../scripts/export_showdown_text.py) và cache qua `@functools.lru_cache`).
  - Tự bỏ qua `"unknown_item"` / `""` / `None` qua `known_item()`.
- **Tầng 2 — Rule tính toán toán học**:
  - **`safe_move_flags()`, `safe_move_priority()`, `_safe_move_attr()`**: Đọc an toàn thuộc tính `Move` (tránh `KeyError: 'flags'`/`'priority'` trên `Move('recharge')`).
  - **`effective_move_multiplier()`**: Tính hệ số khắc hệ thực tế có xét Item miễn nhiễm (`ITEM_TYPE_IMMUNITIES`: *Air Balloon* miễn nhiễm `GROUND`, không bị *Mold Breaker* xuyên), hiệu ứng tiếp đất (`GROUNDING_ITEMS`: *Iron Ball* hủy miễn nhiễm `GROUND` của *Levitate* và *Air Balloon*), Ability miễn nhiễm (`ABILITY_TYPE_IMMUNITIES`), Ability giảm/tăng sát thương (`ABILITY_TYPE_RESISTANCES`) và `MOLD_BREAKER_ABILITIES`.
  - **`compare_speed(..., battle=None)`**: So sánh tốc độ thực tế (base stat + stage multiplier + tê liệt + Item `choicescarf`/`ironball` + `SideCondition.TAILWIND` + đảo chiều `Field.TRICK_ROOM`).
  - **`defensive_risk()` & `best_move_summary()`**: Đánh giá nguy cơ bị khắc hệ từ đối thủ (gồm cả Item & Ability) và tóm tắt chiêu mạnh nhất của từng Pokémon dự bị.
  - **`fmt_move_effects()`, `fmt_stats_brief()`, `summarize_pokemon_profile()`**: Định dạng thông tin chi tiết vào `Observation.text` và hồ sơ Pokédex dùng chung.

---

## 4. [src/battle_scouting.py](../../../src/battle_scouting.py)
Cung cấp Sổ Trinh Sát Đối Thủ và bộ phát hiện sự kiện lộ thông tin, được dùng bởi adapter trong `src/battle/game.py`:
- **`randbats_info(species)`**: Tra cứu set `gen9randombattle` từ [data/showdown/randbats_gen9_sets.json](../../../data/showdown/randbats_gen9_sets.json) (có fallback `baseSpecies` qua `GenData`).
- **`scout_line()` & `format_scouting_sheet()`**: Dựng khối `SỔ TRINH SÁT ĐỊCH:` tinh gọn — con đã ngất nén còn `<species> (<types>) [NGẤT]`; con `[TRÊN SÂN]` bỏ lặp `Base Stats`/`Đe doạ ta`/`Ta đánh` (giữ `Set khả dĩ`, tối đa 8 chiêu đoán, `Tera`); con dự bị còn sống giữ đầy đủ kèo + tối đa 5 chiêu đoán.
- **`snapshot_opponent_team()` & `diff_opponent_reveals()`**: So sánh snapshot qua từng lượt để tự động ghi nhận loài mới, Ability mới, Item mới/bị mất, chiêu mới và hạ gục vào `_battle_log`.

---

## 5. [src/tactical_engine.py](../../../src/tactical_engine.py) và [`src/tactics/`](../../../src/tactics/)
`src/tactical_engine.py` là compatibility facade; implementation được chia theo hợp đồng dữ liệu (`models.py`), damage/speed (`damage.py`), action evaluation (`evaluation.py`) và battle analysis (`analysis.py`):
- **`estimate_damage_pct()` & `estimate_opponent_threat()`**: Ước lượng `% HP` gây ra (hỗ trợ `+mega`, `+zmove`, `+tera` + gắn nhãn `[TERA: <TYPE>]`, xử lý an toàn `Move('recharge')`); khi địch lộ <2 move, tính thêm boosts/Item/Burn/Thời tiết và coverage phổ biến từ `randbats_gen9_sets.json`.
- **Soft Action Masking & `check_field_noop()`**: Ẩn các chiêu chắc chắn 0% (miễn nhiễm hệ/Ability/Item, `leechseed`/`substitute`/`taunt`/`encore`/`yawn`/status vô hiệu, bẫy/màn chắn đã bật sẵn, hồi máu khi HP >= 95%) khỏi `Observation.legal_actions`.
- **`analyze_battle_tactics()` & `_estimate_switch_hazard_pct()`**: Chấm điểm đa dạng `TOP GỢI Ý` (tối đa 6 mục gồm cả Top move + Top switch/utility), tính sát thương Entry Hazards + tốc độ khi switch-in, chống lặp stall/pivot, dự báo 2 lượt (B2), gắn nhãn lý do bật Tera (`Tera né điểm yếu` / `Tera lật OHKO`), và xuất `recommended_action` làm context/fallback. LLM quyết định action trên mọi lượt có nhiều lựa chọn.
- **`classify_own_team_roles()`**: Gắn vai trò, `Tera:<TYPE>` và danh sách chiêu của 6 con đội ta đối chiếu team địch khi `needs_replan=True`.
