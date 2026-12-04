"""Thread-safe Vietnamese SRT subtitle exporter for YouTube Live & dry-run recordings."""

from dataclasses import dataclass
import os
import threading
import time
from typing import List, Optional


def format_srt_time(seconds: float) -> str:
    """Format non-negative seconds as SRT timestamp HH:MM:SS,mmm."""
    total_ms = max(0, int(round(float(seconds) * 1000.0)))
    ms = total_ms % 1000
    total_s = total_ms // 1000
    sec = total_s % 60
    total_m = total_s // 60
    minute = total_m % 60
    hour = total_m // 60
    return f"{hour:02d}:{minute:02d}:{sec:02d},{ms:03d}"


@dataclass
class _SubtitleCue:
    start_sec: float
    end_sec: float
    text: str


class SubtitleExporter:
    """Incrementally writes non-overlapping UTF-8 .srt cues synced to session start."""

    def __init__(self, path: str, start_monotonic: Optional[float] = None) -> None:
        self.path = str(path or "").strip()
        self._start_monotonic = time.monotonic() if start_monotonic is None else float(start_monotonic)
        self._lock = threading.Lock()
        self._cues: List[_SubtitleCue] = []
        self._last_text = ""

    @property
    def enabled(self) -> bool:
        return bool(self.path)

    def add_cue(
        self,
        text: str,
        *,
        duration_sec: Optional[float] = None,
        at_sec: Optional[float] = None,
    ) -> None:
        """Append a Vietnamese subtitle cue, clamping any previous cue to avoid overlap."""
        if not self.enabled:
            return
        clean = " ".join(str(text or "").split()).strip()
        if not clean:
            return

        with self._lock:
            if clean == self._last_text and self._cues:
                return
            now_sec = (
                max(0.0, float(at_sec))
                if at_sec is not None
                else max(0.0, time.monotonic() - self._start_monotonic)
            )
            dur = (
                max(0.8, float(duration_sec))
                if duration_sec is not None
                else max(2.2, min(6.5, len(clean) * 0.065 + 1.0))
            )

            if self._cues:
                prev = self._cues[-1]
                if now_sec <= prev.start_sec:
                    now_sec = prev.start_sec + 0.5
                if prev.end_sec > now_sec - 0.05:
                    prev.end_sec = max(prev.start_sec + 0.4, now_sec - 0.05)

            self._cues.append(_SubtitleCue(start_sec=now_sec, end_sec=now_sec + dur, text=clean))
            self._last_text = clean
            self._flush_unlocked()

    def _flush_unlocked(self) -> None:
        if not self.enabled:
            return
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        lines: List[str] = []
        for idx, cue in enumerate(self._cues, start=1):
            lines.append(str(idx))
            lines.append(f"{format_srt_time(cue.start_sec)} --> {format_srt_time(cue.end_sec)}")
            lines.append(cue.text)
            lines.append("")
        tmp_path = f"{self.path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        os.replace(tmp_path, self.path)

    def count(self) -> int:
        with self._lock:
            return len(self._cues)

    def close(self) -> None:
        with self._lock:
            if self._cues:
                self._flush_unlocked()
