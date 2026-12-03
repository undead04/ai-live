# Data Models & Persistence Schemas

Tài liệu mô tả toàn bộ cấu trúc dữ liệu (dataclasses), hợp đồng giao tiếp giữa các lớp và schema lưu trữ bền vững trong `ai-live`.

---

## 1. Cấu hình trung tâm (`StreamConfig` — `src/config.py`)

| Nhóm | Thuộc tính chính | Mặc định / Biến môi trường |
| :--- | :--- | :--- |
| **Video & Audio** | `width`, `height`, `fps`, `video_bitrate`, `audio_sample_rate`, `audio_bitrate` | `1280`, `720`, `30`, `"2500k"`, `44100`, `"128k"` |
| **Stream Mode** | `mode`, `enable_preview`, `preview_port`, `dry_run_output`, `youtube_rtmp_base`, `stream_key` | `STREAM_MODE="preview"`, `ENABLE_PREVIEW="1"`, `PREVIEW_PORT="8080"`, `DRY_RUN_OUTPUT="output_preview.mp4"`, `YOUTUBE_STREAM_KEY` |
| **Persistence** | `memory_path`, `knowledge_db_path`, `auto_save_interval_sec`, `max_history_items` | `AI_MEMORY_PATH="saves/ai_memory.json"`, `AI_KNOWLEDGE_DB_PATH="saves/knowledge.db"`, `180`, `8` |
| **Game Backend** | `game_backend`, `showdown_format`, `showdown_opponent`, `showdown_server_url`, `showdown_username` | `GAME_BACKEND="dummy"`, `SHOWDOWN_FORMAT="gen9randombattle"`, `SHOWDOWN_OPPONENT="heuristic"`, `ws://localhost:8000/showdown/websocket` |
| **AI & LLM** | `colab_api_url`, `vllm_api_url`, `vllm_smart_api_url`, `model_id`, `smart_model_id`, `max_vision_pixels`, `use_mock_ai`, `use_local_transformers`, `adaptive_thinking`, `always_thinking`, `native_thinking`, `think_interval_sec` | `AI_MODEL_ID="Qwen/Qwen3.5-4B"` (Colab mặc định `9B` FP8), `ADAPTIVE_THINKING="1"`, `ALWAYS_THINKING="0"`, `NATIVE_THINKING="0"`, `MAX_VISION_PIXELS=92160` (`320*288`), `THINK_INTERVAL_SEC="1.5"` |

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

### `AgentDecision` (`src/agent.py`)
```python
@dataclass
class AgentDecision:
    thought: str               # Bình luận tiếng Việt hiển thị trên HUD (<= 20 từ)
    action: str                # Hành động hợp lệ đã khớp với legal_actions
    lesson: str = ""           # Bài học chiến thuật mới (nếu có)
    subgoal: str = ""          # Mục tiêu chiến thuật trước mắt (<= 10 từ)
    model: str = ""            # Tên model đã xử lý
    used_thinking: bool = False
    raw: str = ""              # Chuỗi JSON thô từ LLM
    used_fallback: bool = False
    retrieved_rules: List[str] = field(default_factory=list)
```

### Trace JSONL (`AgentTraceLogger` — `src/trace.py`)
Khi bật `--trace <path>` hoặc `AI_TRACE_PATH`, mỗi dòng là một JSON object thuộc 3 loại sự kiện:
- `session_start`: `episode_id`, `game`, `opponent`, `battle_idx`, `ts`.
- `turn`: `episode_id`, `turn_idx`, `obs_chars`, `has_scouting`, `legal_actions`, `legal_count`, `action`, `used_fallback`, `used_thinking`, `think_reason`, `has_team_plan`, `needs_replan`, `replan_reason`, `retrieved_rules`, `latency_ms`, `model`, `thought`, `subgoal`, `lesson`, `raw_preview`, `obs_preview`, `ts`.
- `battle_end`: `episode_id`, `won`, `summary`, `turns`, `fallbacks`, `has_scouting`, `log_lines`, `battle_log_tail`, `reflection_lessons`, `rules_lessons`, `pending_lessons`, `duration_sec`, `ts`.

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
    {"user": "Lượt 1: chọn move:thunderbolt", "assistant": "{\"action\": \"move:thunderbolt\", \"thought\": \"...\"}"}
  ],
  "session_summary": "Tóm tắt các lượt cũ bị đẩy ra (tối đa 600 ký tự)",
  "lessons": ["5 bài học gần nhất"],
  "history": ["tối đa 16 nước đi gần nhất"],
  "step_count": 42,
  "episode_id": "battle-gen9randombattle-1"
}
```

- `team_plan` & `team_plan_version`: Kế hoạch cả trận (Cách A) được chốt ở lượt 1, ghim cứng ở các lượt thường và chỉ cập nhật khi có biến cố (`needs_replan=True`); được reset khi sang trận mới (`start_episode`).
- `session_turns`: Giữ tối đa **10 lượt gần nhất** dạng gọn (`Lượt N: chọn <action>` + `{"action", "thought"}`), đưa **2 lượt gần nhất** vào prompt để giữ mạch bình luận VTuber mà không lặp observation; lượt cũ hơn nén vào `session_summary` (tối đa 600 ký tự). Được reset sạch khi bắt đầu mỗi trận đấu mới (`start_episode(episode_id)`).
- `current_subgoal`: Giữ lại để tương thích ngược (`ai_memory.json` / fallback hiển thị HUD), **không** nhồi vào prompt LLM.
- `history`: Giữ tối đa **16 mục**, đưa 4 nước gần nhất vào prompt để tránh lặp hành động vô nghĩa.
- `lessons`: Giữ tối đa **5 bài học gần nhất** để hiển thị nhanh và truyền ngữ cảnh.
- `episode_id`: Mã trận đấu (`battle_tag`) của phiên hiện tại, giúp phát hiện trận mới ngay cả khi mở lại app từ `ai_memory.json`.

---

## 5. Kho tri thức dài hạn SQLite FTS5 (`saves/knowledge.db` — `src/knowledge.py`)

### Schema bảng & Virtual Table

```sql
CREATE TABLE IF NOT EXISTS rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'lesson',        -- 'lesson' | 'fact'
    situation TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL DEFAULT 'lesson',     -- 'lesson' | 'reflection' | 'fact'
    content TEXT NOT NULL,
    tag TEXT NOT NULL DEFAULT 'general',        -- 'team_plan' | 'hazard' | 'setup' | 'choice' | 'stall' | 'endgame' | 'general'
    score REAL NOT NULL DEFAULT 1.0,
    uses INTEGER NOT NULL DEFAULT 1,
    step INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL,
    UNIQUE(topic, content)
);

CREATE VIRTUAL TABLE IF NOT EXISTS rules_fts USING fts5(
    topic,
    situation,
    content,
    content='rules',
    content_rowid='id'
);
-- Đồng bộ tự động qua 3 trigger: rules_ai (INSERT), rules_ad (DELETE), rules_au (UPDATE)

CREATE TABLE IF NOT EXISTS battles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL,
    won INTEGER NOT NULL,                       -- 1 = thắng, 0 = thua
    summary TEXT NOT NULL,
    step INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS pending_lessons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL,
    situation TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    tag TEXT NOT NULL DEFAULT 'general',
    losses INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(topic, content)
);

CREATE TABLE IF NOT EXISTS team_profiles (
    archetype TEXT PRIMARY KEY,                 -- 'setup_offense' | 'hazard_stall' | 'choice_pivot' | 'balanced'
    battles INTEGER NOT NULL DEFAULT 0,
    wins INTEGER NOT NULL DEFAULT 0,
    opp_turns INTEGER NOT NULL DEFAULT 0,
    opp_switches INTEGER NOT NULL DEFAULT 0,
    opp_tactical_moves INTEGER NOT NULL DEFAULT 0,
    tera_uses INTEGER NOT NULL DEFAULT 0,
    tera_turn_sum INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
```

### Quy tắc điểm số & Chống nhiễm độc dữ liệu (Anti-Poisoning)
1. **Điểm khởi tạo**: `fact` = `5.0`; `reflection` = `2.0`; `lesson` = `1.5`.
2. **Chống trùng lặp (`_is_similar`)**: So sánh Jaccard trên tập token (`len >= 2`) trong cùng `topic`. Nếu trùng hoặc tương đồng (`>= 0.65`), hệ thống chỉ tăng `uses` thêm `1` và cập nhật `step`/`updated_at` — **không tăng `score`**.
3. **Phân loại theo nhãn (`tag`) & Lọc tên loài (`_contains_pokemon_species`)**: Mỗi bài học được gắn `tag` (`team_plan`, `hazard`, `setup`, `choice`, `stall`, `endgame`, `general`) để `retrieve_with_ids()` ưu tiên đúng tình huống. Mọi bài học nhắc bảng khắc hệ (`_is_type_chart_claim`), chữ rác/CJK (`_is_garbage_lesson`), hoặc nhắc tên loài Pokémon cụ thể (`_contains_pokemon_species`) đều bị chặn.
4. **Plan-Outcome Reflection & Cách ly `pending_lessons`**: Kết thúc trận, `_reflect_on_battle_tagged()` đọc `team_plan_history` + `battle_log` rút tối đa 2 bài học gắn `tag`:
   - **Thắng**: ghi vào `rules` (`score=2.0`); nếu trùng bài học đang chờ trong `pending_lessons`, gọi `promote_if_pending()` để xóa dòng chờ và cộng bonus `+0.5` (`2.5`).
   - **Thua**: lưu vào bảng riêng `pending_lessons` (giới hạn 200 dòng/topic), **không** chèn vào `rules` và **không** được `retrieve()` truy xuất cho tới khi một trận thắng sau đó xác nhận.
5. **Thưởng / Phạt & `team_profiles`**: Thưởng/phạt `±0.5` cho các `rule_id` (`kind='lesson'`) đã dùng trong trận (tự xóa nếu `score <= 0.1`); đồng thời cập nhật thống kê hành vi đối thủ vào `team_profiles` theo `archetype`.
