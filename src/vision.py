"""Visual delta measurement, dHash state fingerprinting, dialog detection, and 3x3 grid overlay."""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import numpy as np
from PIL import Image, ImageDraw, ImageFont

_GRID_COLS = ("A", "B", "C")
_GRID_ROWS = ("1", "2", "3")


@dataclass
class VisualDelta:
    outcome: str
    raw_ratio: float
    effective_ratio: float
    changed_cells: List[str]


def compute_changed_ratio(prev_frame: Image.Image, curr_frame: Image.Image) -> float:
    """Return fraction of pixels that changed noticeably between two frames."""
    a = np.asarray(prev_frame.convert("L").resize((80, 72)), dtype=np.int16)
    b = np.asarray(curr_frame.convert("L").resize((80, 72)), dtype=np.int16)
    changed = np.abs(a - b) > 12
    return float(np.mean(changed))


def compute_state_hash(frame: Image.Image) -> str:
    """Compute a 64-bit perceptual difference hash (dHash) as a 16-char hex string."""
    gray = np.asarray(
        frame.convert("L").resize((9, 8), Image.Resampling.BILINEAR),
        dtype=np.int16,
    )
    diff = gray[:, 1:] > gray[:, :-1]
    bits = 0
    for val in diff.flatten():
        bits = (bits << 1) | int(bool(val))
    return f"{bits:016x}"


def hamming_distance(hash_a: str, hash_b: str) -> int:
    """Compute Hamming distance between two 16-char hex dHashes."""
    if not hash_a or not hash_b:
        return 64
    try:
        return (int(hash_a, 16) ^ int(hash_b, 16)).bit_count()
    except ValueError:
        return 64


def measure_idle_noise(frame_a: Optional[Image.Image], frame_b: Optional[Image.Image]) -> float:
    """Estimate natural animation noise between two settled frames without input."""
    if frame_a is None or frame_b is None:
        return 0.0
    return min(0.05, compute_changed_ratio(frame_a, frame_b))


def compute_diff_cells(prev_frame: Image.Image, curr_frame: Image.Image) -> List[str]:
    """Return up to top 3 grid cells (A1..C3) with the largest visual change."""
    a = np.asarray(prev_frame.convert("L").resize((80, 72)), dtype=np.int16)
    b = np.asarray(curr_frame.convert("L").resize((80, 72)), dtype=np.int16)
    mask = np.abs(a - b) > 12
    h, w = mask.shape
    cell_ratios: List[Tuple[float, str]] = []
    for r_idx, r_lbl in enumerate(_GRID_ROWS):
        y0 = (h * r_idx) // 3
        y1 = (h * (r_idx + 1)) // 3
        for c_idx, c_lbl in enumerate(_GRID_COLS):
            x0 = (w * c_idx) // 3
            x1 = (w * (c_idx + 1)) // 3
            local_ratio = float(np.mean(mask[y0:y1, x0:x1]))
            if local_ratio > 0.015:
                cell_ratios.append((local_ratio, f"{c_lbl}{r_lbl}"))
    cell_ratios.sort(key=lambda item: -item[0])
    return [lbl for _, lbl in cell_ratios[:3]]


def analyze_visual_delta(
    prev_frame: Optional[Image.Image],
    curr_frame: Image.Image,
    idle_noise: float = 0.0,
) -> VisualDelta:
    """Classify visual delta into initial / blocked / micro_change / moved / scene_change."""
    if prev_frame is None:
        return VisualDelta(
            outcome="initial",
            raw_ratio=0.0,
            effective_ratio=0.0,
            changed_cells=[],
        )

    raw_ratio = compute_changed_ratio(prev_frame, curr_frame)
    effective_ratio = max(0.0, raw_ratio - idle_noise * 1.15)
    changed_cells = compute_diff_cells(prev_frame, curr_frame)

    if effective_ratio < 0.0025:
        outcome = "blocked"
    elif effective_ratio < 0.025:
        outcome = "micro_change"
    elif raw_ratio < 0.42:
        outcome = "moved"
    else:
        outcome = "scene_change"

    return VisualDelta(
        outcome=outcome,
        raw_ratio=raw_ratio,
        effective_ratio=effective_ratio,
        changed_cells=changed_cells,
    )


def classify_visual_delta(
    prev_frame: Optional[Image.Image], curr_frame: Image.Image
) -> Tuple[str, float]:
    """Backward-compatible visual delta classification: initial / blocked / moved / scene_change."""
    if prev_frame is None:
        return "initial", 0.0
    ratio = compute_changed_ratio(prev_frame, curr_frame)
    if ratio < 0.015:
        return "blocked", ratio
    if ratio < 0.42:
        return "moved", ratio
    return "scene_change", ratio


def detect_dialog_box_heuristic(frame: Image.Image) -> bool:
    """Conservative heuristic for classic GB/GBC/GBA bottom dialog boxes."""
    rgb = np.asarray(frame.convert("RGB"), dtype=np.int16)
    gray = np.asarray(frame.convert("L"), dtype=np.uint8)
    h, w = gray.shape
    if h < 40 or w < 40:
        return False

    strip_y0 = int(h * 0.72)
    strip_gray = gray[strip_y0:, :]
    strip_rgb = rgb[strip_y0:, :, :]

    # Dialog boxes have neutral/white/cream backgrounds (low RGB spread)
    rgb_spread = np.max(strip_rgb, axis=-1) - np.min(strip_rgb, axis=-1)
    low_sat_frac = float(np.mean(rgb_spread <= 26))
    bright_frac = float(np.mean(strip_gray >= 195))
    dark_frac = float(np.mean(strip_gray <= 95))

    x0, x1 = int(w * 0.05), int(w * 0.95)
    top_band = gray[int(h * 0.64) : int(h * 0.75), x0:x1]
    bot_band = gray[int(h * 0.92) : h, x0:x1]
    has_top_border = bool(np.any(np.mean(top_band <= 110, axis=1) >= 0.45))
    has_bot_border = bool(np.any(np.mean(bot_band <= 110, axis=1) >= 0.45))

    return (
        low_sat_frac >= 0.62
        and bright_frac >= 0.48
        and 0.02 <= dark_frac <= 0.45
        and has_top_border
        and has_bot_border
    )


def analyze_open_directions(frame: Image.Image) -> Dict[str, List[str]]:
    """Detect open vs out-of-bounds void cardinal directions around center (B2)."""
    arr = np.asarray(
        frame.convert("RGB").resize((90, 81), Image.Resampling.NEAREST),
        dtype=np.float32,
    )
    h, w, _ = arr.shape
    corners = [
        arr[0:8, 0:8],
        arr[0:8, w - 8 : w],
        arr[h - 8 : h, 0:8],
        arr[h - 8 : h, w - 8 : w],
    ]
    void_colors: List[np.ndarray] = []
    for patch in corners:
        std_val = float(np.mean(np.std(patch, axis=(0, 1))))
        mean_rgb = np.mean(patch, axis=(0, 1))
        spread = float(np.max(mean_rgb) - np.min(mean_rgb))
        bright = float(np.mean(mean_rgb))
        if std_val < 4.0 and spread < 18.0 and bright < 145.0:
            void_colors.append(mean_rgb)

    regions = {
        "UP": arr[0:27, 30:60],
        "DOWN": arr[54:81, 30:60],
        "LEFT": arr[27:54, 0:30],
        "RIGHT": arr[27:54, 60:90],
    }
    open_dirs: List[str] = []
    void_dirs: List[str] = []

    for direction, region in regions.items():
        is_void = False
        if void_colors:
            reg_std = float(np.mean(np.std(region, axis=(0, 1))))
            if reg_std < 16.0:
                for vc in void_colors:
                    diff = np.max(np.abs(region - vc), axis=-1)
                    if float(np.mean(diff < 14.0)) > 0.72:
                        is_void = True
                        break
        if is_void:
            void_dirs.append(direction)
        else:
            open_dirs.append(direction)

    return {"open": open_dirs, "void": void_dirs}


def prepare_ai_vision_frame(frame: Image.Image, draw_grid: bool = True) -> Image.Image:
    """Upscale pixel art 2x with NEAREST and optionally overlay a 3x3 A1..C3 grid."""
    rgb = frame.convert("RGB")
    if rgb.width < 300:
        rgb = rgb.resize((rgb.width * 2, rgb.height * 2), Image.Resampling.NEAREST)

    if not draw_grid:
        return rgb

    w, h = rgb.size
    draw = ImageDraw.Draw(rgb)
    font = ImageFont.load_default()
    line_color = (0, 220, 255)

    for i in (1, 2):
        x = (w * i) // 3
        y = (h * i) // 3
        draw.line([(x, 0), (x, h)], fill=line_color, width=1)
        draw.line([(0, y), (w, y)], fill=line_color, width=1)

    for row_idx, row_lbl in enumerate(_GRID_ROWS):
        for col_idx, col_lbl in enumerate(_GRID_COLS):
            cx = (w * col_idx) // 3 + 3
            cy = (h * row_idx) // 3 + 2
            label = f"{col_lbl}{row_lbl}"
            draw.rectangle([cx - 2, cy - 1, cx + 16, cy + 11], fill=(10, 15, 28))
            draw.text((cx, cy), label, font=font, fill=line_color)

    return rgb
