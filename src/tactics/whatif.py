"""What-if matchup simulator for custom Tera, boost, and bench-vs-bench scenarios."""

import copy
from dataclasses import dataclass
from typing import Dict, Optional
from poke_env.battle.abstract_battle import AbstractBattle
from poke_env.battle.move import Move
from poke_env.battle.move_category import MoveCategory
from poke_env.battle.pokemon import Pokemon
from poke_env.battle.pokemon_type import PokemonType

from src.pokedex_knowledge import _norm_id
from src.tactics.damage import (
    _effective_speed,
    _has_trick_room,
    _hp_pct,
    _is_faster,
    estimate_damage_pct,
    estimate_opponent_threat,
)


@dataclass
class WhatIfResult:
    attacker_species: str
    defender_species: str
    incoming_min_pct: float
    incoming_max_pct: float
    counter_max_pct: float
    counter_move: str
    defender_faster: bool
    survives_switch: bool
    survives_before_acting: bool
    summary: str


def _parse_tera_type(raw: Optional[str]) -> Optional[PokemonType]:
    clean = str(raw or "").strip().upper()
    if not clean:
        return None
    return getattr(PokemonType, clean, None)


def _clone_with_overrides(
    mon: Pokemon,
    *,
    tera_type: Optional[str] = None,
    boosts: Optional[Dict[str, int]] = None,
) -> Pokemon:
    cloned = copy.copy(mon)
    cloned._boosts = dict(getattr(mon, "boosts", None) or {})
    if boosts:
        for stat, delta in boosts.items():
            cur = int(cloned._boosts.get(stat, 0) or 0)
            cloned._boosts[stat] = max(-6, min(6, cur + int(delta)))
    parsed_tera = _parse_tera_type(tera_type)
    if parsed_tera is not None:
        cloned._terastallized_type = parsed_tera
        cloned._terastallized = True
    return cloned


def _find_mon(team: Optional[Dict[str, Pokemon]], species: str) -> Optional[Pokemon]:
    target = _norm_id(species)
    for mon in (team or {}).values():
        if _norm_id(getattr(mon, "species", "")) == target:
            return mon
    return None


def simulate_whatif(
    battle: Optional[AbstractBattle],
    *,
    own_mon: Optional[Pokemon] = None,
    opp_mon: Optional[Pokemon] = None,
    own_species: str = "",
    opp_species: str = "",
    own_tera_type: Optional[str] = None,
    opp_tera_type: Optional[str] = None,
    own_boosts: Optional[Dict[str, int]] = None,
    opp_boosts: Optional[Dict[str, int]] = None,
    entry_hazard_pct: float = 0.0,
    move_id: str = "",
) -> WhatIfResult:
    """Simulate a what-if matchup (custom Tera, boosts, or bench vs bench) without mutating battle state."""
    base_own = own_mon or (
        _find_mon(getattr(battle, "team", None), own_species)
        if (battle is not None and own_species)
        else getattr(battle, "active_pokemon", None)
    )
    base_opp = opp_mon or (
        _find_mon(getattr(battle, "opponent_team", None), opp_species)
        if (battle is not None and opp_species)
        else getattr(battle, "opponent_active_pokemon", None)
    )
    if base_own is None or base_opp is None:
        return WhatIfResult(
            attacker_species=own_species or "?",
            defender_species=opp_species or "?",
            incoming_min_pct=0.0,
            incoming_max_pct=0.0,
            counter_max_pct=0.0,
            counter_move="",
            defender_faster=False,
            survives_switch=True,
            survives_before_acting=True,
            summary="Không đủ dữ liệu Pokémon để giả lập.",
        )

    sim_own = _clone_with_overrides(base_own, tera_type=own_tera_type, boosts=own_boosts)
    sim_opp = _clone_with_overrides(base_opp, tera_type=opp_tera_type, boosts=opp_boosts)

    in_min, in_max, _ = estimate_opponent_threat(
        sim_own, sim_opp, battle=battle, defender_is_own=True
    )

    best_counter = 0.0
    best_move_name = ""
    if move_id:
        mv = Move(_norm_id(move_id), gen=9)
        est = estimate_damage_pct(mv, sim_own, sim_opp, battle=battle, attacker_is_own=True)
        best_counter = est.max_pct
        best_move_name = mv.id
    else:
        for mv in (getattr(sim_own, "moves", None) or {}).values():
            if mv.category == MoveCategory.STATUS:
                continue
            est = estimate_damage_pct(mv, sim_own, sim_opp, battle=battle, attacker_is_own=True)
            if est.max_pct > best_counter:
                best_counter = est.max_pct
                best_move_name = mv.id

    trick_room = _has_trick_room(battle)
    own_spe = _effective_speed(sim_own, is_own=True, battle=battle, own_side=True)
    opp_spe = _effective_speed(sim_opp, is_own=False, battle=battle, own_side=False)
    own_faster = _is_faster(own_spe, opp_spe, trick_room=trick_room)

    own_hp = _hp_pct(sim_own)
    survives_switch = (entry_hazard_pct + in_max) < own_hp
    survives_before_acting = survives_switch and (
        own_faster or (entry_hazard_pct + 2.0 * in_max) < own_hp
    )

    spd_txt = "nhanh hơn" if own_faster else "chậm hơn"
    if not survives_switch:
        verdict = "NGẤT KHI ĐỔI VÀO"
    elif not survives_before_acting:
        verdict = "CHẾT TRƯỚC KHI ĐÁNH"
    else:
        verdict = "SỐNG ĐỂ PHẢN CÔNG"

    summary = (
        f"Giả lập {sim_own.species} vs {sim_opp.species}: "
        f"chịu ~{in_min:.0f}-{in_max:.0f}% (bẫy -{entry_hazard_pct:.0f}%), "
        f"phản công {best_move_name or 'đòn tốt nhất'} ~{best_counter:.0f}% ({spd_txt}) -> {verdict}"
    )
    return WhatIfResult(
        attacker_species=sim_own.species,
        defender_species=sim_opp.species,
        incoming_min_pct=in_min,
        incoming_max_pct=in_max,
        counter_max_pct=best_counter,
        counter_move=best_move_name,
        defender_faster=own_faster,
        survives_switch=survives_switch,
        survives_before_acting=survives_before_acting,
        summary=summary,
    )
