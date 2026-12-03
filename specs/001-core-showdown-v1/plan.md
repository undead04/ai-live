# Implementation Plan: Core AI Đấu Pokémon & Showdown Singles (v1)

**Branch**: `001-core-showdown-v1` (merged to `main` @ `65548cd`) | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

## Summary

Tái kiến trúc `ai-live` thành 4 tầng tách biệt (`BaseGame` → `GameAgent` → `BaseLLMClient` + `SelfLearningKnowledgeBase` → `StreamRenderer` + `FFmpegStreamer`), gỡ bỏ toàn bộ code giả lập RPG/GameBoy, và bổ sung adapter `ShowdownGame` (`poke-env`) đánh thể thức đơn `gen9randombattle` trên server Pokémon Showdown local.

## Technical Context (Tech Stack)

- **Ngôn ngữ / Runtime**: Python `>=3.11` (hiện chạy Python `3.13.14`, quản lý bằng `uv`), Node.js `v26.5.0` (chạy server Showdown local).
- **Thư viện chính (`pyproject.toml`)**:
  - `poke-env==0.17.0` (websockets, gymnasium, orjson, pettingzoo) — giao tiếp Pokémon Showdown.
  - `pillow>=10.0.0`, `numpy>=1.26.0` — vẽ khung hình game & ghép HUD 1280x720.
  - `requests>=2.31.0` — gọi HTTP tới Colab `/chat` hoặc vLLM.
  - `imageio-ffmpeg>=0.5.1` — pipe video RGB24 + audio PCM sang YouTube RTMP / MP4.
- **Nhóm optional `[colab]`**: `torch`, `transformers`, `accelerate`, `bitsandbytes`, `qwen-vl-utils`, `fastapi`, `uvicorn`, `pydantic` (import lười để máy Windows `--mock` / `--colab-url` không cần cài).
- **Lưu trữ**:
  - `SQLite` + `FTS5` (`saves/knowledge.db`) — kho tri thức dài hạn (`rules`, `rules_fts`).
  - `JSON` (`saves/ai_memory.json`) — trí nhớ phiên (`AgentMemory`).
- **Kiểm thử**: `tests/test_core.py` (unit/integration không cần server ngoài) & `tests/test_showdown_e2e.py` (E2E trên Showdown local cổng `8000`).

## Các Quyết Định Kiến Trúc Quan Trọng (Architecture Decisions)

| Quyết định | Lựa chọn đã chốt | Lý do & Trade-off |
|---|---|---|
| **1. Kiến thức tĩnh vs Tự học RAG** | Dữ liệu tĩnh (khắc hệ, BP, PP, accuracy) tra cứu trực tiếp từ `poke-env` mỗi lượt; KB (`SQLite FTS5`) chỉ lưu bài học chiến thuật (`lesson`) + `fact` và thưởng/phạt theo kết quả trận (`±0.5`). | Tránh AI đoán mò sai bảng khắc hệ; giữ RAG nhỏ gọn, tập trung học đọc bài đối thủ. |
| **2. Tách rời `BaseGame` và `poke_env`** | `src/game.py` giữ interface thuần (`Observation`, `BaseGame`, `DummyBattleGame`); chỉ `src/showdown_game.py` import `poke_env`. | `src/main.py` lazy-import `ShowdownGame`; sau này gắn `DoubleBattle` hoặc capture màn hình Champions chỉ cần thêm class kế thừa `BaseGame`. |
| **3. Đồng bộ bất đồng bộ & Render 30fps** | `ShowdownGame` chạy `poke-env` trên `POKE_LOOP`, cầu nối qua `asyncio.Future` + `threading.Condition`; `get_frame()` cache ảnh theo `_state_version` và dùng `RLock`. | `get_frame()` không bao giờ block mạng; bỏ `game_lock` toàn cục ở `main.py` để stream luôn giữ 30fps mượt. |
| **4. Chuẩn hoá API Colab `/chat`** | Đổi từ `/decide` (gắn chặt schema RPG) sang `POST /chat` nhận OpenAI `messages` chuẩn. | `colab_ai_server.py` trở thành proxy LLM dùng chung cho mọi game, không cần sửa Colab mỗi khi đổi game. |
| **5. Tài liệu & Bản đồ kiến trúc** | Giữ **Spec Kit** (`.specify/` + `specs/`) cho quy hoạch & tiến độ; dùng `scripts/gen_map.py` (Python `ast`, 0 AI) thay cho `Understand-Anything`. | Nhẹ repo, chạy <1 giây, 0 tốn token mỗi lần cập nhật sơ đồ phụ thuộc. |

## Constitution Check

- [x] **I. `BaseGame` tách khỏi `poke_env`**: Đạt — chỉ `src/showdown_game.py` và `tests/test_showdown_e2e.py` import `poke_env`.
- [x] **II. Tách dữ liệu tĩnh & Tự học**: Đạt — `ShowdownGame._format_battle()` tính sẵn `damage_multiplier`; `SelfLearningKnowledgeBase` chỉ lưu `lesson`/`fact`.
- [x] **III. Backend-Agnostic LLM & Safe Fallback**: Đạt — `BaseLLMClient` + fallback về `legal_actions[0]`.
- [x] **IV. Non-Blocking 30fps**: Đạt — `think_worker` chạy thread riêng, `get_frame()` trả cache.
- [x] **V. Spec-Driven Scope Control**: Đạt — đã cài Spec Kit + `constitution.md` + `AGENTS.md`.

## Project Structure (Hiện tại)

```text
ai-live/
├── .specify/                 # Spec Kit templates, scripts (PS), constitution.md
├── .agents/skills/           # 9 skills speckit-* cho Antigravity
├── specs/001-core-showdown-v1/
│   ├── spec.md               # Đặc tả tính năng v1 (Singles)
│   ├── plan.md               # Kế hoạch, tech stack & quyết định kiến trúc
│   └── tasks.md              # Danh sách task đã hoàn thành & việc tiếp theo
├── docs/
│   ├── ARCHITECTURE.md       # Giải thích luồng chạy, AgentMemory & Knowledge Base
│   └── architecture_map.html # Bản đồ tương tác sinh tự động từ scripts/gen_map.py
├── scripts/
│   ├── start_showdown.ps1    # Tự tải & bật server Pokémon Showdown local (:8000)
│   └── gen_map.py            # Quét Python AST sinh docs/architecture_map.html
├── src/
│   ├── main.py               # Vòng lặp 30fps + CLI (--game, --opponent, --mock, --colab-url)
│   ├── config.py             # StreamConfig (env vars)
│   ├── agent.py              # GameAgent & AgentMemory
│   ├── llm.py                # VLLMOpenAIClient, TransformersQwenClient, RemoteColabClient, MockLLMClient
│   ├── knowledge.py          # SelfLearningKnowledgeBase (SQLite FTS5)
│   ├── game.py               # Observation, BaseGame, DummyBattleGame
│   ├── showdown_game.py      # ShowdownGame(BaseGame) + _LLMBridgePlayer
│   ├── renderer.py           # StreamRenderer (1280x720 HUD)
│   ├── preview.py            # LivePreviewServer (MJPEG :8080)
│   └── streamer.py           # FFmpegStreamer (RTMP / MP4)
├── tests/
│   ├── test_core.py          # Unit & integration tests (5/5 pass)
│   └── test_showdown_e2e.py  # E2E test Showdown local (1 trận hoàn chỉnh pass)
├── colab_ai_server.py        # FastAPI /chat + /health cho Google Colab
└── colab_ai_server.ipynb     # Notebook Colab chạy vLLM + Tunnel
```
