# ADR-004: Dùng SQLite FTS5 nhúng cho Kho tri thức tự học

- **Trạng thái**: Superseded (thay thế bởi `BattleStatsStore` trong `src/knowledge.py` + `TacticalNeuralPolicy` trong `src/tactical_nn.py`)
- **Ngày**: 2026-12-01
- **Phạm vi**: `src/knowledge.py`, `src/agent.py`

## Bối cảnh
Hệ thống cần một kho tri thức dài hạn có khả năng truy xuất nhanh theo ngữ cảnh trận đấu, chống trùng lặp bài học và tự động thưởng/phạt theo kết quả thắng/thua mà không cần cài đặt hay vận hành thêm dịch vụ Vector DB ngoài (Qdrant, Chroma, Milvus) hay embedding model tốn VRAM.

## Quyết định
1. Sử dụng **SQLite FTS5** (tích hợp sẵn trong thư viện chuẩn Python `sqlite3`) lưu tại `saves/knowledge.db` ([src/knowledge.py](../../../src/knowledge.py)).
2. Dùng bảng `rules` kết hợp virtual table `rules_fts` (ranking `BM25`) và 3 trigger đồng bộ (`rules_ai`, `rules_ad`, `rules_au`).
3. Chống trùng lặp bằng độ tương đồng Jaccard (`_is_similar >= 0.65`) trong cùng `topic`: gộp bài học trùng ý và chỉ tăng `uses` (`+1`), **không tự cộng `score`** để chống khuếch đại ảo giác (Spec 003).
4. Áp dụng cơ chế gán điểm theo trận qua `reinforce_ids` trên các `rule_id` đã được truy xuất (`+0.5` khi thắng, `-0.5` khi thua); nếu `score <= 0.1` thì tự động xóa. Bài học giữa trận được đệm tạm và chỉ lưu khi thắng.

## Hệ quả
- **Tích cực**: Zero-dependency ngoài stdlib, một file `.db` duy nhất dễ sao lưu/kiểm tra, tốc độ truy xuất dưới 1ms.
- **Đánh đổi**: Truy xuất dựa trên từ khóa BM25 thay vì ngữ nghĩa embedding; phụ thuộc vào việc đặt từ khóa `topic` và `situation` rõ ràng.

## Cập nhật sau khi đơn giản hóa (2026-12-04)
- Các bảng `rules`, `rules_fts`, `pending_lessons`, `team_profiles` và quy trình Reflection bằng LLM đã được loại bỏ để tránh nhiễu prompt và trùng lặp vai trò tự học.
- `src/knowledge.py` hiện chỉ giữ `BattleStatsStore` (bảng `battles` ghi nhận thắng/thua/tỷ lệ thắng), còn phần tự học chiến thuật được chuyển sang **Deep RL Residual Policy-Value** (`src/tactical_nn.py`).
