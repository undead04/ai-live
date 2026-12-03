# Feature Specification: Nâng cấp Tri thức Tĩnh (Ability, Chỉ số, Chiêu thức) & Nền tảng Team Builder

**Feature Branch**: `002-battle-knowledge-upgrade`

**Created**: 2026-12-01

**Status**: Implemented (đã kiểm thử qua `test_core.py` và `test_battle_knowledge.py`)

**Input**: Bổ sung đầy đủ kiến thức nền tĩnh (Ability miễn nhiễm/kháng/chiến thuật, chỉ số Speed/Công/Thủ, STAB, hiệu ứng chiêu thức, độ ưu tiên, cảnh báo khắc hệ phòng thủ cho con đứng sân và dự bị) vào `src/pokedex_knowledge.py` và `ShowdownGame`, đồng thời nâng cấp `DEFAULT_SYSTEM_PROMPT` và cung cấp hàm tra cứu hồ sơ Pokémon dùng chung cho AI Team Builder sau này.

## User Scenarios & Testing

### User Story 1 - AI nhìn rõ Speed, Công/Thủ & Hiệu ứng chiêu thức để đánh chuẩn (Priority: P1)

Là người xem/chủ kênh, tôi muốn ở mỗi lượt đấu, AI được cung cấp đầy đủ dữ liệu cơ học tĩnh từ engine `poke-env` (chỉ số của ta & `base_stats` của địch, STAB `x1.5`, độ ưu tiên `priority`, hiệu ứng chiêu như hồi máu / đặt bẫy / buff chỉ số / gây trạng thái / tự đổi / hút máu / phản sát thương), để AI không đánh bừa hoặc dùng sai chiêu trạng thái.

**Why this priority**: Model nhỏ (4B) không thể tự nhớ hết hàng trăm chiêu thức và chỉ số của ~1000 Pokémon; cung cấp dữ liệu tĩnh chính xác giúp tăng chất lượng nước đi ngay lập tức mà không tốn token RAG.

**Independent Test**: Tạo test đơn vị kiểm tra các helper trong `src/pokedex_knowledge.py` và `_format_battle()` trên các Pokémon/chiêu mẫu (`swordsdance`, `stealthrock`, `willowisp`, `uturn`, `recover`, `protect`, `quickattack`, `flareblitz`, `gigadrain`, `thunderbolt`).

**Acceptance Scenarios**:
1. **Given** Pokémon ta có chiêu cùng hệ (STAB) đánh vào địch, **When** `ShowdownGame._format_battle()` tạo văn bản quan sát, **Then** dòng chiêu hiển thị nhãn `STAB` cùng hệ số khắc hệ (`x2`, `x0.5`, `MIỄN NHIỄM`).
2. **Given** chiêu thức có cơ chế đặc biệt (`priority != 0`, `boosts`, `status`, `heal`, `drain`, `recoil`, `side_condition`, `self_switch`, `force_switch`, `is_protect_move`, `weather`, `terrain`), **When** định dạng chiêu, **Then** dòng chiêu kèm tóm tắt tác dụng ngắn gọn bằng tiếng Việt (vd: `Ưu tiên +1`, `Boost atk+2`, `Đặt STEALTH_ROCK`, `Hồi 50% HP`, `Tự đổi sau khi đánh`).
3. **Given** cả hai bên đều có Pokémon trên sân, **When** tạo `Observation.text`, **Then** hiển thị chỉ số thực (`stats` nếu có, fallback `base_stats`) của ta và `base_stats` + Level của địch, kèm nhận xét tốc độ tương đối (ta có lợi thế `Speed` hay không dựa trên `base_stats["spe"]` & boost).

---

### User Story 2 - AI thấy rõ nguy cơ khắc hệ phòng thủ để biết lúc nào cần Đổi Pokémon (Priority: P1)

Là người xem, tôi muốn AI biết Pokémon đang đứng sân và từng Pokémon dự bị **bị hệ của địch khắc hay kháng hệ của địch**, để AI biết rút lui khi bị khắc nặng (`x2`/`x4`) và chọn đúng con khắc/kháng hệ để tung ra.

**Why this priority**: Hiện tại AI chỉ thấy *"mình đánh địch x2"* chứ không thấy *"địch đánh mình x4"*, dẫn đến chết oan chủ lực hoặc đổi nhầm con yếu hệ.

**Independent Test**: Unit test kiểm tra phần `Nguy cơ từ hệ địch` và dòng `Dự bị:` với các cặp hệ rõ ràng (vd: Pikachu vs Garchomp/Charizard).

**Acceptance Scenarios**:
1. **Given** Pokémon địch có hệ đánh siêu hiệu quả lên Pokémon đang đứng sân của ta, **When** tạo `Observation.text`, **Then** hiển thị rõ cảnh báo phòng thủ (vd: `Nguy cơ từ hệ địch: yếu x2`).
2. **Given** đội ta có Pokémon dự bị còn sống, **When** liệt kê mục `Dự bị:`, **Then** mỗi con dự bị hiển thị thêm đánh giá phòng thủ trước hệ địch (`kháng x0.5` / `miễn nhiễm x0` / `x1` / `yếu x2`) **và chiêu gây sát thương tốt nhất** lên địch (`đánh tốt nhất: <move> (x4 STAB)`) để AI không "đổi mù".
3. **Given** danh sách hành động hợp lệ của một lượt, **When** tạo `LEGAL_ACTIONS`, **Then** các lựa chọn `move:...` luôn đứng trước `switch:...` để fallback mặc định không spam đổi Pokémon.

---

### User Story 3 - Nhận diện Ability (đã lộ & khả dĩ) và Chuẩn bị nền tảng cho AI Team Builder (Priority: P1)

Là người chơi/nhà phát triển, tôi muốn AI biết tác dụng Ability của Pokémon hai bên (kể cả Ability chưa lộ nhưng có thể có như `Levitate` trên Bronzong hay `Flash Fire` trên Heatran), để không đánh `Earthquake` hụt vào Pokémon lơ lửng, đồng thời đóng gói sẵn tri thức Pokédex thành module dùng chung cho tính năng AI Team Builder sau này.

**Why this priority**: Nếu không tính Ability, chiêu Đất đánh vào Rotom-Wash hoặc Bronzong vẫn báo `x2` trên bảng hệ khiến AI đánh hụt liên tục; tách thành `src/pokedex_knowledge.py` cũng giúp tránh trùng lặp code khi làm Team Builder ở spec sau.

**Independent Test**: Unit test kiểm tra `effective_move_multiplier()` và `summarize_pokemon_profile()` với `rotomwash`, `bronzong`, `gholdengo`, `heatran`, `moldbreaker`.

**Acceptance Scenarios**:
1. **Given** Pokémon địch có Ability miễn nhiễm đã xác nhận (vd: `rotomwash` có `levitate`, `gholdengo` có `goodasgold`, `heatran` lộ `flashfire`, `waterabsorb`/`stormdrain`/`dryskin`, `voltabsorb`/`lightningrod`/`motordrive`, `sapsipper`, `eartheater`), **When** đánh giá chiêu bị chặn (trừ khi Pokémon ta có `moldbreaker`/`teravolt`/`turboblaze`), **Then** dòng chiêu ghi rõ `MIỄN NHIỄM DO ABILITY (<ability>)`.
2. **Given** Pokémon địch có nhiều Ability khả dĩ chưa lộ (`ability is None`, `possible_abilities` chứa Ability miễn nhiễm/kháng như `bronzong` có `levitate` hoặc `heatproof`), **When** tạo `Observation.text`, **Then** hiển thị danh sách Ability khả dĩ của địch và cảnh báo ngay trên chiêu bị ảnh hưởng (vd: `CẨN THẬN: có thể có levitate`).
3. **Given** một Pokémon có Ability chiến thuật quan trọng (`thickfat`, `heatproof`, `purifyingsalt`, `intimidate`, `regenerator`, `unaware`, `multiscale`, `disguise`, `sturdy`, `prankster`, `speedboost`, `magicbounce`, `magicguard`, `roughskin`, `ironbarbs`, `protean`, `libero`), **When** hiển thị trên sân hoặc gọi `summarize_pokemon_profile(species, gen=9)`, **Then** kèm mô tả ngắn tiếng Việt về tác dụng Ability đó.
4. **Given** bất kỳ tên loài Pokémon nào (vd: `"garchomp"`), **When** gọi `summarize_pokemon_profile(species, gen=9)` trong `src/pokedex_knowledge.py`, **Then** trả về hồ sơ tóm tắt gồm hệ, `base_stats`, danh sách Ability kèm giải thích và điểm mạnh/yếu phòng thủ để phục vụ AI Team Builder sau này.

---

### User Story 4 - Prompt chiến thuật ngắn gọn, rõ ràng cho model 4B (Priority: P2)

Là người phát triển, tôi muốn `DEFAULT_SYSTEM_PROMPT` trong `src/agent.py` bổ sung nguyên tắc chiến thuật cốt lõi (đọc Speed, ưu tiên STAB + khắc hệ, tôn trọng cảnh báo miễn nhiễm/khả dĩ từ Ability, đổi con khi bị khắc nặng, dùng Status/Protect/Tera có mục đích) nhưng vẫn giữ ngắn gọn để không làm chậm suy luận trên Colab.

**Why this priority**: Có dữ liệu tốt nhưng không hướng dẫn ưu tiên đọc dữ liệu thì model 4B vẫn dễ ra quyết định thiếu nhất quán.

**Independent Test**: Chạy `tests/test_core.py` và kiểm tra độ dài prompt + đảm bảo `GameAgent` vẫn ép đầu ra JSON khớp `LEGAL_ACTIONS`.

**Acceptance Scenarios**:
1. **Given** `DEFAULT_SYSTEM_PROMPT` mới, **When** `GameAgent.decide()` chạy, **Then** giữ nguyên định dạng JSON trả về (`thought`, `action`, `subgoal`, `lesson`) và vượt qua toàn bộ `tests/test_core.py` và `tests/test_showdown_e2e.py`.

---

### Edge Cases & Ràng buộc

- `opp` (`opponent_active_pokemon`) có thể là `None` → mọi phép tính `damage_multiplier`, Speed và Ability phải kiểm tra `if opp is not None`.
- `me.stats` đôi khi có giá trị `None` ở lượt đầu hoặc trong unit test giả lập → fallback sang `me.base_stats`.
- Nếu Pokémon ta có `moldbreaker`, `teravolt`, hoặc `turboblaze`, không báo miễn nhiễm/giảm sát thương từ các Ability phòng thủ có thể bị xuyên qua (`levitate`, `flashfire`, `waterabsorb`, `thickfat`, `heatproof`, `multiscale`, `sturdy`...).
- Không vượt quá độ dài ngữ cảnh hợp lý (~400–600 token cho `Observation.text`) để model 4B trên Colab vẫn phản hồi nhanh.
- Không sửa `colab_ai_server.py` (mọi thay đổi nằm hoàn toàn ở local, không cần pull lại trên Colab).
