"""Deterministic opponent scouting sheet, Showdown randbats sets lookup, and reveal diffing."""

import functools
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from poke_env.battle.pokemon import Pokemon
from poke_env.data import GenData

from src.pokedex_knowledge import (
    _norm_id,
    best_move_summary,
    defensive_risk,
    known_item,
)

_DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "showdown"


@functools.lru_cache(maxsize=2)
def _load_randbats_sets() -> Dict[str, Any]:
    """Load exported Gen 9 Random Battle sets JSON, returning {} if missing or invalid."""
    path = _DATA_DIR / "randbats_gen9_sets.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _dedup_ordered(items: Iterable[str], normalize: bool = False) -> List[str]:
    out: List[str] = []
    seen = set()
    for item in items:
        val = _norm_id(item) if normalize else str(item).strip()
        if val and val not in seen:
            seen.add(val)
            out.append(val)
    return out


def randbats_info(species: str) -> Optional[Dict[str, Any]]:
    """Return aggregated Randbats knowledge and moves repeated across available set variants."""
    sets_db = _load_randbats_sets()
    if not sets_db:
        return None

    sp_id = _norm_id(species)
    entry = sets_db.get(sp_id)
    if entry is None:
        pokedex = GenData.from_gen(9).pokedex
        p_entry = pokedex.get(sp_id)
        if isinstance(p_entry, dict) and p_entry.get("baseSpecies"):
            base_id = _norm_id(str(p_entry["baseSpecies"]))
            entry = sets_db.get(base_id)

    if not isinstance(entry, dict):
        return None

    raw_sets = entry.get("sets") or []
    roles: List[str] = []
    moves: List[str] = []
    abilities: List[str] = []
    tera: List[str] = []
    move_counts: Dict[str, int] = {}
    move_order: List[str] = []

    for s in raw_sets:
        if not isinstance(s, dict):
            continue
        if s.get("role"):
            roles.append(str(s["role"]))
        set_moves = _dedup_ordered(s.get("movepool") or [], normalize=True)
        moves.extend(set_moves)
        for move in set_moves:
            if move not in move_counts:
                move_order.append(move)
                move_counts[move] = 0
            move_counts[move] += 1
        abilities.extend(s.get("abilities") or [])
        tera.extend(s.get("teraTypes") or [])

    move_rank = {move: index for index, move in enumerate(move_order)}
    likely_moves = sorted(move_order, key=lambda move: (-move_counts[move], move_rank[move]))
    return {
        "level": entry.get("level"),
        "roles": _dedup_ordered(roles),
        "moves": _dedup_ordered(moves, normalize=True),
        "likely_randbats_moves": likely_moves[:5],
        "abilities": _dedup_ordered(abilities, normalize=True),
        "tera": _dedup_ordered(tera),
    }


def _fmt_types(mon: Pokemon) -> str:
    names = [t.name for t in (mon.types or []) if t is not None]
    return "/".join(names) if names else "?"


def _hp_pct(mon: Pokemon) -> int:
    fraction = float(mon.current_hp_fraction or 0.0)
    if fraction > 0.0 and not mon.fainted:
        return max(1, min(100, int(round(fraction * 100))))
    return max(0, min(100, int(round(fraction * 100))))


def scout_line(
    mon: Pokemon,
    my_active: Optional[Pokemon],
    is_active: bool,
    randbats: bool = True,
) -> str:
    """Format a compact, high-signal Vietnamese scouting line for one opponent Pokémon."""
    if mon.fainted:
        return f"{mon.species} ({_fmt_types(mon)}) [NGẤT]"

    active_tag = " [TRÊN SÂN]" if is_active else ""
    st = mon.status.name if mon.status else "-"
    parts: List[str] = [f"{mon.species} ({_fmt_types(mon)}){active_tag} HP {_hp_pct(mon)}% | TT: {st}"]

    if mon.ability:
        parts.append(f"Ability: {_norm_id(mon.ability)}")

    it_id = known_item(mon)
    if it_id:
        parts.append(f"Item: {it_id}")

    revealed_moves = [_norm_id(m) for m in (mon.moves or {}).keys() if _norm_id(m)]
    parts.append("Chiêu đã lộ: " + (", ".join(revealed_moves) if revealed_moves else "chưa rõ"))

    if not is_active and my_active is not None:
        threat = defensive_risk(my_active, mon)
        hit = best_move_summary(my_active, mon)
        if threat:
            parts.append(f"Đe doạ ta: {threat}")
        if hit:
            parts.append(f"Ta đánh: {hit}")

    if randbats:
        info = randbats_info(mon.species)
        if info:
            if info["roles"]:
                parts.append("Set khả dĩ: " + "/".join(info["roles"]))
            if len(revealed_moves) < 4:
                revealed_set = set(revealed_moves)
                if is_active:
                    cand_moves = [
                        m for m in info["likely_randbats_moves"] if m not in revealed_set
                    ][:5]
                    label = "Likely Randbats moves (chưa lộ)"
                else:
                    cand_moves = [m for m in info["moves"] if m not in revealed_set][:5]
                    label = "Chiêu có thể"
                if cand_moves:
                    parts.append(label + ": " + ", ".join(cand_moves))
            if not mon.ability and info["abilities"]:
                parts.append("Ability khả dĩ: " + ", ".join(info["abilities"][:3]))
            if info["tera"]:
                parts.append("Tera: " + "/".join(info["tera"]))

    return " | ".join(parts)


def format_scouting_sheet(
    opponent_team: Dict[str, Pokemon],
    opp_active: Optional[Pokemon],
    my_active: Optional[Pokemon],
    randbats: bool = True,
    expected_total: Optional[int] = None,
) -> str:
    """Format the full opponent scouting sheet with the active Pokémon listed first."""
    if not opponent_team:
        return ""

    mons = list(opponent_team.values())
    ordered: List[Pokemon] = []
    if opp_active is not None:
        ordered.append(opp_active)
    for mon in mons:
        if opp_active is None or mon is not opp_active:
            ordered.append(mon)

    if expected_total is not None and int(expected_total) > 0:
        total = max(int(expected_total), len(mons))
        fainted_cnt = sum(1 for m in mons if m.fainted)
        alive_total = max(0, total - fainted_cnt)
        unrevealed = max(0, total - len(mons))
        if unrevealed > 0:
            header = f"SỔ TRINH SÁT ĐỊCH: (địch còn {alive_total}/{total} sống, {unrevealed} chưa lộ)"
        else:
            header = f"SỔ TRINH SÁT ĐỊCH: (địch còn {alive_total}/{total} sống)"
    else:
        header = "SỔ TRINH SÁT ĐỊCH:"

    lines = [header]
    for mon in ordered:
        is_act = opp_active is not None and mon is opp_active
        lines.append("- " + scout_line(mon, my_active, is_active=is_act, randbats=randbats))
    return "\n".join(lines)


def snapshot_opponent_team(team: Dict[str, Pokemon]) -> Dict[str, Dict[str, Any]]:
    """Capture a pure-dict snapshot of revealed opponent information keyed by species."""
    snap: Dict[str, Dict[str, Any]] = {}
    for mon in (team or {}).values():
        sp = str(mon.species)
        snap[sp] = {
            "ability": _norm_id(mon.ability),
            "item": known_item(mon),
            "moves": sorted({_norm_id(m) for m in (mon.moves or {}).keys() if _norm_id(m)}),
            "fainted": bool(mon.fainted),
            "hp": _hp_pct(mon),
        }
    return snap


def diff_opponent_reveals(
    prev: Dict[str, Dict[str, Any]],
    curr: Dict[str, Dict[str, Any]],
) -> List[str]:
    """Return human-readable Vietnamese events for newly revealed opponent info."""
    events: List[str] = []
    for sp, cur in curr.items():
        old = prev.get(sp)
        if old is None:
            events.append(f"Phát hiện {sp} của địch.")
            old_ab = ""
            old_item = ""
            old_moves: set[str] = set()
            old_fainted = False
        else:
            old_ab = str(old.get("ability") or "")
            old_item = str(old.get("item") or "")
            old_moves = set(old.get("moves") or [])
            old_fainted = bool(old.get("fainted", False))

        new_ab = str(cur.get("ability") or "")
        if new_ab and new_ab != old_ab:
            events.append(f"{sp} địch lộ Ability {new_ab}.")

        new_item = str(cur.get("item") or "")
        if new_item and new_item != old_item:
            events.append(f"{sp} địch lộ Item {new_item}.")
        elif old_item and not new_item:
            events.append(f"{sp} địch mất/dùng hết item {old_item}.")

        for mv in cur.get("moves") or []:
            if mv not in old_moves:
                events.append(f"{sp} địch dùng {mv}.")

        if bool(cur.get("fainted", False)) and not old_fainted:
            events.append(f"{sp} địch bị hạ gục!")

    return events
