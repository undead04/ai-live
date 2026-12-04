"""Headless Chromium/Edge CDP screencast capture for recording the live Web Broadcast Studio."""

import asyncio
import base64
import io
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from typing import Optional
from PIL import Image


def find_chromium_browser(preferred: str = "") -> Optional[str]:
    """Locate an installed Chromium-based browser executable (Chrome or Edge)."""
    candidates = []
    if preferred:
        candidates.append(preferred)
    env_path = os.getenv("PREVIEW_BROWSER_PATH", "").strip()
    if env_path:
        candidates.append(env_path)

    for cmd in ("chrome", "msedge", "chromium", "google-chrome"):
        found = shutil.which(cmd)
        if found:
            candidates.append(found)

    win_paths = (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    )
    candidates.extend(win_paths)

    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _poll_cdp_ws_url(cdp_port: int, timeout_sec: float) -> Optional[str]:
    deadline = time.monotonic() + max(0.5, timeout_sec)
    list_url = f"http://127.0.0.1:{cdp_port}/json/list"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(list_url, timeout=1.0) as resp:
                if resp.status == 200:
                    targets = json.loads(resp.read().decode("utf-8"))
                    if isinstance(targets, list):
                        for item in targets:
                            if isinstance(item, dict) and item.get("type") == "page":
                                ws_url = str(item.get("webSocketDebuggerUrl") or "")
                                if ws_url:
                                    return ws_url
        except Exception:
            pass
        time.sleep(0.15)
    return None


class BrowserPreviewCapture:
    """Captures RGB24 frames from the live Web Broadcast Studio via Chrome DevTools Protocol."""

    def __init__(
        self,
        url: str,
        width: int = 1280,
        height: int = 720,
        quality: int = 85,
        browser_path: str = "",
    ) -> None:
        self.url = url
        self.width = int(width)
        self.height = int(height)
        self.quality = max(30, min(100, int(quality)))
        self.browser_path = browser_path

        self._lock = threading.Lock()
        self._latest_rgb: Optional[bytes] = None
        self._frame_count: int = 0
        self._stop_event = threading.Event()
        self._first_frame_event = threading.Event()
        self._proc: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self._profile_dir: Optional[str] = None

    @property
    def frame_count(self) -> int:
        with self._lock:
            return self._frame_count

    def get_latest_rgb(self) -> Optional[bytes]:
        with self._lock:
            return self._latest_rgb

    def _cdp_worker(self, ws_url: str) -> None:
        try:
            asyncio.run(self._cdp_loop(ws_url))
        except Exception:
            pass

    async def _cdp_loop(self, ws_url: str) -> None:
        import websockets

        cmd_seq = 1

        async def _send(ws, method: str, params: Optional[dict] = None) -> None:
            nonlocal cmd_seq
            payload = {"id": cmd_seq, "method": method}
            if params is not None:
                payload["params"] = params
            cmd_seq += 1
            await ws.send(json.dumps(payload))

        async with websockets.connect(
            ws_url,
            max_size=16 * 1024 * 1024,
            ping_interval=20,
            ping_timeout=20,
        ) as ws:
            await _send(
                ws,
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": self.width,
                    "height": self.height,
                    "deviceScaleFactor": 1,
                    "mobile": False,
                },
            )
            await _send(ws, "Page.enable")
            await _send(
                ws,
                "Page.startScreencast",
                {
                    "format": "jpeg",
                    "quality": self.quality,
                    "maxWidth": self.width,
                    "maxHeight": self.height,
                    "everyNthFrame": 1,
                },
            )

            while not self._stop_event.is_set():
                try:
                    raw_msg = await asyncio.wait_for(ws.recv(), timeout=0.5)
                except asyncio.TimeoutError:
                    continue
                except Exception:
                    break

                try:
                    msg = json.loads(raw_msg)
                except Exception:
                    continue

                if msg.get("method") != "Page.screencastFrame":
                    continue
                params = msg.get("params") or {}
                session_id = params.get("sessionId")
                b64_data = params.get("data")
                if session_id is not None:
                    try:
                        await _send(ws, "Page.screencastFrameAck", {"sessionId": session_id})
                    except Exception:
                        break
                if not b64_data:
                    continue

                try:
                    img_bytes = base64.b64decode(b64_data)
                    with Image.open(io.BytesIO(img_bytes)) as img:
                        rgb_img = img.convert("RGB")
                        if rgb_img.size != (self.width, self.height):
                            rgb_img = rgb_img.resize((self.width, self.height), Image.Resampling.BILINEAR)
                        rgb_bytes = rgb_img.tobytes()
                    with self._lock:
                        self._latest_rgb = rgb_bytes
                        self._frame_count += 1
                    self._first_frame_event.set()
                except Exception:
                    continue

    def start(self, timeout_sec: float = 15.0) -> bool:
        exe = find_chromium_browser(self.browser_path)
        if not exe:
            return False

        self._stop_event.clear()
        self._first_frame_event.clear()
        cdp_port = _pick_free_port()
        self._profile_dir = tempfile.mkdtemp(prefix="ai_live_cdp_")

        cmd = [
            exe,
            "--headless=new",
            f"--remote-debugging-port={cdp_port}",
            f"--user-data-dir={self._profile_dir}",
            f"--window-size={self.width},{self.height}",
            "--force-device-scale-factor=1",
            "--hide-scrollbars",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows",
            "--autoplay-policy=no-user-gesture-required",
            "--disable-gpu-sandbox",
            self.url,
        ]

        t0 = time.monotonic()
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            self.stop()
            return False

        ws_url = _poll_cdp_ws_url(cdp_port, timeout_sec=min(10.0, max(2.0, timeout_sec)))
        if not ws_url:
            self.stop()
            return False

        self._thread = threading.Thread(
            target=self._cdp_worker,
            args=(ws_url,),
            daemon=True,
        )
        self._thread.start()

        remaining = max(1.0, timeout_sec - (time.monotonic() - t0))
        if not self._first_frame_event.wait(timeout=remaining):
            self.stop()
            return False
        return True

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

        if self._proc is not None:
            proc = self._proc
            self._proc = None
            try:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=3.0,
                    )
                else:
                    proc.terminate()
                    proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        if self._profile_dir:
            shutil.rmtree(self._profile_dir, ignore_errors=True)
            self._profile_dir = None
