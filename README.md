# AI Live — AI Tự Chơi Pokémon & Livestream 720p30

**AI Live** là hệ thống kết hợp **Bộ tính toán chiến thuật tất định (Python)** + **LLM (`Qwen3.5-9B / 4B`)** để AI tự đấu Pokémon Showdown (hỗ trợ Mega Evolution, Z-Move, Terastallize), tự bình luận tiếng Việt như VTuber và phát trực tiếp 720p30 lên **Web Preview** (`http://localhost:8080`) hoặc **YouTube Live**.

---

## Hệ thống hoạt động như thế nào? (Luồng tổng thể)

Thay vì bắt AI tự đoán sát thương hay học thuộc luật chơi bằng chữ, hệ thống chia thành **2 máy phối hợp với nhau**:

```mermaid
flowchart LR
    subgraph WIN["Máy Windows (Local)"]
        SD["Pokémon Showdown Server<br/>(localhost:8000)"] <-->|"WebSocket"| GAME["ShowdownGame + Tầng 1<br/>(tactical_engine.py + tactical_nn.py)"]
        GAME -->|"Observation gọn<br/>(% HP, OHKO, Top gợi ý, NN)"| AGENT["GameAgent<br/>(agent.py + BattleStatsStore)"]
        AGENT -->|"action hợp lệ"| GAME
        GAME -->|"frame 640x480 / protocol"| RENDER["StreamRenderer / Web Studio<br/>-> Preview (:8080) / YouTube"]
    end

    subgraph COLAB["Google Colab (GPU L4 / T4)"]
        TUNNEL["Cloudflare Tunnel<br/>(https://*.trycloudflare.com)"] --> API["FastAPI Bridge (:8000)"]
        API --> VLLM["vLLM (:8001)<br/>Qwen3.5-9B FP8 / 4B"]
        DRIVE[("Google Drive Cache<br/>ai-live-models")] -.->|"Copy nhanh lần sau"| VLLM
    end

    AGENT <-->|"POST /chat (JSON)"| TUNNEL
```

### Trong 1 lượt đấu diễn ra chuyện gì?
1. **Tầng 1 + Deep RL — Python & PyTorch tính trước (`src/tactical_engine.py`, `src/tactical_nn.py`, `src/pokedex_knowledge.py`)**:
   - Tính ước lượng **`% HP`** gây ra và sát thương nhận vào (`CHẮC CHẮN OHKO`, `2HKO`, `3HKO`), hỗ trợ **`+mega`**, **`+zmove`**, **`+tera`** (gắn nhãn rõ `[TERA: <TYPE>]`), **Trick Room** / **Tailwind**, và xử lý an toàn lượt `Move('recharge')`.
   - Chấm điểm đổi người có tính **sát thương Entry Hazards** (Stealth Rock / Spikes / Toxic Spikes / Sticky Web, tôn trọng Heavy-Duty Boots / Magic Guard) và tốc độ khi vào sân; nới điều kiện đổi khẩn cấp (`switch_urgent`) khi bị khắc hệ nặng hoặc địch vừa counter-switch.
   - **Dự báo 2 lượt (Cách B2)**: Kiểm tra con dự bị đã lộ của địch có thể vào đỡ đòn top 1 để đe doạ ngược không, và tính thắng/thua kèo 2HKO theo tốc độ.
   - **Residual Policy-Value (`TacticalNeuralPolicy`)**: Khi bật `--use-nn`, trích 38 đặc trưng mỗi nước đi để mạng Actor-Critic PyTorch cộng phần bù `[-45, +45]` lên `base_score` cố định của Tầng 1 và xuất giá trị thế cờ `V(s)` (`DL Critic`).
   - **Ẩn luôn các chiêu chắc chắn vô hiệu (0%)** (miễn nhiễm hệ/Ability/Item, `leechseed`/`substitute`/`taunt`/`encore`/`yawn`/status vô tác dụng, bẫy/màn chắn đã bật sẵn...) khỏi `LEGAL_ACTIONS`, xuất `recommended_action` và `fast_path_action` (nước đi rõ ràng không cần hỏi LLM).
   - **Ghi log thất bại thực tế**: Trích các sự kiện `|-fail|`, `|-immune|`, `|-miss|`, `|cant|` cùng hiệu ứng đang dính (`[Leech Seed]`, `[Substitute]`, `[Taunt]`, `[Yawn]`) vào nhật ký và observation.
2. **Tầng 2 — Agent Loop (`team_plan` ghim suốt trận) + Validation & Dual-Stream (`src/agent.py`, `src/knowledge.py`)**:
   - **Lượt 1 & lúc Re-plan**: Python gắn sẵn vai trò 6 Pokémon đội ta đối chiếu team địch (`PHÂN TÍCH VAI TRÒ ĐỘI TA`) để AI chốt **`team_plan`** (`win_con`, `pivot_support`, `sack`, `strategy`).
   - **Các lượt sau**: `team_plan` bị **khóa mặc định**, chỉ mở khóa Re-plan khi có biến cố lớn (Win-Con gãy/dưới 20% HP, địch lộ con khắc chế Win-Con, hoặc vào Endgame).
   - **Smart Router Hybrid & Validation (tối đa 2 lần retry)**: Các lượt `fast_path_action` rõ ràng chạy thẳng trong `< 1 ms`; lượt bước ngoặt (chuyển người, Tera/Z-Move, B2, kèo sát nút, `DL Critic V(s) < -0.35`) gọi LLM qua `GameAgent.decide()`, kiểm tra `action` + `reason` tiếng Việt + `team_plan` (retry tối đa 2 lần rồi mới fallback về `recommended_action`).
   - **Dual-Stream (Stream 1 Quyết định + Stream 2 Bình luận VTuber)**: Song song sau khi đánh, `GameAgent.commentate()` sinh bình luận tiếng Anh + phụ đề tiếng Việt `.srt` + `mood` (`idle`, `thinking`, `hype`, `panic`, `smug`, `salty`, `ko`); kết quả thắng/thua lưu vào `BattleStatsStore` (`saves/knowledge.db`) và cập nhật Deep RL (`--rl-train`).
3. **Luồng hình ảnh & Web Preview đồng bộ (`src/renderer.py`, `src/preview.py`, `src/preview_ui/`)**:
   - Giao diện 16:9 tại `http://localhost:8080`: bên trái (`78%`) nhúng sân đấu Pokémon Showdown full màn hình (đã ẩn `.battle-log`), bên phải (`22%`) là VTuber **Aria** (7 biểu cảm: `idle`, `thinking`, `hype`, `panic`, `smug`, `salty`, `ko`) và bóng thoại highlight từ khóa.
   - Đồng bộ hai chiều `viewer_battle_id`/`viewer_ended`/`viewer_busy` giữa `showdown_stage.html` và backend để không cắt ngang hoạt ảnh trận trước, hiện bảng Kết Thúc đúng lúc và giữ nhịp đọc phụ đề vừa phải.

> Muốn xem chi tiết từng luồng (Turn Lifecycle, Battle & Self-Learning, Colab Cache, DoD Eval), xem thêm tại **[docs/architecture/workflows.md](docs/architecture/workflows.md)**.

---

## 4 Workflow sử dụng chính (Làm theo từng bước)

### Workflow 1: Chạy thử ngay trên máy (Không cần GPU, không cần Showdown)
Dùng để kiểm tra giao diện VTuber Studio và luồng render video:
```powershell
.venv\Scripts\python -m src.main --mock
```
- Mở trình duyệt vào **`http://localhost:8080`** để xem livestream giả lập.
- Nếu muốn test xuất ra file video `.mp4`:
  ```powershell
  $env:STREAM_MODE="dry_run"; $env:ENABLE_PREVIEW="0"; .venv\Scripts\python -m src.main --mock --max-seconds 15
  ```

---

### Workflow 2: Bật AI đấu Pokémon Showdown thật với Google Colab GPU

#### Bước 1 — Bật Server AI trên Google Colab
1. Mở [colab_ai_server.ipynb](colab_ai_server.ipynb) trên Google Colab (khuyên dùng GPU **L4 24GB** để chạy `Qwen/Qwen3.5-9B` FP8; nếu dùng **T4 16GB** notebook tự lùi về `Qwen/Qwen3.5-4B`).
2. Chạy **Cell 1** (cài dependencies nhanh qua `uv` + `hf_transfer` & `git pull`, tự bỏ qua nếu đã cài sẵn).
3. Chạy **Cell 2**:
   - Mặc định dùng **`MODEL_SOURCE = 'hf_fast'`** (tải thẳng từ HuggingFace về SSD `/content/models` với `hf_transfer`, không cần chờ mount/copy Google Drive); hỗ trợ chuyển sang `'drive_copy'` (copy 4 luồng + backup nền) hoặc `'drive_direct'`.
   - Bật sẵn **`TEXT_ONLY_MODE = True`** và **`VLLM_STARTUP_MODE = 'fast'`** (`--enforce-eager`) giúp khởi chạy song song vLLM (`8001`), FastAPI (`8000`) và Cloudflare Tunnel nhanh nhất.
   - Toàn bộ log chi tiết được ghi vào `/content/logs/` (`vllm.log`, `fastapi.log`, `tunnel.log`).
   - Chờ đến khi thấy dòng **`PUBLIC URL: https://xxxx.trycloudflare.com`** rồi copy link đó.

#### Bước 2 — Bật Server Pokémon Showdown local (Terminal 1)
```powershell
powershell -ExecutionPolicy Bypass -File scripts/start_showdown.ps1
```
*(Lần đầu script sẽ tự clone và cài `pokemon-showdown` vào `c:\UIT\Lab\game\pokemon-showdown`, giữ terminal này chạy nền ở cổng `8000`).*

#### Bước 3 — Chạy AI chiến đấu & xem Live (Terminal 2)
```powershell
.venv\Scripts\python -m src.main --game showdown --colab-url https://<link-colab-cua-ban>
```
- Mở **`http://localhost:8080`** để xem AI tự đánh và bình luận trực tiếp.
- Để phát lên **YouTube Live**: đặt `STREAM_MODE=rtmp` và `YOUTUBE_STREAM_KEY=<key>` rồi chạy lệnh trên.

---

### Workflow 3: Tự vào web Showdown thách đấu AI (`--opponent human`)
1. Đảm bảo **Terminal 1** đang chạy `scripts/start_showdown.ps1`.
2. Ở **Terminal 2**, chạy:
   ```powershell
   .venv\Scripts\python -m src.main --game showdown --opponent human --colab-url https://<link-colab-cua-ban>
   ```
   *(Hoặc thêm `--mock` nếu chỉ muốn test thách đấu không cần Colab).*
3. Mở **`http://127.0.0.1:8000`** trên trình duyệt → tìm tên bot được in trong terminal (ví dụ `AILive1234`) và thách đấu thể thức `gen9randombattle`.
   - **Mẹo nếu trình duyệt báo `"Couldn't connect to server!"`**: bấm **`Retry with HTTP`**, hoặc vào Site Settings của tab đó bật **Insecure content = Allow** (vì server Showdown local chạy `ws://` không SSL).

---

### Workflow 4: Chạy Eval đánh giá hàng loạt & Kiểm tra chuẩn DoD
Dùng để đo tỷ lệ thắng, độ trễ, tỷ lệ fallback và vệ sinh Knowledge Base (không cần mở giao diện preview):

1. **Test nhanh 2 trận** (kiểm tra kết nối & DoD trước khi chạy lâu):
   ```powershell
   .venv\Scripts\python scripts\eval_battles.py --game showdown --opponent heuristic --battles 2 --colab-url https://<link-colab> --trace saves\verify_trace.jsonl --verify
   ```
2. **Chạy Eval 20 trận (hỗ trợ đa luồng `-j` / `--concurrency`)**:
   ```powershell
   .venv\Scripts\python scripts\eval_battles.py --game showdown --opponent heuristic --battles 20 -j 3 --colab-url https://<link-colab> --trace saves\eval_20.jsonl --verify
   ```
3. **Các tuỳ chọn chế độ suy nghĩ (dùng được cho cả `src.main` và `eval_battles.py`):**
   - *Mặc định*: **Adaptive Thinking** bằng Structured JSON CoT (~3,6s/lượt TB).
   - `--no-thinking`: Tắt hẳn Thinking, chỉ chạy Fast Mode (~2,5s/lượt).
   - `--thinking`: Ép bật Thinking ở mọi lượt.
4. **Kiểm tra lại file trace bất kỳ lúc nào:**
   ```powershell
   .venv\Scripts\python scripts\verify_agent.py --trace saves\eval_20.jsonl
   ```

---

### Workflow 5: Train Deep RL Self-Play cục bộ & Đấu Rank tự học không cần LLM

Hệ thống hỗ trợ mạng **Residual Policy-Value (PyTorch)** chạy trên 38 đặc trưng trích xuất từ Tầng 1 (`src/tactical_nn.py`), tự học bằng **PPO-Clip + Replay Buffer + tự động Rollback** theo từng môi trường khi tụt Win-Rate, và **không cần GPU Colab / LLM**:

1. **Pha 1 — Pre-train Self-Play trên server Showdown local (`localhost:8000`)**:
   - Đảm bảo Terminal 1 đang chạy `scripts/start_showdown.ps1`.
   - Chạy luyện hỗn hợp (**60% Self-Play** đấu các bản checkpoint trước của chính nó, **30% `heuristic`**, **10% `maxpower`**) với nhiều worker song song:
     ```powershell
     .venv\Scripts\python scripts\train_rl.py --episodes 2000 --mode mixed --workers 4 --eval-every 100
     ```
   - Model tốt nhất được tự động lưu tại `saves/tactical_nn.pt` (trên nền điểm cố định của Tầng 1).
2. **Pha 2 — Mở đấu Rank (Ladder) hoặc đấu Local không cần LLM (`--rl-only`)**:
   - Cờ `--rl-only` tương đương `--no-llm --use-nn --rl-train`: bỏ qua hoàn toàn cuộc gọi LLM, dùng trực tiếp Tầng 1 + Neural Policy (`< 5 ms/lượt`), vừa đánh vừa cập nhật online sau mỗi trận kèm Rollback bảo vệ:
     ```powershell
     # Đấu với bot local (tự đánh & tự học, xem trực tiếp tại http://localhost:8080)
     .venv\Scripts\python -m src.main --game showdown --opponent heuristic --rl-only

     # Đấu Rank trên Showdown chính thức không cần Colab/LLM (cần SHOWDOWN_USERNAME & SHOWDOWN_PASSWORD trong .env)
     .venv\Scripts\python -m src.main --game showdown --opponent ladder --server official --rl-only
     ```
   - Khi muốn **vừa nhanh vừa thông minh vượt 1200+ Elo (Chế độ Smart Router Hybrid + Livestream)**, bỏ `--no-llm` và giữ `--use-nn --rl-train` kèm `--colab-url`:
     ```powershell
     .venv\Scripts\python -m src.main --game showdown --opponent ladder --server official --use-nn --rl-train --colab-url https://<link-colab>
     ```
     - **70% lượt `move:` rõ ràng** (hơn phương án `#2` và `switch:` tốt nhất `>= 20` điểm, không gặp Wall/Setup): Tầng 1 + Neural RL tự chốt trong **~1 ms** (`RL-FAST`, không tốn lượt LLM).
     - **Các lượt bước ngoặt** (Lượt 1 lập `team_plan`, mọi pha `switch:` chiến thuật, gặp Wall hồi máu / địch Setup, Tera/Z-Move, kèo sát nút hoặc khi DL Critic báo thế cờ xấu `V(s) < -0.35`): Tự đẩy sang **LLM** quyết định và **DL học ngược lại** từ các nước đi của LLM sau trận.

---

## Cấu trúc mã nguồn theo nhóm chức năng

| Nhóm | File chính | Vai trò |
| :--- | :--- | :--- |
| **Game & Tầng 1 chiến thuật** | [src/game.py](src/game.py), [src/showdown_game.py](src/showdown_game.py), [src/pokedex_knowledge.py](src/pokedex_knowledge.py), [src/battle_scouting.py](src/battle_scouting.py), [src/tactical_engine.py](src/tactical_engine.py) | Giao tiếp Showdown, trinh sát địch, tính `% HP`, trích xuất 38 đặc trưng/nước đi, chống lặp stall/pivot, hỗ trợ Mega/Z-Move/Tera |
| **Deep RL Policy-Value** | [src/tactical_nn.py](src/tactical_nn.py) | Mạng Residual Actor-Critic PyTorch (`hidden_dim=96`) trên 38 đặc trưng Tầng 1 (PPO-Clip, Replay Buffer, Auto-Rollback theo domain, lazy-import `torch`) |
| **AI Brain & Memory** | [src/agent.py](src/agent.py), [src/persona.py](src/persona.py), [src/knowledge.py](src/knowledge.py), [src/llm.py](src/llm.py), [src/trace.py](src/trace.py) | Lắp prompt Dual-Stream (Decision + VTuber Commentary), gọi LLM (hoặc bỏ qua khi `--no-llm`), ép chọn hành động hợp lệ, lưu thống kê trận SQLite (`BattleStatsStore`) & JSONL trace |
| **Livestream & Preview** | [src/main.py](src/main.py), [src/renderer.py](src/renderer.py), [src/preview.py](src/preview.py), [src/web_capture.py](src/web_capture.py), [src/subtitles.py](src/subtitles.py), [src/streamer.py](src/streamer.py), [src/config.py](src/config.py) | Vòng lặp 30fps, vẽ HUD VTuber, Web Preview `:8080`, chụp CDP trình duyệt, xuất phụ đề `.srt`, đẩy FFmpeg RTMP |
| **Colab GPU Server** | [colab_ai_server.py](colab_ai_server.py), [colab_ai_server.ipynb](colab_ai_server.ipynb) | FastAPI `/chat` + vLLM (`Qwen3.5-9B` FP8 / `4B`) + Google Drive cache + Tunnel |
| **Scripts & Kiểm thử** | [scripts/start_showdown.ps1](scripts/start_showdown.ps1), [scripts/train_rl.py](scripts/train_rl.py), [scripts/eval_battles.py](scripts/eval_battles.py), [scripts/verify_agent.py](scripts/verify_agent.py), [tests/](tests/) | Bật Showdown, train Self-Play RL, chạy Eval/DoD, unit/E2E tests |

---

## Tài liệu kiến trúc & Quy trình phát triển
- **Giải thích luồng chạy chi tiết (Workflows)**: [docs/architecture/workflows.md](docs/architecture/workflows.md)
- **Tài liệu kiến trúc hệ thống**: [docs/architecture/README.md](docs/architecture/README.md) & bản đồ phụ thuộc tương tác [docs/architecture_map.html](docs/architecture_map.html)
- **Tiêu chuẩn DoD cho AI Agent**: [docs/architecture/dod-ai-agent.md](docs/architecture/dod-ai-agent.md)
- **Quy trình Spec Kit cho tính năng mới**: [AGENTS.md](AGENTS.md) & [.specify/memory/constitution.md](.specify/memory/constitution.md) (`speckit-specify` → `speckit-plan` → `speckit-tasks` → `speckit-implement`).
