"""Web Broadcast Studio (HTML/CSS/JS + MJPEG + JSON state) & legacy MJPEG live preview server."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import re
import threading
import time
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse
from PIL import Image

from src.persona import DEFAULT_PERSONA

_UI_DIR = Path(__file__).resolve().parent / "preview_ui"
_VTUBER_DIR = Path(__file__).resolve().parent.parent / "assets" / "vtuber"

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".png": "image/png",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}

_LOW_HP_RE = re.compile(r"\bHP\s+(?:[0-9]|[12][0-9])%")
_WORD_SALTY_RE = re.compile(r"\b(?:nháp|lag|cay|rng|dỗi|xui)\b", re.IGNORECASE)
_WORD_SMUG_RE = re.compile(r"\bnon\b", re.IGNORECASE)
_WORD_HYPE_RE = re.compile(r"\bez\b", re.IGNORECASE)
_WORD_PANIC_RE = re.compile(r"\b(?:ối|cứu)\b", re.IGNORECASE)

ALL_VTUBER_MOODS = ("idle", "thinking", "hype", "panic", "smug", "salty", "ko")
MOOD_FALLBACK_MAP: Dict[str, str] = {
    "smug": "hype",
    "salty": "panic",
    "ko": "panic",
    "thinking": "idle",
    "hype": "idle",
    "panic": "idle",
}


def resolve_mood_fallback(mood: str, available_moods: set[str] | list[str] | tuple[str, ...]) -> str:
    """Resolve a target VTuber mood to the closest available sprite mood without hitting SVG unnecessarily."""
    avail = {str(m).strip().lower() for m in available_moods}
    cur = (mood or "idle").strip().lower()
    seen: set[str] = set()
    while cur and cur not in avail and cur not in seen:
        seen.add(cur)
        cur = MOOD_FALLBACK_MAP.get(cur, "idle")
    return cur if cur in avail else "idle"


def infer_vtuber_mood(
    status: str,
    obs_text: str = "",
    thought: str = "",
    last_won: Optional[bool] = None,
) -> str:
    """Infer PNGTuber expression ('idle', 'thinking', 'hype', 'panic', 'smug', 'salty', 'ko')."""
    st = (status or "").strip().upper()
    if st in ("THINKING", "DEEP-THINK"):
        return "thinking"

    combined = f"{obs_text}\n{thought}".lower()

    if any(
        kw in combined
        for kw in (
            "404",
            "bay màu",
            "sập nguồn",
            "quá nhiệt",
            "bị hạ gục",
            "đứng hình",
            "tắt điện",
            "ngất rồi",
            "rụng luôn",
            "rụng rồi",
            "gãy cánh",
            "mất chủ lực",
            "hết cứu",
            "trắng màn hình",
        )
    ):
        return "ko"

    if (
        _WORD_SALTY_RE.search(combined)
        or any(
            kw in combined
            for kw in (
                "chơi hèn",
                "lỗi game",
                "đen thế",
                "đen quá",
                "không phục",
                "hụt rồi",
                "hụt mất",
                "trượt rồi",
                "vận xui",
                "khó chịu thật",
                "phục thù",
                "đỏ thế",
                "hên thế",
            )
        )
    ):
        return "salty"

    if last_won is False:
        return "panic"
    if (
        _LOW_HP_RE.search(obs_text or "")
        or _WORD_PANIC_RE.search(combined)
        or any(
            kw in combined
            for kw in (
                "yếu x4",
                "nguy hiểm",
                "toang",
                "chạy lẹ",
                "căng quá",
                "căng thật",
                "lỗi server",
                "rút gấp",
                "rút về",
                "rút lẹ",
                "thót tim",
                "hú hồn",
                "suýt chết",
                "khó thở",
                "kèo xấu",
                "không ổn",
                "nguy rồi",
                "đau quá",
            )
        )
    ):
        return "panic"

    if (
        _WORD_SMUG_RE.search(combined)
        or any(
            kw in combined
            for kw in (
                "9000 iq",
                "bổn ai",
                "non lắm",
                "quá non",
                "chấp",
                "dễ ợt",
                "bắt bài",
                "miễn nhiễm",
                "đọc vị",
                "đoán trước",
                "nằm trong tính toán",
                "vô tác dụng",
                "không xi nhê",
                "gãi ngứa",
                "quá dễ",
                "thiên tài",
                "biết ngay",
                "nhìn thấu",
                "lừa được",
                "dính bẫy",
            )
        )
    ):
        return "smug"

    if (
        last_won is True
        or _WORD_HYPE_RE.search(combined)
        or any(
            kw in combined
            for kw in (
                "x4",
                "x2",
                "+tera",
                "ohko",
                "một hit",
                "1 hit",
                "dứt điểm",
                "chiến thắng",
                "quá đẹp",
                "chốt đơn",
                "quẩy",
                "chuẩn bài",
                "outplay",
                "cực cháy",
                "cháy quá",
                "quá nét",
                "đẹp mắt",
                "ngon luôn",
                "ngon lành",
                "bùng nổ",
                "đỉnh quá",
                "thắng rồi",
                "hạ gục",
                "tuyệt vời",
                "quá đã",
                "lật kèo",
                "quét sạch",
                "sweep",
            )
        )
    ):
        return "hype"

    return "idle"


_LEGACY_HTML_PAGE = """<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>AI LIVE // NEURAL GAMING ARENA (LEGACY)</title>
  <style>
    :root {
      --bg: #05070e;
      --panel: rgba(14, 21, 37, 0.86);
      --border: rgba(56, 189, 248, 0.32);
      --cyan: #38bdf8;
      --purple: #c084fc;
      --green: #34d399;
      --red: #ef4444;
      --text: #f1f5f9;
      --muted: #94a3b8;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      min-height: 100vh;
      background-color: var(--bg);
      color: var(--text);
      font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: space-between;
      padding: 14px 20px;
      overflow: hidden;
    }
    .topbar {
      width: 100%; max-width: 1320px;
      display: flex; align-items: center; justify-content: space-between; gap: 12px;
      padding: 10px 18px; background: var(--panel); border: 1px solid var(--border); border-radius: 12px;
    }
    .brand { display: flex; align-items: center; gap: 12px; font-weight: 800; font-size: 15px; }
    .live-pill {
      display: inline-flex; align-items: center; gap: 7px; padding: 4px 10px; border-radius: 6px;
      background: rgba(239, 68, 68, 0.2); border: 1px solid rgba(239, 68, 68, 0.7);
      color: #fecaca; font-size: 12px; font-weight: 800;
    }
    .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--red); }
    .brand-accent { color: var(--cyan); }
    .controls { display: flex; align-items: center; gap: 10px; }
    .stat-chip {
      padding: 5px 11px; border-radius: 7px; background: rgba(15, 23, 42, 0.85);
      border: 1px solid rgba(148, 163, 184, 0.25); font-size: 12px; font-weight: 700; color: var(--green);
    }
    button, a.btn {
      cursor: pointer; padding: 6px 13px; border-radius: 7px; border: 1px solid rgba(56, 189, 248, 0.45);
      background: rgba(56, 189, 248, 0.16); color: var(--text); font-size: 12px; font-weight: 700; text-decoration: none;
    }
    .stage-wrap { flex: 1; width: 100%; max-width: 1320px; display: flex; align-items: center; justify-content: center; padding: 12px 0; min-height: 0; }
    .stream-frame { padding: 4px; border-radius: 16px; background: linear-gradient(135deg, rgba(56, 189, 248, 0.7), rgba(168, 85, 247, 0.7)); }
    .stream-frame img { display: block; max-width: 100%; max-height: calc(100vh - 130px); border-radius: 12px; background: #070a12; }
    .footer { width: 100%; max-width: 1320px; display: flex; justify-content: space-between; font-size: 12px; color: var(--muted); }
    body.theater .topbar, body.theater .footer { display: none; }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="brand">
      <span class="live-pill"><span class="dot"></span>LIVE</span>
      <span>AI LIVE <span class="brand-accent">// LEGACY MJPEG</span></span>
    </div>
    <div class="controls">
      <span class="stat-chip" id="uptime">00:00:00</span>
      <a class="btn" href="/">★ VTUBER STUDIO</a>
      <button onclick="reloadStream()">↻ RECONNECT</button>
      <button onclick="document.body.classList.toggle('theater')">▣ THEATER (T)</button>
    </div>
  </header>
  <main class="stage-wrap">
    <div class="stream-frame"><img id="feed" src="/stream.mjpg" alt="AI Live Gaming Stream" onerror="setTimeout(reloadStream, 1500)" /></div>
  </main>
  <footer class="footer">
    <span>Phím tắt: <b>T</b> Chế độ rạp chiếu • <b>R</b> Tải lại luồng</span>
    <span>720p MJPEG • Legacy Render Mode</span>
  </footer>
  <script>
    const startTs = Date.now();
    setInterval(() => {
      const s = Math.floor((Date.now() - startTs) / 1000);
      document.getElementById("uptime").textContent = [Math.floor(s/3600), Math.floor((s%3600)/60), s%60].map(n => String(n).padStart(2, "0")).join(":");
    }, 1000);
    function reloadStream() { document.getElementById("feed").src = "/stream.mjpg?t=" + Date.now(); }
    document.addEventListener("keydown", (e) => {
      if (e.key === "t" || e.key === "T") document.body.classList.toggle("theater");
      if (e.key === "r" || e.key === "R") reloadStream();
    });
  </script>
</body>
</html>
""".encode("utf-8")


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


class LivePreviewServer:
    """Serves Web Broadcast HUD, raw game MJPEG, composed MJPEG, VTuber assets, and JSON state."""

    def __init__(self, width: int, height: int, port: int = 8080) -> None:
        self.width = width
        self.height = height
        self.port = port
        self._lock = threading.Lock()
        self._latest_jpeg: Optional[bytes] = None
        self._latest_game_jpeg: Optional[bytes] = None
        self._toasts: List[Dict[str, Any]] = []
        self._toast_seq = 0
        self._state: Dict[str, Any] = {
            "status": "PLAYING",
            "mood": "idle",
            "character_name": DEFAULT_PERSONA.display_tag,
            "brain_label": "LLM",
            "step_count": 0,
            "kb_count": 0,
            "wins": 0,
            "losses": 0,
            "subgoal": "",
            "thought": DEFAULT_PERSONA.greeting,
            "last_action": "",
            "recent_actions": [],
            "thinking_cues": [],
            "episode_id": "",
            "toasts": [],
        }
        self._protocol: Dict[str, Any] = {
            "battle_id": "",
            "player_side": "p1",
            "lines": [],
            "status_hint": "",
        }
        self._transition: Dict[str, Any] = {"active": False}
        self._last_viewer_seen_ts: float = 0.0
        self._viewer_battle_id: str = ""
        self._viewer_ended: bool = False
        self._viewer_busy: bool = False
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def update_frame(self, rgb_bytes: bytes) -> None:
        img = Image.frombytes("RGB", (self.width, self.height), rgb_bytes)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        with self._lock:
            self._latest_jpeg = buf.getvalue()

    def update_game_frame(self, frame: Image.Image) -> None:
        """Encode and store the latest raw game viewport frame for /game.mjpg."""
        buf = io.BytesIO()
        frame.convert("RGB").save(buf, format="JPEG", quality=90)
        with self._lock:
            self._latest_game_jpeg = buf.getvalue()

    def update_state(self, state: Dict[str, Any]) -> None:
        """Update JSON telemetry/thought/mood state served at /api/state."""
        with self._lock:
            merged = dict(self._state)
            merged.update(state)
            merged["toasts"] = list(self._toasts)
            self._state = merged

    def push_toast(self, kind: str, title: str, body: str) -> None:
        """Append a notification toast (scout, learn, win, loss) keeping the latest 8."""
        with self._lock:
            self._toast_seq += 1
            toast = {
                "id": f"t-{self._toast_seq}",
                "kind": str(kind or "scout"),
                "title": str(title or ""),
                "body": str(body or ""),
                "ts": round(time.time(), 3),
            }
            self._toasts.append(toast)
            self._toasts = self._toasts[-8:]
            self._state["toasts"] = list(self._toasts)

    def _get_state_bytes(self) -> bytes:
        with self._lock:
            payload = dict(self._state)
            payload["transition"] = dict(self._transition)
        return json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def set_battle_transition(self, payload: Optional[Dict[str, Any]]) -> None:
        """Set or clear the post-battle victory/defeat countdown overlay state."""
        if not isinstance(payload, dict) or not payload.get("active"):
            clean: Dict[str, Any] = {"active": False}
        else:
            clean = {
                "active": True,
                "won": bool(payload.get("won", False)),
                "title": str(payload.get("title") or ""),
                "subtitle": str(payload.get("subtitle") or ""),
                "wins": int(payload.get("wins") or 0),
                "losses": int(payload.get("losses") or 0),
                "total_sec": float(payload.get("total_sec") or 0.0),
                "ends_at": float(payload.get("ends_at") or 0.0),
            }
        with self._lock:
            self._transition = clean

    @staticmethod
    def _parse_bool_param(val: str) -> bool:
        return str(val or "").strip().lower() in ("1", "true", "yes", "on")

    def record_viewer_status(
        self,
        viewer_battle_id: str,
        viewer_ended: bool,
        viewer_busy: bool,
        now: Optional[float] = None,
    ) -> None:
        """Record latest live browser animation state reported by /api/battle-protocol."""
        ts = float(now if now is not None else time.time())
        with self._lock:
            self._last_viewer_seen_ts = ts
            self._viewer_battle_id = str(viewer_battle_id or "")
            self._viewer_ended = bool(viewer_ended)
            self._viewer_busy = bool(viewer_busy)

    def get_viewer_status(self) -> Dict[str, Any]:
        """Return snapshot of the latest connected browser viewer playback state."""
        with self._lock:
            return {
                "last_seen_ts": self._last_viewer_seen_ts,
                "battle_id": self._viewer_battle_id,
                "ended": self._viewer_ended,
                "busy": self._viewer_busy,
            }

    def update_battle_protocol(self, payload: Optional[Dict[str, Any]]) -> None:
        """Store latest live Showdown battle protocol lines for /api/battle-protocol."""
        if not isinstance(payload, dict):
            return
        battle_id = str(payload.get("battle_id") or "")
        side_raw = str(payload.get("player_side") or "p1").strip().lower()
        player_side = side_raw if side_raw in ("p1", "p2") else "p1"
        raw_lines = payload.get("lines") or []
        lines = [str(x) for x in raw_lines if str(x)]
        status_hint = str(payload.get("status_hint") or "")
        with self._lock:
            self._protocol = {
                "battle_id": battle_id,
                "player_side": player_side,
                "lines": lines,
                "status_hint": status_hint,
            }

    def _get_protocol_delta_bytes(self, req_battle_id: str, since: int) -> bytes:
        with self._lock:
            cur_id = str(self._protocol.get("battle_id") or "")
            side = str(self._protocol.get("player_side") or "p1")
            lines = list(self._protocol.get("lines") or ())
            hint = str(self._protocol.get("status_hint") or "")
            transition = dict(self._transition)

        total = len(lines)
        if cur_id and req_battle_id == cur_id and 0 <= since <= total:
            resp = {
                "battle_id": cur_id,
                "player_side": side,
                "reset": False,
                "since": since,
                "total": total,
                "lines": lines[since:],
                "status_hint": hint,
                "transition": transition,
            }
        else:
            resp = {
                "battle_id": cur_id,
                "player_side": side,
                "reset": True,
                "since": 0,
                "total": total,
                "lines": lines,
                "status_hint": hint,
                "transition": transition,
            }
        return json.dumps(resp, ensure_ascii=False).encode("utf-8")

    def _get_jpeg(self) -> Optional[bytes]:
        with self._lock:
            return self._latest_jpeg

    def _get_game_jpeg(self) -> Optional[bytes]:
        with self._lock:
            return self._latest_game_jpeg if self._latest_game_jpeg is not None else self._latest_jpeg

    @staticmethod
    def _safe_file_bytes(base_dir: Path, rel_name: str) -> Optional[tuple[bytes, str]]:
        clean = unquote(rel_name or "").strip()
        if not clean or "/" in clean or "\\" in clean or ".." in clean:
            return None
        target = (base_dir / clean).resolve()
        try:
            target.relative_to(base_dir.resolve())
        except ValueError:
            return None
        if not target.is_file():
            return None
        ctype = _CONTENT_TYPES.get(target.suffix.lower())
        if not ctype:
            return None
        return (target.read_bytes(), ctype)

    def start(self) -> None:
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def _send_bytes(self, body: bytes, content_type: str, no_store: bool = False) -> None:
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                if no_store:
                    self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _serve_mjpeg(self, getter) -> None:
                self.send_response(200)
                self.send_header("Age", "0")
                self.send_header("Cache-Control", "no-cache, private")
                self.send_header("Pragma", "no-cache")
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.end_headers()
                try:
                    while True:
                        frame = getter()
                        if frame is not None:
                            header = (
                                b"--frame\r\n"
                                b"Content-Type: image/jpeg\r\n"
                                + f"Content-Length: {len(frame)}\r\n\r\n".encode("ascii")
                            )
                            self.wfile.write(header + frame + b"\r\n")
                        time.sleep(1 / 15)
                except (BrokenPipeError, ConnectionResetError):
                    return

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                clean_path = parsed.path
                qs = parse_qs(parsed.query)

                if clean_path in ("/", "/index.html"):
                    index_file = _UI_DIR / "index.html"
                    if index_file.is_file():
                        self._send_bytes(index_file.read_bytes(), "text/html; charset=utf-8")
                    else:
                        self._send_bytes(_LEGACY_HTML_PAGE, "text/html; charset=utf-8")
                    return

                if clean_path == "/showdown-stage":
                    stage_file = _UI_DIR / "showdown_stage.html"
                    if stage_file.is_file():
                        self._send_bytes(stage_file.read_bytes(), "text/html; charset=utf-8")
                    else:
                        self.send_error(404)
                    return

                if clean_path == "/legacy":
                    self._send_bytes(_LEGACY_HTML_PAGE, "text/html; charset=utf-8")
                    return

                if clean_path.startswith("/static/"):
                    res = parent._safe_file_bytes(_UI_DIR, clean_path[len("/static/"):])
                    if res is None:
                        self.send_error(404)
                        return
                    self._send_bytes(res[0], res[1])
                    return

                if clean_path.startswith("/assets/vtuber/"):
                    res = parent._safe_file_bytes(_VTUBER_DIR, clean_path[len("/assets/vtuber/"):])
                    if res is None:
                        self.send_error(404)
                        return
                    self._send_bytes(res[0], res[1])
                    return

                if clean_path == "/api/state":
                    self._send_bytes(parent._get_state_bytes(), "application/json; charset=utf-8", no_store=True)
                    return

                if clean_path == "/api/battle-protocol":
                    req_bid = (qs.get("battle_id") or [""])[0]
                    try:
                        since = max(0, int((qs.get("since") or ["0"])[0]))
                    except (TypeError, ValueError):
                        since = 0
                    if "viewer_battle_id" in qs or "viewer_ended" in qs or "viewer_busy" in qs:
                        v_bid = (qs.get("viewer_battle_id") or [req_bid])[0]
                        v_ended = parent._parse_bool_param((qs.get("viewer_ended") or ["0"])[0])
                        v_busy = parent._parse_bool_param((qs.get("viewer_busy") or ["0"])[0])
                        parent.record_viewer_status(v_bid, v_ended, v_busy)
                    self._send_bytes(
                        parent._get_protocol_delta_bytes(req_bid, since),
                        "application/json; charset=utf-8",
                        no_store=True,
                    )
                    return

                if clean_path == "/game.mjpg":
                    self._serve_mjpeg(parent._get_game_jpeg)
                    return

                if clean_path == "/stream.mjpg":
                    self._serve_mjpeg(parent._get_jpeg)
                    return

                self.send_error(404)

            def log_message(self, format: str, *args) -> None:
                pass  # Suppress noisy HTTP access logs

        for candidate_port in range(self.port, self.port + 10):
            try:
                self._server = _ReusableThreadingHTTPServer(("0.0.0.0", candidate_port), Handler)
                self.port = candidate_port
                break
            except OSError:
                continue

        if self._server is None:
            print(f"[Preview] Warning: Could not bind ports {self.port}-{self.port + 9}; preview disabled.")
            return

        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        print(f"[Preview] Live Broadcast Studio running on port {self.port} (http://localhost:{self.port})")

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
