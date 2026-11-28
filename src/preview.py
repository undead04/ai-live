"""Lightweight MJPEG HTTP live preview server for Colab/browser viewing."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import threading
import time
from typing import Optional
from PIL import Image

_HTML_PAGE = b"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8" />
  <title>AI Live - Preview</title>
  <style>
    body { margin: 0; background: #0f121c; display: flex; align-items: center; justify-content: center; height: 100vh; }
    img { max-width: 100%; max-height: 100vh; border-radius: 10px; box-shadow: 0 10px 30px rgba(0,0,0,0.6); }
  </style>
</head>
<body>
  <img src="/stream.mjpg" alt="AI Live Preview" />
</body>
</html>
"""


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
        img.save(buf, format="JPEG", quality=80)
        with self._lock:
            self._latest_jpeg = buf.getvalue()

    def _get_jpeg(self) -> Optional[bytes]:
        with self._lock:
            return self._latest_jpeg

    def start(self) -> None:
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path in ("/", "/index.html"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(_HTML_PAGE)))
                    self.end_headers()
                    self.wfile.write(_HTML_PAGE)
                    return

                if self.path == "/stream.mjpg":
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
