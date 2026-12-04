"""Pokémon Showdown singles adapter using poke-env implementing BaseGame."""

import asyncio
import json
import os
from pathlib import Path
import random
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image, ImageDraw

from poke_env.battle.abstract_battle import AbstractBattle
from poke_env.battle.effect import Effect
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
from poke_env.ps_client.server_configuration import (
    ServerConfiguration,
    ShowdownServerConfiguration,
)
from poke_env.teambuilder import ConstantTeambuilder

from src.game import (
    _BODY_FONT_CANDIDATES,
    _FONT_CANDIDATES,
    BaseGame,
    Observation,
    _load_font,
)
from src.battle_scouting import (
    diff_opponent_reveals,
    format_scouting_sheet,
    snapshot_opponent_team,
)
from src.persona import DEFAULT_PERSONA
from src.pokedex_knowledge import (
    _norm_id,
    best_move_summary,
    compare_speed,
    defensive_risk,
    describe_ability,
    describe_item,
    effective_move_multiplier,
    fmt_move_effects,
    fmt_stats_brief,
    known_item,
    safe_move_priority,
)
from src.tactical_engine import (
    TacticalReport,
    analyze_battle_tactics,
    classify_own_team_roles,
)


def _safe_set_result(fut: asyncio.Future, value: str) -> None:
    if not fut.done():
        fut.set_result(value)


def _unpack_pending(pending: Any) -> Tuple[Any, Any, Any, int]:
    """Unpack a 3-tuple (legacy test fixture) or 4-tuple _pending entry."""
    if len(pending) >= 4:
        return pending[0], pending[1], pending[2], int(pending[3])
    return pending[0], pending[1], pending[2], 0


_RAW_VOLATILE_EFFECTS: Tuple[Tuple[str, str], ...] = (
    ("LEECH_SEED", "Leech Seed"),
    ("SUBSTITUTE", "Substitute"),
    ("TAUNT", "Taunt"),
    ("ENCORE", "Encore"),
    ("YAWN", "Yawn"),
    ("CONFUSION", "Confusion"),
    ("DISABLE", "Disable"),
    ("TORMENT", "Torment"),
    ("HEAL_BLOCK", "Heal Block"),
    ("CURSE", "Curse"),
    ("PERISH1", "Perish 1"),
    ("PERISH2", "Perish 2"),
    ("PERISH3", "Perish 3"),
    ("DESTINY_BOND", "Destiny Bond"),
    ("FOCUS_ENERGY", "Focus Energy"),
    ("MAGNET_RISE", "Magnet Rise"),
    ("PROTOSYNTHESIS", "Protosynthesis"),
    ("QUARK_DRIVE", "Quark Drive"),
)
_VOLATILE_EFFECT_LABELS: Tuple[Tuple[Effect, str], ...] = tuple(
    (getattr(Effect, attr), label)
    for attr, label in _RAW_VOLATILE_EFFECTS
    if getattr(Effect, attr, None) is not None
)
_CHOICE_ITEMS_SET = frozenset({"choiceband", "choicespecs", "choicescarf"})
_BENCH_REMOVAL_IDS = frozenset({"defog", "rapidspin", "courtchange", "mortalspin", "tidyup"})
_BENCH_HEAL_IDS = frozenset(
    {
        "recover", "roost", "softboiled", "synthesis", "morningsun",
        "moonlight", "slackoff", "shoreup", "milkdrink", "strengthsap", "wish",
    }
)
_SIDE_LAYER_NAMES = frozenset({"SPIKES", "TOXIC_SPIKES"})
_SIDE_TIMED_DURATIONS: Dict[str, int] = {
    "TAILWIND": 4,
    "REFLECT": 5,
    "LIGHT_SCREEN": 5,
    "AURORA_VEIL": 5,
}

_CANT_REASON_LABELS: Dict[str, str] = {
    "par": "tê liệt",
    "slp": "đang ngủ",
    "frz": "đóng băng",
    "flinch": "bị flinch",
}


def _clean_proto_ident(ident: str) -> str:
    txt = str(ident or "").strip()
    return txt.split(": ", 1)[-1].strip() if ": " in txt else txt


def _fmt_active_effects(mon: Optional[Pokemon]) -> str:
    """Format notable active volatile effects for battle observation text."""
    if mon is None:
        return ""
    effects = getattr(mon, "effects", None) or {}
    if not effects:
        return ""
    names = [label for ef, label in _VOLATILE_EFFECT_LABELS if ef in effects]
    return f"[{', '.join(names)}]" if names else ""


def _is_mon_terastallized(mon: Optional[Pokemon]) -> bool:
    if mon is None:
        return False
    return bool(getattr(mon, "is_terastallized", False) or getattr(mon, "terastallized", False))


def _fmt_side_conditions(sc_map: Optional[Dict[Any, Any]], current_turn: int) -> str:
    """Format side conditions with stack counts (Spikes/Toxic Spikes) or remaining turns."""
    if not sc_map:
        return ""
    parts: List[str] = []
    cur_t = int(current_turn or 0)
    for sc, val in sc_map.items():
        name = getattr(sc, "name", None) or str(sc)
        if name in _SIDE_LAYER_NAMES and isinstance(val, (int, float)) and int(val) > 0:
            parts.append(f"{name} x{int(val)}")
        elif name in _SIDE_TIMED_DURATIONS and cur_t > 0 and isinstance(val, (int, float)) and 0 < int(val) <= cur_t:
            dur = _SIDE_TIMED_DURATIONS[name]
            rem = max(1, min(dur, dur - (cur_t - int(val))))
            parts.append(f"{name} (~{rem} lượt)")
        else:
            parts.append(name)
    return ", ".join(parts)


def _fmt_timed_conditions(
    cond_map: Optional[Dict[Any, Any]],
    current_turn: int,
    default_duration: int = 5,
) -> str:
    """Format active weather/field conditions with estimated remaining turns."""
    if not cond_map:
        return ""
    parts: List[str] = []
    cur_t = int(current_turn or 0)
    for cond, val in cond_map.items():
        name = getattr(cond, "name", None) or str(cond)
        if cur_t > 0 and isinstance(val, (int, float)) and 0 < int(val) <= cur_t:
            rem = max(1, min(default_duration, default_duration - (cur_t - int(val))))
            parts.append(f"{name} (~{rem} lượt)")
        else:
            parts.append(name)
    return ", ".join(parts)


def _fmt_bench_utility_tags(mon: Optional[Pokemon]) -> str:
    """Return compact utility role tags (Phá bẫy / Hồi máu / Ưu tiên) for a reserve Pokémon."""
    if mon is None:
        return ""
    moves = (getattr(mon, "moves", None) or {}).values()
    if not moves:
        return ""
    has_removal = False
    has_heal = False
    has_prio = False
    for mv in moves:
        mid = _norm_id(getattr(mv, "id", ""))
        if mid in _BENCH_REMOVAL_IDS:
            has_removal = True
        if mid in _BENCH_HEAL_IDS or float(getattr(mv, "heal", 0) or 0) > 0:
            has_heal = True
        if getattr(mv, "category", None) != MoveCategory.STATUS and safe_move_priority(mv) > 0:
            has_prio = True
    tags: List[str] = []
    if has_removal:
        tags.append("Phá bẫy")
    if has_heal:
        tags.append("Hồi máu")
    if has_prio:
        tags.append("Ưu tiên")
    return "Tiện ích: " + "/".join(tags) if tags else ""


def _extract_protocol_failure_events(
    raw_msgs: Any,
    start_idx: int,
    *,
    player_role: str = "",
) -> Tuple[List[str], int]:
    """Scan newly arrived Showdown _replay_data messages for opponent moves and move failures/immunities/misses."""
    msgs = list(raw_msgs or ())
    total = len(msgs)
    cursor = max(0, min(int(start_idx), total))
    if cursor >= total:
        return ([], total)

    last_move = ""
    last_actor = ""
    for msg in msgs[max(0, cursor - 2) : cursor]:
        parts = [str(p) for p in msg if p is not None]
        if parts and parts[0] == "":
            parts = parts[1:]
        if parts and parts[0] == "move" and len(parts) >= 3:
            last_actor = _clean_proto_ident(parts[1])
            last_move = parts[2].strip()

    role_clean = (player_role or "").strip()
    events: List[str] = []
    for msg in msgs[cursor:]:
        if not msg:
            continue
        parts = [str(p) for p in msg if p is not None]
        if parts and parts[0] == "":
            parts = parts[1:]
        if not parts:
            continue
        tag = parts[0]
        if tag == "move" and len(parts) >= 3:
            raw_ident = parts[1].strip()
            last_actor = _clean_proto_ident(raw_ident)
            last_move = parts[2].strip()
            if role_clean and raw_ident and not raw_ident.startswith(role_clean):
                events.append(f"{last_actor} địch dùng {last_move}.")
        elif tag == "-fail":
            target = _clean_proto_ident(parts[1]) if len(parts) > 1 else ""
            reason = parts[2].strip() if len(parts) > 2 and not parts[2].startswith("[") else ""
            suffix = f" [{reason}]" if reason else ""
            if last_move:
                who = last_actor or target
                events.append(f"Chiêu {last_move} ({who}) thất bại (But it failed!){suffix}!")
            else:
                events.append(f"Chiêu trên {target or 'sân'} thất bại (But it failed!){suffix}!")
        elif tag == "-immune":
            target = _clean_proto_ident(parts[1]) if len(parts) > 1 else "đối thủ"
            if last_move:
                events.append(f"Chiêu {last_move} vô hiệu/miễn nhiễm trước {target} (It doesn't affect...)!")
            else:
                events.append(f"{target} miễn nhiễm với chiêu vừa đánh!")
        elif tag == "-miss":
            actor = _clean_proto_ident(parts[1]) if len(parts) > 1 else (last_actor or "Pokémon")
            if last_move:
                events.append(f"Chiêu {last_move} của {actor} đánh hụt (missed)!")
            else:
                events.append(f"{actor} đánh hụt (missed)!")
        elif tag in ("cant", "-cant"):
            actor = _clean_proto_ident(parts[1]) if len(parts) > 1 else "Pokémon"
            reason = parts[2].strip() if len(parts) > 2 else ""
            reason_lbl = _CANT_REASON_LABELS.get(reason, reason or "bị cản trở")
            events.append(f"{actor} không thể ra chiêu ({reason_lbl})!")

    return (events, total)


def _resolve_showdown_username(username: str = "") -> str:
    """Resolve valid Showdown player username (<=18 chars, no leading '_') defaulting to '<Persona>Bot'."""
    default_nick = f"{DEFAULT_PERSONA.name}Bot"
    clean = (username or "").strip().lstrip("_")
    if not clean:
        clean = default_nick.lstrip("_") or "AriaBot"
    return clean[:18]


def _build_opponent_username() -> str:
    """Build a compact, clearly distinct bot opponent username for Showdown battles."""
    return f"RivalBot{random.randint(10, 99)}"


_OFFICIAL_SERVER_ALIASES = frozenset(
    {"official", "showdown", "play.pokemonshowdown.com", "https://play.pokemonshowdown.com"}
)
_LOCAL_SERVER_ALIASES = frozenset({"local", "localhost"})
_RANDOM_FORMAT_TOKENS = ("random", "factory", "challengecup", "hackmonscup")


def _resolve_server_configuration(server_url: str) -> ServerConfiguration:
    """Resolve user server input ('official', 'local', or ws/wss URL) into poke-env ServerConfiguration."""
    raw = (server_url or "").strip()
    low = raw.lower().rstrip("/")
    if low in _OFFICIAL_SERVER_ALIASES:
        return ShowdownServerConfiguration
    if not raw or low in _LOCAL_SERVER_ALIASES:
        return ServerConfiguration(
            "ws://localhost:8000/showdown/websocket",
            "https://play.pokemonshowdown.com/action.php?",
        )
    return ServerConfiguration(raw, "https://play.pokemonshowdown.com/action.php?")


def _is_official_server_url(server_url: str) -> bool:
    """Return True if the resolved Showdown server points to official Pokémon Showdown."""
    ws_url = _resolve_server_configuration(server_url).websocket_url.lower()
    if "localhost" in ws_url or "127.0.0.1" in ws_url:
        return False
    return "psim.us" in ws_url or "pokemonshowdown.com" in ws_url


def _format_requires_team(battle_format: str) -> bool:
    """Return True if the Singles format requires a user-provided custom team."""
    fmt = (battle_format or "").strip().lower()
    return not any(tok in fmt for tok in _RANDOM_FORMAT_TOKENS)


def _load_custom_team(team_path: str) -> str:
    """Validate and parse a Showdown/Pokepaste team file into a packed Showdown team string."""
    clean_path = (team_path or "").strip()
    if not clean_path or not os.path.isfile(clean_path):
        raise ValueError(f"Không tìm thấy tệp đội hình: '{clean_path or '(trống)'}'.")
    try:
        raw = Path(clean_path).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ValueError(f"Không thể đọc tệp đội hình '{clean_path}': {exc}") from exc
    if not raw:
        raise ValueError(f"Tệp đội hình '{clean_path}' đang rỗng.")
    try:
        tb = ConstantTeambuilder(raw)
    except Exception as exc:
        raise ValueError(f"Đội hình trong '{clean_path}' không đúng định dạng Showdown/Pokepaste: {exc}") from exc
    mons = getattr(tb, "team", None) or []
    packed = (tb.yield_team() or "").strip()
    if not mons or not packed or not all(
        (getattr(m, "species", None) or getattr(m, "nickname", None)) and getattr(m, "moves", None)
        for m in mons
    ):
        raise ValueError(f"Đội hình trong '{clean_path}' không chứa Pokémon hợp lệ.")
    return packed


def _select_teampreview_order(battle: AbstractBattle) -> str:
    """Choose a deterministic valid lead order for Singles Team Preview."""
    team_mons = list((getattr(battle, "team", None) or {}).values())
    if not team_mons:
        return "/team 123456"

    opp_mons = list((getattr(battle, "opponent_team", None) or {}).values())
    scored: List[Tuple[float, int]] = []
    for idx, mon in enumerate(team_mons, start=1):
        spe = float((getattr(mon, "base_stats", None) or {}).get("spe", 0) or 0)
        score = spe * 0.01
        for opp in opp_mons:
            risk = defensive_risk(mon, opp)
            if "miễn nhiễm" in risk:
                score += 2.0
            elif "kháng" in risk:
                score += 0.8
            elif "yếu" in risk:
                score -= 1.2
            best = best_move_summary(mon, opp)
            if "x4" in best:
                score += 1.5
            elif "x2" in best:
                score += 0.7
        scored.append((score, -idx))

    best_lead = -max(scored)[1]
    order = [best_lead] + [i for i in range(1, len(team_mons) + 1) if i != best_lead]
    for i in order:
        team_mons[i - 1]._selected_in_teampreview = True
    return "/team " + "".join(str(i) for i in order)


def _extract_fatal_server_error(message: str) -> str:
    """Detect fatal Showdown server auth/team/ladder errors from a raw websocket frame."""
    for line in (message or "").splitlines():
        if line.startswith("|nametaken|"):
            return "Đăng nhập Pokémon Showdown thất bại (tên tài khoản không hợp lệ hoặc sai mật khẩu)."
        if line.startswith("|popup|"):
            low = line.lower()
            if any(tok in low for tok in ("team was rejected", "your team", "not allowed", "invalid team", "banned")):
                return "Đội hình cố định bị máy chủ Showdown từ chối do không hợp lệ với thể thức."
            if any(tok in low for tok in ("wrong password", "login", "registered", "throttle", "locked")):
                return "Máy chủ Showdown từ chối xác thực tài khoản hoặc giới hạn tìm trận."
    return ""


def _is_chat_protocol_line(line: str) -> bool:
    """Return True if a Showdown protocol line is a chat message from players."""
    return (line or "").startswith(("|c|", "|c:|", "|chat|"))


def _extract_updatesearch_games(message: str) -> List[str]:
    """Extract active battle room tags from a Showdown |updatesearch|{...} frame."""
    tags: List[str] = []
    for line in (message or "").splitlines():
        if not line.startswith("|updatesearch|"):
            continue
        raw_json = line[len("|updatesearch|") :]
        try:
            payload = json.loads(raw_json)
        except (TypeError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        games = payload.get("games")
        if isinstance(games, dict):
            for key in games:
                k = str(key or "").strip()
                if k.startswith("battle-") and k not in tags:
                    tags.append(k)
    return tags


def _is_unexpected_opponent_init(
    split_messages: List[List[str]], expected_opponent: str
) -> bool:
    """Return True if battle |player| headers list 2+ players without expected_opponent."""
    exp = _norm_id(expected_opponent)
    if not exp:
        return False
    players: List[str] = []
    for msg in split_messages or ():
        if len(msg) >= 4 and msg[1] == "player":
            name = _norm_id(msg[3])
            if name and name not in players:
                players.append(name)
    return len(players) >= 2 and exp not in players


def _fmt_types(mon: Pokemon) -> str:
    names = [t.name for t in (mon.types or []) if t is not None]
    return "/".join(names) if names else "?"


def _hp_pct(mon: Pokemon) -> int:
    return max(0, min(100, int(round(float(mon.current_hp_fraction or 0.0) * 100))))


def _build_label_map(valid_orders: List[Any]) -> Dict[str, SingleBattleOrder]:
    """Build legal action label map with Move orders before Switch orders (incl. Mega/Z-Move/Tera)."""
    filtered = [
        o
        for o in valid_orders
        if isinstance(o, SingleBattleOrder)
        and isinstance(o.order, (Move, Pokemon))
        and not o.dynamax
    ]
    move_orders = [o for o in filtered if isinstance(o.order, Move)]
    switch_orders = [o for o in filtered if isinstance(o.order, Pokemon)]

    label_map: Dict[str, SingleBattleOrder] = {}
    for order in move_orders + switch_orders:
        if isinstance(order.order, Move):
            suffix = ""
            if getattr(order, "mega", False):
                suffix += "+mega"
            if getattr(order, "z_move", False):
                suffix += "+zmove"
            if getattr(order, "terastallize", False):
                suffix += "+tera"
            label = f"move:{order.order.id}{suffix}"
        else:
            label = f"switch:{order.order.species}"
        if label not in label_map:
            label_map[label] = order
    return label_map


class _LLMBridgePlayer(Player):
    """Internal poke-env Player bridging async choose_move requests to ShowdownGame."""

    def __init__(self, game: "ShowdownGame", **kwargs: Any) -> None:
        filtered_kwargs = {k: v for k, v in kwargs.items() if k != "start_listening"}
        super().__init__(start_listening=False, **filtered_kwargs)
        self._game = game
        orig_handle_message = self.ps_client._handle_message

        async def _guarded_handle_message(message: str) -> Any:
            fatal = _extract_fatal_server_error(message)
            if fatal:
                self._game._set_fatal_error(fatal)
                return None
            if not self._game._accepting_battles:
                stale = _extract_updatesearch_games(message)
                if stale:
                    with self._game._lock:
                        self._game._stale_battle_tags.update(stale)
            try:
                return await orig_handle_message(message)
            except Exception as exc:
                if "|challstr|" in (message or ""):
                    self._game._set_fatal_error(
                        "Không thể đăng nhập Pokémon Showdown (kiểm tra tên tài khoản, mật khẩu hoặc kết nối)."
                    )
                    return None
                raise exc

        self.ps_client._handle_message = _guarded_handle_message  # type: ignore[method-assign]

        async def _listen_with_reconnect() -> None:
            reconnect_attempt = 0
            while not self._game._stopped and not self._game._fatal_error:
                started_at = time.monotonic()
                await self.ps_client.listen()
                if self._game._stopped or self._game._fatal_error:
                    break
                if (time.monotonic() - started_at) >= 15.0:
                    reconnect_attempt = 0
                reconnect_attempt += 1
                delay = min(15.0, 2.0 * reconnect_attempt)
                self.ps_client.logged_in.clear()
                self._game._on_websocket_disconnected()
                print(
                    f"[ShowdownGame] Mất kết nối WebSocket ({self.username}), "
                    f"tự động kết nối lại sau {delay:.0f}s (lần {reconnect_attempt})...",
                    flush=True,
                )
                await asyncio.sleep(delay)

        self.ps_client._listening_coroutine = asyncio.run_coroutine_threadsafe(
            _listen_with_reconnect(), self.ps_client.loop
        )

    def teampreview(self, battle: AbstractBattle) -> str:
        return _select_teampreview_order(battle)

    async def _handle_battle_message(self, split_messages: List[List[str]]) -> None:
        battle_tag = (
            split_messages[0][0][1:]
            if (split_messages and split_messages[0] and split_messages[0][0].startswith(">"))
            else ""
        )
        is_stale = False
        if battle_tag:
            with self._game._lock:
                if (
                    not self._game._accepting_battles
                    or battle_tag in self._game._stale_battle_tags
                ):
                    is_stale = True
            if (
                not is_stale
                and self._game.opponent is not None
                and battle_tag not in self._battles
                and _is_unexpected_opponent_init(split_messages, self._game.opponent.username)
            ):
                is_stale = True

        if is_stale:
            await self._game._forfeit_stale_room(battle_tag, join_first=False)
            return
        await super()._handle_battle_message(split_messages)

    async def choose_move(self, battle: AbstractBattle) -> BattleOrder:
        label_map = _build_label_map(battle.valid_orders)
        if not label_map:
            return self.choose_default_move()

        fut = asyncio.get_running_loop().create_future()
        token = self._game._publish_request(battle, label_map, fut)
        timeout_sec = self._game.turn_timeout_sec
        if timeout_sec > 0:
            try:
                chosen_label = await asyncio.wait_for(fut, timeout=timeout_sec)
            except asyncio.TimeoutError:
                fallback_label = self._game._expire_pending_request(token)
                chosen_label = fallback_label or next(iter(label_map))
                print(
                    f"[ShowdownGame] Quá thời gian lượt ({timeout_sec:.0f}s), chọn nhanh: {chosen_label}",
                    flush=True,
                )
        else:
            chosen_label = await fut
        return label_map.get(chosen_label) or self.choose_default_move()

    def _battle_finished_callback(self, battle: AbstractBattle) -> None:
        self._game._on_battle_finished(battle)


class ShowdownGame(BaseGame):
    """Connects GameAgent to a Pokémon Showdown server (singles random & custom-team formats)."""

    def __init__(
        self,
        battle_format: str = "gen9randombattle",
        opponent: str = "heuristic",
        server_url: str = "ws://localhost:8000/showdown/websocket",
        username: str = "",
        password: str = "",
        team_path: str = "",
        request_timeout: float = 2.0,
        post_battle_delay_sec: float = 0.0,
        turn_timeout_sec: float = 0.0,
        ladder_cooldown_sec: float = 5.0,
        max_battles: int = 0,
        nn_policy: Optional[Any] = None,
    ) -> None:
        fmt = (battle_format or "gen9randombattle").strip().lower()
        if "doubles" in fmt or "vgc" in fmt:
            raise NotImplementedError("Đấu đôi/VGC chưa hỗ trợ — sẽ làm ở bước tiếp theo.")

        self.battle_format = battle_format
        self.opponent_mode = (opponent or "heuristic").strip().lower()
        self.request_timeout = request_timeout
        self.post_battle_delay_sec = max(0.0, float(post_battle_delay_sec))
        self.ladder_cooldown_sec = max(1.0, float(ladder_cooldown_sec)) if self.opponent_mode == "ladder" else 0.0
        if turn_timeout_sec > 0:
            self.turn_timeout_sec = float(turn_timeout_sec)
        elif self.opponent_mode == "ladder":
            self.turn_timeout_sec = 45.0
        else:
            self.turn_timeout_sec = 0.0
        self.max_battles = max(0, int(max_battles))
        self._next_battle_after: float = 0.0

        self._font_title = _load_font(_FONT_CANDIDATES, 20)
        self._font_body = _load_font(_BODY_FONT_CANDIDATES, 15)
        self._font_small = _load_font(_BODY_FONT_CANDIDATES, 13)

        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._stopped = False
        self._accepting_battles = False
        self._stale_battle_tags: set[str] = set()
        self._forfeited_stale_tags: set[str] = set()
        self._pending: Optional[
            Tuple[AbstractBattle, Dict[str, SingleBattleOrder], asyncio.Future, int]
        ] = None
        self._pending_token: int = 0
        self._last_observed_token: int = 0
        self._pending_fallback_action: str = ""
        self._timed_out_tokens: set[int] = set()
        self._completed_battles: int = 0
        self._fatal_error: str = ""
        self._battle_task: Optional[asyncio.Task[Any]] = None
        self._searching_ladder: bool = False
        self._current_battle: Optional[AbstractBattle] = None
        self._finished_result: Optional[Tuple[bool, str]] = None
        self._frame_cache: Optional[Image.Image] = None
        self._cached_version = -1
        self._state_version = 0
        self._last_events: List[str] = []
        self._battle_log: List[str] = []
        self._opp_snap: Dict[str, Dict[str, Any]] = {}
        self._my_fainted: set[str] = set()
        self._prev_snap: Optional[Dict[str, Any]] = None
        self._last_battle_tag = ""
        self._replay_log_cursor = 0
        self._last_chosen_action = ""
        self._recent_chosen_actions: List[str] = []
        self._opp_switched_last_turn: bool = False
        self._win_con: Tuple[str, ...] = ()
        self._sack: Tuple[str, ...] = ()
        self._has_team_plan: bool = False
        self._broken_wincon_reported: set[str] = set()
        self._seen_opp_for_plan: set[str] = set()
        self._endgame_replanned: bool = False
        self._nn_policy = nn_policy
        self._pending_rl_obs: Optional[Tuple[List[str], Dict[str, List[float]], Dict[str, float]]] = None
        self._battle_rl_steps: List[Dict[str, Any]] = []

        server_cfg = _resolve_server_configuration(server_url)
        clean_password = (password or "").strip()

        if self.opponent_mode == "ladder" and _is_official_server_url(server_url):
            if not (username or "").strip() or not clean_password:
                raise ValueError(
                    "Đấu Rank trên máy chủ Pokémon Showdown chính thức cần cấu hình cả SHOWDOWN_USERNAME và SHOWDOWN_PASSWORD."
                )

        loaded_team: Optional[str] = None
        if _format_requires_team(battle_format):
            if not (team_path or "").strip():
                raise ValueError(
                    f"Thể thức '{battle_format}' yêu cầu đội hình cố định. Hãy cấu hình SHOWDOWN_TEAM_PATH hoặc truyền --team."
                )
            loaded_team = _load_custom_team(team_path)
        elif (team_path or "").strip():
            loaded_team = _load_custom_team(team_path)

        self.opponent: Optional[Player] = None
        opp_acct = AccountConfiguration(_build_opponent_username(), None)
        opp_kwargs: Dict[str, Any] = {
            "account_configuration": opp_acct,
            "battle_format": battle_format,
            "max_concurrent_battles": 1,
            "server_configuration": server_cfg,
            "start_timer_on_battle_start": False,
            "open_timeout": 30.0,
            "ping_interval": 30.0,
            "ping_timeout": 60.0,
        }
        if self.opponent_mode == "heuristic":
            self.opponent = SimpleHeuristicsPlayer(**opp_kwargs)
        elif self.opponent_mode == "random":
            self.opponent = RandomPlayer(**opp_kwargs)
        elif self.opponent_mode == "maxpower":
            self.opponent = MaxBasePowerPlayer(**opp_kwargs)
        elif self.opponent_mode not in ("human", "ladder"):
            raise ValueError(
                f"Unknown showdown opponent '{opponent}'. Use heuristic, random, maxpower, human, or ladder."
            )

        # Showdown usernames must be <= 18 chars and cannot start with '_'
        acct_name = _resolve_showdown_username(username)
        acct = AccountConfiguration(acct_name, clean_password or None)

        self.player = _LLMBridgePlayer(
            self,
            account_configuration=acct,
            battle_format=battle_format,
            max_concurrent_battles=1,
            server_configuration=server_cfg,
            start_timer_on_battle_start=False,
            open_timeout=30.0,
            ping_interval=30.0,
            ping_timeout=60.0,
            team=loaded_team,
        )

        if self.opponent_mode == "human":
            print(
                f"[ShowdownGame] Chế độ đấu người! Mở http://localhost:8000 và thách đấu bot '{self.player.username}' ({battle_format}).",
                flush=True,
            )
        elif self.opponent_mode == "ladder":
            target_lbl = "Pokémon Showdown chính thức" if _is_official_server_url(server_url) else server_cfg.websocket_url
            limit_lbl = f"{self.max_battles} trận" if self.max_battles > 0 else "không giới hạn"
            print(
                f"[ShowdownGame] Chế độ đấu Rank (Ladder) | Tài khoản: {self.player.username} | Máy chủ: {target_lbl} | Thể thức: {battle_format} | Giới hạn: {limit_lbl}",
                flush=True,
            )

        self._bg_future = asyncio.run_coroutine_threadsafe(self._battle_forever(), POKE_LOOP)

    def _on_websocket_disconnected(self) -> None:
        """Unblock any pending turn and cancel the active battle task so _battle_forever waits for reconnect."""
        with self._cond:
            if self._pending is not None:
                _, label_map, fut, _ = _unpack_pending(self._pending)
                self._pending = None
                POKE_LOOP.call_soon_threadsafe(_safe_set_result, fut, next(iter(label_map), ""))
            task = self._battle_task
            self._cond.notify_all()
        if task is not None and not task.done():
            POKE_LOOP.call_soon_threadsafe(task.cancel)

    def _set_fatal_error(self, message: str) -> None:
        with self._cond:
            if not self._fatal_error:
                self._fatal_error = message
            task = self._battle_task
            self._cond.notify_all()
        if task is not None and not task.done():
            POKE_LOOP.call_soon_threadsafe(task.cancel)

    def is_session_complete(self) -> bool:
        with self._lock:
            if self._fatal_error:
                return True
            if self.max_battles > 0 and self._completed_battles >= self.max_battles and self._finished_result is None:
                return True
            return False

    def session_error(self) -> str:
        with self._lock:
            return self._fatal_error

    async def _forfeit_stale_room(self, battle_tag: str, *, join_first: bool = False) -> bool:
        tag = str(battle_tag or "").strip()
        if not tag:
            return False
        with self._lock:
            self._stale_battle_tags.add(tag)
            if tag in self._forfeited_stale_tags:
                return False
            self._forfeited_stale_tags.add(tag)
        try:
            if join_first:
                await self.player.ps_client.send_message(f"/join {tag}")
            await self.player.ps_client.send_message("/forfeit", room=tag)
            await self.player.ps_client.send_message("/leave", room=tag)
        except Exception:
            pass
        return True

    async def _cleanup_stale_battles_on_startup(self) -> None:
        wait_deadline = time.monotonic() + 12.0
        while not self._stopped and not self._fatal_error and time.monotonic() < wait_deadline:
            player_ready = self.player.ps_client.logged_in.is_set()
            opp_ready = self.opponent is None or self.opponent.ps_client.logged_in.is_set()
            if player_ready and opp_ready:
                break
            await asyncio.sleep(0.2)

        if self._stopped or self._fatal_error:
            return

        if not self.player.ps_client.logged_in.is_set():
            if self.opponent_mode == "ladder":
                self._set_fatal_error("Hết thời gian chờ đăng nhập máy chủ Pokémon Showdown.")
            return

        await asyncio.sleep(0.4)
        with self._lock:
            pending_stale = list(self._stale_battle_tags)
        for tag in pending_stale:
            await self._forfeit_stale_room(tag, join_first=True)

        with self._lock:
            stale_count = len(self._stale_battle_tags)
        if stale_count > 0:
            await asyncio.sleep(0.3)
            print(
                f"[ShowdownGame] Đã dọn {stale_count} trận cũ còn tồn đọng của '{self.player.username}'.",
                flush=True,
            )

        with self._lock:
            self._accepting_battles = True

    async def _forfeit_and_leave_active_battles(self) -> None:
        if self.opponent_mode == "ladder":
            try:
                await self.player.ps_client.send_message("/cancelsearch")
            except Exception:
                pass
        for b in list((getattr(self.player, "battles", None) or {}).values()):
            if not getattr(b, "finished", False):
                tag = getattr(b, "battle_tag", "")
                if tag:
                    try:
                        await self.player.ps_client.send_message("/forfeit", room=tag)
                    except Exception:
                        pass
                    try:
                        await self.player.ps_client.send_message("/leave", room=tag)
                    except Exception:
                        pass
        if self.opponent is not None:
            for b in list((getattr(self.opponent, "battles", None) or {}).values()):
                if not getattr(b, "finished", False):
                    tag = getattr(b, "battle_tag", "")
                    if tag:
                        try:
                            await self.opponent.ps_client.send_message("/leave", room=tag)
                        except Exception:
                            pass
        await asyncio.sleep(0.15)

    async def _battle_forever(self) -> None:
        try:
            await self._cleanup_stale_battles_on_startup()
        except asyncio.CancelledError:
            return
        consecutive_errors = 0
        while not self._stopped and not self._fatal_error:
            if self.max_battles > 0 and self._completed_battles >= self.max_battles:
                with self._cond:
                    self._cond.notify_all()
                break
            while not self._stopped and not self._fatal_error:
                with self._lock:
                    hold = (
                        (self.post_battle_delay_sec > 0 and self._finished_result is not None)
                        or time.monotonic() < self._next_battle_after
                    )
                if not hold:
                    break
                await asyncio.sleep(0.2)
            if self._stopped or self._fatal_error:
                break
            if self.max_battles > 0 and self._completed_battles >= self.max_battles:
                with self._cond:
                    self._cond.notify_all()
                break
            while (
                not self._stopped
                and not self._fatal_error
                and not self.player.ps_client.logged_in.is_set()
            ):
                await asyncio.sleep(0.25)
            if self._stopped or self._fatal_error:
                break
            try:
                if self.opponent_mode == "ladder":
                    self._searching_ladder = True
                    coro = self.player.ladder(1)
                elif self.opponent is not None:
                    coro = self.player.battle_against(self.opponent, n_battles=1)
                else:
                    coro = self.player.accept_challenges(None, 1)
                task = asyncio.create_task(coro)
                with self._lock:
                    self._battle_task = task
                try:
                    await task
                    consecutive_errors = 0
                finally:
                    self._searching_ladder = False
                    with self._lock:
                        if self._battle_task is task:
                            self._battle_task = None
            except asyncio.CancelledError:
                if self._stopped or self._fatal_error:
                    break
                continue
            except Exception as exc:
                if self._stopped or self._fatal_error:
                    break
                consecutive_errors += 1
                backoff = min(15.0, 2.0 * consecutive_errors) if self.opponent_mode == "ladder" else 1.0
                print(f"[ShowdownGame] Lỗi vòng đấu ({type(exc).__name__}), thử lại sau {backoff:.0f}s...", flush=True)
                await asyncio.sleep(backoff)

    def _append_battle_log_unlocked(self, turn: int, msg: str) -> None:
        self._battle_log.append(f"T{turn}: {msg}")
        self._battle_log = self._battle_log[-80:]

    def _update_events_from_battle_unlocked(self, battle: AbstractBattle) -> None:
        me = battle.active_pokemon
        opp = battle.opponent_active_pokemon
        curr_opp = snapshot_opponent_team(battle.opponent_team)
        curr = {
            "me_sp": me.species if me else "",
            "me_hp": _hp_pct(me) if me else 0,
            "opp_sp": opp.species if opp else "",
            "opp_hp": _hp_pct(opp) if opp else 0,
        }
        prev = self._prev_snap
        self._opp_switched_last_turn = bool(
            prev is not None and curr["opp_sp"] and curr["opp_sp"] != prev["opp_sp"]
        )
        new_events: List[str] = []
        if prev is not None:
            if curr["opp_sp"] and curr["opp_sp"] != prev["opp_sp"]:
                new_events.append(f"Địch tung {curr['opp_sp']} ra sân!")
            elif curr["opp_sp"] == prev["opp_sp"]:
                if curr["opp_hp"] < prev["opp_hp"]:
                    diff = prev["opp_hp"] - curr["opp_hp"]
                    new_events.append(f"{curr['opp_sp']} địch mất {diff}% HP.")

            if curr["me_sp"] and curr["me_sp"] != prev["me_sp"]:
                new_events.append(f"Ta đổi sang {curr['me_sp']}.")
            elif curr["me_sp"] == prev["me_sp"] and curr["me_hp"] < prev["me_hp"]:
                diff = prev["me_hp"] - curr["me_hp"]
                new_events.append(f"{curr['me_sp']} của ta mất {diff}% HP.")
        elif me and opp:
            new_events.append(f"Bắt đầu: {me.species} vs {opp.species}!")

        proto_events, self._replay_log_cursor = _extract_protocol_failure_events(
            getattr(battle, "_replay_data", None),
            self._replay_log_cursor,
            player_role=str(getattr(battle, "player_role", "") or ""),
        )
        new_events.extend(proto_events)

        for ev in new_events:
            self._last_events.append(ev)
            self._append_battle_log_unlocked(battle.turn, ev)

        self._last_events = self._last_events[-4:]
        self._prev_snap = curr

        for m in battle.team.values():
            if m.fainted and m.species not in self._my_fainted:
                self._my_fainted.add(m.species)
                self._append_battle_log_unlocked(battle.turn, f"{m.species} của ta bị hạ gục!")

        for rev in diff_opponent_reveals(self._opp_snap, curr_opp):
            self._append_battle_log_unlocked(battle.turn, rev)
        self._opp_snap = curr_opp

    def _publish_request(
        self,
        battle: AbstractBattle,
        label_map: Dict[str, SingleBattleOrder],
        fut: asyncio.Future,
    ) -> int:
        with self._cond:
            if self._stopped:
                fallback = next(iter(label_map), "")
                POKE_LOOP.call_soon_threadsafe(_safe_set_result, fut, fallback)
                return 0

            if battle.battle_tag != self._last_battle_tag:
                self._last_battle_tag = battle.battle_tag
                self._replay_log_cursor = 0
                self._prev_snap = None
                self._last_events = []
                self._battle_log = []
                self._opp_snap = {}
                self._my_fainted = set()
                self._last_chosen_action = ""
                self._recent_chosen_actions = []
                self._pending_rl_obs = None
                self._battle_rl_steps = []
                self._opp_switched_last_turn = False
                self._win_con = ()
                self._sack = ()
                self._has_team_plan = False
                self._broken_wincon_reported = set()
                self._seen_opp_for_plan = set()
                self._endgame_replanned = False

            self._update_events_from_battle_unlocked(battle)
            self._pending_token += 1
            token = self._pending_token
            self._pending = (battle, label_map, fut, token)
            self._pending_fallback_action = next(iter(label_map), "")
            self._current_battle = battle
            self._state_version += 1
            self._cond.notify_all()
            return token

    def _expire_pending_request(self, token: int) -> str:
        with self._cond:
            if self._pending is not None:
                _, label_map, _, cur_tok = _unpack_pending(self._pending)
                if cur_tok == token:
                    fallback = (
                        self._pending_fallback_action
                        if self._pending_fallback_action in label_map
                        else next(iter(label_map), "")
                    )
                    self._pending = None
                    self._timed_out_tokens.add(token)
                    if fallback:
                        self._last_events.append(f"Hết giờ suy nghĩ -> chọn nhanh: {fallback}")
                        self._last_events = self._last_events[-4:]
                    self._state_version += 1
                    self._cond.notify_all()
                    return fallback
            return ""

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
            for m in battle.team.values():
                if m.fainted and m.species not in self._my_fainted:
                    self._my_fainted.add(m.species)
                    self._append_battle_log_unlocked(battle.turn, f"{m.species} của ta bị hạ gục!")

            curr_opp = snapshot_opponent_team(battle.opponent_team)
            for rev in diff_opponent_reveals(self._opp_snap, curr_opp):
                self._append_battle_log_unlocked(battle.turn, rev)
            self._opp_snap = curr_opp

            proto_events, self._replay_log_cursor = _extract_protocol_failure_events(
                getattr(battle, "_replay_data", None),
                self._replay_log_cursor,
                player_role=str(getattr(battle, "player_role", "") or ""),
            )
            for ev in proto_events:
                self._last_events.append(ev)
                self._append_battle_log_unlocked(battle.turn, ev)

            end_msg = "Kết thúc: Chiến thắng!" if won else "Kết thúc: Thất bại."
            self._finished_result = (won, summary)
            self._current_battle = battle
            self._completed_battles += 1
            cooldown = max(self.post_battle_delay_sec, self.ladder_cooldown_sec)
            if cooldown > 0:
                self._next_battle_after = time.monotonic() + cooldown
            self._last_events.append(end_msg)
            self._last_events = self._last_events[-4:]
            self._append_battle_log_unlocked(battle.turn, end_msg)
            self._state_version += 1
            self._cond.notify_all()

    def _format_battle(
        self,
        battle: AbstractBattle,
        label_map: Dict[str, SingleBattleOrder],
        tactical_report: Optional[TacticalReport] = None,
        needs_replan: bool = False,
    ) -> str:
        if tactical_report is None:
            tactical_report = analyze_battle_tactics(
                battle,
                label_map,
                last_action=self._last_chosen_action,
                recent_actions=tuple(getattr(self, "_recent_chosen_actions", ())),
                opp_just_switched=getattr(self, "_opp_switched_last_turn", False),
            )
        opp_name = battle.opponent_username or "Đối thủ"
        state_flags: List[str] = []
        if getattr(battle, "force_switch", False):
            state_flags.append("[BẮT BUỘC ĐỔI SAU KHI NGẤT]")
        elif getattr(battle, "trapped", False):
            state_flags.append("[BỊ KHÓA SÂN - KHÔNG THỂ ĐỔI]")
        flag_suffix = (" | " + " ".join(state_flags)) if state_flags else ""
        lines: List[str] = [
            f"Định dạng: {self.battle_format} | Lượt {battle.turn} | Đối thủ: {opp_name}{flag_suffix}"
        ]

        me = battle.active_pokemon
        opp = battle.opponent_active_pokemon

        if me is not None:
            st = me.status.name if me.status else "-"
            boosts = [f"{k}{v:+d}" for k, v in (me.boosts or {}).items() if v]
            boost_str = f" | Boost: {' '.join(boosts)}" if boosts else ""
            extras: List[str] = []
            me_item = known_item(me)
            if me_item:
                it_note = describe_item(me_item)
                extras.append(f"Item: {me_item} ({it_note})" if it_note else f"Item: {me_item}")
            if me_item in _CHOICE_ITEMS_SET:
                me_last_mv = getattr(me, "last_move", None)
                if me_last_mv is not None:
                    last_id = getattr(me_last_mv, "id", "") or str(me_last_mv)
                    if last_id:
                        extras.append(f"Khóa Choice: {last_id}")
            if me.ability:
                ab_note = describe_ability(me.ability)
                extras.append(f"Ability: {me.ability} ({ab_note})" if ab_note else f"Ability: {me.ability}")
            me_eff = _fmt_active_effects(me)
            if me_eff:
                extras.append(f"Hiệu ứng: {me_eff}")
            extra_str = f" | {', '.join(extras)}" if extras else ""
            me_tera_tag = " [ĐÃ TERA]" if _is_mon_terastallized(me) else ""
            risk_here = defensive_risk(me, opp) if opp is not None else ""
            risk_str = f" | Nguy cơ từ hệ địch: {risk_here}" if risk_here else ""
            lines.append(
                f"TA: {me.species} ({_fmt_types(me)}){me_tera_tag} HP {_hp_pct(me)}% | Trạng thái: {st}{boost_str}{extra_str}"
            )
            lines.append(f"  {fmt_stats_brief(me, is_own=True)}{risk_str}")

        if opp is not None:
            ost = opp.status.name if opp.status else "-"
            oboosts = [f"{k}{v:+d}" for k, v in (opp.boosts or {}).items() if v]
            oboost_str = f" | Boost: {' '.join(oboosts)}" if oboosts else ""
            if opp.ability:
                oab_note = describe_ability(opp.ability)
                oab_str = f" | Ability: {opp.ability} ({oab_note})" if oab_note else f" | Ability: {opp.ability}"
            elif getattr(opp, "possible_abilities", None):
                poss_parts: List[str] = []
                for pa in opp.possible_abilities:
                    pnote = describe_ability(pa)
                    poss_parts.append(f"{pa} ({pnote})" if pnote else pa)
                oab_str = " | Ability khả dĩ: " + ", ".join(poss_parts)
            else:
                oab_str = ""
            opp_item = known_item(opp)
            if opp_item:
                oit_note = describe_item(opp_item)
                oitem_str = f" | Item: {opp_item} ({oit_note})" if oit_note else f" | Item: {opp_item}"
            else:
                oitem_str = ""
            opp_eff = _fmt_active_effects(opp)
            oeff_str = f" | Hiệu ứng: {opp_eff}" if opp_eff else ""
            opp_moves_dict = getattr(opp, "moves", None) or {}
            rev_parts: List[str] = []
            for mid, omv in opp_moves_dict.items():
                cur_pp = getattr(omv, "current_pp", None)
                max_pp = getattr(omv, "max_pp", None)
                if cur_pp is not None and max_pp:
                    rev_parts.append(f"{mid} ({cur_pp}/{max_pp})")
                else:
                    rev_parts.append(str(mid))
            revealed = ", ".join(rev_parts) if rev_parts else "chưa rõ"
            opp_last_mv = getattr(opp, "last_move", None)
            last_mv_str = ""
            if opp_last_mv is not None:
                opp_last_id = getattr(opp_last_mv, "id", "") or str(opp_last_mv)
                if opp_last_id:
                    lock_tag = " [KHÓA CHOICE!]" if opp_item in _CHOICE_ITEMS_SET else ""
                    last_mv_str = f" | Vừa dùng: {opp_last_id}{lock_tag}"
            opp_tera_tag = " [ĐÃ TERA]" if _is_mon_terastallized(opp) else ""
            lines.append(
                f"ĐỊCH: {opp.species} ({_fmt_types(opp)}){opp_tera_tag} HP {_hp_pct(opp)}% | Trạng thái: {ost}"
                f"{oboost_str}{oab_str}{oitem_str}{oeff_str} | Chiêu đã lộ: {revealed}{last_mv_str}"
            )
            lines.append(f"  {fmt_stats_brief(opp, is_own=False)}")
        else:
            lines.append("ĐỊCH: Chưa có Pokémon trên sân")

        if me is not None and opp is not None:
            spd_line = compare_speed(me, opp, battle=battle)
            if spd_line:
                lines.append(spd_line)

        if tactical_report.summary_text:
            lines.append(tactical_report.summary_text)

        masked_set = {m[0] for m in tactical_report.masked_actions}
        seen_base_moves: set[str] = set()
        move_lines: List[str] = []
        switch_parts: List[str] = []
        for label, order in label_map.items():
            if label in masked_set:
                continue
            if isinstance(order.order, Move):
                mv = order.order
                has_gimmick = bool(
                    getattr(order, "mega", False)
                    or getattr(order, "z_move", False)
                    or getattr(order, "terastallize", False)
                )
                if has_gimmick and mv.id in seen_base_moves:
                    continue
                if not has_gimmick:
                    seen_base_moves.add(mv.id)
                mtype = mv.type.name if mv.type else "?"
                _, eff_note = effective_move_multiplier(mv, me, opp)
                fx_note = fmt_move_effects(mv)
                if mv.category == MoveCategory.STATUS:
                    desc = f"{mtype} | Chiêu trạng thái | PP {mv.current_pp}/{mv.max_pp}"
                    if eff_note:
                        desc += f" | {eff_note}"
                else:
                    cat_name = "Vật lý" if mv.category == MoveCategory.PHYSICAL else "Đặc biệt"
                    acc = mv.accuracy
                    acc_str = "100%" if (acc is True or acc >= 1.0) else f"{int(round(float(acc) * 100))}%"
                    stab_str = " | STAB" if (me is not None and mv.type in (me.types or [])) else ""
                    eff_str = f" | {eff_note}" if eff_note else ""
                    desc = f"{mtype} | {cat_name} | BP {mv.base_power} | Chính xác {acc_str} | PP {mv.current_pp}/{mv.max_pp}{stab_str}{eff_str}"
                if fx_note:
                    desc += f" | {fx_note}"
                g_tags: List[str] = []
                if getattr(order, "mega", False):
                    g_tags.append("MEGA")
                if getattr(order, "z_move", False):
                    g_tags.append("Z-MOVE")
                if getattr(order, "terastallize", False):
                    g_tags.append("TERA")
                gimmick_tag = f" [{'/'.join(g_tags)}]" if g_tags else ""
                move_lines.append(f"- {label}{gimmick_tag} | {desc}")
            elif isinstance(order.order, Pokemon):
                mon = order.order
                hp_txt = "ngất" if mon.fainted else f"{_hp_pct(mon)}%"
                details: List[str] = []
                if getattr(mon, "status", None):
                    details.append(f"TT: {mon.status.name}")
                mon_item = known_item(mon)
                if mon_item:
                    details.append(f"Item: {mon_item}")
                mon_ab = _norm_id(getattr(mon, "ability", None))
                if mon_ab:
                    details.append(f"Ab: {mon_ab}")
                mon_tera = getattr(mon, "tera_type", None)
                if mon_tera is not None and (
                    "gen9" in self.battle_format.lower() or getattr(battle, "can_tera", False)
                ):
                    details.append(f"Tera: {mon_tera.name}")
                risk = defensive_risk(mon, opp)
                if risk:
                    details.append(risk)
                best = best_move_summary(mon, opp)
                if best:
                    details.append(best)
                util_tag = _fmt_bench_utility_tags(mon)
                if util_tag:
                    details.append(util_tag)
                meta_str = f" [{'; '.join(details)}]" if details else ""
                switch_parts.append(f"{mon.species} {hp_txt} ({_fmt_types(mon)}){meta_str}")

        if move_lines:
            lines.append("Chiêu khả dụng:\n" + "\n".join(move_lines))

        own_mons = list((getattr(battle, "team", None) or {}).values())
        alive_own = sum(1 for m in own_mons if not m.fainted)
        total_own = max(len(own_mons), alive_own)
        fainted_own = [m.species for m in own_mons if m.fainted]
        if switch_parts or fainted_own:
            header = (
                f"Dự bị đội ta (còn {alive_own}/{total_own} sống): "
                if total_own > 0
                else "Dự bị đội ta: "
            )
            body = " | ".join(switch_parts) if switch_parts else "không có"
            fnt_suffix = f" | Đã ngất: {', '.join(fainted_own)}" if fainted_own else ""
            lines.append(header + body + fnt_suffix)

        opp_expected = max(len(battle.opponent_team or {}), total_own)
        if total_own >= 4:
            opp_expected = max(6, opp_expected)
        scouting = format_scouting_sheet(
            battle.opponent_team,
            opp,
            me,
            randbats="randombattle" in self.battle_format.lower(),
            expected_total=opp_expected if opp_expected > 0 else None,
        )
        if scouting:
            lines.append(scouting)

        if needs_replan:
            role_sheet = classify_own_team_roles(battle)
            if role_sheet:
                lines.append(role_sheet)

        field_bits: List[str] = []
        w_str = _fmt_timed_conditions(battle.weather, getattr(battle, "turn", 0))
        if w_str:
            field_bits.append("Thời tiết: " + w_str)
        f_str = _fmt_timed_conditions(battle.fields, getattr(battle, "turn", 0))
        if f_str:
            field_bits.append("Sân: " + f_str)
        own_sc_str = _fmt_side_conditions(battle.side_conditions, getattr(battle, "turn", 0))
        if own_sc_str:
            field_bits.append("Bẫy ta: " + own_sc_str)
        opp_sc_str = _fmt_side_conditions(battle.opponent_side_conditions, getattr(battle, "turn", 0))
        if opp_sc_str:
            field_bits.append("Bẫy địch: " + opp_sc_str)
        if field_bits:
            lines.append(" | ".join(field_bits))

        if self._battle_log:
            lines.append("Diễn biến trận (mới nhất cuối): " + " ; ".join(self._battle_log[-12:]))
        elif self._last_events:
            lines.append("Diễn biến gần đây: " + " ; ".join(self._last_events))

        if me is not None:
            gimmick_avail: List[str] = []
            if getattr(battle, "can_mega_evolve", False):
                gimmick_avail.append("Mega Evolution (+mega)")
            if getattr(battle, "can_z_move", False):
                gimmick_avail.append("Z-Move (+zmove)")
            if getattr(battle, "can_tera", False):
                tera_type = me.tera_type.name if me.tera_type else "?"
                gimmick_avail.append(f"Terastallize {tera_type} (+tera)")
            gimmick_line = (
                "Kỹ năng đặc biệt khả dụng: " + ", ".join(gimmick_avail)
                if gimmick_avail
                else "Kỹ năng đặc biệt khả dụng: Không"
            )
            opp_used_tera = bool(getattr(battle, "opponent_used_tera", False)) or any(
                _is_mon_terastallized(m) for m in (getattr(battle, "opponent_team", None) or {}).values()
            )
            if (
                "gen9" in self.battle_format.lower()
                or getattr(battle, "can_tera", False)
                or getattr(battle, "used_tera", False)
                or opp_used_tera
            ):
                opp_tera_status = "ĐÃ DÙNG" if opp_used_tera else "CHƯA DÙNG (còn bài tẩy)"
                gimmick_line += f" | Địch Tera: {opp_tera_status}"
            lines.append(gimmick_line)

        return "\n".join(lines)

    def set_tactical_context(self, context: Dict[str, Any]) -> None:
        """Receive high-level agent context (win_con, sack, has_team_plan) without coupling poke_env."""
        with self._lock:
            self._win_con = tuple(
                _norm_id(str(x)) for x in (context.get("win_con") or ()) if _norm_id(str(x))
            )
            self._sack = tuple(
                _norm_id(str(x)) for x in (context.get("sack") or ()) if _norm_id(str(x))
            )
            self._has_team_plan = bool(context.get("has_team_plan", bool(self._win_con)))

    def _detect_replan_trigger_unlocked(self, battle: AbstractBattle) -> Tuple[bool, str]:
        """Return (needs_replan, reason) only on Turn 1 or 3 high-impact battle state changes."""
        opp_team = getattr(battle, "opponent_team", None) or {}
        if not self._has_team_plan:
            for opp_mon in opp_team.values():
                self._seen_opp_for_plan.add(_norm_id(opp_mon.species))
            return (True, "Lập kế hoạch đội hình đầu trận")

        own_team = getattr(battle, "team", None) or {}
        wincon_alive = []
        for m in own_team.values():
            mid = _norm_id(m.species)
            if mid in self._win_con:
                if m.fainted or _hp_pct(m) < 20:
                    if mid not in self._broken_wincon_reported:
                        self._broken_wincon_reported.add(mid)
                        return (True, f"Win-Con {m.species} bị hạ gục hoặc mất khả năng sweep")
                else:
                    wincon_alive.append(m)

        for opp_mon in opp_team.values():
            opp_id = _norm_id(opp_mon.species)
            if opp_id in self._seen_opp_for_plan:
                continue
            self._seen_opp_for_plan.add(opp_id)
            if opp_mon.fainted or not wincon_alive:
                continue
            opp_ab = _norm_id(getattr(opp_mon, "ability", "") or "")
            bst = sum(int(v or 0) for v in (getattr(opp_mon, "base_stats", None) or {}).values())
            threatens_wincon = any("yếu" in defensive_risk(wc, opp_mon) for wc in wincon_alive)
            if threatens_wincon or opp_ab == "unaware" or bst >= 580:
                return (True, f"Địch lộ bài tẩy mới ({opp_mon.species}) đe doạ Win-Con")

        alive_count = sum(1 for m in own_team.values() if not m.fainted)
        if not self._endgame_replanned and getattr(battle, "turn", 0) >= 8 and alive_count <= 2:
            self._endgame_replanned = True
            return (True, "Chuyển sang giai đoạn Endgame")

        return (False, "")

    def battle_telemetry(self) -> Dict[str, Any]:
        """Return deterministic end-of-battle HP margin and Deep RL trajectory telemetry."""
        with self._lock:
            battle = self._current_battle
            opp_team_vals = list((getattr(battle, "opponent_team", None) or {}).values()) if battle is not None else []
            own_team_vals = list((getattr(battle, "team", None) or {}).values()) if battle is not None else []
            own_avg_hp = (
                sum(0.0 if m.fainted else _hp_pct(m) for m in own_team_vals) / max(1, len(own_team_vals))
                if own_team_vals
                else 0.0
            )
            opp_avg_hp = (
                sum(0.0 if m.fainted else _hp_pct(m) for m in opp_team_vals) / max(1, len(opp_team_vals))
                if opp_team_vals
                else 0.0
            )
            hp_margin = max(-1.0, min(1.0, (own_avg_hp - opp_avg_hp) / 100.0)) if battle is not None else 0.0
            return {
                "hp_margin": round(hp_margin, 4),
                "rl_trajectory": list(getattr(self, "_battle_rl_steps", []) or []),
            }

    def observe(self) -> Observation:
        with self._cond:
            if (
                not self._stopped
                and not getattr(self, "_fatal_error", "")
                and self._pending is None
                and self._finished_result is None
            ):
                self._cond.wait(timeout=self.request_timeout)

            if self._finished_result is not None and self._pending is None:
                return Observation(text=self._finished_result[1], legal_actions=[], done=True)

            if self._pending is not None:
                battle, label_map, _, token = _unpack_pending(self._pending)
                self._last_observed_token = token
                needs_replan, replan_reason = self._detect_replan_trigger_unlocked(battle)
                nn_pol = getattr(self, "_nn_policy", None)
                report = analyze_battle_tactics(
                    battle,
                    label_map,
                    last_action=self._last_chosen_action,
                    recent_actions=tuple(getattr(self, "_recent_chosen_actions", ())),
                    win_con=self._win_con,
                    sack=self._sack,
                    opp_just_switched=getattr(self, "_opp_switched_last_turn", False),
                    nn_policy=nn_pol,
                )
                if nn_pol is not None and report.action_features:
                    ordered_acts = [c.label for c in report.scored_actions if c.label in report.action_features]
                    self._pending_rl_obs = (
                        ordered_acts,
                        dict(report.action_features),
                        dict(report.base_scores or {}),
                    )
                else:
                    self._pending_rl_obs = None
                if report.recommended_action and report.recommended_action in label_map:
                    self._pending_fallback_action = report.recommended_action
                text = self._format_battle(
                    battle,
                    label_map,
                    tactical_report=report,
                    needs_replan=needs_replan,
                )
                return Observation(
                    text=text,
                    legal_actions=report.filtered_legal_actions,
                    done=False,
                    info={
                        "turn": battle.turn,
                        "battle_tag": battle.battle_tag,
                        "should_think": report.should_think,
                        "think_reason": report.think_reason,
                        "needs_replan": needs_replan,
                        "replan_reason": replan_reason,
                        "masked_actions": [m[0] for m in report.masked_actions],
                        "recommended_action": report.recommended_action,
                        "fast_path_action": report.fast_path_action,
                        "nn_value": report.nn_value,
                    },
                )

            wait_txt = (
                "Đang tìm trận Rank Pokémon Showdown..."
                if getattr(self, "opponent_mode", "") == "ladder"
                else "Đang chờ trận đấu/đối thủ..."
            )
            return Observation(
                text=wait_txt,
                legal_actions=[],
                info={"waiting": True},
            )

    def step(self, action: str) -> Observation:
        with self._cond:
            if self._pending is None:
                return self.observe()

            battle, label_map, fut, token = _unpack_pending(self._pending)
            last_obs_tok = getattr(self, "_last_observed_token", 0)
            if last_obs_tok and token and token != last_obs_tok:
                # Pending turn changed (e.g., Turn Timer already resolved the old turn); re-observe cleanly.
                return self.observe()
            self._pending = None
            chosen = action if action in label_map else next(iter(label_map))
            rl_obs = getattr(self, "_pending_rl_obs", None)
            self._pending_rl_obs = None
            if rl_obs is not None:
                rl_acts, rl_feats, rl_bases = rl_obs
                if chosen in rl_acts and len(rl_acts) > 1:
                    rl_steps = getattr(self, "_battle_rl_steps", None)
                    if rl_steps is None:
                        rl_steps = []
                        self._battle_rl_steps = rl_steps
                    rl_steps.append(
                        {
                            "features": [rl_feats[a] for a in rl_acts],
                            "base_scores": [float(rl_bases.get(a, 0.0) or 0.0) for a in rl_acts],
                            "chosen_idx": rl_acts.index(chosen),
                        }
                    )
            is_forced_switch = bool(getattr(battle, "force_switch", False)) or not any(
                k.startswith("move:") for k in label_map
            )
            if chosen.startswith("switch:") and is_forced_switch:
                self._last_chosen_action = ""
            else:
                self._last_chosen_action = chosen
                recent_list = getattr(self, "_recent_chosen_actions", None)
                if recent_list is None:
                    recent_list = []
                    self._recent_chosen_actions = recent_list
                recent_list.append(chosen)
                if len(recent_list) > 8:
                    del recent_list[:-8]
            self._last_events.append(f"Ta chọn: {chosen}")
            self._last_events = self._last_events[-4:]
            self._state_version += 1
            POKE_LOOP.call_soon_threadsafe(_safe_set_result, fut, chosen)

            deadline = time.monotonic() + 60.0
            while (
                not self._stopped
                and not getattr(self, "_fatal_error", "")
                and self._pending is None
                and self._finished_result is None
            ):
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                self._cond.wait(timeout=rem)

            return self.observe()

    def result(self) -> Optional[Tuple[bool, str]]:
        with self._lock:
            return self._finished_result

    def battle_log(self) -> str:
        with self._lock:
            return "\n".join(self._battle_log)

    def get_battle_protocol(self) -> Dict[str, Any]:
        """Return non-blocking Showdown protocol snapshot from poke-env's _replay_data."""
        with self._lock:
            battle = self._current_battle
            if battle is None:
                hint = (
                    f"Đang tìm trận Rank Pokémon Showdown ({self.battle_format})..."
                    if self.opponent_mode == "ladder"
                    else f"Đang chờ trận Pokémon Showdown ({self.battle_format} vs {self.opponent_mode})..."
                )
                return {
                    "battle_id": "",
                    "player_side": "p1",
                    "lines": [],
                    "status_hint": hint,
                }

            raw_msgs = list(getattr(battle, "_replay_data", None) or ())
            lines: List[str] = []
            for msg in raw_msgs:
                if not msg:
                    continue
                line = "|".join(str(x) for x in msg)
                if not line or line.startswith("|init|") or line.startswith("|title|"):
                    continue
                if self.opponent_mode == "ladder" and _is_chat_protocol_line(line):
                    continue
                lines.append(line)

            if getattr(battle, "finished", False) and not any(
                ln.startswith(("|win|", "|tie")) for ln in lines
            ):
                won = getattr(battle, "won", None)
                if won is True:
                    winner = self.player.username or "Aria"
                    lines.append(f"|win|{winner}")
                elif won is False:
                    winner = getattr(battle, "opponent_username", None) or "Đối thủ"
                    lines.append(f"|win|{winner}")
                else:
                    lines.append("|tie")

            return {
                "battle_id": str(getattr(battle, "battle_tag", "") or ""),
                "player_side": str(getattr(battle, "player_role", None) or "p1"),
                "lines": lines,
                "status_hint": "",
            }

    def reset(self) -> Observation:
        with self._lock:
            self._finished_result = None
            self._next_battle_after = 0.0
            self._last_events = []
            self._battle_log = []
            self._opp_snap = {}
            self._my_fainted = set()
            self._prev_snap = None
            self._last_chosen_action = ""
            self._recent_chosen_actions = []
            self._opp_switched_last_turn = False
            self._win_con = ()
            self._sack = ()
            self._has_team_plan = False
            self._broken_wincon_reported = set()
            self._seen_opp_for_plan = set()
            self._endgame_replanned = False
            self._pending_rl_obs = None
            self._battle_rl_steps = []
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
                _, label_map, fut, _ = _unpack_pending(self._pending)
                self._pending = None
                POKE_LOOP.call_soon_threadsafe(_safe_set_result, fut, next(iter(label_map), ""))
            task = getattr(self, "_battle_task", None)
            self._cond.notify_all()

        if task is not None and not task.done():
            POKE_LOOP.call_soon_threadsafe(task.cancel)
        if self._bg_future is not None and not self._bg_future.done():
            self._bg_future.cancel()

        try:
            asyncio.run_coroutine_threadsafe(
                self._forfeit_and_leave_active_battles(), POKE_LOOP
            ).result(timeout=3.0)
        except Exception:
            pass

        for p in (self.player, self.opponent):
            if p is not None:
                try:
                    asyncio.run_coroutine_threadsafe(p.ps_client.stop_listening(), POKE_LOOP).result(timeout=5)
                except Exception:
                    pass
