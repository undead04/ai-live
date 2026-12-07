"""Damage, speed, and guaranteed-no-op mechanics calculations."""

import math
from typing import Any, Dict, List, Optional, Tuple
from poke_env.battle.abstract_battle import AbstractBattle
from poke_env.battle.effect import Effect
from poke_env.battle.field import Field
from poke_env.battle.move import Move
from poke_env.battle.move_category import MoveCategory
from poke_env.battle.pokemon import Pokemon
from poke_env.battle.pokemon_type import PokemonType
from poke_env.battle.side_condition import SideCondition
from poke_env.battle.status import Status
from poke_env.battle.weather import Weather
from poke_env.data import GenData
from src.battle_scouting import randbats_info
from src.pokedex_knowledge import (
    ITEM_SPEED_MULT,
    ITEM_TYPE_IMMUNITIES,
    MOLD_BREAKER_ABILITIES,
    _norm_id,
    effective_move_multiplier,
    known_item,
    safe_move_priority,
)

from src.tactics.constants import (
    _HAZARD_BY_SC,
    _SCREEN_SCS,
    _FIXED_LEVEL_MOVES,
    _POWDER_MOVES,
    _STATUS_MOVE_FALLBACK,
    _HEAL_MOVES,
)
from src.tactics.models import DamageEstimate
from src.tactics.smogon_calc import (
    calculate_smogon_damage_detail,
    calculate_smogon_stats,
)

def resolve_z_move_power(move: Move) -> int:
    """Return Z-Move base power from poke_env metadata or standard Gen 7 BP table."""
    if move.category == MoveCategory.STATUS:
        return 0
    z_bp = int(getattr(move, "z_move_power", 0) or 0)
    if z_bp > 0:
        return z_bp
    bp = int(getattr(move, "base_power", 0) or 0)
    if bp <= 0:
        return 0
    if bp <= 55:
        return 100
    if bp <= 65:
        return 120
    if bp <= 75:
        return 140
    if bp <= 85:
        return 160
    if bp <= 95:
        return 175
    if bp <= 100:
        return 180
    if bp <= 110:
        return 185
    if bp <= 125:
        return 190
    if bp <= 135:
        return 195
    return 200

def resolve_mega_profile(mon: Pokemon, gen: int = 9) -> Optional[Dict[str, Any]]:
    """Look up Mega Evolution types, base_stats, and ability from GenData Pokédex."""
    sp_id = _norm_id(getattr(mon, "species", ""))
    if not sp_id or "mega" in sp_id:
        return None
    pokedex = GenData.from_gen(gen).pokedex
    item_id = known_item(mon)

    candidates: List[str] = []
    if item_id.endswith("x"):
        candidates.append(f"{sp_id}megax")
    elif item_id.endswith("y"):
        candidates.append(f"{sp_id}megay")
    candidates.extend([f"{sp_id}mega", f"{sp_id}megax", f"{sp_id}megay"])

    for cand in candidates:
        entry = pokedex.get(cand)
        if not isinstance(entry, dict):
            continue
        raw_types = entry.get("types") or []
        ptypes: List[PokemonType] = []
        for tname in raw_types:
            try:
                ptypes.append(PokemonType[str(tname).upper()])
            except KeyError:
                pass
        abilities = entry.get("abilities") or {}
        ab_raw = next(iter(abilities.values()), "")
        return {
            "species": cand,
            "base_stats": dict(entry.get("baseStats") or {}),
            "types": ptypes,
            "ability": _norm_id(str(ab_raw)),
        }
    return None

def _stage_mult(stage: int) -> float:
    return (2.0 + stage) / 2.0 if stage >= 0 else 2.0 / (2.0 - stage)

def _estimate_stat(
    mon: Pokemon,
    stat_name: str,
    *,
    is_own: bool,
    base_override: Optional[Dict[str, Any]] = None,
) -> float:
    stats = getattr(mon, "stats", None) or {}
    if is_own and not base_override and stats.get(stat_name) is not None:
        return float(stats[stat_name])
    smogon_stats = calculate_smogon_stats(mon, own_side=is_own, base_override=base_override)
    if smogon_stats is not None and stat_name in smogon_stats[1]:
        return float(smogon_stats[1][stat_name])
    bs = base_override if base_override else (getattr(mon, "base_stats", None) or {})
    base = int(bs.get(stat_name) or 80)
    level = int(getattr(mon, "level", None) or 80)
    core = math.floor(((2 * base + 31 + 21) * level) / 100)
    return float(core + (level + 10 if stat_name == "hp" else 5))

def _has_trick_room(battle: Optional[AbstractBattle]) -> bool:
    if battle is None:
        return False
    return Field.TRICK_ROOM in (getattr(battle, "fields", None) or {})

def _effective_speed(
    mon: Pokemon,
    *,
    is_own: bool,
    base_override: Optional[Dict[str, Any]] = None,
    battle: Optional[AbstractBattle] = None,
    own_side: Optional[bool] = None,
) -> float:
    side_flag = is_own if own_side is None else own_side
    smogon_stats = calculate_smogon_stats(
        mon,
        battle=battle,
        own_side=side_flag,
        base_override=base_override,
    )
    if smogon_stats is not None:
        stats, raw_stats = smogon_stats
        eff_spe = float(stats["spe"])
        own_raw = (getattr(mon, "stats", None) or {}).get("spe") if (is_own and not base_override) else None
        if own_raw is not None and raw_stats.get("spe"):
            eff_spe *= float(own_raw) / max(1.0, float(raw_stats["spe"]))
        return eff_spe

    spd = _estimate_stat(mon, "spe", is_own=is_own, base_override=base_override)
    spd *= _stage_mult(int((getattr(mon, "boosts", None) or {}).get("spe") or 0))
    if getattr(mon, "status", None) == Status.PAR:
        spd *= 0.5
    spd *= ITEM_SPEED_MULT.get(known_item(mon), 1.0)
    if battle is not None:
        scs = (
            (getattr(battle, "side_conditions", None) or {})
            if side_flag
            else (getattr(battle, "opponent_side_conditions", None) or {})
        )
        if SideCondition.TAILWIND in scs:
            spd *= 2.0
    return spd

def _is_faster(me_spe: float, opp_spe: float, *, trick_room: bool = False) -> bool:
    if trick_room:
        return me_spe < opp_spe * 0.95
    return me_spe > opp_spe * 1.05

def _hp_pct(mon: Pokemon) -> float:
    frac = getattr(mon, "current_hp_fraction", None)
    if frac is None:
        return 100.0
    val = float(frac)
    if val <= 0.0 and not getattr(mon, "fainted", False):
        return 100.0
    return max(0.0, min(100.0, val * 100.0))

def _expected_hits(move: Move, atk_ab: str) -> float:
    n_hit = getattr(move, "n_hit", None)
    if isinstance(n_hit, (tuple, list)) and len(n_hit) == 2:
        lo, hi = int(n_hit[0]), int(n_hit[1])
        if hi > lo:
            return float(hi) if atk_ab == "skilllink" else (3.1 if (lo, hi) == (2, 5) else (lo + hi) / 2.0)
        return float(max(1, lo))
    if isinstance(n_hit, (int, float)) and n_hit > 1:
        return float(n_hit)
    return 1.0

def _ko_label(min_pct: float, max_pct: float, target_hp_pct: float) -> str:
    hp = max(1.0, target_hp_pct)
    if min_pct >= hp:
        return "CHẮC CHẮN OHKO"
    if max_pct >= hp:
        return "CÓ THỂ OHKO"
    if min_pct * 2.0 >= hp:
        return "2HKO"
    if min_pct * 3.0 >= hp:
        return "3HKO"
    return "SÁT THƯƠNG THẤP"

def _is_grounded_mon(
    mon: Pokemon,
    battle: Optional[AbstractBattle] = None,
    *,
    tera_type: Any = None,
) -> bool:
    """Return True if mon is grounded (affected by Terrain / Grassy EQ halving)."""
    fields = set(getattr(battle, "fields", None) or ()) if battle is not None else set()
    if Field.GRAVITY in fields:
        return True
    if known_item(mon) == "ironball":
        return True
    if known_item(mon) == "airballoon":
        return False
    if _norm_id(getattr(mon, "ability", None)) == "levitate":
        return False
    if tera_type is not None:
        return getattr(tera_type, "name", "").upper() != "FLYING"
    mon_types = {t.name.upper() for t in (getattr(mon, "types", None) or ()) if t is not None}
    return "FLYING" not in mon_types


def estimate_end_of_turn_chip_pct(
    mon: Pokemon,
    battle: Optional[AbstractBattle] = None,
) -> float:
    """Estimate net % HP lost (>0) or healed (<0) at end of turn from status/weather/effects/item."""
    ab = _norm_id(getattr(mon, "ability", None))
    if ab == "magicguard":
        return 0.0
    chip = 0.0
    st = getattr(mon, "status", None)
    if st == Status.BRN:
        chip += 3.125 if ab == "heatproof" else 6.25
    elif st == Status.PSN:
        chip += -12.5 if ab == "poisonheal" else 12.5
    elif st == Status.TOX:
        chip += -12.5 if ab == "poisonheal" else 12.5

    weathers = set(getattr(battle, "weather", None) or ()) if battle is not None else set()
    item = known_item(mon)
    mon_types = {t.name.upper() for t in (getattr(mon, "types", None) or ()) if t is not None}
    if Weather.SANDSTORM in weathers:
        if not (mon_types & {"ROCK", "GROUND", "STEEL"}) and ab not in (
            "overcoat", "sandveil", "sandrush", "sandforce"
        ) and item != "safetygoggles":
            chip += 6.25

    effects = getattr(mon, "effects", None) or {}
    if Effect.LEECH_SEED in effects:
        chip += 12.5
    salt_cure_eff = getattr(Effect, "SALT_CURE", None)
    if salt_cure_eff is not None and salt_cure_eff in effects:
        chip += 25.0 if (mon_types & {"WATER", "STEEL"}) else 12.5

    if item == "leftovers":
        chip -= 6.25
    elif item == "blacksludge":
        chip += -6.25 if "POISON" in mon_types else 12.5
    return chip


def _finalize_damage_estimate(
    min_pct: float,
    max_pct: float,
    mult: float,
    note: str,
    *,
    opp_hp_pct: float,
    hits: float,
    is_phys: bool,
    atk_ab: str,
    def_ab: str,
    def_item: str,
    defender: Pokemon,
    ko_n: Optional[int] = None,
    ko_chance: Optional[float] = None,
) -> DamageEstimate:
    """Apply full-HP OHKO guards (Sash/Sturdy/Disguise/Ice Face) and label KO tier."""
    if ko_n is not None and ko_chance is not None:
        if ko_n == 1:
            ko_tag = (
                "CHẮC CHẮN OHKO"
                if ko_chance >= 0.999
                else f"CÓ THỂ OHKO ({int(round(ko_chance * 100))}%)"
            )
        elif ko_n == 2:
            ko_tag = "2HKO" if ko_chance >= 0.999 else "2HKO (roll)"
        elif ko_n == 3:
            ko_tag = "3HKO"
        else:
            ko_tag = "SÁT THƯƠNG THẤP"
    else:
        ko_tag = _ko_label(min_pct, max_pct, opp_hp_pct)

    if hits == 1.0 and opp_hp_pct >= 99.0:
        def_species = _norm_id(getattr(defender, "species", ""))
        ignores_def_ab = atk_ab in MOLD_BREAKER_ABILITIES
        if def_ab == "disguise" and not ignores_def_ab and "busted" not in def_species:
            return DamageEstimate(0.0, 12.5, mult, "VỠ DISGUISE (~12%)", False, note)
        if def_ab == "iceface" and is_phys and not ignores_def_ab and "noice" not in def_species:
            return DamageEstimate(0.0, 0.0, mult, "VỠ ICE FACE (0%)", False, note)
        if max_pct >= 99.0 and (
            def_item == "focussash" or (def_ab == "sturdy" and not ignores_def_ab)
        ):
            min_pct = min(min_pct, 99.0)
            max_pct = min(max_pct, 99.0)
            ko_tag = "TRỤ 1 HP (Sash/Sturdy)"
    return DamageEstimate(min_pct, max_pct, mult, ko_tag, False, note)


def estimate_damage_pct(
    move: Move,
    attacker: Pokemon,
    defender: Optional[Pokemon],
    *,
    battle: Optional[AbstractBattle] = None,
    mega: bool = False,
    z_move: bool = False,
    terastallize: bool = False,
    attacker_is_own: bool = True,
) -> DamageEstimate:
    """Estimate % HP damage range and KO tier for a move (supporting Mega, Z-Move, Tera)."""
    if defender is None:
        return DamageEstimate(0.0, 0.0, 1.0, "KHÔNG RÕ", False, "")
    if _norm_id(getattr(move, "id", "")) == "recharge":
        return DamageEstimate(0.0, 0.0, 1.0, "NẠP LẠI", False, "Đang nạp lại (Recharge)")

    mega_prof = resolve_mega_profile(attacker) if mega else None
    base_override = mega_prof["base_stats"] if mega_prof else None
    atk_types = list(mega_prof["types"]) if (mega_prof and mega_prof["types"]) else [
        t for t in (getattr(attacker, "types", None) or []) if t is not None
    ]
    atk_ab = mega_prof["ability"] if mega_prof else _norm_id(getattr(attacker, "ability", None))
    def_ab = _norm_id(getattr(defender, "ability", None))

    mult, note = effective_move_multiplier(move, attacker, defender)
    # Mega with Mold Breaker-family ability bypasses defensive ability immunities
    if mult == 0.0 and mega_prof and atk_ab in MOLD_BREAKER_ABILITIES:
        raw_mult = float(defender.damage_multiplier(move))
        if raw_mult > 0.0 and ITEM_TYPE_IMMUNITIES.get(known_item(defender)) != (
            move.type.name.upper() if move.type else ""
        ):
            mult = raw_mult
            note = f"Hiệu quả x{mult:g} (xuyên Ability)"

    if mult == 0.0:
        return DamageEstimate(0.0, 0.0, 0.0, "VÔ HIỆU", True, note)

    if move.category == MoveCategory.STATUS:
        return DamageEstimate(0.0, 0.0, mult, "TRẠNG THÁI", False, note)

    weathers = set(getattr(battle, "weather", None) or ()) if battle is not None else set()
    fields = set(getattr(battle, "fields", None) or ()) if battle is not None else set()
    tera_type = getattr(attacker, "tera_type", None) if terastallize else None
    atk_grounded = _is_grounded_mon(attacker, battle, tera_type=tera_type)
    def_grounded = _is_grounded_mon(defender, battle)

    if Field.PSYCHIC_TERRAIN in fields and def_grounded and safe_move_priority(move) > 0:
        return DamageEstimate(0.0, 0.0, 0.0, "VÔ HIỆU", True, "MIỄN NHIỄM (Psychic Terrain chặn chiêu ưu tiên)")

    level = int(getattr(attacker, "level", None) or 80)
    def_max_hp = max(1.0, _estimate_stat(defender, "hp", is_own=not attacker_is_own))
    opp_hp_pct = _hp_pct(defender)

    if move.id in _FIXED_LEVEL_MOVES:
        pct = 100.0 * level / def_max_hp
        return DamageEstimate(pct, pct, mult, _ko_label(pct, pct, opp_hp_pct), False, note)

    move_id = _norm_id(getattr(move, "id", ""))
    atk_item = known_item(attacker)
    def_item = known_item(defender)
    is_phys = move.category == MoveCategory.PHYSICAL
    hits = 1.0 if z_move else _expected_hits(move, atk_ab)

    smogon_detail = calculate_smogon_damage_detail(
        move,
        attacker,
        defender,
        battle=battle,
        species_override=str(mega_prof["species"]) if mega_prof else "",
        ability_override=atk_ab if mega_prof else "",
        z_move=z_move,
        terastallize=terastallize,
        attacker_is_own=attacker_is_own,
    )
    if smogon_detail is not None:
        return _finalize_damage_estimate(
            float(smogon_detail["min_pct"]),
            float(smogon_detail["max_pct"]),
            mult,
            note,
            opp_hp_pct=opp_hp_pct,
            hits=1.0 if z_move else float(smogon_detail.get("hits") or hits),
            is_phys=is_phys,
            atk_ab=atk_ab,
            def_ab=def_ab,
            def_item=def_item,
            defender=defender,
            ko_n=smogon_detail.get("ko_n"),
            ko_chance=smogon_detail.get("ko_chance"),
        )

    # Minimal offline fallback when @smogon/calc Node worker is unavailable/disabled
    bp = resolve_z_move_power(move) if z_move else int(getattr(move, "base_power", 0) or 0)
    if bp <= 0:
        bp = 60

    atk_stat_key = "def" if move.id == "bodypress" else ("atk" if is_phys else "spa")
    def_stat_key = "def" if (is_phys or move.id in ("psyshock", "psystrike", "secretsword")) else "spd"

    atk_val = _estimate_stat(attacker, atk_stat_key, is_own=attacker_is_own, base_override=base_override)
    def_val = _estimate_stat(defender, def_stat_key, is_own=not attacker_is_own)

    atk_boosts = getattr(attacker, "boosts", None) or {}
    def_boosts = getattr(defender, "boosts", None) or {}
    if def_ab != "unaware":
        atk_val *= _stage_mult(int(atk_boosts.get(atk_stat_key) or 0))
    if atk_ab != "unaware":
        def_val *= _stage_mult(int(def_boosts.get(def_stat_key) or 0))

    base_dmg = (((2.0 * level / 5.0 + 2.0) * bp * (atk_val / max(1.0, def_val))) / 50.0) + 2.0
    base_dmg *= hits

    in_orig = move.type is not None and move.type in atk_types
    if terastallize and tera_type is not None and move.type == tera_type:
        stab = 2.0 if in_orig else 1.5
    elif in_orig:
        stab = 1.5
    else:
        stab = 1.0
    base_dmg *= stab * mult

    max_pct = max(0.0, 100.0 * base_dmg / def_max_hp)
    min_pct = max_pct * 0.85
    return _finalize_damage_estimate(
        min_pct,
        max_pct,
        mult,
        note,
        opp_hp_pct=opp_hp_pct,
        hits=hits,
        is_phys=is_phys,
        atk_ab=atk_ab,
        def_ab=def_ab,
        def_item=def_item,
        defender=defender,
    )

_STAB_MOVE_BY_TYPE: Dict[str, Tuple[str, str]] = {
    "NORMAL": ("bodyslam", "hypervoice"),
    "FIRE": ("blazekick", "flamethrower"),
    "WATER": ("liquidation", "surf"),
    "GRASS": ("seedbomb", "energyball"),
    "ELECTRIC": ("thunderpunch", "thunderbolt"),
    "ICE": ("iciclecrash", "icebeam"),
    "FIGHTING": ("sacredsword", "aurasphere"),
    "POISON": ("poisonjab", "sludgebomb"),
    "GROUND": ("drillrun", "earthpower"),
    "FLYING": ("drillpeck", "airslash"),
    "PSYCHIC": ("zenheadbutt", "psychic"),
    "BUG": ("xscissor", "bugbuzz"),
    "ROCK": ("rockslide", "powergem"),
    "GHOST": ("shadowclaw", "shadowball"),
    "DRAGON": ("dragonclaw", "dragonpulse"),
    "DARK": ("crunch", "darkpulse"),
    "STEEL": ("ironhead", "flashcannon"),
    "FAIRY": ("playrough", "dazzlinggleam"),
}


def estimate_opponent_threat(
    defender: Pokemon,
    attacker: Optional[Pokemon],
    *,
    battle: Optional[AbstractBattle] = None,
    defender_is_own: bool = True,
) -> Tuple[float, float, str]:
    """Estimate worst incoming % HP damage from opponent's revealed moves and STAB baseline."""
    if attacker is None:
        return (0.0, 0.0, "Chưa rõ")

    worst_min, worst_max = 0.0, 0.0
    revealed_damaging = [
        mv
        for mv in (getattr(attacker, "moves", None) or {}).values()
        if mv.category != MoveCategory.STATUS and (mv.base_power or 0) > 0
    ]
    for mv in revealed_damaging:
        est = estimate_damage_pct(
            mv, attacker, defender, battle=battle, attacker_is_own=not defender_is_own
        )
        if est.max_pct > worst_max:
            worst_min, worst_max = est.min_pct, est.max_pct

    # If opponent hasn't revealed >=2 damaging moves, check representative ~85-BP STAB via @smogon/calc + randbats coverage
    if len(revealed_damaging) < 2:
        bs = getattr(attacker, "base_stats", None) or {}
        use_phys = int(bs.get("atk") or 80) >= int(bs.get("spa") or 80)
        for pt in getattr(attacker, "types", None) or []:
            if pt is None:
                continue
            pair = _STAB_MOVE_BY_TYPE.get(pt.name.upper())
            if not pair:
                continue
            rep_id = pair[0] if use_phys else pair[1]
            stab_est = estimate_damage_pct(
                Move(rep_id, gen=9),
                attacker,
                defender,
                battle=battle,
                attacker_is_own=not defender_is_own,
            )
            if stab_est.max_pct > worst_max:
                worst_min, worst_max = stab_est.min_pct, stab_est.max_pct

        revealed_ids = {_norm_id(k) for k in (getattr(attacker, "moves", None) or {}).keys()}
        rb = randbats_info(getattr(attacker, "species", ""))
        if rb and rb.get("moves"):
            checked_cov = 0
            for cov_id in rb["moves"]:
                nid = _norm_id(cov_id)
                if not nid or nid in revealed_ids:
                    continue
                checked_cov += 1
                if checked_cov > 8:
                    break
                try:
                    cov_mv = Move(nid, gen=9)
                    if cov_mv.category == MoveCategory.STATUS or int(getattr(cov_mv, "base_power", 0) or 0) <= 0:
                        continue
                    cov_est = estimate_damage_pct(
                        cov_mv, attacker, defender, battle=battle, attacker_is_own=not defender_is_own
                    )
                    cov_mx = cov_est.max_pct * 0.90
                    cov_mn = cov_est.min_pct * 0.90
                    if cov_mx > worst_max:
                        worst_min, worst_max = cov_mn, cov_mx
                except Exception:
                    continue

    def_hp_pct = _hp_pct(defender)
    if worst_min >= def_hp_pct:
        lbl = f"NGUY HIỂM CHẮC CHẮN OHKO (~{worst_min:.0f}-{worst_max:.0f}%)"
    elif worst_max >= def_hp_pct:
        lbl = f"Nguy cơ OHKO (~{worst_min:.0f}-{worst_max:.0f}%)"
    elif worst_min * 2.0 >= def_hp_pct:
        lbl = f"Đe doạ 2HKO (~{worst_min:.0f}-{worst_max:.0f}%)"
    else:
        lbl = f"Áp lực thấp (~{worst_min:.0f}-{worst_max:.0f}%)"
    return (worst_min, worst_max, lbl)

def check_field_noop(
    move: Move,
    battle: AbstractBattle,
    me: Optional[Pokemon],
    opp: Optional[Pokemon] = None,
) -> Tuple[bool, str]:
    """Detect guaranteed wasted status/field/healing/ailment moves based on current field & HP."""
    if opp is None:
        opp = getattr(battle, "opponent_active_pokemon", None)

    mv_id = _norm_id(getattr(move, "id", ""))
    if mv_id == "recharge":
        return (False, "")

    sc = getattr(move, "side_condition", None)
    if sc is not None:
        opp_scs = getattr(battle, "opponent_side_conditions", None) or {}
        own_scs = getattr(battle, "side_conditions", None) or {}
        if sc in _HAZARD_BY_SC:
            max_layers, msg = _HAZARD_BY_SC[sc]
            cur_layers = int(opp_scs.get(sc, 0) or 0)
            if cur_layers >= max_layers:
                return (True, f"VÔ HIỆU ({msg})")
        if sc in _SCREEN_SCS and sc in own_scs:
            return (True, f"VÔ HIỆU ({sc.name} đã bật)")

    if move.category == MoveCategory.STATUS and (
        mv_id in _HEAL_MOVES or float(getattr(move, "heal", 0) or 0) > 0
    ):
        if me is not None and _hp_pct(me) >= 95.0:
            return (True, "VÔ HIỆU (HP đã gần đầy)")

    if mv_id == "substitute" and me is not None:
        me_effects = getattr(me, "effects", None) or {}
        if Effect.SUBSTITUTE in me_effects:
            return (True, "VÔ HIỆU (đã có Substitute trên sân)")
        if _hp_pct(me) <= 25.0:
            return (True, "VÔ HIỆU (HP <= 25% không đủ tạo Substitute)")

    if opp is not None:
        opp_effects = getattr(opp, "effects", None) or {}
        opp_types = [t for t in (getattr(opp, "types", None) or ()) if t is not None]
        opp_status = getattr(opp, "status", None)

        if mv_id == "leechseed":
            if Effect.LEECH_SEED in opp_effects:
                return (True, "VÔ HIỆU (địch đã dính Leech Seed)")
            if PokemonType.GRASS in opp_types:
                return (True, "MIỄN NHIỄM (hệ Grass miễn Leech Seed)")

        if mv_id == "taunt" and Effect.TAUNT in opp_effects:
            return (True, "VÔ HIỆU (địch đã bị Taunt)")
        if mv_id == "encore" and Effect.ENCORE in opp_effects:
            return (True, "VÔ HIỆU (địch đã bị Encore)")
        if mv_id == "yawn":
            if Effect.YAWN in opp_effects:
                return (True, "VÔ HIỆU (địch đã dính Yawn)")
            if opp_status is not None:
                return (True, f"VÔ HIỆU (địch đã dính {opp_status.name})")

        if move.category == MoveCategory.STATUS:
            mv_status = getattr(move, "status", None)
            if mv_status is None:
                mv_status = _STATUS_MOVE_FALLBACK.get(mv_id)
            if mv_status is not None:
                if mv_id in _POWDER_MOVES and PokemonType.GRASS in opp_types:
                    return (True, "MIỄN NHIỄM (hệ Grass miễn chiêu Bột/Powder)")
                if opp_status is not None:
                    return (True, f"VÔ HIỆU (địch đã dính {opp_status.name})")
                if mv_status == Status.BRN and PokemonType.FIRE in opp_types:
                    return (True, "MIỄN NHIỄM (hệ Fire miễn Burn)")
                if mv_status == Status.PAR:
                    if PokemonType.ELECTRIC in opp_types:
                        return (True, "MIỄN NHIỄM (hệ Electric miễn Paralyze)")
                    if mv_id == "thunderwave" and PokemonType.GROUND in opp_types:
                        return (True, "MIỄN NHIỄM (Thunder Wave vô hiệu với hệ Ground)")
                if mv_status in (Status.PSN, Status.TOX) and (
                    PokemonType.POISON in opp_types or PokemonType.STEEL in opp_types
                ):
                    me_ab = _norm_id(getattr(me, "ability", "") if me is not None else "")
                    if me_ab != "corrosion":
                        return (True, "MIỄN NHIỄM (hệ Poison/Steel miễn Toxic/Poison)")

    return (False, "")
