"""Central configuration for the AI YouTube Livestreamer."""

from dataclasses import dataclass, field
import os


def _default_gba_core() -> str:
    default = (
        "cores/mgba_libretro.dll"
        if os.name == "nt"
        else "/usr/lib/x86_64-linux-gnu/libretro/mgba_libretro.so"
    )
    return os.getenv("GBA_CORE_PATH", default)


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

    # Paths (override via env vars for Google Drive persistence or local Windows testing)
    rom_path: str = field(default_factory=lambda: os.getenv("GAME_ROM_PATH", "roms/pokemon_emerald.gba"))
    gba_core_path: str = field(default_factory=_default_gba_core)
    save_state_path: str = field(default_factory=lambda: os.getenv("SAVE_STATE_PATH", "saves/latest.state"))
    memory_path: str = field(default_factory=lambda: os.getenv("AI_MEMORY_PATH", "saves/ai_memory.json"))
    knowledge_db_path: str = field(default_factory=lambda: os.getenv("AI_KNOWLEDGE_DB_PATH", "saves/knowledge.db"))
    world_map_path: str = field(default_factory=lambda: os.getenv("WORLD_MAP_PATH", "saves/world_map.json"))
    dry_run_output: str = field(default_factory=lambda: os.getenv("DRY_RUN_OUTPUT", "output_preview.mp4"))

    # AI Agent settings
    colab_api_url: str = field(default_factory=lambda: os.getenv("COLAB_API_URL", ""))
    vllm_api_url: str = field(default_factory=lambda: os.getenv("VLLM_API_URL", ""))
    vllm_smart_api_url: str = field(default_factory=lambda: os.getenv("VLLM_SMART_API_URL", ""))
    model_id: str = field(default_factory=lambda: os.getenv("AI_MODEL_ID", "Qwen/Qwen3-VL-4B-Instruct-FP8"))
    smart_model_id: str = field(default_factory=lambda: os.getenv("AI_SMART_MODEL_ID", "Qwen/Qwen3.5-4B"))
    max_vision_pixels: int = field(default_factory=lambda: int(os.getenv("MAX_VISION_PIXELS", str(320 * 288))))
    game_goal: str = field(
        default_factory=lambda: os.getenv(
            "GAME_GOAL",
            "Khám phá thế giới Pokémon, nhận Pokémon khởi đầu, luyện cấp, "
            "thu thập 8 Huy hiệu Gym và vô địch Liên đoàn Pokémon.",
        )
    )
    use_mock_ai: bool = field(default_factory=lambda: os.getenv("USE_MOCK_AI", "0") == "1")
    think_interval_frames: int = 3   # Settle frames after last button release (~0.1s)
    action_hold_frames: int = 3      # Hold each button for ~0.10s (snappy GB/GBA input)
    action_gap_frames: int = 2       # Gap between button presses (~0.07s)
    anti_stuck_threshold: int = 2    # Trigger override after N blocked turns
    auto_save_interval_sec: int = 180  # Save game + memory every 3 minutes
    max_history_items: int = 8

    # Gentle dynamic turbo for dialog / overworld walking
    enable_turbo: bool = field(default_factory=lambda: os.getenv("ENABLE_TURBO", "1") == "1")
    turbo_ticks_fast: int = field(default_factory=lambda: int(os.getenv("TURBO_TICKS_FAST", "4")))
    turbo_ticks_normal: int = 2

    # Stream mode: "preview" (live web preview only, no FFmpeg/MP4), "rtmp" (YouTube Live), "dry_run" (MP4)
    mode: str = field(default_factory=lambda: os.getenv("STREAM_MODE", "preview"))

    # Live MJPEG preview server (viewable in browser at http://localhost:8080)
    enable_preview: bool = field(default_factory=lambda: os.getenv("ENABLE_PREVIEW", "1") == "1")
    preview_port: int = field(default_factory=lambda: int(os.getenv("PREVIEW_PORT", "8080")))

    @property
    def rtmp_url(self) -> str:
        key = self.stream_key.strip()
        if not key:
            raise ValueError("YOUTUBE_STREAM_KEY is empty. Set it before starting RTMP mode.")
        return f"{self.youtube_rtmp_base}/{key}"
