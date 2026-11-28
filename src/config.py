"""Central configuration for the AI YouTube Livestreamer."""

from dataclasses import dataclass
import os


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
    stream_key: str = os.getenv("YOUTUBE_STREAM_KEY", "")

    # Paths (override via env vars for Google Drive persistence on Colab)
    rom_path: str = os.getenv("GAME_ROM_PATH", "roms/pokemon_emerald.gba")
    gba_core_path: str = os.getenv(
        "GBA_CORE_PATH", "/usr/lib/x86_64-linux-gnu/libretro/mgba_libretro.so"
    )
    save_state_path: str = os.getenv("SAVE_STATE_PATH", "saves/latest.state")
    memory_path: str = os.getenv("AI_MEMORY_PATH", "saves/ai_memory.json")
    dry_run_output: str = os.getenv("DRY_RUN_OUTPUT", "output_preview.mp4")

    # AI Agent settings
    model_id: str = os.getenv("AI_MODEL_ID", "Qwen/Qwen2.5-VL-7B-Instruct")
    use_mock_ai: bool = os.getenv("USE_MOCK_AI", "0") == "1"
    think_interval_frames: int = 90  # ~3 seconds at 30fps between AI decisions
    action_hold_frames: int = 8      # Hold each GameBoy button for ~0.26s
    action_gap_frames: int = 6       # Gap between button presses
    anti_stuck_threshold: int = 3    # Trigger warning after N identical screenshots
    auto_save_interval_sec: int = 180  # Save game + memory every 3 minutes
    max_history_items: int = 8

    # Stream mode: "rtmp" for YouTube Live, "dry_run" for local MP4 test
    mode: str = os.getenv("STREAM_MODE", "dry_run")

    # Live MJPEG preview server (viewable in Colab iframe / browser)
    enable_preview: bool = os.getenv("ENABLE_PREVIEW", "1") == "1"
    preview_port: int = int(os.getenv("PREVIEW_PORT", "8080"))

    @property
    def rtmp_url(self) -> str:
        key = self.stream_key.strip()
        if not key:
            raise ValueError("YOUTUBE_STREAM_KEY is empty. Set it before starting RTMP mode.")
        return f"{self.youtube_rtmp_base}/{key}"
