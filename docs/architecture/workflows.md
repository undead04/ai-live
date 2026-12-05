# Luồng Hoạt Động Hệ Thống (Workflows)

Tài liệu mô tả luồng quyết định hiện tại: tactical engine tính dữ kiện Pokémon, LLM chọn action, game adapter xác nhận action hợp lệ, còn vòng render 30fps tiếp tục độc lập.

## 1. Workflow một lượt đấu (Turn Lifecycle)

```mermaid
sequenceDiagram
    autonumber
    participant SD as Pokémon Showdown
    participant SG as ShowdownGame + Tactical Engine
    participant AG as GameAgent + Stats
    participant LLM as Configured LLM
    participant UI as StreamRenderer & Preview

    SD->>SG: Battle state + legal orders
    SG->>SG: Tính damage, immunity, hazards, tactical rankings, B2
    SG-->>UI: get_frame() / protocol không chờ suy luận
    SG->>AG: Observation(text, legal_actions, info)
    alt Chỉ có một legal action
        AG->>SG: Thực thi action bị ép buộc
    else Có nhiều legal actions
        AG->>LLM: GameAgent.decide() với observation và legal actions
        LLM-->>AG: JSON action + reason + team_plan tùy chọn
        AG->>AG: Validate action; retry tối đa 2 lần
        opt LLM lỗi hoặc output không hợp lệ
            AG->>AG: Chọn deterministic legal fallback
        end
        AG->>SG: Action đã được xác thực
    end
    SG->>SD: Gửi action hợp lệ
    AG-->>UI: Stream 2 commentary bất đồng bộ
```

1. **Showdown gửi tình huống**: `poke-env` cung cấp trạng thái trận và các `legal_actions` hiện tại.
2. **Tactical Engine tạo context**: `tactical_engine.py` và `pokedex_knowledge.py` tính miễn nhiễm, sát thương, OHKO/2HKO, hazards, tốc độ, B2 lookahead và đề xuất xếp hạng. Các kết quả này được đưa vào observation; chúng không tự chốt action.
3. **LLM quyết định**: Với nhiều hơn một lựa chọn, `think_worker` gọi `GameAgent.decide()` cho mọi lượt, không phụ thuộc tactical ranking hoặc thinking trigger. Nếu chỉ còn một action, action đó được thực thi trực tiếp vì không có lựa chọn chiến thuật.
4. **Validate và fallback**: Agent đối chiếu output với legal actions, retry tối đa 2 lần và dùng action hợp lệ khi LLM lỗi hoặc không thể đưa ra output hợp lệ.
5. **Commentary**: Sau action, `GameAgent.commentate()` chạy bất đồng bộ để sinh thought, subtitle tiếng Việt và mood. Lỗi commentary không chặn game loop.

## 2. Workflow vòng đời trận đấu và persistence

```mermaid
flowchart LR
    A[Trận mới] --> B[Reset AgentMemory theo episode]
    B --> C[Quan sát + tactical context]
    C --> D{Số legal actions}
    D -->|1| E[Thực thi action bị ép buộc]
    D -->|Nhiều hơn 1| F[LLM quyết định qua GameAgent]
    E --> G[Game adapter kiểm tra action]
    F --> G
    G --> H{Trận kết thúc?}
    H -->|Chưa| C
    H -->|Rồi| I[BattleStatsStore ghi kết quả]
    I --> J[Trace ghi battle_end và reset]
```

- `AgentMemory` giữ team plan, lịch sử ngắn hạn và summary trong phiên; nó được reset khi bắt đầu trận mới.
- `BattleStatsStore` lưu W/L và summary để thống kê; kết quả không cập nhật một tactical policy riêng.
- `AgentTraceLogger` giữ turn decisions, fallback status, latency và battle-end telemetry cho eval/DoD.

## 3. Workflow trên Google Colab GPU (Cache Drive & Tunnel)

```mermaid
flowchart TD
    C1[Cell 1: git pull + cài dependencies] --> C2[Cell 2: kiểm tra GPU]
    C2 -->|L4 / A100| M9B[Qwen3.5-9B FP8]
    C2 -->|T4| M4B[Qwen3.5-4B]
    M9B --> CACHE{Có weights trong Drive?}
    M4B --> CACHE
    CACHE -->|Có| COPY[Copy cache vào local disk]
    CACHE -->|Chưa| DOWNLOAD[Tải từ HuggingFace]
    COPY --> RUN[vLLM + FastAPI + Cloudflare Tunnel]
    DOWNLOAD --> RUN
```

- Colab phục vụ LLM qua vLLM và FastAPI; local client gửi request đến endpoint `/chat`.
- Model cache và GPU chỉ phục vụ LLM inference.

## 4. Workflow kiểm chứng & Eval chuẩn DoD

```mermaid
flowchart LR
    T1[Unit tests + compileall] -->|PASS| T2[Trace-Verify nhanh]
    T2 -->|DoD gates PASS| T3[Full evaluation]
    T3 --> T4[verify_agent trên trace]
```

Trước khi chạy eval lớn, kiểm tra decision routing, legal-action validation, fallback, tactical mechanics và trace. Chi tiết ngưỡng xem tại [dod-ai-agent.md](dod-ai-agent.md).