---
description: "Trạng thái triển khai thực tế của ai-live (v1 Core + Showdown Singles) và các bước tiếp theo"
---

# Tasks: Core AI Đấu Pokémon & Showdown Singles (v1)

**Input**: [spec.md](spec.md), [plan.md](plan.md)

---

## Phase 1: Dọn bỏ RPG & Tách Core (`US1`) ✅ Hoàn tất

- [x] T001 Backup dữ liệu cũ (`roms/`, `saves/`) ra ngoài repo và gỡ bỏ `emulator.py`, `navigator.py`, `game_adapter.py`, `vision.py`, `colab_launcher.ipynb`, `test_windows_e2e.py`
- [x] T002 Tách các backend LLM (`VLLMOpenAIClient`, `TransformersQwenClient`, `RemoteColabClient`, `MockLLMClient`, `parse_json_loose`) sang `src/llm.py`
- [x] T003 Viết lại `SelfLearningKnowledgeBase` (`src/knowledge.py`) theo schema `topic` + `kind` (`fact`/`lesson`), khử trùng lặp và `reinforce_recent`
- [x] T004 Viết lại `GameAgent` và `AgentMemory` (`src/agent.py`) độc lập RPG, ép đầu ra khớp `legal_actions` và học từ kết quả trận đấu (`learn_from_result`)
- [x] T005 Tạo `BaseGame` + `DummyBattleGame` (`src/game.py`) và tinh gọn `src/config.py`

## Phase 2: Pipeline Livestream & Colab `/chat` (`US3`) ✅ Hoàn tất

- [x] T006 Tổng quát hoá `src/renderer.py` (bỏ gamepad ảo, thêm card `NƯỚC ĐI GẦN ĐÂY // RECENT ACTIONS`, tiêu đề `AI PLAYS POKÉMON // CHAMPIONS`)
- [x] T007 Viết lại `src/main.py` chạy vòng lặp 30fps với suy nghĩ ở thread nền
- [x] T008 Chuyển `colab_ai_server.py` và `colab_ai_server.ipynb` sang endpoint chung `POST /chat`
- [x] T009 Cập nhật `pyproject.toml`, `requirements.txt`, `uv.lock` (gỡ `pyboy`) và viết `tests/test_core.py` (5/5 test pass + dry-run MP4 pass)

## Phase 3: Tích hợp Pokémon Showdown Singles (`US2`) ✅ Hoàn tất

- [x] T010 Cài `poke-env==0.17.0` và tạo `scripts/start_showdown.ps1` cài/chạy server Showdown local (`c:\UIT\Lab\game\pokemon-showdown`, cổng `8000`)
- [x] T011 Xây dựng `src/showdown_game.py` (`_LLMBridgePlayer` + `ShowdownGame`) hỗ trợ `gen9randombattle`, đối thủ `heuristic|random|maxpower|human`, tra cứu khắc hệ `damage_multiplier` và vẽ khung hình `640x480`
- [x] T012 Thêm `threading.RLock()` cho `DummyBattleGame` (`src/game.py`), bỏ `game_lock` toàn cục ở `src/main.py` và thêm cờ CLI `--game`, `--opponent`, `--format`
- [x] T013 Viết `tests/test_showdown_e2e.py` (pass trọn 1 trận 51 lượt trên Showdown local + dry-run 60s `main.py` xuất MP4 thành công) và commit/push lên `origin/main` (`65548cd`)

## Phase 4: Quy chuẩn Spec Kit & Tài liệu kiến trúc ✅ Hoàn tất

- [x] T014 Cài `specify-cli` (`1.4.6.dev0`) và khởi tạo Spec Kit cho Antigravity (`.specify/`, `.agents/skills/speckit-*`, `.specify/memory/constitution.md`, `AGENTS.md`)
- [x] T015 Viết `scripts/gen_map.py` (quét Python AST, 0 AI) sinh `docs/architecture_map.html` và viết `docs/ARCHITECTURE.md` giải thích cơ chế Memory & Knowledge Base
- [x] T016 Lập bộ hồ sơ baseline `specs/001-core-showdown-v1/` (`spec.md`, `plan.md`, `tasks.md`)

---

## Phase 5: Lộ trình tiếp theo (Chưa làm — tạo spec mới `002-*` khi bắt đầu)

- [ ] T017 Hỗ trợ **Đấu đôi / VGC** (`DoubleBattle` trong `src/showdown_game.py`: chọn 2 hành động mỗi lượt, chọn mục tiêu, tốc độ & Protect/Fake Out) — bắt đầu bằng `/speckit-specify`
- [ ] T018 Thêm **Team Builder** nạp team chuẩn VGC/Champions cho `ShowdownGame`
- [ ] T019 Thử nghiệm với **Colab GPU thật** (`--colab-url`) & tinh chỉnh prompt/KB chiến thuật
- [ ] T020 Adapter cho **Pokémon Champions thật** (capture màn hình + điều khiển thiết bị) sau khi bộ não VGC đã ổn định
