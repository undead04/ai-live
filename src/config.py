"""Central configuration for the AI YouTube Livestreamer."""

from dataclasses import dataclass, field
import os
from dotenv import load_dotenv

# Loads variables from .env into the system environment
load_dotenv()

@dataclass
class StreamConfig:
    # Video output settings (YouTube Live 720p30)
    width: int = 1280
    height: int = 720
    fps: int = 30
    video_bitrate: str = "2500k"
    audio_sample_rate: int = 44100
    audio_bitrate: str = "128k"

    # YouTube RTMP endpoint
    youtube_rtmp_base: str = "rtmp://a.rtmp.youtube.com/live2"
    stream_key: str = field(default_factory=lambda: os.getenv("YOUTUBE_STREAM_KEY", ""))

    # Persistence & output paths
    memory_path: str = field(default_factory=lambda: os.getenv("AI_MEMORY_PATH", "saves/ai_memory.json"))
    knowledge_db_path: str = field(default_factory=lambda: os.getenv("AI_KNOWLEDGE_DB_PATH", "saves/knowledge.db"))
    no_llm: bool = field(default_factory=lambda: os.getenv("NO_LLM", "0") == "1")
    use_neural_policy: bool = field(
        default_factory=lambda: os.getenv("USE_NEURAL_POLICY", "0") == "1"
    )
    neural_model_path: str = field(
        default_factory=lambda: os.getenv("NEURAL_MODEL_PATH", "saves/tactical_nn.pt")
    )
    enable_neural_training: bool = field(
        default_factory=lambda: os.getenv("ENABLE_NEURAL_TRAINING", "0") == "1"
    )
    trace_path: str = field(default_factory=lambda: os.getenv("AI_TRACE_PATH", ""))
    subtitle_vi_path: str = field(default_factory=lambda: os.getenv("SUBTITLE_VI_PATH", ""))
    dry_run_output: str = field(default_factory=lambda: os.getenv("DRY_RUN_OUTPUT", "output_preview.mp4"))

    # Game backend settings
    game_backend: str = field(default_factory=lambda: os.getenv("GAME_BACKEND", "dummy"))
    showdown_format: str = field(default_factory=lambda: os.getenv("SHOWDOWN_FORMAT", "gen9randombattle"))
    showdown_opponent: str = field(default_factory=lambda: os.getenv("SHOWDOWN_OPPONENT", "heuristic"))
    showdown_server_url: str = field(
        default_factory=lambda: os.getenv("SHOWDOWN_SERVER_URL", "ws://localhost:8000/showdown/websocket")
    )
    showdown_username: str = field(default_factory=lambda: os.getenv("SHOWDOWN_USERNAME", ""))
    showdown_password: str = field(default_factory=lambda: os.getenv("SHOWDOWN_PASSWORD", ""))
    showdown_team_path: str = field(default_factory=lambda: os.getenv("SHOWDOWN_TEAM_PATH", ""))
    showdown_turn_timeout_sec: float = field(
        default_factory=lambda: float(os.getenv("SHOWDOWN_TURN_TIMEOUT_SEC", "45.0"))
    )
    showdown_ladder_cooldown_sec: float = field(
        default_factory=lambda: float(os.getenv("SHOWDOWN_LADDER_COOLDOWN_SEC", "3.0"))
    )
    showdown_max_battles: int = field(
        default_factory=lambda: int(os.getenv("SHOWDOWN_MAX_BATTLES", "0"))
    )

    # AI Agent & LLM settings
    colab_api_url: str = field(default_factory=lambda: os.getenv("COLAB_API_URL", ""))
    vllm_api_url: str = field(default_factory=lambda: os.getenv("VLLM_API_URL", ""))
    vllm_smart_api_url: str = field(default_factory=lambda: os.getenv("VLLM_SMART_API_URL", ""))
    model_id: str = field(default_factory=lambda: os.getenv("AI_MODEL_ID", "Qwen/Qwen3.5-4B"))
    smart_model_id: str = field(default_factory=lambda: os.getenv("AI_SMART_MODEL_ID", "Qwen/Qwen3.5-4B"))
    max_vision_pixels: int = field(default_factory=lambda: int(os.getenv("MAX_VISION_PIXELS", str(320 * 288))))
    game_goal: str = field(
        default_factory=lambda: os.getenv(
            "GAME_GOAL",
            "Thắng càng nhiều trận đấu Pokémon càng tốt, học từ mỗi trận để chơi giỏi hơn.",
        )
    )
    use_mock_ai: bool = field(default_factory=lambda: os.getenv("USE_MOCK_AI", "0") == "1")
    use_local_transformers: bool = field(
        default_factory=lambda: os.getenv("USE_LOCAL_TRANSFORMERS", "0") == "1"
    )
    adaptive_thinking: bool = field(
        default_factory=lambda: os.getenv("ADAPTIVE_THINKING", "1") == "1"
    )
    always_thinking: bool = field(
        default_factory=lambda: os.getenv("ALWAYS_THINKING", "0") == "1"
    )
    think_interval_sec: float = field(
        default_factory=lambda: float(os.getenv("THINK_INTERVAL_SEC", "0.15"))
    )
    post_battle_delay_sec: float = field(
        default_factory=lambda: float(os.getenv("POST_BATTLE_DELAY_SEC", "4.0"))
    )
    auto_save_interval_sec: int = 180
    max_history_items: int = 8

    # Stream mode: "preview" (live web preview only, no FFmpeg/MP4), "rtmp" (YouTube Live), "dry_run" (MP4)
    mode: str = field(default_factory=lambda: os.getenv("STREAM_MODE", "preview"))

    # Live MJPEG preview server (viewable in browser at http://localhost:8080)
    enable_preview: bool = field(default_factory=lambda: os.getenv("ENABLE_PREVIEW", "1") == "1")
    preview_port: int = field(default_factory=lambda: int(os.getenv("PREVIEW_PORT", "8080")))
    capture_web_preview: bool = field(default_factory=lambda: os.getenv("CAPTURE_WEB_PREVIEW", "1") == "1")

    @property
    def rtmp_url(self) -> str:
        key = self.stream_key.strip()
        if not key:
            raise ValueError("YOUTUBE_STREAM_KEY is empty. Set it before starting RTMP mode.")
        return f"{self.youtube_rtmp_base}/{key}"
