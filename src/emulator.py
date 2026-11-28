"""Unified emulator wrapper supporting .gba (mGBA via Libretro) and .gb/.gbc (PyBoy)."""

import ctypes
import os
from typing import Dict, List, Optional
import numpy as np
from PIL import Image

# Libretro constants
_RETRO_DEVICE_JOYPAD = 1
_RETRO_ENVIRONMENT_GET_CAN_DUPE = 3
_RETRO_ENVIRONMENT_SET_PIXEL_FORMAT = 10
_RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY = 9

_RETRO_PIXEL_FORMAT_0RGB1555 = 0
_RETRO_PIXEL_FORMAT_XRGB8888 = 1
_RETRO_PIXEL_FORMAT_RGB565 = 2

_LIBRETRO_BUTTON_MAP: Dict[str, int] = {
    "B": 0,
    "Y": 1,
    "SELECT": 2,
    "START": 3,
    "UP": 4,
    "DOWN": 5,
    "LEFT": 6,
    "RIGHT": 7,
    "A": 8,
    "X": 9,
    "L": 10,
    "R": 11,
}

_DEFAULT_MGBA_PATHS = [
    "/usr/lib/x86_64-linux-gnu/libretro/mgba_libretro.so",
    "/usr/lib/libretro/mgba_libretro.so",
    "cores/mgba_libretro.so",
    "cores/mgba_libretro.dll",
]


class _RetroGameInfo(ctypes.Structure):
    _fields_ = [
        ("path", ctypes.c_char_p),
        ("data", ctypes.c_void_p),
        ("size", ctypes.c_size_t),
        ("meta", ctypes.c_char_p),
    ]


class BaseEmulator:
    def tick(self, frames: int = 1) -> None:
        raise NotImplementedError

    def press(self, button: str) -> None:
        raise NotImplementedError

    def release(self, button: str) -> None:
        raise NotImplementedError

    def get_frame(self) -> Image.Image:
        raise NotImplementedError

    def get_audio(self) -> Optional[np.ndarray]:
        return None

    def save_state(self, path: str) -> None:
        raise NotImplementedError

    def load_state(self, path: str) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass


class PyBoyEmulator(BaseEmulator):
    """Wrapper around PyBoy for .gb and .gbc ROMs."""

    def __init__(self, rom_path: str) -> None:
        from pyboy import PyBoy

        self.pyboy = PyBoy(rom_path, window="null", sound_emulated=True)
        self.pyboy.set_emulation_speed(0)

    def tick(self, frames: int = 1) -> None:
        self.pyboy.tick(frames, True)

    def press(self, button: str) -> None:
        if button.upper() not in {"L", "R"}:
            self.pyboy.button_press(button.lower())

    def release(self, button: str) -> None:
        if button.upper() not in {"L", "R"}:
            self.pyboy.button_release(button.lower())

    def get_frame(self) -> Image.Image:
        return self.pyboy.screen.image.copy()

    def get_audio(self) -> Optional[np.ndarray]:
        try:
            sound = getattr(self.pyboy, "sound", None)
            if sound is not None and hasattr(sound, "ndarray"):
                return sound.ndarray
        except Exception:
            pass
        return None

    def save_state(self, path: str) -> None:
        with open(path, "wb") as f:
            self.pyboy.save_state(f)

    def load_state(self, path: str) -> None:
        with open(path, "rb") as f:
            self.pyboy.load_state(f)

    def close(self) -> None:
        self.pyboy.stop()


class LibretroGBAEmulator(BaseEmulator):
    """Pure-ctypes Libretro wrapper for .gba ROMs using mgba_libretro.so/.dll."""

    def __init__(self, rom_path: str, core_path: Optional[str] = None) -> None:
        resolved_core = self._find_core(core_path)
        self.lib = ctypes.CDLL(resolved_core)
        self._pixel_format = _RETRO_PIXEL_FORMAT_XRGB8888
        self._pressed: set[int] = set()
        self._latest_frame = Image.new("RGB", (240, 160), (0, 0, 0))
        self._audio_chunks: List[np.ndarray] = []
        self._system_dir = os.path.abspath(os.path.dirname(rom_path) or ".").encode("utf-8")

        self._setup_signatures()
        self._register_callbacks()

        self.lib.retro_init()

        with open(rom_path, "rb") as f:
            self._rom_bytes = f.read()

        self._rom_buf = (ctypes.c_ubyte * len(self._rom_bytes)).from_buffer_copy(self._rom_bytes)
        game_info = _RetroGameInfo(
            path=os.path.abspath(rom_path).encode("utf-8"),
            data=ctypes.cast(self._rom_buf, ctypes.c_void_p),
            size=len(self._rom_bytes),
            meta=None,
        )
        if not self.lib.retro_load_game(ctypes.byref(game_info)):
            raise RuntimeError(f"mGBA core failed to load ROM: {rom_path}")

    @staticmethod
    def _find_core(core_path: Optional[str]) -> str:
        candidates = [core_path] if core_path else []
        candidates.extend(_DEFAULT_MGBA_PATHS)
        for path in candidates:
            if path and os.path.exists(path):
                return path
        raise FileNotFoundError(
            "mGBA Libretro core not found. On Colab/Ubuntu run: "
            "`apt-get install -y libretro-mgba` or set GBA_CORE_PATH."
        )

    def _setup_signatures(self) -> None:
        self.lib.retro_init.restype = None
        self.lib.retro_deinit.restype = None
        self.lib.retro_run.restype = None
        self.lib.retro_load_game.argtypes = [ctypes.POINTER(_RetroGameInfo)]
        self.lib.retro_load_game.restype = ctypes.c_bool
        self.lib.retro_unload_game.restype = None
        self.lib.retro_serialize_size.restype = ctypes.c_size_t
        self.lib.retro_serialize.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        self.lib.retro_serialize.restype = ctypes.c_bool
        self.lib.retro_unserialize.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        self.lib.retro_unserialize.restype = ctypes.c_bool

    def _register_callbacks(self) -> None:
        env_cb_t = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_uint, ctypes.c_void_p)
        video_cb_t = ctypes.CFUNCTYPE(
            None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_size_t
        )
        audio_cb_t = ctypes.CFUNCTYPE(None, ctypes.c_int16, ctypes.c_int16)
        audio_batch_cb_t = ctypes.CFUNCTYPE(
            ctypes.c_size_t, ctypes.POINTER(ctypes.c_int16), ctypes.c_size_t
        )
        input_poll_cb_t = ctypes.CFUNCTYPE(None)
        input_state_cb_t = ctypes.CFUNCTYPE(
            ctypes.c_int16, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint
        )

        def on_env(cmd: int, data: int) -> bool:
            if cmd == _RETRO_ENVIRONMENT_SET_PIXEL_FORMAT and data:
                fmt = ctypes.cast(data, ctypes.POINTER(ctypes.c_uint))[0]
                self._pixel_format = fmt
                return fmt in (
                    _RETRO_PIXEL_FORMAT_XRGB8888,
                    _RETRO_PIXEL_FORMAT_RGB565,
                    _RETRO_PIXEL_FORMAT_0RGB1555,
                )
            if cmd == _RETRO_ENVIRONMENT_GET_CAN_DUPE and data:
                ctypes.cast(data, ctypes.POINTER(ctypes.c_bool))[0] = True
                return True
            if cmd == _RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY and data:
                ctypes.cast(data, ctypes.POINTER(ctypes.c_char_p))[0] = self._system_dir
                return True
            return False

        def on_video(data: int, width: int, height: int, pitch: int) -> None:
            if not data or width == 0 or height == 0:
                return
            buf_size = pitch * height
            raw = (ctypes.c_uint8 * buf_size).from_address(data)
            arr = np.frombuffer(raw, dtype=np.uint8)

            if self._pixel_format == _RETRO_PIXEL_FORMAT_XRGB8888:
                bgra = arr.reshape((height, pitch // 4, 4))[:, :width, :]
                rgb = bgra[:, :, [2, 1, 0]]
            elif self._pixel_format == _RETRO_PIXEL_FORMAT_RGB565:
                u16 = arr.view(np.uint16).reshape((height, pitch // 2))[:, :width]
                r = ((u16 >> 11) & 0x1F) << 3
                g = ((u16 >> 5) & 0x3F) << 2
                b = (u16 & 0x1F) << 3
                rgb = np.stack([r, g, b], axis=-1).astype(np.uint8)
            else:
                u16 = arr.view(np.uint16).reshape((height, pitch // 2))[:, :width]
                r = ((u16 >> 10) & 0x1F) << 3
                g = ((u16 >> 5) & 0x1F) << 3
                b = (u16 & 0x1F) << 3
                rgb = np.stack([r, g, b], axis=-1).astype(np.uint8)

            self._latest_frame = Image.fromarray(np.ascontiguousarray(rgb), mode="RGB")

        def on_audio_sample(left: int, right: int) -> None:
            self._audio_chunks.append(np.array([[left, right]], dtype=np.int16))

        def on_audio_batch(data: ctypes.POINTER(ctypes.c_int16), frames: int) -> int:
            if data and frames > 0:
                pcm = np.ctypeslib.as_array(data, shape=(frames * 2,)).reshape((frames, 2)).copy()
                self._audio_chunks.append(pcm)
            return frames

        def on_input_poll() -> None:
            pass

        def on_input_state(port: int, device: int, index: int, btn_id: int) -> int:
            if port == 0 and device == _RETRO_DEVICE_JOYPAD and btn_id in self._pressed:
                return 1
            return 0

        # Keep references so GC doesn't collect C callbacks
        self._cb_env = env_cb_t(on_env)
        self._cb_video = video_cb_t(on_video)
        self._cb_audio = audio_cb_t(on_audio_sample)
        self._cb_audio_batch = audio_batch_cb_t(on_audio_batch)
        self._cb_input_poll = input_poll_cb_t(on_input_poll)
        self._cb_input_state = input_state_cb_t(on_input_state)

        self.lib.retro_set_environment(self._cb_env)
        self.lib.retro_set_video_refresh(self._cb_video)
        self.lib.retro_set_audio_sample(self._cb_audio)
        self.lib.retro_set_audio_sample_batch(self._cb_audio_batch)
        self.lib.retro_set_input_poll(self._cb_input_poll)
        self.lib.retro_set_input_state(self._cb_input_state)

    def tick(self, frames: int = 1) -> None:
        self._audio_chunks.clear()
        for _ in range(frames):
            self.lib.retro_run()

    def press(self, button: str) -> None:
        btn_id = _LIBRETRO_BUTTON_MAP.get(button.upper())
        if btn_id is not None:
            self._pressed.add(btn_id)

    def release(self, button: str) -> None:
        btn_id = _LIBRETRO_BUTTON_MAP.get(button.upper())
        if btn_id is not None:
            self._pressed.discard(btn_id)

    def get_frame(self) -> Image.Image:
        return self._latest_frame.copy()

    def get_audio(self) -> Optional[np.ndarray]:
        if not self._audio_chunks:
            return None
        return np.vstack(self._audio_chunks)

    def save_state(self, path: str) -> None:
        size = self.lib.retro_serialize_size()
        if size == 0:
            return
        buf = (ctypes.c_ubyte * size)()
        if self.lib.retro_serialize(ctypes.cast(buf, ctypes.c_void_p), size):
            with open(path, "wb") as f:
                f.write(bytes(buf))

    def load_state(self, path: str) -> None:
        with open(path, "rb") as f:
            data = f.read()
        buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        self.lib.retro_unserialize(ctypes.cast(buf, ctypes.c_void_p), len(data))

    def close(self) -> None:
        self.lib.retro_unload_game()
        self.lib.retro_deinit()


def create_emulator(rom_path: str, gba_core_path: Optional[str] = None) -> BaseEmulator:
    """Create the appropriate emulator based on ROM file extension."""
    ext = os.path.splitext(rom_path)[1].lower()
    if ext == ".gba":
        return LibretroGBAEmulator(rom_path, core_path=gba_core_path)
    if ext in {".gb", ".gbc"}:
        return PyBoyEmulator(rom_path)
    raise ValueError(f"Unsupported ROM extension '{ext}'. Use .gba, .gb, or .gbc.")
