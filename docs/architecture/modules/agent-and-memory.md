# Module: Agent, LLM & Stats (`agent.py`, `llm.py`, `knowledge.py`, `trace.py`)

Nhóm module này điều phối quyết định qua LLM, quản lý bộ nhớ ngắn hạn theo phiên, lưu lịch sử thắng/thua và ghi trace JSONL.

## 1. [src/agent.py](../../../src/agent.py)
- **`AgentMemory`**: Quản lý ngữ cảnh ngắn hạn theo từng trận (`1 trận = 1 session`, lưu tại `saves/ai_memory.json`), gồm `grand_goal`, `team_plan`, lần cập nhật plan gần nhất, trigger replan đang chờ, `session_turns`, `session_summary`, `history`, `step_count` và `episode_id`.
- **`GameAgent.decide()`**: Tạo Pydantic JSON Schema theo action IDs hợp lệ; yêu cầu `updated_plan` chỉ khi Python bật replan. Nếu plan lỗi nhưng action hợp lệ, vẫn dùng action và giữ trigger để thử lại ở lượt sau.
- **Switch loop / fallback**: Cảnh báo khi bốn lượt gần nhất luân phiên giữa hai switch; khi timeout hoặc output lỗi, ưu tiên action heuristic hợp lệ và tránh switch gây ngất vì entry hazards nếu có lựa chọn an toàn.
- **`GameAgent.commentate()`**: Chạy Stream 2 để sinh lời bình luận VTuber, phụ đề tiếng Việt và mood.
- **`GameAgent.learn_from_result()`**: Lưu kết quả trận vào `BattleStatsStore`; không cập nhật policy chiến thuật.

## 2. [src/llm.py](../../../src/llm.py)
- **`BaseLLMClient`**: Giao diện chung cho mock, Colab, vLLM và local Transformers.
- **`VLLMOpenAIClient`**: Gửi `response_format: json_schema` với temperature `0.2`, repetition penalty `1.02`, timeout 9 giây và tối đa 450 output tokens.
- **`TransformersQwenClient`**: Chạy LLM local; các dependency tensor chỉ phục vụ inference của LLM này.

## 3. [src/knowledge.py](../../../src/knowledge.py) và [src/trace.py](../../../src/trace.py)
- **`BattleStatsStore`**: Lưu lịch sử thắng/thua trong `saves/knowledge.db`.
- **`AgentTraceLogger`**: Ghi JSONL cho `session_start`, `turn` và `battle_end`; không ghi trajectory huấn luyện policy.