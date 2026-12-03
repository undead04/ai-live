# Kiến trúc hệ thống `ai-live`

> Tài liệu kiến trúc tổng thể cho **AI Live** — hệ thống AI tự chơi Pokémon (mô phỏng & Pokémon Showdown) và livestream 720p30 lên YouTube Live / Web Preview.
>
> Để xem bản đồ phụ thuộc tương tác mới nhất được sinh tự động từ AST Python (0 AI, 0 token), chạy:
> ```bash
> uv run python scripts/gen_map.py --open
> ```
> File kết quả: [docs/architecture_map.html](../architecture_map.html).

---

## 1. Mục lục tài liệu kiến trúc

| Tài liệu / Thư mục | Nội dung |
| :--- | :--- |
| **[workflows.md](workflows.md)** | **Đọc đầu tiên**: Sơ đồ & giải thích luồng chạy thực tế (1 lượt đấu, tự học KB, Colab Drive Cache, Eval DoD) |
| [tech-stack.md](tech-stack.md) | Ngôn ngữ, thư viện runtime, backend LLM/Colab, Pokémon Showdown và công cụ phát triển |
| [data-models.md](data-models.md) | Hợp đồng dữ liệu (`Observation`, `AgentDecision`, `AgentMemory`, `StreamConfig`, Trace JSONL) và schema SQLite FTS5 |
| [design-system.md](design-system.md) | Hệ thống giao diện Cyber-Gaming HUD 1280×720 (`StreamRenderer`) và Web Preview (`LivePreviewServer`) |
| [dod-ai-agent.md](dod-ai-agent.md) | Tiêu chuẩn Definition of Done (DoD) và quy trình Trace-Verify → Full-Eval cho AI Agent |
| [decisions/](decisions/) | Các quyết định kiến trúc quan trọng (Architecture Decision Records — ADR) |
| [modules/](modules/) | Chi tiết từng phân hệ mã nguồn trong `src/` và `colab_ai_server.py` |

---

## 2. Bức tranh tổng thể (4 lớp tách biệt)

```text
┌───────────────────────────┐      Observation(text, legal_actions, info)
│   1. Môi trường & Tầng 1  │ ─────────────────────────────────────────────┐
│   src/game.py (BaseGame)  │                                              ▼
│   src/showdown_game.py    │ ◄──── action (1 lựa chọn hợp lệ) ────  ┌──────────────┐
│   src/pokedex_knowledge.py│                                        │ 2. GameAgent │
│   src/tactical_engine.py  │                                        │ src/agent.py │
└───────────────────────────┘                                        └──────┬───────┘
            │                                                        └──────┬───────┘
            │ get_frame() (640x480, non-blocking)                           │
            ▼                                                  ┌────────────┴────────────┐
┌───────────────────────────┐                                  ▼                         ▼
│ 4. Livestream Pipeline    │                         ┌─────────────────┐       ┌─────────────────┐
│   src/renderer.py (720p)  │                         │ 3a. LLM Client  │       │ 3b. Knowledge   │
│   src/preview.py  (:8080) │                         │   src/llm.py    │       │ src/knowledge.py│
│   src/streamer.py (RTMP)  │                         │ colab_ai_server │       │ SQLite FTS5     │
└───────────────────────────┘                         └─────────────────┘       └─────────────────┘
```

### Nguyên tắc tách lớp cốt lõi (theo [Constitution](../../.specify/memory/constitution.md))
1. **Độc lập môi trường (`BaseGame`)**: `GameAgent`, `StreamRenderer`, `LivePreviewServer`, `FFmpegStreamer` chỉ giao tiếp qua `BaseGame` và `Observation`, hoàn toàn không phụ thuộc `poke-env`.
2. **Tách tri thức tĩnh và chiến thuật tự học**: Dữ liệu cơ chế cố định (khắc hệ, STAB, Ability, tốc độ, BP, accuracy, PP) được tra trực tiếp từ `src/pokedex_knowledge.py` và `poke-env`; `SelfLearningKnowledgeBase` chỉ lưu và đánh điểm kinh nghiệm chiến thuật.
3. **LLM bất khả tri & An toàn hành động**: Mọi backend LLM đi qua `BaseLLMClient`. Hành động trả về luôn được ép khớp với `legal_actions` và fallback an toàn về `legal_actions[0]` nếu JSON lỗi hoặc mất kết nối.
4. **Render 30fps không chặn (Non-blocking)**: `BaseGame.get_frame()` và `get_audio()` không bao giờ chờ mạng hay suy luận LLM.

---

## 3. Mô hình luồng xử lý (Threading & Async)

Trong [src/main.py](../../src/main.py), hệ thống tách biệt hoàn toàn giữa vòng lặp video thời gian thực và vòng lặp suy luận AI:

| Luồng | Thành phần | Nhiệm vụ |
| :--- | :--- | :--- |
| **Main Thread** | `run()` (`src/main.py`) | Vòng lặp 30fps cố định: lấy `game.get_frame()`, gọi `renderer.render(...)`, đẩy frame tới `LivePreviewServer` (`:8080`) và `FFmpegStreamer`, tự động lưu `AgentMemory` mỗi `180s`. |
| **Think Worker Thread** | `think_worker` (`src/main.py`) | Chạy nền tuần tự: phát hiện `battle_tag` mới để gọi `agent.start_episode()`, sau đó `game.observe()` → `agent.decide(obs)` → `game.step(action)`. Khi `obs.done == True`, truyền `game.battle_log()` vào `agent.learn_from_result(...)` và reset/sang trận mới. |
| **Poke-env Event Loop** | `POKE_LOOP` (`src/showdown_game.py`) | Chạy WebSocket client của `poke-env` kết nối `ws://localhost:8000/showdown/websocket`, đồng bộ trạng thái trận với `ShowdownGame` qua `threading.RLock` và `asyncio.Future`. |
| **Preview & Audio Threads** | `LivePreviewServer`, `FFmpegStreamer` | Phục vụ luồng MJPEG qua HTTP và đẩy audio PCM `s16le` qua local TCP socket vào `ffmpeg`. |
