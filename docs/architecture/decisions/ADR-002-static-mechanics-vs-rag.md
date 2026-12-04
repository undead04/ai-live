# ADR-002: Tách tri thức tĩnh Pokédex khỏi RAG tự học

- **Trạng thái**: Partially Superseded (phần tra cứu tĩnh giữ nguyên; phần RAG `SelfLearningKnowledgeBase` đã rút gọn thành `BattleStatsStore` và chuyển phần tự học sang `TacticalNeuralPolicy`)
- **Ngày**: 2026-12-01
- **Phạm vi**: `src/pokedex_knowledge.py`, `src/showdown_game.py`, `src/agent.py`, `src/knowledge.py`

## Bối cảnh
Trong các phiên bản đầu, nếu để LLM tự ghi nhớ bảng khắc hệ Pokémon (ví dụ: hệ Nước khắc hệ Lửa) vào Knowledge Base, mô hình nhỏ (4B) dễ sinh ra ảo giác và tự làm nhiễm độc kho tri thức ("KB poisoning"), dẫn đến chọn sai chiêu ở các trận sau.

## Quyết định
1. **Tra cứu tất định (Deterministic Lookup)**: Mọi dữ liệu cố định — hệ số khắc hệ (`opp.damage_multiplier(move)`), miễn nhiễm/kháng từ Ability (`ABILITY_TYPE_IMMUNITIES`, `ABILITY_TYPE_RESISTANCES`), sát thương cơ bản, độ chính xác, PP, so sánh tốc độ (`compare_speed`) và rủi ro phòng thủ (`defensive_risk`) — được tính trực tiếp từ `poke-env` và [src/pokedex_knowledge.py](../../../src/pokedex_knowledge.py), sau đó chèn thẳng vào `Observation.text` mỗi lượt.
2. **Tách phần tự học khỏi dữ liệu tĩnh**: Dữ liệu tĩnh ở Tầng 1 (`tactical_engine.py`, `pokedex_knowledge.py`) được giữ tách biệt; `src/knowledge.py` (`BattleStatsStore`) lưu lịch sử thắng/thua, còn phần tự học chiến thuật do `TacticalNeuralPolicy` (`src/tactical_nn.py`) đảm nhiệm.
3. **Bộ lọc chống nhiễm độc (`_is_type_chart_claim`)**: Trong [src/agent.py](../../../src/agent.py), mọi `lesson` do LLM đề xuất có chứa từ khóa bảng khắc hệ đều bị chặn trước khi ghi vào `knowledge.db`.

## Hệ quả
- **Tích cực**: AI không bao giờ đoán sai bảng khắc hệ hay miễn nhiễm Ability; kho tri thức sạch và tập trung đúng vào chiến thuật.
- **Đánh đổi**: Khi chuyển sang môi trường không có `poke-env` (vd: capture màn hình game thật), cần bổ sung bộ nhận diện/tra cứu Pokédex tĩnh tương đương ở tầng `BaseGame`.
