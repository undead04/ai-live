"""FFmpeg RTMP & MP4 dry-run streamer using dual-pipe (raw video + PCM audio)."""

import os
import subprocess
from typing import Optional
import numpy as np

from src.config import StreamConfig


class FFmpegStreamer:
    """Streams raw RGB24 frames and s16le stereo audio to YouTube RTMP or local MP4."""

    def __init__(self, config: StreamConfig) -> None:
        self.config = config
        self._proc: Optional[subprocess.Popen] = None
        self._audio_r_fd: Optional[int] = None
        self._audio_w_fd: Optional[int] = None
        self._samples_per_frame = config.audio_sample_rate // config.fps

    def start(self) -> None:
        r_fd, w_fd = os.pipe()
        self._audio_r_fd = r_fd
        self._audio_w_fd = w_fd
        os.set_inheritable(r_fd, True)

        target = self.config.rtmp_url if self.config.mode == "rtmp" else self.config.dry_run_output
        output_flags = (
            ["-f", "flv", target]
            if self.config.mode == "rtmp"
            else ["-movflags", "+faststart", target]
        )

        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel", "warning",
            # Video input from stdin
            "-f", "rawvideo",
            "-vcodec", "rawvideo",
            "-pix_fmt", "rgb24",
            "-s", f"{self.config.width}x{self.config.height}",
            "-r", str(self.config.fps),
            "-i", "pipe:0",
            # Audio input from extra pipe fd
            "-f", "s16le",
            "-acodec", "pcm_s16le",
            "-ar", str(self.config.audio_sample_rate),
            "-ac", "2",
            "-i", f"pipe:{r_fd}",
            # Encoding settings tuned for low-latency live streaming
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-tune", "zerolatency",
            "-pix_fmt", "yuv420p",
            "-b:v", self.config.video_bitrate,
            "-maxrate", self.config.video_bitrate,
            "-bufsize", "5000k",
            "-g", str(self.config.fps * 2),
            "-c:a", "aac",
            "-b:a", self.config.audio_bitrate,
            *output_flags,
        ]

        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            pass_fds=(r_fd,),
        )
        # Parent only writes to w_fd; close r_fd in parent
        os.close(r_fd)
        self._audio_r_fd = None

    def write_frame(self, rgb_bytes: bytes, audio_pcm: Optional[np.ndarray] = None) -> None:
        if not self._proc or not self._proc.stdin or self._audio_w_fd is None:
            raise RuntimeError("FFmpegStreamer has not been started.")

        self._proc.stdin.write(rgb_bytes)

        if audio_pcm is None or audio_pcm.size == 0:
            pcm = np.zeros((self._samples_per_frame, 2), dtype=np.int16)
        else:
            pcm = self._normalize_audio(audio_pcm)

        os.write(self._audio_w_fd, pcm.tobytes())

    def _normalize_audio(self, audio_pcm: np.ndarray) -> np.ndarray:
        arr = np.asarray(audio_pcm)
        if arr.ndim == 1:
            arr = np.stack([arr, arr], axis=-1)
        if arr.dtype != np.int16:
            arr = np.clip(arr, -32768, 32767).astype(np.int16)

        target_len = self._samples_per_frame
        if len(arr) < target_len:
            pad = np.zeros((target_len - len(arr), 2), dtype=np.int16)
            arr = np.vstack([arr, pad])
        elif len(arr) > target_len:
            arr = arr[:target_len]
        return arr

    def stop(self) -> None:
        if self._proc and self._proc.stdin:
            try:
                self._proc.stdin.close()
            except OSError:
                pass
        if self._audio_w_fd is not None:
            try:
                os.close(self._audio_w_fd)
            except OSError:
                pass
            self._audio_w_fd = None
        if self._proc:
            self._proc.wait(timeout=10)
            self._proc = None
