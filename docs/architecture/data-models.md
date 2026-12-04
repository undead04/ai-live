# Data Models & Persistence Schemas

Tài liệu mô tả toàn bộ cấu trúc dữ liệu (dataclasses), hợp đồng giao tiếp giữa các lớp và schema lưu trữ bền vững trong `ai-live`.

---

## 1. Cấu hình trung tâm (`StreamConfig` — `src/config.py`)

| Nhóm | Thuộc tính chính | Mặc định / Biến môi trường |
| :--- | :--- | :--- |
| **Video & Audio** | `width`, `height`, `fps`, `video_bitrate`, `audio_sample_rate`, `audio_bitrate` | `1280`, `720`, `30`, `"2500k"`, `44100`, `"128k"` |
| **Stream Mode** | `mode`, `enable_preview`, `preview_port`, `capture_web_preview`, `dry_run_output`, `subtitle_vi_path`, `youtube_rtmp_base`, `stream_key` | `STREAM_MODE="preview"`, `ENABLE_PREVIEW="1"`, `PREVIEW_PORT="8080"`, `CAPTURE_WEB_PREVIEW="1"`, `DRY_RUN_OUTPUT="output_preview.mp4"`, `SUBTITLE_VI_PATH=""`, `YOUTUBE_STREAM_KEY` |
| **Persistence & RL** | `memory_path`, `knowledge_db_path`, `no_llm`, `use_neural_policy`, `neural_model_path`, `enable_neural_training`, `trace_path`, `auto_save_interval_sec`, `max_history_items` | `AI_MEMORY_PATH="saves/ai_memory.json"`, `AI_KNOWLEDGE_DB_PATH="saves/knowledge.db"`, `NO_LLM="0"`, `USE_NEURAL_POLICY="0"`, `NEURAL_MODEL_PATH="saves/tactical_nn.pt"`, `ENABLE_NEURAL_TRAINING="0"`, `180`, `8` |
| **Game Backend** | `game_backend`, `showdown_format`, `showdown_opponent`, `showdown_server_url`, `showdown_username`, `showdown_password`, `showdown_team_path`, `showdown_turn_timeout_sec`, `showdown_ladder_cooldown_sec`, `showdown_max_battles` | `GAME_BACKEND="dummy"`, `SHOWDOWN_FORMAT="gen9randombattle"`, `SHOWDOWN_OPPONENT="heuristic"`, `ws://localhost:8000/showdown/websocket`, `45.0`, `3.0`, `0` |
| **AI & LLM** | `colab_api_url`, `vllm_api_url`, `vllm_smart_api_url`, `model_id`, `smart_model_id`, `max_vision_pixels`, `use_mock_ai`, `use_local_transformers`, `adaptive_thinking`, `always_thinking`, `think_interval_sec` | `AI_MODEL_ID="Qwen/Qwen3.5-4B"`, `ADAPTIVE_THINKING="1"`, `ALWAYS_THINKING="0"`, `MAX_VISION_PIXELS=92160` (`320*288`), `THINK_INTERVAL_SEC="0.15"` |

---

## 2. Hợp đồng Môi trường Game (`Observation` — `src/game.py`)

Mọi lớp kế thừa `BaseGame` đều trao đổi với `GameAgent` thông qua `Observation`:

```python
@dataclass
class Observation:
    text: str                                 # Mô tả trạng thái trận đấu + LEGAL_ACTIONS + phân tích Pokédex
    legal_actions: List[str]                  # Danh sách lựa chọn hợp lệ (vd: "move:Thunderbolt", "switch:Garchomp")
    frame: Optional[Image.Image] = None       # Khung hình PIL hiện tại (640x480)
    done: bool = False                        # True khi trận đấu kết thúc
    info: Dict[str, Any] = field(default_factory=dict)  # Metadata: topic, scene, won, summary, step...
```

---

## 3. Hợp đồng Agent & LLM (`src/agent.py`, `src/llm.py`, `colab_ai_server.py`)

### `AgentDecision` & `CommentaryResult` (`src/agent.py`)
```python
@dataclass
class AgentDecision:
    thought: str               # Bình luận/giải thích ngắn
    action: str                # Hành động hợp lệ đã khớp với legal_actions
    subgoal: str = ""          # Mục tiêu chiến thuật trước mắt (tùy chọn)
    model: str = ""            # Tên model hoặc nhãn bộ não ('RL-NEURAL', 'RL-FAST', ...)
    used_thinking: bool = False
    raw: str = ""              # Chuỗi JSON thô từ LLM
    used_fallback: bool = False
    retry_count: int = 0
    validation_errors: List[str] = field(default_factory=list)
    reason: str = ""

@dataclass
class CommentaryResult:
    thought: str               # Thoại VTuber tiếng Anh cho Stream 2
    mood: str = "thinking"     # idle | thinking | hype | panic | smug | salty | ko
    model: str = ""
    raw: str = ""
    used_fallback: bool = False
    subtitle_vi: str = ""      # Phụ đề tiếng Việt xuất .srt
```

### Trace JSONL (`AgentTraceLogger` — `src/trace.py`)
Khi bật `--trace <path>` hoặc `AI_TRACE_PATH`, mỗi dòng là một JSON object thuộc 3 loại sự kiện:
- `session_start`: `episode_id`, `game`, `opponent`, `battle_idx`, `ts`.
- `turn`: `episode_id`, `turn_idx`, `obs_chars`, `has_scouting`, `legal_actions`, `legal_count`, `action`, `used_fallback`, `retry_count`, `validation_errors`, `used_thinking`, `think_reason`, `has_team_plan`, `needs_replan`, `replan_reason`, `latency_ms`, `model`, `thought`, `subgoal`, `raw_preview`, `obs_preview`, `ts`.
- `battle_end`: `episode_id`, `won`, `summary`, `turns`, `fallbacks`, `has_scouting`, `log_lines`, `battle_log_tail`, `duration_sec`, `hp_margin`, `ts`.

### `LLMResult` (`src/llm.py`) & `ChatRequest` (`colab_ai_server.py`)
```python
@dataclass
class LLMResult:
    text: str
    model: str = ""
    used_thinking: bool = False
    usage: Dict[str, Any] = field(default_factory=dict)
```
Endpoint `POST /chat` trên Colab Server nhận `ChatRequest`:
- `messages: List[Dict[str, Any]]` (chuẩn OpenAI multimodal: `text` + `image_url`)
- `json_mode: bool = True`
- `enable_thinking: bool = False`
- `max_tokens: int = 256`
- `tier: str = "fast"` (`"fast"` hoặc `"smart"`)

---

## 4. Trí nhớ ngắn hạn (`AgentMemory` — `saves/ai_memory.json`)

`AgentMemory` (`src/agent.py`) tuần tự hóa sang JSON tại `saves/ai_memory.json` (lưu định kỳ mỗi 180s và khi tắt ứng dụng):

```json
{
  "grand_goal": "Thắng càng nhiều trận đấu Pokémon càng tốt, học từ mỗi trận để chơi giỏi hơn.",
  "current_subgoal": "Hạ Gyarados bằng Thunderbolt",
  "team_plan": {
    "win_con": ["scizor"],
    "pivot_support": ["blissey"],
    "sack": ["klefki"],
    "strategy": "Giữ Scizor khỏe quét cuối trận, Klefki đặt bẫy và hy sinh."
  },
  "team_plan_version": 1,
  "session_turns": [
    {"user": "Lượt 1: chọn move:thunderbolt", "assistant": "{\"action\": \"move:thunderbolt\", \"reason\": \"...\"}"}
  ],
  "session_summary": "Tóm tắt các lượt cũ bị đẩy ra (tối đa 900 ký tự)",
  "history": ["tối đa 24 nước đi gần nhất"],
  "step_count": 42,
  "episode_id": "battle-gen9randombattle-1"
}
```

- `team_plan` & `team_plan_version`: Kế hoạch cả trận được chốt ở lượt 1, ghim cứng ở các lượt thường và chỉ cập nhật khi có biến cố (`needs_replan=True`); được reset khi sang trận mới (`start_episode`).
- `session_turns`: Giữ tối đa **16 lượt gần nhất** dạng gọn (`Lượt N: chọn <action>` + `{"action", "reason"}`); lượt cũ hơn nén vào `session_summary` (tối đa 900 ký tự). Được reset sạch khi bắt đầu mỗi trận đấu mới (`start_episode(episode_id)`).
- `current_subgoal`: Giữ lại để tương thích ngược (`ai_memory.json` / fallback hiển thị HUD), **không** nhồi vào prompt LLM.
- `history`: Giữ tối đa **24 mục**, đưa 8 nước gần nhất vào prompt để tránh lặp hành động vô nghĩa.
- `episode_id`: Mã trận đấu (`battle_tag`) của phiên hiện tại, giúp phát hiện trận mới ngay cả khi mở lại app từ `ai_memory.json`.

---

## 5. Lưu trữ thống kê & Checkpoint Deep RL (`saves/knowledge.db`, `saves/tactical_nn.pt`)

### Bảng SQLite `battles` (`BattleStatsStore` — `src/knowledge.py`)

```sql
CREATE TABLE IF NOT EXISTS battles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL,
    won INTEGER NOT NULL,                       -- 1 = thắng, 0 = thua
    summary TEXT NOT NULL,
    step INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
```

### Checkpoint Deep RL (`TacticalNeuralPolicy` — `src/tactical_nn.py`)
Lưu tại `saves/tactical_nn.pt` (PyTorch `torch.save` atomic replace), gồm:
- `model_state_dict`, `best_state_dict`, `window_best_state_dict`, `optimizer_state_dict` (mạng Residual Actor-Critic `hidden_dim = 96` trên `ACTION_FEATURE_DIM = 38` đặc trưng mỗi nước đi, `max_delta = 45.0`).
- Metadata tiến hóa: `generation`, `trained_battles`, `best_generation`, `best_win_rate`, `best_domain`, `window_domain`, `window_best_win_rate`, `window_best_generation`, `last_loss`, `recent_outcomes` (cửa sổ 20 trận cô lập theo domain dùng cho Auto-Rollback khi tụt win-rate quá `rollback_margin = 0.15`).
