"""1280x720 Cyber-Gaming livestream renderer with HUD widgets, visual gamepad, and typewriter overlay."""

import os
from typing import Dict, List, Optional, Tuple
import numpy as np
from PIL import Image, ImageDraw, ImageFont

_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
]

_BOLD_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]

_KEY_LABELS: Dict[str, str] = {
    "UP": "▲ UP",
    "DOWN": "▼ DN",
    "LEFT": "◄ LT",
    "RIGHT": "► RT",
    "A": "A",
    "B": "B",
    "START": "START",
    "SELECT": "SEL",
    "L": "L",
    "R": "R",
}

_KEY_COLORS: Dict[str, Tuple[int, int, int]] = {
    "UP": (56, 189, 248),
    "DOWN": (56, 189, 248),
    "LEFT": (56, 189, 248),
    "RIGHT": (56, 189, 248),
    "A": (52, 211, 153),
    "B": (251, 113, 133),
    "START": (192, 132, 252),
    "SELECT": (167, 139, 250),
    "L": (251, 191, 36),
    "R": (251, 191, 36),
}


def _load_font(candidates: List[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> List[str]:
    words = text.split()
    if not words:
        return []
    lines: List[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _draw_corner_brackets(
    draw: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    length: int,
    color: Tuple[int, int, int],
    width: int = 3,
) -> None:
    """Draw sharp L-shaped esports HUD corner brackets."""
    # Top-left
    draw.line([(x0, y0), (x0 + length, y0)], fill=color, width=width)
    draw.line([(x0, y0), (x0, y0 + length)], fill=color, width=width)
    # Top-right
    draw.line([(x1 - length, y0), (x1, y0)], fill=color, width=width)
    draw.line([(x1, y0), (x1, y0 + length)], fill=color, width=width)
    # Bottom-left
    draw.line([(x0, y1), (x0 + length, y1)], fill=color, width=width)
    draw.line([(x0, y1 - length), (x0, y1)], fill=color, width=width)
    # Bottom-right
    draw.line([(x1 - length, y1), (x1, y1)], fill=color, width=width)
    draw.line([(x1, y1 - length), (x1, y1)], fill=color, width=width)


class StreamRenderer:
    """Composes GameBoy/GBA screen, AI HUD cards, visual gamepad, and telemetry into 1280x720 RGB."""

    def __init__(self, width: int = 1280, height: int = 720) -> None:
        self.width = width
        self.height = height
        self.font_title = _load_font(_BOLD_FONT_CANDIDATES, 22)
        self.font_label = _load_font(_BOLD_FONT_CANDIDATES, 14)
        self.font_badge = _load_font(_BOLD_FONT_CANDIDATES, 15)
        self.font_body = _load_font(_FONT_CANDIDATES, 21)
        self.font_small = _load_font(_FONT_CANDIDATES, 16)
        self.font_micro = _load_font(_BOLD_FONT_CANDIDATES, 12)

        self._current_thought = ""
        self._revealed_chars = 0
        self._frame_idx = 0
        self._bg_template = self._build_gaming_background()

    def _build_gaming_background(self) -> Image.Image:
        """Pre-render a dark cyber-esports background with ambient neon glows & subtle grid."""
        w, h = self.width, self.height
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)

        # Base dark carbon gradient
        r = np.full((h, w), 7.0, dtype=np.float32)
        g = np.full((h, w), 10.0, dtype=np.float32)
        b = np.full((h, w), 19.0, dtype=np.float32)

        # Ambient cyan radial glow behind left console stage
        dist_left = np.sqrt(((xx - 340.0) / 420.0) ** 2 + ((yy - 360.0) / 360.0) ** 2)
        glow_left = np.clip(1.0 - dist_left, 0.0, 1.0) ** 2.2
        r += glow_left * 10.0
        g += glow_left * 34.0
        b += glow_left * 54.0

        # Ambient violet/magenta radial glow behind right HUD panel
        dist_right = np.sqrt(((xx - 1020.0) / 420.0) ** 2 + ((yy - 340.0) / 380.0) ** 2)
        glow_right = np.clip(1.0 - dist_right, 0.0, 1.0) ** 2.3
        r += glow_right * 32.0
        g += glow_right * 12.0
        b += glow_right * 52.0

        # Subtle cyber grid every 40px
        grid_mask = ((xx.astype(np.int32) % 40) == 0) | ((yy.astype(np.int32) % 40) == 0)
        r = np.where(grid_mask, r + 5.0, r)
        g = np.where(grid_mask, g + 8.0, g)
        b = np.where(grid_mask, b + 14.0, b)

        rgb = np.stack([np.clip(r, 0, 255), np.clip(g, 0, 255), np.clip(b, 0, 255)], axis=-1).astype(np.uint8)
        bg = Image.fromarray(rgb, mode="RGB")
        draw = ImageDraw.Draw(bg)

        # Top neon gradient accent bar (3px tall: cyan -> violet)
        for x in range(w):
            t = x / max(1, w - 1)
            cr = int(34 + (168 - 34) * t)
            cg = int(211 + (85 - 211) * t)
            cb = int(238 + (247 - 238) * t)
            draw.line([(x, 0), (x, 3)], fill=(cr, cg, cb))

        # Subtle bottom accent divider line
        draw.line([(28, h - 10), (w - 28, h - 10)], fill=(26, 38, 60), width=1)
        return bg

    def set_thought(self, thought: str) -> None:
        if thought != self._current_thought:
            self._current_thought = thought
            self._revealed_chars = 0

    def _draw_mini_gamepad(
        self,
        draw: ImageDraw.ImageDraw,
        ox: int,
        oy: int,
        active_btn: Optional[str],
    ) -> None:
        """Draw a stylized mini glowing GameBoy/GBA controller widget."""
        btn = (active_btn or "").upper()
        # Mini console shell
        draw.rounded_rectangle(
            [ox, oy, ox + 172, oy + 96],
            radius=12,
            fill=(10, 15, 28),
            outline=(38, 55, 84),
            width=2,
        )

        # D-Pad center at (ox + 42, oy + 46)
        cx, cy = ox + 42, oy + 46
        arm = 16
        thick = 11
        dpad_base = (30, 41, 59)
        dpad_active = (56, 189, 248)

        # Draw D-Pad base cross
        draw.rounded_rectangle([cx - thick // 2, cy - arm - 4, cx + thick // 2, cy + arm + 4], radius=3, fill=dpad_base)
        draw.rounded_rectangle([cx - arm - 4, cy - thick // 2, cx + arm + 4, cy + thick // 2], radius=3, fill=dpad_base)
        # Highlight active direction
        if btn == "UP":
            draw.rounded_rectangle([cx - thick // 2, cy - arm - 4, cx + thick // 2, cy - 2], radius=3, fill=dpad_active)
        elif btn == "DOWN":
            draw.rounded_rectangle([cx - thick // 2, cy + 2, cx + thick // 2, cy + arm + 4], radius=3, fill=dpad_active)
        elif btn == "LEFT":
            draw.rounded_rectangle([cx - arm - 4, cy - thick // 2, cx - 2, cy + thick // 2], radius=3, fill=dpad_active)
        elif btn == "RIGHT":
            draw.rounded_rectangle([cx + 2, cy - thick // 2, cx + arm + 4, cy + thick // 2], radius=3, fill=dpad_active)
        draw.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=(15, 23, 42))

        # B and A buttons (classic angled layout)
        bx, by = ox + 114, oy + 52
        ax, ay = ox + 146, oy + 38
        b_fill = (251, 113, 133) if btn == "B" else (48, 30, 46)
        b_out = (251, 113, 133) if btn == "B" else (120, 58, 76)
        a_fill = (52, 211, 153) if btn == "A" else (20, 52, 46)
        a_out = (52, 211, 153) if btn == "A" else (48, 128, 102)

        draw.ellipse([bx - 13, by - 13, bx + 13, by + 13], fill=b_fill, outline=b_out, width=2)
        draw.text((bx - 4, by - 7), "B", font=self.font_micro, fill=(10, 15, 28) if btn == "B" else (226, 232, 240))

        draw.ellipse([ax - 13, ay - 13, ax + 13, ay + 13], fill=a_fill, outline=a_out, width=2)
        draw.text((ax - 4, ay - 7), "A", font=self.font_micro, fill=(10, 15, 28) if btn == "A" else (226, 232, 240))

        # START / SELECT pills at bottom center
        sel_col = (167, 139, 250) if btn == "SELECT" else (30, 41, 59)
        st_col = (192, 132, 252) if btn == "START" else (30, 41, 59)
        draw.rounded_rectangle([ox + 58, oy + 76, ox + 90, oy + 86], radius=4, fill=sel_col, outline=(71, 85, 105), width=1)
        draw.rounded_rectangle([ox + 96, oy + 76, ox + 128, oy + 86], radius=4, fill=st_col, outline=(71, 85, 105), width=1)

    def render(
        self,
        game_frame: Image.Image,
        notes: str,
        recent_actions: List[str],
        status_label: str = "PLAYING",
        is_stuck: bool = False,
        *,
        step_count: int = 0,
        kb_facts: int = 0,
        screen_type: str = "overworld",
        brain_label: str = "QWEN3-4B",
        turbo_active: bool = False,
        session_turns: int = 0,
        active_button: Optional[str] = None,
    ) -> bytes:
        self._frame_idx += 1
        # Advance typewriter effect (2 chars per frame at 30fps = 60 chars/sec)
        if self._revealed_chars < len(self._current_thought):
            self._revealed_chars = min(len(self._current_thought), self._revealed_chars + 2)

        canvas = self._bg_template.copy()
        draw = ImageDraw.Draw(canvas)

        # === TOP LEFT BROADCAST HEADER ===
        pulse_on = (self._frame_idx // 15) % 2 == 0
        live_bg = (220, 38, 38) if pulse_on else (153, 27, 27)
        draw.rounded_rectangle([28, 20, 96, 48], radius=6, fill=live_bg)
        dot_color = (255, 255, 255) if pulse_on else (254, 202, 202)
        draw.ellipse([38, 30, 46, 38], fill=dot_color)
        draw.text((52, 25), "LIVE", font=self.font_badge, fill=(255, 255, 255))

        draw.text((110, 21), "AI PLAYS POKÉMON", font=self.font_title, fill=(241, 245, 249))
        draw.text((334, 21), "// NEURAL GAMER", font=self.font_title, fill=(56, 189, 248))

        # === LEFT CONSOLE STAGE (648x580 housing) ===
        stage_x, stage_y = 28, 64
        stage_w, stage_h = 648, 578

        # Outer dark metallic console frame
        draw.rounded_rectangle(
            [stage_x, stage_y, stage_x + stage_w, stage_y + stage_h],
            radius=14,
            fill=(11, 16, 28),
            outline=(36, 56, 86),
            width=2,
        )

        # Fit GameBoy (160x144) or GBA (240x160) crisply inside stage
        pad = 14
        src_w, src_h = game_frame.size
        scale = min((stage_w - pad * 2) / max(1, src_w), (stage_h - pad * 2) / max(1, src_h))
        game_w = int(src_w * scale)
        game_h = int(src_h * scale)
        game_x = stage_x + (stage_w - game_w) // 2
        game_y = stage_y + (stage_h - game_h) // 2

        # Neon border around actual game viewport
        frame_accent = (
            (239, 68, 68)
            if is_stuck
            else (20, 184, 166)
            if status_label == "NAV-EXPLORE"
            else (192, 132, 252)
            if status_label == "DEEP-THINK"
            else (251, 146, 60)
            if status_label == "BATTLE-3.5"
            else (56, 189, 248)
        )
        draw.rectangle(
            [game_x - 3, game_y - 3, game_x + game_w + 2, game_y + game_h + 2],
            outline=frame_accent,
            width=2,
        )
        scaled_game = game_frame.convert("RGB").resize((game_w, game_h), Image.Resampling.NEAREST)
        canvas.paste(scaled_game, (game_x, game_y))

        # Esports HUD corner brackets on the outer console stage
        _draw_corner_brackets(
            draw, stage_x - 1, stage_y - 1, stage_x + stage_w + 1, stage_y + stage_h + 1, 22, frame_accent, width=3
        )

        # === BOTTOM CONSOLE TELEMETRY BAR (y = 654..698) ===
        bar_y, bar_h = 654, 44
        draw.rounded_rectangle(
            [stage_x, bar_y, stage_x + stage_w, bar_y + bar_h],
            radius=10,
            fill=(13, 19, 34),
            outline=(34, 48, 74),
            width=1,
        )
        telemetry_items = [
            ("SCENE", screen_type.upper(), (56, 189, 248)),
            ("BRAIN", brain_label.upper(), (192, 132, 252)),
            ("SESSION", f"{session_turns} TURNS", (52, 211, 153)),
            ("KB", f"{kb_facts} FACTS", (251, 191, 36)),
        ]
        col_w = stage_w // len(telemetry_items)
        for idx, (k, v, col) in enumerate(telemetry_items):
            tx = stage_x + idx * col_w + 14
            if idx > 0:
                draw.line([(stage_x + idx * col_w, bar_y + 9), (stage_x + idx * col_w, bar_y + bar_h - 9)], fill=(30, 44, 68), width=1)
            draw.text((tx, bar_y + 6), k, font=self.font_micro, fill=(100, 116, 139))
            draw.text((tx, bar_y + 21), v, font=self.font_label, fill=col)

        # === RIGHT GAMING HUD PANEL ===
        panel_x = 700
        panel_w = self.width - panel_x - 28

        # Top Status Badge + Telemetry Pills
        if is_stuck:
            badge_color = (239, 68, 68)
            badge_text = "ANTI-STUCK"
        elif status_label == "FAST-REFLEX":
            badge_color = (56, 189, 248)
            badge_text = "FAST-REFLEX"
        elif status_label == "NAV-EXPLORE":
            badge_color = (20, 184, 166)
            badge_text = "NAV-EXPLORE"
        elif status_label == "DEEP-THINK":
            badge_color = (192, 132, 252)
            badge_text = "DEEP-THINK"
        elif status_label == "BATTLE-3.5":
            badge_color = (251, 146, 60)
            badge_text = "BATTLE-3.5"
        elif status_label == "PLAYING":
            badge_color = (16, 185, 129)
            badge_text = "PLAYING"
        else:
            badge_color = (245, 158, 11)
            badge_text = status_label

        badge_w = max(144, int(draw.textlength(badge_text, font=self.font_badge)) + 36)
        draw.rounded_rectangle([panel_x, 18, panel_x + badge_w, 50], radius=8, fill=badge_color)
        draw.ellipse([panel_x + 12, 30, panel_x + 20, 38], fill=(10, 15, 28))
        draw.text((panel_x + 26, 24), badge_text, font=self.font_badge, fill=(10, 15, 28))

        # Right-side mini telemetry pills (STEP # & TURBO)
        turbo_text = "TURBO 2x" if turbo_active else "SPEED 1x"
        turbo_col = (52, 211, 153) if turbo_active else (148, 163, 184)
        turbo_w = int(draw.textlength(turbo_text, font=self.font_label)) + 24
        tx_right = panel_x + panel_w - turbo_w
        draw.rounded_rectangle([tx_right, 20, panel_x + panel_w, 48], radius=7, fill=(15, 23, 42), outline=turbo_col, width=1)
        draw.text((tx_right + 12, 25), turbo_text, font=self.font_label, fill=turbo_col)

        step_text = f"STEP #{step_count}"
        step_w = int(draw.textlength(step_text, font=self.font_label)) + 24
        sx_right = tx_right - step_w - 10
        if sx_right > panel_x + badge_w + 8:
            draw.rounded_rectangle([sx_right, 20, sx_right + step_w, 48], radius=7, fill=(15, 23, 42), outline=(51, 65, 85), width=1)
            draw.text((sx_right + 12, 25), step_text, font=self.font_label, fill=(203, 213, 225))

        # === CARD 1: MISSION // OBJECTIVE (y = 64..206) ===
        notes_y, notes_h = 64, 142
        draw.rounded_rectangle(
            [panel_x, notes_y, panel_x + panel_w, notes_y + notes_h],
            radius=12,
            fill=(14, 21, 37),
            outline=(38, 56, 86),
            width=2,
        )
        # Left neon accent bar
        draw.rounded_rectangle([panel_x + 2, notes_y + 12, panel_x + 6, notes_y + notes_h - 12], radius=2, fill=(56, 189, 248))
        draw.text((panel_x + 20, notes_y + 14), "MISSION // MỤC TIÊU HIỆN TẠI", font=self.font_label, fill=(56, 189, 248))
        draw.line([(panel_x + 20, notes_y + 38), (panel_x + panel_w - 20, notes_y + 38)], fill=(28, 42, 66), width=1)

        note_lines = _wrap_text(draw, notes, self.font_small, panel_w - 40)
        for idx, line in enumerate(note_lines[:3]):
            draw.text((panel_x + 20, notes_y + 48 + idx * 26), line, font=self.font_small, fill=(226, 232, 240))

        # === CARD 2: NEURAL STREAM // AI THOUGHT (y = 222..512) ===
        thought_y, thought_h = 222, 290
        draw.rounded_rectangle(
            [panel_x, thought_y, panel_x + panel_w, thought_y + thought_h],
            radius=12,
            fill=(17, 20, 38),
            outline=(147, 51, 234),
            width=2,
        )
        draw.rounded_rectangle([panel_x + 2, thought_y + 12, panel_x + 6, thought_y + thought_h - 12], radius=2, fill=(192, 132, 252))
        draw.text((panel_x + 20, thought_y + 14), "NEURAL STREAM // SUY NGHĨ CỦA AI", font=self.font_label, fill=(192, 132, 252))
        draw.line([(panel_x + 20, thought_y + 38), (panel_x + panel_w - 20, thought_y + 38)], fill=(48, 32, 74), width=1)

        visible_thought = self._current_thought[: self._revealed_chars]
        thought_lines = _wrap_text(draw, visible_thought, self.font_body, panel_w - 48)
        for idx, line in enumerate(thought_lines[:7]):
            draw.text((panel_x + 20, thought_y + 50 + idx * 32), line, font=self.font_body, fill=(248, 250, 252))
        if thought_lines and (self._revealed_chars < len(self._current_thought) or pulse_on):
            last_idx = min(len(thought_lines), 7) - 1
            last_w = int(draw.textlength(thought_lines[last_idx], font=self.font_body))
            cx = panel_x + 24 + last_w
            cy = thought_y + 53 + last_idx * 32
            if cx + 10 < panel_x + panel_w - 16:
                draw.rectangle([cx, cy, cx + 8, cy + 22], fill=(192, 132, 252))

        # === CARD 3: GAMEPAD HUD // RECENT INPUTS (y = 528..698) ===
        input_y, input_h = 528, 170
        draw.rounded_rectangle(
            [panel_x, input_y, panel_x + panel_w, input_y + input_h],
            radius=12,
            fill=(13, 21, 35),
            outline=(38, 56, 86),
            width=2,
        )
        draw.rounded_rectangle([panel_x + 2, input_y + 12, panel_x + 6, input_y + input_h - 12], radius=2, fill=(52, 211, 153))
        draw.text((panel_x + 20, input_y + 14), "GAMEPAD HUD // COMBO PHÍM", font=self.font_label, fill=(52, 211, 153))
        draw.line([(panel_x + 20, input_y + 38), (panel_x + panel_w - 20, input_y + 38)], fill=(26, 46, 60), width=1)

        # Mini visual controller on the left of Card 3
        highlight_btn = active_button or (recent_actions[-1] if recent_actions else None)
        self._draw_mini_gamepad(draw, panel_x + 20, input_y + 52, highlight_btn)

        # Glowing mechanical keycap combo trail on the right of Card 3 (2 rows x 4 keys)
        keys_x0 = panel_x + 210
        keys_y0 = input_y + 52
        display_keys = recent_actions[-8:]
        kx, ky = keys_x0, keys_y0
        for idx, raw_btn in enumerate(display_keys):
            btn_u = raw_btn.upper()
            label = _KEY_LABELS.get(btn_u, btn_u)
            is_newest = idx == len(display_keys) - 1
            col = _KEY_COLORS.get(btn_u, (52, 211, 153))
            pill_w = max(62, int(draw.textlength(label, font=self.font_label)) + 20)
            if kx + pill_w > panel_x + panel_w - 16:
                kx = keys_x0
                ky += 46
                if ky + 38 > input_y + input_h - 8:
                    break
            fill_col = col if is_newest else (20, 30, 48)
            txt_col = (10, 15, 28) if is_newest else (226, 232, 240)
            border_w = 2 if is_newest else 1
            draw.rounded_rectangle(
                [kx, ky, kx + pill_w, ky + 36],
                radius=8,
                fill=fill_col,
                outline=col,
                width=border_w,
            )
            txt_w = draw.textlength(label, font=self.font_label)
            draw.text((kx + (pill_w - txt_w) / 2, ky + 9), label, font=self.font_label, fill=txt_col)
            kx += pill_w + 8

        return canvas.tobytes()
