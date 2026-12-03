"""Chroma-key green-screen remover and normalizer for PNGTuber sprites in assets/vtuber/."""

import argparse
from collections import deque
from pathlib import Path
from typing import Tuple

import numpy as np
from PIL import Image


def remove_green_screen(
    img: Image.Image,
    target_size: Tuple[int, int] = (768, 768),
) -> Image.Image:
    """Flood-fill green background from image borders, suppress green spill, and fit bottom-aligned RGBA."""
    rgba = img.convert("RGBA")
    arr = np.array(rgba, dtype=np.float32)
    h, w, _ = arr.shape

    r = arr[:, :, 0]
    g = arr[:, :, 1]
    b = arr[:, :, 2]

    # Green dominance mask (handles #00FF00 and minor compression variations)
    green_dom = g - np.maximum(r, b)
    is_bg_candidate = (g > 110.0) & (green_dom > 36.0)

    # Flood-fill from all 4 borders so interior dark/eye regions are never touched
    visited = np.zeros((h, w), dtype=bool)
    queue: deque[Tuple[int, int]] = deque()

    for x in range(w):
        for y in (0, h - 1):
            if is_bg_candidate[y, x] and not visited[y, x]:
                visited[y, x] = True
                queue.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if is_bg_candidate[y, x] and not visited[y, x]:
                visited[y, x] = True
                queue.append((y, x))

    while queue:
        cy, cx = queue.popleft()
        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and is_bg_candidate[ny, nx]:
                visited[ny, nx] = True
                queue.append((ny, nx))

    # Also remove enclosed chroma-green pockets (e.g. between hair strands & arms)
    enclosed_green = (g > 140.0) & (green_dom > 45.0)
    visited = visited | enclosed_green

    alpha = arr[:, :, 3].copy()
    alpha[visited] = 0.0

    # Soft feathering & green-spill suppression on immediate border pixels around cutout
    padded = np.pad(visited, 1, mode="constant", constant_values=True)
    near_bg = (
        padded[:-2, 1:-1]
        | padded[2:, 1:-1]
        | padded[1:-1, :-2]
        | padded[1:-1, 2:]
        | padded[:-2, :-2]
        | padded[:-2, 2:]
        | padded[2:, :-2]
        | padded[2:, 2:]
    ) & (~visited)

    spill_mask = near_bg & (green_dom > 12.0)
    # Reduce alpha proportionally to green dominance on edge fringe
    edge_fade = np.clip(1.0 - (green_dom / 65.0), 0.15, 1.0)
    alpha = np.where(spill_mask, alpha * edge_fade, alpha)

    # Despill green channel everywhere near edges so no green halo remains
    max_rb = np.maximum(r, b)
    g_despilled = np.where(near_bg & (g > max_rb), max_rb, g)
    arr[:, :, 1] = g_despilled
    arr[:, :, 3] = np.clip(alpha, 0.0, 255.0)

    cutout = Image.fromarray(arr.astype(np.uint8), mode="RGBA")

    # Trim transparent margins horizontally/top while keeping bottom flush for bust-up staging
    bbox = cutout.getbbox()
    if bbox is not None:
        left, top, right, bottom = bbox
        cutout = cutout.crop((left, top, right, bottom))

    tw, th = target_size
    pad_top = int(th * 0.05)
    pad_side = int(tw * 0.06)
    avail_w = tw - pad_side * 2
    avail_h = th - pad_top

    cw, ch = cutout.size
    scale = min(avail_w / max(1, cw), avail_h / max(1, ch))
    nw = max(1, int(round(cw * scale)))
    nh = max(1, int(round(ch * scale)))
    resized = cutout.resize((nw, nh), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    ox = (tw - nw) // 2
    oy = th - nh  # bottom-aligned bust framing
    canvas.paste(resized, (ox, oy), resized)
    return canvas


def main() -> int:
    parser = argparse.ArgumentParser(description="Chroma-key green background from VTuber raw sprites.")
    parser.add_argument("inputs", nargs="+", help="Pairs of mood=input_path (e.g. idle=raw.png)")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "assets" / "vtuber",
        help="Output directory (default: assets/vtuber)",
    )
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    for spec in args.inputs:
        if "=" not in spec:
            raise ValueError(f"Expected mood=path, got: {spec}")
        mood, raw_path = spec.split("=", 1)
        src = Path(raw_path.strip())
        if not src.is_file():
            raise FileNotFoundError(f"Input image not found: {src}")
        with Image.open(src) as im:
            out_img = remove_green_screen(im)
        dest = args.out_dir / f"{mood.strip()}.png"
        out_img.save(dest, format="PNG")
        alpha_arr = np.array(out_img)[:, :, 3]
        trans_pct = float((alpha_arr < 16).mean() * 100.0)
        print(f"[OK] Saved {dest} ({out_img.size[0]}x{out_img.size[1]} RGBA, {trans_pct:.1f}% transparent)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
