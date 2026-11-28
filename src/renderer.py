"""1280x720 livestream frame renderer with typewriter thought overlay."""

import os
from typing import List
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


class StreamRenderer:
    """Composes GameBoy screen, AI thoughts, notes, and input history into 1280x720 RGB."""

    def __init__(self, width: int = 1280, height: int = 720) -> None:
        self.width = width
        self.height = height
        self.font_title = _load_font(_BOLD_FONT_CANDIDATES, 22)
        self.font_label = _load_font(_BOLD_FONT_CANDIDATES, 16)
        self.font_body = _load_font(_FONT_CANDIDATES, 22)
        self.font_small = _load_font(_FONT_CANDIDATES, 16)

        self._current_thought = ""
        self._revealed_chars = 0

    def set_thought(self, thought: str) -> None:
        if thought != self._current_thought:
            self._current_thought = thought
            self._revealed_chars = 0

    def render(
        self,
        game_frame: Image.Image,
        notes: str,
        recent_actions: List[str],
        status_label: str = "PLAYING",
        is_stuck: bool = False,
    ) -> bytes:
        # Advance typewriter effect (2 chars per frame at 30fps = 60 chars/sec)
        if self._revealed_chars < len(self._current_thought):
            self._revealed_chars = min(len(self._current_thought), self._revealed_chars + 2)

        canvas = Image.new("RGB", (self.width, self.height), (15, 18, 28))
        draw = ImageDraw.Draw(canvas)

        # Left side: Fit GameBoy (160x144) or GBA (240x160) cleanly inside 640x576 box
        box_x, box_y = 32, 72
        box_w, box_h = 640, 576
        src_w, src_h = game_frame.size
        scale = min(box_w / max(1, src_w), box_h / max(1, src_h))
        game_w = int(src_w * scale)
        game_h = int(src_h * scale)
        game_x = box_x + (box_w - game_w) // 2
        game_y = box_y + (box_h - game_h) // 2

        draw.rounded_rectangle(
            [game_x - 6, game_y - 6, game_x + game_w + 6, game_y + game_h + 6],
            radius=12,
            fill=(26, 32, 48),
            outline=(56, 189, 248),
            width=3,
        )
        scaled_game = game_frame.convert("RGB").resize((game_w, game_h), Image.Resampling.NEAREST)
        canvas.paste(scaled_game, (game_x, game_y))

        # Top bar label above game
        draw.text((game_x, 28), "AI PLAYS POKÉMON • 24/7 COLAB STREAM", font=self.font_title, fill=(226, 232, 240))

        # Right panel coordinates
        panel_x = 704
        panel_w = self.width - panel_x - 32

        # Status badge
        badge_color = (239, 68, 68) if is_stuck else (16, 185, 129) if status_label == "PLAYING" else (245, 158, 11)
        badge_text = "ANTI-STUCK" if is_stuck else status_label
        draw.rounded_rectangle([panel_x, 26, panel_x + 150, 58], radius=8, fill=badge_color)
        draw.text((panel_x + 16, 32), badge_text, font=self.font_label, fill=(15, 23, 42))

        # Card 1: Current Goal / AI Notes
        notes_y, notes_h = 72, 130
        draw.rounded_rectangle(
            [panel_x, notes_y, panel_x + panel_w, notes_y + notes_h],
            radius=12,
            fill=(26, 32, 48),
            outline=(51, 65, 85),
            width=2,
        )
        draw.text((panel_x + 18, notes_y + 14), "MỤC TIÊU HIỆN TẠI", font=self.font_label, fill=(56, 189, 248))
        note_lines = _wrap_text(draw, notes, self.font_small, panel_w - 36)
        for idx, line in enumerate(note_lines[:3]):
            draw.text((panel_x + 18, notes_y + 44 + idx * 24), line, font=self.font_small, fill=(226, 232, 240))

        # Card 2: AI Thought (Typewriter)
        thought_y, thought_h = 220, 290
        draw.rounded_rectangle(
            [panel_x, thought_y, panel_x + panel_w, thought_y + thought_h],
            radius=12,
            fill=(26, 32, 48),
            outline=(168, 85, 247),
            width=2,
        )
        draw.text((panel_x + 18, thought_y + 14), "SUY NGHĨ CỦA AI", font=self.font_label, fill=(192, 132, 252))
        visible_thought = self._current_thought[:self._revealed_chars]
        thought_lines = _wrap_text(draw, visible_thought, self.font_body, panel_w - 36)
        for idx, line in enumerate(thought_lines[:7]):
            draw.text((panel_x + 18, thought_y + 52 + idx * 32), line, font=self.font_body, fill=(248, 250, 252))

        # Card 3: Recent Inputs
        input_y, input_h = 528, 120
        draw.rounded_rectangle(
            [panel_x, input_y, panel_x + panel_w, input_y + input_h],
            radius=12,
            fill=(26, 32, 48),
            outline=(51, 65, 85),
            width=2,
        )
        draw.text((panel_x + 18, input_y + 14), "PHÍM VỪA BẤM", font=self.font_label, fill=(52, 211, 153))

        btn_x = panel_x + 18
        for btn in recent_actions[-7:]:
            pill_w = max(54, int(draw.textlength(btn, font=self.font_label)) + 20)
            if btn_x + pill_w > panel_x + panel_w - 16:
                break
            draw.rounded_rectangle([btn_x, input_y + 52, btn_x + pill_w, input_y + 88], radius=8, fill=(30, 41, 59), outline=(52, 211, 153), width=1)
            draw.text((btn_x + 10, input_y + 60), btn, font=self.font_label, fill=(226, 232, 240))
            btn_x += pill_w + 10

        return canvas.tobytes()
