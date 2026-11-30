"""Lightweight MJPEG HTTP live preview server with Cyber-Gaming broadcast theater UI."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import threading
import time
from typing import Optional
from PIL import Image

_HTML_PAGE = """<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>AI LIVE // NEURAL GAMING ARENA</title>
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
      background-image:
        radial-gradient(circle at 20% 25%, rgba(56, 189, 248, 0.14), transparent 45%),
        radial-gradient(circle at 82% 75%, rgba(168, 85, 247, 0.16), transparent 48%),
        linear-gradient(rgba(56, 189, 248, 0.04) 1px, transparent 1px),
        linear-gradient(90deg, rgba(56, 189, 248, 0.04) 1px, transparent 1px);
      background-size: 100% 100%, 100% 100%, 36px 36px, 36px 36px;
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
      width: 100%;
      max-width: 1320px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 10px 18px;
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 12px;
      backdrop-filter: blur(10px);
      box-shadow: 0 8px 30px rgba(0, 0, 0, 0.45);
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 12px;
      font-weight: 800;
      letter-spacing: 0.08em;
      font-size: 15px;
    }
    .live-pill {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      padding: 4px 10px;
      border-radius: 6px;
      background: rgba(239, 68, 68, 0.2);
      border: 1px solid rgba(239, 68, 68, 0.7);
      color: #fecaca;
      font-size: 12px;
      font-weight: 800;
      letter-spacing: 0.1em;
    }
    .dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--red);
      box-shadow: 0 0 10px var(--red);
      animation: pulse 1.2s infinite ease-in-out;
    }
    @keyframes pulse {
      0%, 100% { opacity: 1; transform: scale(1); }
      50% { opacity: 0.35; transform: scale(0.8); }
    }
    .brand-accent { color: var(--cyan); }
    .controls {
      display: flex;
      align-items: center;
      gap: 10px;
    }
    .stat-chip {
      padding: 5px 11px;
      border-radius: 7px;
      background: rgba(15, 23, 42, 0.85);
      border: 1px solid rgba(148, 163, 184, 0.25);
      font-size: 12px;
      font-weight: 700;
      color: var(--green);
      font-variant-numeric: tabular-nums;
    }
    button {
      cursor: pointer;
      padding: 6px 13px;
      border-radius: 7px;
      border: 1px solid rgba(56, 189, 248, 0.45);
      background: linear-gradient(135deg, rgba(56, 189, 248, 0.16), rgba(168, 85, 247, 0.16));
      color: var(--text);
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.05em;
      transition: transform 0.12s ease, border-color 0.15s ease, box-shadow 0.15s ease;
    }
    button:hover {
      border-color: var(--cyan);
      box-shadow: 0 0 16px rgba(56, 189, 248, 0.35);
      transform: translateY(-1px);
    }
    .stage-wrap {
      flex: 1;
      width: 100%;
      max-width: 1320px;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 12px 0;
      min-height: 0;
    }
    .stream-frame {
      position: relative;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 4px;
      border-radius: 16px;
      background: linear-gradient(135deg, rgba(56, 189, 248, 0.7), rgba(168, 85, 247, 0.7), rgba(52, 211, 153, 0.6));
      box-shadow:
        0 0 35px rgba(56, 189, 248, 0.22),
        0 0 75px rgba(168, 85, 247, 0.16),
        0 20px 50px rgba(0, 0, 0, 0.7);
      max-width: 100%;
      max-height: calc(100vh - 122px);
    }
    .stream-frame img {
      display: block;
      max-width: 100%;
      max-height: calc(100vh - 130px);
      width: auto;
      height: auto;
      border-radius: 12px;
      background: #070a12;
    }
    .footer {
      width: 100%;
      max-width: 1320px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 12px;
      color: var(--muted);
      padding: 2px 6px;
    }
    .footer b { color: var(--cyan); }
    body.theater .topbar,
    body.theater .footer { display: none; }
    body.theater { padding: 6px; }
    body.theater .stream-frame,
    body.theater .stream-frame img { max-height: calc(100vh - 16px); }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="brand">
      <span class="live-pill"><span class="dot"></span>LIVE</span>
      <span>AI LIVE <span class="brand-accent">// NEURAL GAMING ARENA</span></span>
    </div>
    <div class="controls">
      <span class="stat-chip" id="uptime">00:00:00</span>
      <button onclick="reloadStream()">↻ RECONNECT</button>
      <button onclick="toggleTheater()">▣ THEATER (T)</button>
      <button onclick="toggleFullscreen()">⛶ FULLSCREEN (F)</button>
    </div>
  </header>

  <main class="stage-wrap">
    <div class="stream-frame" id="stage">
      <img id="feed" src="/stream.mjpg" alt="AI Live Gaming Stream" onerror="setTimeout(reloadStream, 1500)" />
    </div>
  </main>

  <footer class="footer">
    <span>Phím tắt: <b>F</b> Toàn màn hình • <b>T</b> Chế độ rạp chiếu • <b>R</b> Tải lại luồng</span>
    <span>720p MJPEG • Dual-Brain System 1 + Qwen3-VL / Qwen3.5</span>
  </footer>

  <script>
    const startTs = Date.now();
    const uptimeEl = document.getElementById("uptime");
    setInterval(() => {
      const s = Math.floor((Date.now() - startTs) / 1000);
      const hh = String(Math.floor(s / 3600)).padStart(2, "0");
      const mm = String(Math.floor((s % 3600) / 60)).padStart(2, "0");
      const ss = String(s % 60).padStart(2, "0");
      uptimeEl.textContent = `${hh}:${mm}:${ss}`;
    }, 1000);

    function reloadStream() {
      const img = document.getElementById("feed");
      img.src = "/stream.mjpg?t=" + Date.now();
    }
    function toggleTheater() {
      document.body.classList.toggle("theater");
    }
    function toggleFullscreen() {
      const el = document.documentElement;
      if (!document.fullscreenElement) {
        el.requestFullscreen?.();
      } else {
        document.exitFullscreen?.();
      }
    }
    document.addEventListener("keydown", (e) => {
      if (e.key === "f" || e.key === "F") toggleFullscreen();
      if (e.key === "t" || e.key === "T") toggleTheater();
      if (e.key === "r" || e.key === "R") reloadStream();
    });
  </script>
</body>
</html>
""".encode("utf-8")


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


class LivePreviewServer:
    """Serves latest rendered frames over HTTP MJPEG on a background thread."""

    def __init__(self, width: int, height: int, port: int = 8080) -> None:
        self.width = width
        self.height = height
        self.port = port
        self._lock = threading.Lock()
        self._latest_jpeg: Optional[bytes] = None
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def update_frame(self, rgb_bytes: bytes) -> None:
        img = Image.frombytes("RGB", (self.width, self.height), rgb_bytes)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        with self._lock:
            self._latest_jpeg = buf.getvalue()

    def _get_jpeg(self) -> Optional[bytes]:
        with self._lock:
            return self._latest_jpeg

    def start(self) -> None:
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                clean_path = self.path.split("?", 1)[0]
                if clean_path in ("/", "/index.html"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(_HTML_PAGE)))
                    self.end_headers()
                    self.wfile.write(_HTML_PAGE)
                    return

                if clean_path == "/stream.mjpg":
                    self.send_response(200)
                    self.send_header("Age", "0")
                    self.send_header("Cache-Control", "no-cache, private")
                    self.send_header("Pragma", "no-cache")
                    self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                    self.end_headers()
                    try:
                        while True:
                            frame = parent._get_jpeg()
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
        print(f"[Preview] Live MJPEG preview running on port {self.port} (http://localhost:{self.port})")

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
