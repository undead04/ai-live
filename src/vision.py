"""Visual delta measurement and 3x3 coordinate grid overlay for AI vision."""

from typing import Optional, Tuple
import numpy as np
from PIL import Image, ImageDraw, ImageFont

_GRID_COLS = ("A", "B", "C")
_GRID_ROWS = ("1", "2", "3")


def compute_changed_ratio(prev_frame: Image.Image, curr_frame: Image.Image) -> float:
    """Return fraction of pixels that changed noticeably between two frames."""
    a = np.asarray(prev_frame.convert("L").resize((80, 72)), dtype=np.int16)
    b = np.asarray(curr_frame.convert("L").resize((80, 72)), dtype=np.int16)
    changed = np.abs(a - b) > 12
    return float(np.mean(changed))


def classify_visual_delta(
    prev_frame: Optional[Image.Image], curr_frame: Image.Image
) -> Tuple[str, float]:
    """Classify frame change into initial / blocked / moved / scene_change."""
    if prev_frame is None:
        return "initial", 0.0
    ratio = compute_changed_ratio(prev_frame, curr_frame)
    if ratio < 0.015:
        return "blocked", ratio
    if ratio < 0.42:
        return "moved", ratio
    return "scene_change", ratio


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
