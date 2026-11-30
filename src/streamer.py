"""Cross-platform FFmpeg RTMP & MP4 streamer using stdin (video) + async TCP (audio)."""

import queue
import shutil
import socket
import subprocess
import threading
from typing import Optional
import numpy as np

from src.config import StreamConfig


def _find_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError as exc:
        raise FileNotFoundError(
            "ffmpeg not found in PATH and imageio-ffmpeg is not installed. "
            "Run `uv sync` or install FFmpeg."
        ) from exc


class FFmpegStreamer:
    """Streams raw RGB24 frames and s16le stereo audio to YouTube RTMP or local MP4."""

    def __init__(self, config: StreamConfig) -> None:
        self.config = config
        self._proc: Optional[subprocess.Popen] = None
        self._audio_srv: Optional[socket.socket] = None
        self._audio_conn: Optional[socket.socket] = None
        self._audio_queue: queue.Queue[Optional[bytes]] = queue.Queue(maxsize=60)
        self._audio_thread: Optional[threading.Thread] = None
        self._samples_per_frame = config.audio_sample_rate // config.fps

    def start(self) -> None:
        ffmpeg_exe = _find_ffmpeg()

        # Local TCP socket for audio works identically on Windows & Linux without pass_fds
        self._audio_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._audio_srv.bind(("127.0.0.1", 0))
        self._audio_srv.listen(1)
        audio_port = self._audio_srv.getsockname()[1]

        def audio_worker() -> None:
            try:
                if self._audio_srv is None:
                    return
                conn, _ = self._audio_srv.accept()
                self._audio_conn = conn
                while True:
                    chunk = self._audio_queue.get()
                    if chunk is None:
                        break
                    conn.sendall(chunk)
            except OSError:
                pass
            finally:
                if self._audio_conn is not None:
                    try:
                        self._audio_conn.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
                    try:
                        self._audio_conn.close()
                    except OSError:
                        pass
                    self._audio_conn = None

        self._audio_thread = threading.Thread(target=audio_worker, daemon=True)
        self._audio_thread.start()

        target = self.config.rtmp_url if self.config.mode == "rtmp" else self.config.dry_run_output
        output_flags = (
            ["-f", "flv", target]
            if self.config.mode == "rtmp"
            else ["-movflags", "+faststart", target]
        )

        cmd = [
            ffmpeg_exe,
            "-y",
            "-loglevel", "warning",
            # Video input from stdin (no probing needed for rawvideo)
            "-probesize", "32",
            "-analyzeduration", "0",
            "-f", "rawvideo",
            "-vcodec", "rawvideo",
            "-pix_fmt", "rgb24",
            "-s", f"{self.config.width}x{self.config.height}",
            "-r", str(self.config.fps),
            "-i", "pipe:0",
            # Audio input from local TCP socket (no probing needed for raw PCM)
            "-probesize", "32",
            "-analyzeduration", "0",
            "-f", "s16le",
            "-acodec", "pcm_s16le",
            "-ar", str(self.config.audio_sample_rate),
            "-ac", "2",
            "-i", f"tcp://127.0.0.1:{audio_port}",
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

        self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def write_frame(self, rgb_bytes: bytes, audio_pcm: Optional[np.ndarray] = None) -> None:
        if not self._proc or not self._proc.stdin:
            raise RuntimeError("FFmpegStreamer has not been started.")

        if audio_pcm is None or audio_pcm.size == 0:
            pcm = np.zeros((self._samples_per_frame, 2), dtype=np.int16)
        else:
            pcm = self._normalize_audio(audio_pcm)

        # Enqueue audio before blocking on stdin.write so FFmpeg never stalls waiting on TCP
        try:
            self._audio_queue.put_nowait(pcm.tobytes())
        except queue.Full:
            pass

        self._proc.stdin.write(rgb_bytes)

    def _normalize_audio(self, audio_pcm: np.ndarray) -> np.ndarray:
        arr = np.asarray(audio_pcm)
        if arr.ndim == 1:
            arr = np.stack([arr, arr], axis=-1)
        if arr.dtype == np.int8:
            arr = arr.astype(np.int16) * 256
        elif arr.dtype != np.int16:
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
        try:
            self._audio_queue.put(None, timeout=1)
        except queue.Full:
            pass
        if self._audio_thread is not None:
            self._audio_thread.join(timeout=3)
        if self._audio_srv is not None:
            try:
                self._audio_srv.close()
            except OSError:
                pass
            self._audio_srv = None
        if self._proc:
            try:
                self._proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()
            self._proc = None
