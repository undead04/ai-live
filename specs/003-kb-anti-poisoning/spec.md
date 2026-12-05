# Feature Specification: Chống Nhiễm Độc Kho Tri Thức (KB Anti-Poisoning) & Gán Điểm Theo Trận

**Feature Branch**: `003-kb-anti-poisoning`

**Created**: 2026-12-01

**Status**: Superseded (legacy lesson/RAG storage was removed; `BattleStatsStore` records outcomes only. Tactical mechanics remain context for the LLM, as clarified by `016-llm-only-brain`.)

**Input**: Khắc phục tình trạng AI tự "đầu độc" `saves/knowledge.db` (lặp lại các câu sai về khắc hệ để tự cộng `+0.4` điểm lên `10.0`, ghi bài học từng lượt kể cả trận thua, và làm rác bảng `rules` bằng log thắng/thua).

## User Scenarios & Testing

### User Story 1 - Chỉ lưu bài học từ trận thắng & Chặn tự cộng điểm khi lặp lại (Priority: P1)

Là người vận hành AI, tôi muốn AI không được tự tăng điểm tin cậy cho bài học chỉ vì nó lặp lại câu đó nhiều lần, và các bài học rút ra giữa trận chỉ được ghi vào kho tri thức khi trận đấu **thắng**, để bài học sai không bao giờ thống trị RAG.

**Why this priority**: Quan sát thực tế trên 32 trận (3 thắng / 29 thua, 492 dòng trong `knowledge.db`) cho thấy AI tự bịa câu sai như `"Ground type là vũ khí hủy diệt với Water type!"` rồi lặp lại 63 lần để tự đẩy lên `score=10.0`.

**Independent Test**: Unit test kiểm tra lặp lại `record_lesson()` không làm tăng `score`, và bài học phát sinh trong trận thua bị huỷ khi kết thúc trận.

**Acceptance Scenarios**:
1. **Given** một bài học đã tồn tại trong `rules`, **When** gọi `record_lesson()` với nội dung trùng hoặc tương đồng (`>= 0.65`), **Then** chỉ tăng `uses` và cập nhật `step`/`updated_at`, **tuyệt đối không tăng `score`**.
2. **Given** AI phát sinh 1–3 bài học trong lúc đang đấu, **When** trận đấu kết thúc với `won=False`, **Then** các bài học tạm trong phiên bị huỷ bỏ, không ghi vào `rules`.
3. **Given** AI phát sinh bài học hợp lệ trong trận và kết thúc với `won=True`, **When** gọi `learn_from_result()`, **Then** các bài học tạm đó mới được lưu vào `rules` với `score=2.0`.

---

### User Story 2 - Lọc bỏ bài học bịa về Bảng Khắc Hệ (Priority: P1)

Là người phát triển, tôi muốn hệ thống tự động từ chối lưu các `lesson` phát biểu về khắc hệ giữa các hệ Pokémon (vì `src/pokedex_knowledge.py` đã tra cứu chính xác 100% ở mỗi lượt), để KB chỉ tập trung lưu kinh nghiệm chiến thuật thực thụ.

**Why this priority**: Model 4B rất hay nhầm bảng khắc hệ khi tự tổng kết (vd: Grass khắc Flying, Fighting khắc Bug, Fairy khắc Fairy).

**Independent Test**: Unit test hàm `_is_type_chart_claim()` với các câu sai thực tế lấy từ `knowledge.db` và các câu chiến thuật hợp lệ (nên cho qua).

**Acceptance Scenarios**:
1. **Given** câu `"Ground type là vũ khí hủy diệt với Water type!"` hoặc `"Grass mạnh với Flying"`, **When** kiểm tra qua `_is_type_chart_claim()`, **Then** bị nhận diện là phát biểu khắc hệ và bị loại bỏ.
2. **Given** câu chiến thuật hợp lệ như `"Giữ Protect để đọc đòn Fake Out ở lượt đầu"`, **When** kiểm tra qua `_is_type_chart_claim()`, **Then** được giữ lại.

---

### User Story 3 - Tách bảng `battles` riêng & Thưởng/Phạt đúng bài học đã dùng (Credit Assignment) (Priority: P1)

Là người đánh giá hiệu suất AI, tôi muốn nhật ký thắng/thua mỗi trận được lưu vào bảng `battles` riêng (kèm thống kê win-rate) thay vì nhét vào `rules`, và chỉ thưởng/phạt đúng các `rule_id` đã được truy xuất trong trận đó.

**Why this priority**: Nhét log `"Thua trận: ..."` vào `rules` khiến `retrieve()` kéo log trận đấu ra thay cho bài học, và `reinforce_recent()` cộng/trừ nhầm lên những bài học vừa chèn chứ không phải những bài học thực sự dẫn tới thắng/thua.

**Independent Test**: Unit test kiểm tra `record_battle()` + `get_battle_stats()`, `retrieve_with_ids()`, và `reinforce_ids()` sau trận thắng/thua.

**Acceptance Scenarios**:
1. **Given** trận đấu kết thúc, **When** gọi `learn_from_result()`, **Then** ghi vào bảng `battles` (không chèn log trận vào `rules`) và gọi `get_battle_stats()` trả về `total`, `wins`, `losses`, `win_rate`.
2. **Given** `retrieve_with_ids()` đã trả về danh sách `(rule_id, text)` trong trận, **When** trận kết thúc thắng/thua, **Then** chỉ các `rule_id` đó được `+0.5` (thắng) hoặc `-0.5` (thua, tự xoá nếu `<= 0.1`), không đụng tới `kind='fact'`.

---

### User Story 4 - Prompt tiết chế viết `lesson` & Tuỳ chọn dọn sạch KB nhiễm độc (Priority: P2)

Là người dùng, tôi muốn prompt nhắc AI để `"lesson": ""` làm mặc định (chỉ viết khi có kinh nghiệm chiến thuật thật sự mới, cấm viết về khắc hệ) và có lệnh `--reset-kb` để xoá sạch các bài học cũ bị nhiễm độc mà vẫn giữ lại `fact` tĩnh.

**Independent Test**: Kiểm tra `kb.clear_lessons()` chỉ xoá `kind='lesson'`, giữ nguyên `kind='fact'`.

**Acceptance Scenarios**:
1. **Given** `knowledge.db` chứa cả `fact` và `lesson` nhiễm độc, **When** chạy `--reset-kb` hoặc `kb.clear_lessons()`, **Then** toàn bộ `lesson` cũ bị xoá, các `fact` được giữ nguyên.

---

### Edge Cases & Ràng buộc

- Giữ tương thích ngược với hàm `retrieve(topic, query_text, limit)` cũ (trả về `List[str]`).
- Tạo bảng `battles` bằng `CREATE TABLE IF NOT EXISTS` để database cũ mở lên không lỗi schema.
- Bộ nhớ tạm `_episode_lessons` tối đa 3 câu mỗi trận và phải được reset sạch sau mỗi `learn_from_result()`.
- Không đụng tới `colab_ai_server.py`.
