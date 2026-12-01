"""Game environment interface and dummy battle simulator (next: Pokémon Showdown / poke-env adapter)."""

from dataclasses import dataclass, field
import os
import random
import threading
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont


@dataclass
class Observation:
    text: str
    legal_actions: List[str]
    frame: Optional[Image.Image] = None
    done: bool = False
    info: Dict[str, Any] = field(default_factory=dict)


class BaseGame:
    """Abstract game adapter interface. Implement a Showdown (poke-env) or screen-capture subclass next."""

    def reset(self) -> Observation:
        raise NotImplementedError

    def observe(self) -> Observation:
        raise NotImplementedError

    def step(self, action: str) -> Observation:
        raise NotImplementedError

    def get_frame(self) -> Image.Image:
        raise NotImplementedError

    def get_audio(self) -> Optional[Any]:
        return None

    def result(self) -> Optional[Tuple[bool, str]]:
        return None

    def close(self) -> None:
        pass


_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]
_BODY_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
]


def _load_font(candidates: List[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


class DummyBattleGame(BaseGame):
    """Toy 1v1 turn-based battle simulator to test the LLM + stream loop without external servers.

    Note: Replace or subclass BaseGame with a real Pokémon Showdown (poke-env) adapter next.
    """

    _MOVES: Dict[str, Tuple[int, str]] = {
        "move:Thunderbolt": (32, "Sấm Sét"),
        "move:Quick Attack": (18, "Tấn Công Nhanh"),
        "move:Earthquake": (34, "Động Đất"),
        "move:Protect": (0, "Bảo Vệ"),
    }

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._font_title = _load_font(_FONT_CANDIDATES, 22)
        self._font_body = _load_font(_BODY_FONT_CANDIDATES, 17)
        self._font_small = _load_font(_BODY_FONT_CANDIDATES, 14)
        self.battle_count = 0
        self.reset()

    def reset(self) -> Observation:
        with self._lock:
            self.battle_count += 1
            self.turn = 1
            self.player_team: Dict[str, Dict[str, Any]] = {
                "Pikachu": {"hp": 100, "max_hp": 100, "moves": ["move:Thunderbolt", "move:Quick Attack", "move:Protect"]},
                "Garchomp": {"hp": 120, "max_hp": 120, "moves": ["move:Earthquake", "move:Quick Attack", "move:Protect"]},
            }
            self.active_name = "Pikachu"
            self.enemy_name = random.choice(["Charizard", "Tyranitar", "Gyarados", "Dragonite"])
            self.enemy_hp = 110
            self.enemy_max_hp = 110
            self.done = False
            self.won = False
            self.last_log = f"Trận #{self.battle_count}: {self.active_name} đối đầu {self.enemy_name}!"
            return self.observe()

    def _legal_actions(self) -> List[str]:
        mon = self.player_team[self.active_name]
        actions = list(mon["moves"])
        for ally_name, ally in self.player_team.items():
            if ally_name != self.active_name and ally["hp"] > 0:
                actions.append(f"switch:{ally_name}")
        return actions

    def observe(self) -> Observation:
        with self._lock:
            if self.done:
                return self.reset()
            mon = self.player_team[self.active_name]
            text = (
                f"Trận #{self.battle_count} | Lượt {self.turn}\n"
                f"Ta: {self.active_name} HP {mon['hp']}/{mon['max_hp']}\n"
                f"Địch: {self.enemy_name} HP {self.enemy_hp}/{self.enemy_max_hp}\n"
                f"Diễn biến gần nhất: {self.last_log}"
            )
            return Observation(
                text=text,
                legal_actions=self._legal_actions(),
                done=self.done,
                info={"turn": self.turn, "battle": self.battle_count},
            )

    def step(self, action: str) -> Observation:
        with self._lock:
            if self.done:
                self.reset()

            legal = self._legal_actions()
            chosen = action if action in legal else legal[0]
            protected = False
            events: List[str] = []

            if chosen.startswith("switch:"):
                target = chosen.split(":", 1)[1]
                if target in self.player_team and self.player_team[target]["hp"] > 0:
                    self.active_name = target
                    events.append(f"Đổi sang {target}!")
            elif chosen == "move:Protect":
                protected = True
                events.append(f"{self.active_name} dùng Protect!")
            else:
                base_dmg, _ = self._MOVES.get(chosen, (20, chosen))
                dmg = max(8, base_dmg + random.randint(-6, 8))
                self.enemy_hp = max(0, self.enemy_hp - dmg)
                events.append(f"{self.active_name} tung {chosen.split(':', 1)[1]} (-{dmg} HP địch).")

            if self.enemy_hp <= 0:
                self.done = True
                self.won = True
                self.last_log = " ".join(events) + f" {self.enemy_name} gục ngã! Chiến thắng!"
            else:
                enemy_move = random.choice(["Flamethrower", "Dragon Claw", "Crunch"])
                if protected:
                    events.append(f"{self.enemy_name} dùng {enemy_move} nhưng bị Protect chặn đứng!")
                else:
                    edmg = random.randint(14, 28)
                    mon = self.player_team[self.active_name]
                    mon["hp"] = max(0, mon["hp"] - edmg)
                    events.append(f"{self.enemy_name} phản công {enemy_move} (-{edmg} HP).")
                    if mon["hp"] <= 0:
                        alive = [n for n, m in self.player_team.items() if m["hp"] > 0]
                        if alive:
                            self.active_name = alive[0]
                            events.append(f"{self.active_name} ra sân tiếp ứng!")
                        else:
                            self.done = True
                            self.won = False
                            events.append("Đội hình đã kiệt sức! Thua trận.")
                self.last_log = " ".join(events)

            self.turn += 1
            return Observation(
                text=self.last_log,
                legal_actions=[] if self.done else self._legal_actions(),
                done=self.done,
                info={"turn": self.turn, "won": self.won},
            )

    def result(self) -> Optional[Tuple[bool, str]]:
        with self._lock:
            if not self.done:
                return None
            return (
                self.won,
                f"Trận #{self.battle_count} ({self.active_name} vs {self.enemy_name}) kết thúc sau {self.turn - 1} lượt: {self.last_log}",
            )

    def get_frame(self) -> Image.Image:
        with self._lock:
            w, h = 640, 480
            img = Image.new("RGB", (w, h), (15, 23, 42))
            draw = ImageDraw.Draw(img)

            # Arena backdrop bands
            draw.rectangle([0, 0, w, 54], fill=(17, 24, 39))
            draw.text((20, 14), f"ARENA MÔ PHỎNG • TRẬN #{self.battle_count} • LƯỢT {self.turn}", font=self._font_body, fill=(56, 189, 248))

            # Enemy card (top-right)
            draw.rounded_rectangle([300, 76, 616, 184], radius=12, fill=(30, 41, 59), outline=(248, 113, 113), width=2)
            draw.text((318, 90), f"ĐỊCH: {self.enemy_name}", font=self._font_title, fill=(248, 250, 252))
            enemy_ratio = self.enemy_hp / max(1, self.enemy_max_hp)
            draw.rounded_rectangle([318, 130, 596, 150], radius=6, fill=(15, 23, 42))
            if enemy_ratio > 0:
                draw.rounded_rectangle([318, 130, 318 + int(278 * enemy_ratio), 150], radius=6, fill=(239, 68, 68))
            draw.text((318, 156), f"HP: {self.enemy_hp}/{self.enemy_max_hp}", font=self._font_small, fill=(203, 213, 225))

            # Player card (bottom-left)
            mon = self.player_team[self.active_name]
            draw.rounded_rectangle([24, 214, 340, 326], radius=12, fill=(30, 41, 59), outline=(52, 211, 153), width=2)
            draw.text((42, 228), f"TA: {self.active_name}", font=self._font_title, fill=(248, 250, 252))
            player_ratio = mon["hp"] / max(1, mon["max_hp"])
            draw.rounded_rectangle([42, 268, 320, 288], radius=6, fill=(15, 23, 42))
            if player_ratio > 0:
                hp_col = (16, 185, 129) if player_ratio > 0.4 else (245, 158, 11)
                draw.rounded_rectangle([42, 268, 42 + int(278 * player_ratio), 288], radius=6, fill=hp_col)
            draw.text((42, 294), f"HP: {mon['hp']}/{mon['max_hp']}", font=self._font_small, fill=(203, 213, 225))

            # Battle log box (bottom)
            draw.rounded_rectangle([24, 352, 616, 456], radius=12, fill=(10, 15, 28), outline=(56, 189, 248), width=2)
            draw.text((40, 364), "NHẬT KÝ TRẬN ĐẤU", font=self._font_small, fill=(56, 189, 248))
            words = self.last_log.split()
            lines: List[str] = []
            cur = ""
            for word in words:
                cand = f"{cur} {word}".strip()
                if draw.textlength(cand, font=self._font_body) <= 550:
                    cur = cand
                else:
                    lines.append(cur)
                    cur = word
            if cur:
                lines.append(cur)
            for idx, line in enumerate(lines[:3]):
                draw.text((40, 388 + idx * 22), line, font=self._font_body, fill=(241, 245, 249))

            return img
