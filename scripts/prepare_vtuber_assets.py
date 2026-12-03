"""Prepare and normalize VTuber PNGTuber sprites (white/green/transparent bg -> 768x768 RGBA)."""

import argparse
from collections import deque
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

import numpy as np
from PIL import Image

SUPPORTED_MOODS = ("idle", "thinking", "hype", "panic", "smug", "salty", "ko")
SUPPORTED_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def _flood_fill_mask(candidate: np.ndarray) -> np.ndarray:
    """Flood-fill background candidate mask starting from all four image borders."""
    h, w = candidate.shape
    visited = np.zeros((h, w), dtype=bool)
    queue: deque[Tuple[int, int]] = deque()

    for x in range(w):
        for y in (0, h - 1):
            if candidate[y, x] and not visited[y, x]:
                visited[y, x] = True
                queue.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if candidate[y, x] and not visited[y, x]:
                visited[y, x] = True
                queue.append((y, x))

    while queue:
        cy, cx = queue.popleft()
        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and candidate[ny, nx]:
                visited[ny, nx] = True
                queue.append((ny, nx))
    return visited


def _neighbor_mask(mask: np.ndarray) -> np.ndarray:
    """Return pixels outside mask that touch mask in an 8-neighborhood."""
    padded = np.pad(mask, 1, mode="constant", constant_values=True)
    return (
        padded[:-2, 1:-1]
        | padded[2:, 1:-1]
        | padded[1:-1, :-2]
        | padded[1:-1, 2:]
        | padded[:-2, :-2]
        | padded[:-2, 2:]
        | padded[2:, :-2]
        | padded[2:, 2:]
    ) & (~mask)


def detect_background_mode(img: Image.Image) -> str:
    """Auto-detect whether corners are transparent, chroma-green, or white."""
    rgba = img.convert("RGBA")
    arr = np.array(rgba, dtype=np.float32)
    h, w, _ = arr.shape
    patch = max(4, min(16, h // 12, w // 12))
    corners = np.concatenate(
        [
            arr[:patch, :patch].reshape(-1, 4),
            arr[:patch, w - patch :].reshape(-1, 4),
            arr[h - patch :, :patch].reshape(-1, 4),
            arr[h - patch :, w - patch :].reshape(-1, 4),
        ],
        axis=0,
    )
    if float((corners[:, 3] < 32.0).mean()) >= 0.6:
        return "transparent"

    r, g, b = corners[:, 0], corners[:, 1], corners[:, 2]
    green_dom = g - np.maximum(r, b)
    if float(((g > 110.0) & (green_dom > 36.0)).mean()) >= 0.5:
        return "green"

    chroma = np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)
    if float(((r > 232.0) & (g > 232.0) & (b > 232.0) & (chroma < 24.0)).mean()) >= 0.5:
        return "white"

    return "transparent"


def _remove_green_bg(arr: np.ndarray) -> np.ndarray:
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    green_dom = g - np.maximum(r, b)
    is_bg_candidate = (g > 110.0) & (green_dom > 36.0)
    visited = _flood_fill_mask(is_bg_candidate)
    enclosed_green = (g > 140.0) & (green_dom > 45.0)
    visited = visited | enclosed_green

    alpha = arr[:, :, 3].copy()
    alpha[visited] = 0.0
    near_bg = _neighbor_mask(visited)

    spill_mask = near_bg & (green_dom > 12.0)
    edge_fade = np.clip(1.0 - (green_dom / 65.0), 0.15, 1.0)
    alpha = np.where(spill_mask, alpha * edge_fade, alpha)

    max_rb = np.maximum(r, b)
    arr[:, :, 1] = np.where(near_bg & (g > max_rb), max_rb, g)
    arr[:, :, 3] = np.clip(alpha, 0.0, 255.0)
    return arr


def _remove_white_bg(arr: np.ndarray) -> np.ndarray:
    """Remove outer near-white background via border flood-fill so silver-white hair inside lineart stays safe."""
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    max_c = np.maximum(np.maximum(r, g), b)
    min_c = np.minimum(np.minimum(r, g), b)
    chroma = max_c - min_c

    is_bg_candidate = (r > 238.0) & (g > 238.0) & (b > 238.0) & (chroma < 20.0)
    visited = _flood_fill_mask(is_bg_candidate)

    alpha = arr[:, :, 3].copy()
    alpha[visited] = 0.0

    # Gentle edge feathering on anti-aliased near-white fringe pixels touching background
    near_bg = _neighbor_mask(visited)
    lum = (r + g + b) / 3.0
    fringe = near_bg & (lum > 215.0) & (chroma < 26.0)
    edge_fade = np.clip((255.0 - lum) / 45.0, 0.2, 1.0)
    alpha = np.where(fringe, alpha * edge_fade, alpha)
    arr[:, :, 3] = np.clip(alpha, 0.0, 255.0)
    return arr


def prepare_vtuber_sprite(
    img: Image.Image,
    bg_mode: str = "auto",
    target_size: Tuple[int, int] = (768, 768),
) -> Image.Image:
    """Convert raw VTuber image (white/green/transparent bg) into bottom-aligned 768x768 RGBA PNG."""
    mode = detect_background_mode(img) if bg_mode == "auto" else bg_mode
    rgba = img.convert("RGBA")
    arr = np.array(rgba, dtype=np.float32)

    if mode == "green":
        arr = _remove_green_bg(arr)
    elif mode == "white":
        arr = _remove_white_bg(arr)
    elif mode != "transparent":
        raise ValueError(f"Unsupported bg_mode '{bg_mode}'. Use auto, white, green, or transparent.")

    cutout = Image.fromarray(arr.astype(np.uint8), mode="RGBA")
    bbox = cutout.getbbox()
    if bbox is not None:
        cutout = cutout.crop(bbox)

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
    oy = th - nh
    canvas.paste(resized, (ox, oy), resized)
    return canvas


def _collect_inputs(specs: Iterable[str], input_dir: Path | None) -> List[Tuple[str, Path]]:
    pairs: Dict[str, Path] = {}
    if input_dir is not None:
        if not input_dir.is_dir():
            raise FileNotFoundError(f"Input directory not found: {input_dir}")
        for mood in SUPPORTED_MOODS:
            for ext in SUPPORTED_EXTS:
                cand = input_dir / f"{mood}{ext}"
                if cand.is_file():
                    pairs[mood] = cand
                    break
    for spec in specs:
        if "=" not in spec:
            raise ValueError(f"Expected mood=path, got: {spec}")
        mood, raw_path = spec.split("=", 1)
        m = mood.strip().lower()
        p = Path(raw_path.strip())
        if not p.is_file():
            raise FileNotFoundError(f"Input image not found: {p}")
        pairs[m] = p
    if not pairs:
        raise ValueError("No input images found. Pass --input-dir <dir> or mood=path arguments.")
    return list(pairs.items())


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Remove white/green background and normalize VTuber assets to 768x768 RGBA."
    )
    parser.add_argument("inputs", nargs="*", help="Pairs of mood=input_path (e.g. smug=raw_smug.png)")
    parser.add_argument("--input-dir", type=Path, default=None, help="Directory with <mood>.{png,jpg,webp} files")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "assets" / "vtuber",
        help="Output directory (default: assets/vtuber)",
    )
    parser.add_argument(
        "--bg",
        choices=("auto", "white", "green", "transparent"),
        default="auto",
        help="Background removal mode (default: auto)",
    )
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    for mood, src in _collect_inputs(args.inputs, args.input_dir):
        with Image.open(src) as im:
            detected = detect_background_mode(im) if args.bg == "auto" else args.bg
            out_img = prepare_vtuber_sprite(im, bg_mode=detected)
        dest = args.out_dir / f"{mood}.png"
        out_img.save(dest, format="PNG")
        alpha_arr = np.array(out_img)[:, :, 3]
        trans_pct = float((alpha_arr < 16).mean() * 100.0)
        print(
            f"[OK] {mood}: {src.name} (bg={detected}) -> {dest} "
            f"({out_img.size[0]}x{out_img.size[1]} RGBA, {trans_pct:.1f}% transparent)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
