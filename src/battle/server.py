"""Server, account, team, and Team Preview helpers for Showdown."""

import os
import random
from pathlib import Path
from typing import List, Tuple
from poke_env.battle.abstract_battle import AbstractBattle
from poke_env.ps_client.server_configuration import ServerConfiguration, ShowdownServerConfiguration
from poke_env.teambuilder import ConstantTeambuilder
from src.persona import DEFAULT_PERSONA
from src.pokedex_knowledge import _norm_id, best_move_summary, defensive_risk

_OFFICIAL_SERVER_ALIASES = frozenset(
    {"official", "showdown", "play.pokemonshowdown.com", "https://play.pokemonshowdown.com"}
)
_LOCAL_SERVER_ALIASES = frozenset({"local", "localhost"})
_RANDOM_FORMAT_TOKENS = ("random", "factory", "challengecup", "hackmonscup")
_CRITICAL_WINCON_STATUSES = frozenset(
    {"brn", "burned", "tox", "psn", "poisoned", "par", "paralyzed", "slp", "asleep", "frz", "frozen"}
)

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
