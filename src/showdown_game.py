"""Pokémon Showdown singles adapter using poke-env implementing BaseGame."""

import asyncio
import random
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image, ImageDraw

from poke_env.battle.abstract_battle import AbstractBattle
from poke_env.battle.move import Move
from poke_env.battle.move_category import MoveCategory
from poke_env.battle.pokemon import Pokemon
from poke_env.player import (
    POKE_LOOP,
    MaxBasePowerPlayer,
    Player,
    RandomPlayer,
    SimpleHeuristicsPlayer,
)
from poke_env.player.battle_order import BattleOrder, SingleBattleOrder
from poke_env.ps_client.account_configuration import AccountConfiguration
from poke_env.ps_client.server_configuration import ServerConfiguration

from src.game import (
    _BODY_FONT_CANDIDATES,
    _FONT_CANDIDATES,
    BaseGame,
    Observation,
    _load_font,
)


def _safe_set_result(fut: asyncio.Future, value: str) -> None:
    if not fut.done():
        fut.set_result(value)


def _fmt_types(mon: Pokemon) -> str:
    names = [t.name for t in (mon.types or []) if t is not None]
    return "/".join(names) if names else "?"


def _hp_pct(mon: Pokemon) -> int:
    return max(0, min(100, int(round(float(mon.current_hp_fraction or 0.0) * 100))))


class _LLMBridgePlayer(Player):
    """Internal poke-env Player bridging async choose_move requests to ShowdownGame."""

    def __init__(self, game: "ShowdownGame", **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._game = game

    async def choose_move(self, battle: AbstractBattle) -> BattleOrder:
        orders = [
            o
            for o in battle.valid_orders
            if isinstance(o, SingleBattleOrder)
            and isinstance(o.order, (Move, Pokemon))
            and not (o.mega or o.z_move or o.dynamax)
        ]
        if not orders:
            return self.choose_default_move()

        label_map: Dict[str, SingleBattleOrder] = {}
        for order in orders:
            if isinstance(order.order, Move):
                base = f"move:{order.order.id}"
                label = f"{base}+tera" if order.terastallize else base
            else:
                label = f"switch:{order.order.species}"
            if label not in label_map:
                label_map[label] = order

        fut = asyncio.get_running_loop().create_future()
        self._game._publish_request(battle, label_map, fut)
        chosen_label = await fut
        return label_map.get(chosen_label) or self.choose_default_move()

    def _battle_finished_callback(self, battle: AbstractBattle) -> None:
        self._game._on_battle_finished(battle)


class ShowdownGame(BaseGame):
    """Connects GameAgent to a Pokémon Showdown server (singles gen9randombattle)."""

    def __init__(
        self,
        battle_format: str = "gen9randombattle",
        opponent: str = "heuristic",
        server_url: str = "ws://localhost:8000/showdown/websocket",
        username: str = "",
        request_timeout: float = 2.0,
    ) -> None:
        fmt = (battle_format or "gen9randombattle").strip().lower()
        if "doubles" in fmt or "vgc" in fmt:
            raise NotImplementedError("Đấu đôi/VGC chưa hỗ trợ — sẽ làm ở bước tiếp theo.")

        self.battle_format = battle_format
        self.opponent_mode = (opponent or "heuristic").strip().lower()
        self.request_timeout = request_timeout

        server_cfg = ServerConfiguration(
            server_url,
            "https://play.pokemonshowdown.com/action.php?",
        )
        # Showdown usernames must be <= 18 chars and cannot start with '_'
        acct_name = username.strip() or f"AILive{random.randint(1000, 9999)}"
        acct = AccountConfiguration(acct_name[:18], None)

        self.player = _LLMBridgePlayer(
            self,
            account_configuration=acct,
            battle_format=battle_format,
            max_concurrent_battles=1,
            server_configuration=server_cfg,
            start_timer_on_battle_start=False,
        )

        opp_acct = AccountConfiguration(f"OppBot{random.randint(1000, 9999)}", None)
        opp_kwargs: Dict[str, Any] = {
            "account_configuration": opp_acct,
            "battle_format": battle_format,
            "max_concurrent_battles": 1,
            "server_configuration": server_cfg,
            "start_timer_on_battle_start": False,
        }
        if self.opponent_mode == "heuristic":
            self.opponent: Optional[Player] = SimpleHeuristicsPlayer(**opp_kwargs)
        elif self.opponent_mode == "random":
            self.opponent = RandomPlayer(**opp_kwargs)
        elif self.opponent_mode == "maxpower":
            self.opponent = MaxBasePowerPlayer(**opp_kwargs)
        elif self.opponent_mode == "human":
            self.opponent = None
            print(
                f"[ShowdownGame] Chế độ đấu người! Mở http://localhost:8000 và thách đấu bot '{self.player.username}' ({battle_format}).",
                flush=True,
            )
        else:
            raise ValueError(
                f"Unknown showdown opponent '{opponent}'. Use heuristic, random, maxpower, or human."
            )

        self._font_title = _load_font(_FONT_CANDIDATES, 20)
        self._font_body = _load_font(_BODY_FONT_CANDIDATES, 15)
        self._font_small = _load_font(_BODY_FONT_CANDIDATES, 13)

        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._stopped = False
        self._pending: Optional[
            Tuple[AbstractBattle, Dict[str, SingleBattleOrder], asyncio.Future]
        ] = None
        self._current_battle: Optional[AbstractBattle] = None
        self._finished_result: Optional[Tuple[bool, str]] = None
        self._frame_cache: Optional[Image.Image] = None
        self._cached_version = -1
        self._state_version = 0
        self._last_events: List[str] = []
        self._prev_snap: Optional[Dict[str, Any]] = None
        self._last_battle_tag = ""

        self._bg_future = asyncio.run_coroutine_threadsafe(self._battle_forever(), POKE_LOOP)

    async def _battle_forever(self) -> None:
        while not self._stopped:
            try:
                if self.opponent is not None:
                    await self.player.battle_against(self.opponent, n_battles=1)
                else:
                    await self.player.accept_challenges(None, 1)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                if self._stopped:
                    break
                print(f"[ShowdownGame] Lỗi vòng đấu ({exc}), thử lại sau 1s...", flush=True)
                await asyncio.sleep(1.0)

    def _update_events_from_battle_unlocked(self, battle: AbstractBattle) -> None:
        me = battle.active_pokemon
        opp = battle.opponent_active_pokemon
        curr = {
            "me_sp": me.species if me else "",
            "me_hp": _hp_pct(me) if me else 0,
            "opp_sp": opp.species if opp else "",
            "opp_hp": _hp_pct(opp) if opp else 0,
        }
        prev = self._prev_snap
        if prev is not None:
            if curr["opp_sp"] and curr["opp_sp"] != prev["opp_sp"]:
                self._last_events.append(f"Địch tung {curr['opp_sp']} ra sân!")
            elif curr["opp_sp"] == prev["opp_sp"] and curr["opp_hp"] < prev["opp_hp"]:
                diff = prev["opp_hp"] - curr["opp_hp"]
                self._last_events.append(f"{curr['opp_sp']} địch mất {diff}% HP.")

            if curr["me_sp"] and curr["me_sp"] != prev["me_sp"]:
                self._last_events.append(f"Ta đổi sang {curr['me_sp']}.")
            elif curr["me_sp"] == prev["me_sp"] and curr["me_hp"] < prev["me_hp"]:
                diff = prev["me_hp"] - curr["me_hp"]
                self._last_events.append(f"{curr['me_sp']} của ta mất {diff}% HP.")
        elif me and opp:
            self._last_events.append(f"Bắt đầu: {me.species} vs {opp.species}!")

        self._last_events = self._last_events[-4:]
        self._prev_snap = curr

    def _publish_request(
        self,
        battle: AbstractBattle,
        label_map: Dict[str, SingleBattleOrder],
        fut: asyncio.Future,
    ) -> None:
        with self._cond:
            if self._stopped:
                fallback = next(iter(label_map), "")
                POKE_LOOP.call_soon_threadsafe(_safe_set_result, fut, fallback)
                return

            if battle.battle_tag != self._last_battle_tag:
                self._last_battle_tag = battle.battle_tag
                self._prev_snap = None
                self._last_events = []

            self._update_events_from_battle_unlocked(battle)
            self._pending = (battle, label_map, fut)
            self._current_battle = battle
            self._state_version += 1
            self._cond.notify_all()

    def _on_battle_finished(self, battle: AbstractBattle) -> None:
        with self._cond:
            won = bool(battle.won)
            opp_name = battle.opponent_username or "Đối thủ"
            alive = [m.species for m in battle.team.values() if not m.fainted]
            opp_seen = [m.species for m in battle.opponent_team.values()]
            summary = (
                f"{'Thắng' if won else 'Thua'} vs {opp_name} sau {battle.turn} lượt. "
                f"Đội ta còn: {', '.join(alive) or 'không còn'}; "
                f"đội địch: {', '.join(opp_seen) or 'chưa rõ'}."
            )
            self._finished_result = (won, summary)
            self._current_battle = battle
            self._last_events.append("Kết thúc: Chiến thắng!" if won else "Kết thúc: Thất bại.")
            self._last_events = self._last_events[-4:]
            self._state_version += 1
            self._cond.notify_all()

    def _format_battle(
        self,
        battle: AbstractBattle,
        label_map: Dict[str, SingleBattleOrder],
    ) -> str:
        opp_name = battle.opponent_username or "Đối thủ"
        lines: List[str] = [
            f"Định dạng: {self.battle_format} | Lượt {battle.turn} | Đối thủ: {opp_name}"
        ]

        me = battle.active_pokemon
        if me is not None:
            st = me.status.name if me.status else "-"
            boosts = [f"{k}{v:+d}" for k, v in (me.boosts or {}).items() if v]
            boost_str = f" | Boost: {' '.join(boosts)}" if boosts else ""
            extras: List[str] = []
            if me.item:
                extras.append(f"Item: {me.item}")
            if me.ability:
                extras.append(f"Ability: {me.ability}")
            extra_str = f" | {', '.join(extras)}" if extras else ""
            lines.append(
                f"TA: {me.species} ({_fmt_types(me)}) HP {_hp_pct(me)}% | Trạng thái: {st}{boost_str}{extra_str}"
            )

        opp = battle.opponent_active_pokemon
        if opp is not None:
            ost = opp.status.name if opp.status else "-"
            revealed = ", ".join(opp.moves.keys()) if opp.moves else "chưa rõ"
            lines.append(
                f"ĐỊCH: {opp.species} ({_fmt_types(opp)}) HP {_hp_pct(opp)}% | Trạng thái: {ost} | Chiêu đã lộ: {revealed}"
            )
        else:
            lines.append("ĐỊCH: Chưa có Pokémon trên sân")

        move_lines: List[str] = []
        switch_parts: List[str] = []
        for label, order in label_map.items():
            if isinstance(order.order, Move):
                mv = order.order
                mtype = mv.type.name if mv.type else "?"
                if mv.category == MoveCategory.STATUS:
                    desc = f"{mtype} | Chiêu trạng thái | PP {mv.current_pp}/{mv.max_pp}"
                else:
                    cat_name = "Vật lý" if mv.category == MoveCategory.PHYSICAL else "Đặc biệt"
                    acc = mv.accuracy
                    acc_str = "100%" if (acc is True or acc >= 1.0) else f"{int(round(float(acc) * 100))}%"
                    eff_str = ""
                    if opp is not None:
                        mult = opp.damage_multiplier(mv)
                        eff_str = " | MIỄN NHIỄM" if mult == 0 else f" | Hiệu quả x{mult:g} với địch"
                    desc = f"{mtype} | {cat_name} | BP {mv.base_power} | Chính xác {acc_str} | PP {mv.current_pp}/{mv.max_pp}{eff_str}"
                tera_tag = " [TERA]" if order.terastallize else ""
                move_lines.append(f"- {label}{tera_tag} | {desc}")
            elif isinstance(order.order, Pokemon):
                mon = order.order
                hp_txt = "ngất" if mon.fainted else f"{_hp_pct(mon)}%"
                switch_parts.append(f"{mon.species} {hp_txt} ({_fmt_types(mon)})")

        if move_lines:
            lines.append("Chiêu khả dụng:\n" + "\n".join(move_lines))
        if switch_parts:
            lines.append("Dự bị: " + " | ".join(switch_parts))

        if battle.opponent_team:
            opp_roster = [
                f"{m.species}({'ngất' if m.fainted else str(_hp_pct(m)) + '%'})"
                for m in battle.opponent_team.values()
            ]
            lines.append("Đội địch đã thấy: " + ", ".join(opp_roster))

        field_bits: List[str] = []
        if battle.weather:
            field_bits.append("Thời tiết: " + ", ".join(w.name for w in battle.weather))
        if battle.fields:
            field_bits.append("Sân: " + ", ".join(f.name for f in battle.fields))
        if battle.side_conditions:
            field_bits.append("Bẫy ta: " + ", ".join(s.name for s in battle.side_conditions))
        if battle.opponent_side_conditions:
            field_bits.append("Bẫy địch: " + ", ".join(s.name for s in battle.opponent_side_conditions))
        if field_bits:
            lines.append(" | ".join(field_bits))

        if self._last_events:
            lines.append("Diễn biến gần đây: " + " ; ".join(self._last_events))

        if me is not None:
            tera_type = me.tera_type.name if me.tera_type else "?"
            tera_avail = f"Có ({tera_type})" if battle.can_tera else "Không"
            lines.append(f"Có thể Terastallize: {tera_avail}")

        return "\n".join(lines)

    def observe(self) -> Observation:
        with self._cond:
            if not self._stopped and self._pending is None and self._finished_result is None:
                self._cond.wait(timeout=self.request_timeout)

            if self._finished_result is not None and self._pending is None:
                return Observation(text=self._finished_result[1], legal_actions=[], done=True)

            if self._pending is not None:
                battle, label_map, _ = self._pending
                text = self._format_battle(battle, label_map)
                return Observation(
                    text=text,
                    legal_actions=list(label_map.keys()),
                    done=False,
                    info={"turn": battle.turn, "battle_tag": battle.battle_tag},
                )

            return Observation(
                text="Đang chờ trận đấu/đối thủ...",
                legal_actions=[],
                info={"waiting": True},
            )

    def step(self, action: str) -> Observation:
        with self._cond:
            if self._pending is None:
                return self.observe()

            _, label_map, fut = self._pending
            self._pending = None
            chosen = action if action in label_map else next(iter(label_map))
            self._last_events.append(f"Ta chọn: {chosen}")
            self._last_events = self._last_events[-4:]
            self._state_version += 1
            POKE_LOOP.call_soon_threadsafe(_safe_set_result, fut, chosen)

            deadline = time.monotonic() + 60.0
            while not self._stopped and self._pending is None and self._finished_result is None:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                self._cond.wait(timeout=rem)

            return self.observe()

    def result(self) -> Optional[Tuple[bool, str]]:
        with self._lock:
            return self._finished_result

    def reset(self) -> Observation:
        with self._lock:
            self._finished_result = None
            self._last_events = []
            self._prev_snap = None
            self._state_version += 1
        return self.observe()

    def _snapshot_for_frame(self) -> Dict[str, Any]:
        with self._lock:
            if self._frame_cache is not None and self._cached_version == self._state_version:
                return {"cached": self._frame_cache}
            battle = self._current_battle
            snap: Dict[str, Any] = {
                "cached": None,
                "version": self._state_version,
                "has_battle": battle is not None,
                "events": list(self._last_events),
                "format": self.battle_format,
            }
            if battle is not None:
                me = battle.active_pokemon
                opp = battle.opponent_active_pokemon
                snap.update(
                    {
                        "turn": battle.turn,
                        "opp_name": battle.opponent_username or "Đối thủ",
                        "me_name": me.species if me else "---",
                        "me_types": _fmt_types(me) if me else "",
                        "me_hp": _hp_pct(me) if me else 0,
                        "me_status": me.status.name if (me and me.status) else "",
                        "opp_sp": opp.species if opp else "???",
                        "opp_types": _fmt_types(opp) if opp else "",
                        "opp_hp": _hp_pct(opp) if opp else 0,
                        "opp_status": opp.status.name if (opp and opp.status) else "",
                        "me_dots": [
                            "dead" if m.fainted else "alive"
                            for m in list(battle.team.values())[:6]
                        ],
                        "opp_dots": [
                            "dead" if m.fainted else "alive"
                            for m in list(battle.opponent_team.values())[:6]
                        ],
                    }
                )
            return snap

    def get_frame(self) -> Image.Image:
        snap = self._snapshot_for_frame()
        if snap["cached"] is not None:
            return snap["cached"]

        w, h = 640, 480
        img = Image.new("RGB", (w, h), (15, 23, 42))
        draw = ImageDraw.Draw(img)

        if not snap["has_battle"]:
            draw.rounded_rectangle([40, 170, w - 40, 310], radius=14, fill=(20, 30, 48), outline=(56, 189, 248), width=2)
            draw.text((130, 212), "ĐANG CHỜ TRẬN SHOWDOWN...", font=self._font_title, fill=(56, 189, 248))
            hint = f"Format: {snap['format']} | Đối thủ: {self.opponent_mode}"
            draw.text((140, 254), hint, font=self._font_body, fill=(203, 213, 225))
        else:
            draw.rectangle([0, 0, w, 52], fill=(17, 24, 39))
            header = f"{snap['format']} • LƯỢT {snap['turn']} • VS {snap['opp_name']}"
            draw.text((18, 15), header, font=self._font_body, fill=(56, 189, 248))

            # Enemy card (top-right)
            draw.rounded_rectangle([290, 68, 618, 192], radius=12, fill=(30, 41, 59), outline=(248, 113, 113), width=2)
            draw.text((308, 80), f"ĐỊCH: {snap['opp_sp']}", font=self._font_title, fill=(248, 250, 252))
            meta_opp = f"{snap['opp_types']}" + (f" [{snap['opp_status']}]" if snap["opp_status"] else "")
            draw.text((308, 108), meta_opp, font=self._font_small, fill=(248, 180, 180))
            draw.rounded_rectangle([308, 132, 596, 150], radius=6, fill=(15, 23, 42))
            if snap["opp_hp"] > 0:
                draw.rounded_rectangle([308, 132, 308 + int(288 * snap["opp_hp"] / 100), 150], radius=6, fill=(239, 68, 68))
            draw.text((308, 158), f"HP: {snap['opp_hp']}%", font=self._font_small, fill=(203, 213, 225))
            for i in range(6):
                dot_state = snap["opp_dots"][i] if i < len(snap["opp_dots"]) else "unknown"
                col = (52, 211, 153) if dot_state == "alive" else (239, 68, 68) if dot_state == "dead" else (71, 85, 105)
                dx = 486 + i * 18
                draw.ellipse([dx, 160, dx + 12, 172], fill=col)

            # Player card (bottom-left)
            draw.rounded_rectangle([22, 208, 350, 332], radius=12, fill=(30, 41, 59), outline=(52, 211, 153), width=2)
            draw.text((40, 220), f"TA: {snap['me_name']}", font=self._font_title, fill=(248, 250, 252))
            meta_me = f"{snap['me_types']}" + (f" [{snap['me_status']}]" if snap["me_status"] else "")
            draw.text((40, 248), meta_me, font=self._font_small, fill=(167, 243, 208))
            draw.rounded_rectangle([40, 272, 328, 290], radius=6, fill=(15, 23, 42))
            if snap["me_hp"] > 0:
                hp_col = (16, 185, 129) if snap["me_hp"] > 40 else (245, 158, 11)
                draw.rounded_rectangle([40, 272, 40 + int(288 * snap["me_hp"] / 100), 290], radius=6, fill=hp_col)
            draw.text((40, 298), f"HP: {snap['me_hp']}%", font=self._font_small, fill=(203, 213, 225))
            for i in range(6):
                dot_state = snap["me_dots"][i] if i < len(snap["me_dots"]) else "unknown"
                col = (52, 211, 153) if dot_state == "alive" else (239, 68, 68) if dot_state == "dead" else (71, 85, 105)
                dx = 218 + i * 18
                draw.ellipse([dx, 300, dx + 12, 312], fill=col)

            # Battle log box
            draw.rounded_rectangle([22, 348, 618, 462], radius=12, fill=(10, 15, 28), outline=(56, 189, 248), width=2)
            draw.text((38, 358), "NHẬT KÝ SHOWDOWN", font=self._font_small, fill=(56, 189, 248))
            events = snap["events"][-4:]
            for idx, ev in enumerate(events):
                draw.text((38, 380 + idx * 19), ev[:64], font=self._font_small, fill=(241, 245, 249))

        with self._lock:
            self._frame_cache = img
            self._cached_version = snap["version"]
            return img

    def close(self) -> None:
        with self._cond:
            self._stopped = True
            if self._pending is not None:
                _, label_map, fut = self._pending
                self._pending = None
                POKE_LOOP.call_soon_threadsafe(_safe_set_result, fut, next(iter(label_map), ""))
            self._cond.notify_all()

        if self._bg_future is not None and not self._bg_future.done():
            self._bg_future.cancel()

        for p in (self.player, self.opponent):
            if p is not None:
                try:
                    asyncio.run_coroutine_threadsafe(p.ps_client.stop_listening(), POKE_LOOP).result(timeout=5)
                except Exception:
                    pass
