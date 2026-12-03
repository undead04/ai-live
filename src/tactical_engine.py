"""Layer 1 deterministic tactical engine (damage range, immunities, Mega/Z-Move/Tera, anti-switch-loop)."""

from dataclasses import dataclass, field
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
    ABILITY_TYPE_IMMUNITIES,
    ABILITY_TYPE_RESISTANCES,
    ITEM_SPEED_MULT,
    ITEM_TYPE_IMMUNITIES,
    MOLD_BREAKER_ABILITIES,
    _norm_id,
    defensive_risk,
    effective_move_multiplier,
    known_item,
    safe_move_flags,
    safe_move_priority,
)

_TYPE_BOOST_ITEMS: Dict[str, str] = {
    "silkscarf": "NORMAL",
    "charcoal": "FIRE",
    "mysticwater": "WATER",
    "miracleseed": "GRASS",
    "magnet": "ELECTRIC",
    "nevermeltice": "ICE",
    "blackbelt": "FIGHTING",
    "poisonbarb": "POISON",
    "softsand": "GROUND",
    "sharpbeak": "FLYING",
    "twistedspoon": "PSYCHIC",
    "silverpowder": "BUG",
    "hardstone": "ROCK",
    "spelltag": "GHOST",
    "dragonfang": "DRAGON",
    "blackglasses": "DARK",
    "metalcoat": "STEEL",
    "fairyfeather": "FAIRY",
    "flameplate": "FIRE",
    "splashplate": "WATER",
    "meadowplate": "GRASS",
    "zapplate": "ELECTRIC",
    "icicleplate": "ICE",
    "fistplate": "FIGHTING",
    "toxicplate": "POISON",
    "earthplate": "GROUND",
    "skyplate": "FLYING",
    "mindplate": "PSYCHIC",
    "insectplate": "BUG",
    "stoneplate": "ROCK",
    "spookyplate": "GHOST",
    "dracoplate": "DRAGON",
    "dreadplate": "DARK",
    "ironplate": "STEEL",
    "pixieplate": "FAIRY",
}

_SETUP_MOVES = {
    "swordsdance", "nastyplot", "calmmind", "dragondance", "quiverdance",
    "bulkup", "coil", "shellsmash", "tailglow", "agility", "rockpolish",
    "shiftgear", "victorydance", "tidyup", "clangoroussoul",
}

_HEAL_MOVES = {
    "recover", "roost", "softboiled", "synthesis", "morningsun",
    "moonlight", "slackoff", "shoreup", "milkdrink", "strengthsap",
}

_HAZARD_BY_SC = {
    SideCondition.STEALTH_ROCK: (1, "Stealth Rock đã có sẵn"),
    SideCondition.SPIKES: (3, "Spikes đã tối đa 3 lớp"),
    SideCondition.TOXIC_SPIKES: (2, "Toxic Spikes đã tối đa 2 lớp"),
    SideCondition.STICKY_WEB: (1, "Sticky Web đã có sẵn"),
}

_SCREEN_SCS = {
    SideCondition.REFLECT,
    SideCondition.LIGHT_SCREEN,
    SideCondition.AURORA_VEIL,
}

_SUN_WEATHERS = {Weather.SUNNYDAY, Weather.DESOLATELAND}
_RAIN_WEATHERS = {Weather.RAINDANCE, Weather.PRIMORDIALSEA}
_FIXED_LEVEL_MOVES = {"nightshade", "seismictoss"}


@dataclass
class DamageEstimate:
    min_pct: float
    max_pct: float
    mult: float
    ko_tag: str
    is_immune: bool
    note: str = ""


@dataclass
class ScoredAction:
    label: str
    score: float
    summary: str
    is_noop: bool
    noop_reason: str = ""
    gimmick: str = ""


@dataclass
class TacticalReport:
    summary_text: str
    filtered_legal_actions: List[str]
    masked_actions: List[Tuple[str, str]]
    should_think: bool
    think_reason: str
    scored_actions: List[ScoredAction] = field(default_factory=list)
    recommended_action: str = ""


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
    spd = _estimate_stat(mon, "spe", is_own=is_own, base_override=base_override)
    spd *= _stage_mult(int((getattr(mon, "boosts", None) or {}).get("spe") or 0))
    if getattr(mon, "status", None) == Status.PAR:
        spd *= 0.5
    spd *= ITEM_SPEED_MULT.get(known_item(mon), 1.0)
    if battle is not None:
        side_flag = is_own if own_side is None else own_side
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

    level = int(getattr(attacker, "level", None) or 80)
    def_max_hp = max(1.0, _estimate_stat(defender, "hp", is_own=not attacker_is_own))
    opp_hp_pct = _hp_pct(defender)

    if move.id in _FIXED_LEVEL_MOVES:
        pct = 100.0 * level / def_max_hp
        return DamageEstimate(pct, pct, mult, _ko_label(pct, pct, opp_hp_pct), False, note)

    bp = resolve_z_move_power(move) if z_move else int(getattr(move, "base_power", 0) or 0)
    if bp <= 0:
        bp = 60  # Dynamic-BP moves (e.g. Low Kick, Gyro Ball, Electro Ball) conservative baseline

    flags = safe_move_flags(move)
    mtype_name = move.type.name.upper() if move.type else ""

    # Ability base-power modifiers (Z-Moves ignore Technician)
    if not z_move and atk_ab == "technician" and bp <= 60:
        bp = int(round(bp * 1.5))
    if atk_ab == "toughclaws" and "contact" in flags:
        bp = int(round(bp * 1.3))
    if atk_ab == "sharpness" and "slicing" in flags:
        bp = int(round(bp * 1.5))
    if atk_ab == "sheerforce" and getattr(move, "secondary", None):
        bp = int(round(bp * 1.3))

    # Determine offensive & defensive stat channels
    is_phys = move.category == MoveCategory.PHYSICAL
    atk_stat_key = "def" if move.id == "bodypress" else ("atk" if is_phys else "spa")
    if move.id in ("psyshock", "psystrike", "secretsword"):
        def_stat_key = "def"
    else:
        def_stat_key = "def" if is_phys else "spd"

    atk_val = _estimate_stat(attacker, atk_stat_key, is_own=attacker_is_own, base_override=base_override)
    def_val = _estimate_stat(defender, def_stat_key, is_own=not attacker_is_own)

    atk_boosts = getattr(attacker, "boosts", None) or {}
    def_boosts = getattr(defender, "boosts", None) or {}
    if def_ab != "unaware":
        atk_val *= _stage_mult(int(atk_boosts.get(atk_stat_key) or 0))
    if atk_ab != "unaware":
        def_val *= _stage_mult(int(def_boosts.get(def_stat_key) or 0))

    atk_item = known_item(attacker)
    def_item = known_item(defender)

    if is_phys:
        if atk_ab in ("hugepower", "purepower"):
            atk_val *= 2.0
        if atk_item == "choiceband":
            atk_val *= 1.5
        if getattr(attacker, "status", None) == Status.BRN and atk_ab != "guts" and move.id != "facade":
            atk_val *= 0.5
        if atk_ab == "guts" and getattr(attacker, "status", None) is not None:
            atk_val *= 1.5
    else:
        if atk_item == "choicespecs":
            atk_val *= 1.5

    if def_stat_key == "spd" and def_item == "assaultvest":
        def_val *= 1.5
    if def_item == "eviolite":
        def_val *= 1.5

    hits = 1.0 if z_move else _expected_hits(move, atk_ab)
    base_dmg = (((2.0 * level / 5.0 + 2.0) * bp * (atk_val / max(1.0, def_val))) / 50.0) + 2.0
    base_dmg *= hits

    # STAB calculation (including Terastallization)
    stab = 1.0
    tera_type = getattr(attacker, "tera_type", None) if terastallize else None
    in_orig = move.type is not None and move.type in atk_types
    if terastallize and tera_type is not None and move.type == tera_type:
        stab = 2.0 if in_orig else 1.5
    elif in_orig:
        stab = 2.0 if atk_ab == "adaptability" else 1.5
    base_dmg *= stab

    # Weather modifiers
    weathers = set(getattr(battle, "weather", None) or ()) if battle is not None else set()
    if weathers & _SUN_WEATHERS:
        if mtype_name == "FIRE":
            base_dmg *= 1.5
        elif mtype_name == "WATER":
            base_dmg *= 0.5
    elif weathers & _RAIN_WEATHERS:
        if mtype_name == "WATER":
            base_dmg *= 1.5
        elif mtype_name == "FIRE":
            base_dmg *= 0.5

    base_dmg *= mult

    # Item & Ability final damage modifiers
    if atk_item == "lifeorb":
        base_dmg *= 1.3
    elif atk_item == "expertbelt" and mult >= 2.0:
        base_dmg *= 1.2
    elif _TYPE_BOOST_ITEMS.get(atk_item) == mtype_name:
        base_dmg *= 1.2

    if atk_ab == "waterbubble" and mtype_name == "FIRE":
        base_dmg *= 0.5
    elif atk_ab == "waterbubble" and mtype_name == "WATER":
        base_dmg *= 2.0

    if atk_ab not in MOLD_BREAKER_ABILITIES:
        if def_ab in ("multiscale", "shadowshield") and opp_hp_pct >= 99.0:
            base_dmg *= 0.5

    max_pct = max(0.0, 100.0 * base_dmg / def_max_hp)
    min_pct = max_pct * 0.85
    ko_tag = _ko_label(min_pct, max_pct, opp_hp_pct)
    return DamageEstimate(min_pct, max_pct, mult, ko_tag, False, note)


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

    # If opponent hasn't revealed >=2 damaging moves, check representative 85-BP STAB + common randbats coverage
    if len(revealed_damaging) < 2:
        bs = getattr(attacker, "base_stats", None) or {}
        use_phys = int(bs.get("atk") or 80) >= int(bs.get("spa") or 80)
        atk_ab = _norm_id(getattr(attacker, "ability", None))
        def_ab = _norm_id(getattr(defender, "ability", None))
        atk_item = known_item(attacker)
        def_item = known_item(defender)
        is_grounded = def_item in ("ironball",)
        ignores = atk_ab in MOLD_BREAKER_ABILITIES
        level = int(getattr(attacker, "level", None) or 80)
        atk_key = "atk" if use_phys else "spa"
        def_key = "def" if use_phys else "spd"
        atk_stat = _estimate_stat(attacker, atk_key, is_own=not defender_is_own)
        def_stat = _estimate_stat(defender, def_key, is_own=defender_is_own)
        def_hp = max(1.0, _estimate_stat(defender, "hp", is_own=defender_is_own))

        atk_boosts = getattr(attacker, "boosts", None) or {}
        def_boosts = getattr(defender, "boosts", None) or {}
        if def_ab != "unaware":
            atk_stat *= _stage_mult(int(atk_boosts.get(atk_key) or 0))
        if atk_ab != "unaware":
            def_stat *= _stage_mult(int(def_boosts.get(def_key) or 0))

        if use_phys:
            if atk_ab in ("hugepower", "purepower"):
                atk_stat *= 2.0
            if atk_item == "choiceband":
                atk_stat *= 1.5
            if getattr(attacker, "status", None) == Status.BRN and atk_ab != "guts":
                atk_stat *= 0.5
            if atk_ab == "guts" and getattr(attacker, "status", None) is not None:
                atk_stat *= 1.5
        else:
            if atk_item == "choicespecs":
                atk_stat *= 1.5

        if def_key == "spd" and def_item == "assaultvest":
            def_stat *= 1.5
        if def_item == "eviolite":
            def_stat *= 1.5

        weathers = set(getattr(battle, "weather", None) or ()) if battle is not None else set()

        for pt in getattr(attacker, "types", None) or []:
            if pt is None:
                continue
            m = float(defender.damage_multiplier(pt))
            tname = pt.name.upper()
            if m > 0.0:
                if not (is_grounded and tname == "GROUND") and ITEM_TYPE_IMMUNITIES.get(def_item) == tname:
                    m = 0.0
                elif not ignores and def_ab:
                    if ABILITY_TYPE_IMMUNITIES.get(def_ab) == tname and not (
                        is_grounded and tname == "GROUND"
                    ):
                        m = 0.0
                    elif tname in ABILITY_TYPE_RESISTANCES.get(def_ab, {}):
                        m *= ABILITY_TYPE_RESISTANCES[def_ab][tname]
            if m <= 0.0:
                continue
            dmg = ((((2.0 * level / 5.0 + 2.0) * 85.0 * (atk_stat / max(1.0, def_stat))) / 50.0) + 2.0)
            dmg *= 1.5 * m
            if weathers & _SUN_WEATHERS:
                if tname == "FIRE":
                    dmg *= 1.5
                elif tname == "WATER":
                    dmg *= 0.5
            elif weathers & _RAIN_WEATHERS:
                if tname == "WATER":
                    dmg *= 1.5
                elif tname == "FIRE":
                    dmg *= 0.5
            if atk_item == "lifeorb":
                dmg *= 1.3
            mx = 100.0 * dmg / def_hp
            mn = mx * 0.85
            if mx > worst_max:
                worst_min, worst_max = mn, mx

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


_POWDER_MOVES = frozenset({"spore", "sleeppowder", "stunspore", "poisonpowder"})

_STATUS_MOVE_FALLBACK: Dict[str, Status] = {
    "willowisp": Status.BRN,
    "thunderwave": Status.PAR,
    "glare": Status.PAR,
    "stunspore": Status.PAR,
    "toxic": Status.TOX,
    "poisonpowder": Status.PSN,
    "spore": Status.SLP,
    "sleeppowder": Status.SLP,
    "hypnosis": Status.SLP,
}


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


def _estimate_switch_hazard_pct(
    mon: Pokemon, battle: Optional[AbstractBattle]
) -> Tuple[float, float, str, bool]:
    """Estimate entry hazard HP loss (%), status penalty, note, and Sticky Web drop on switch-in."""
    if battle is None:
        return (0.0, 0.0, "", False)

    own_scs = getattr(battle, "side_conditions", None) or {}
    if not own_scs:
        return (0.0, 0.0, "", False)

    mon_item = known_item(mon)
    mon_ab = _norm_id(getattr(mon, "ability", None))
    if mon_item == "heavydutyboots" or mon_ab == "magicguard":
        return (0.0, 0.0, "", False)

    mon_types = {t.name.upper() for t in (getattr(mon, "types", None) or ()) if t is not None}
    is_grounded = mon_item == "ironball" or (
        "FLYING" not in mon_types and mon_ab != "levitate" and mon_item != "airballoon"
    )

    direct_pct = 0.0
    if SideCondition.STEALTH_ROCK in own_scs:
        try:
            rock_mult = float(mon.damage_multiplier(PokemonType.ROCK))
        except Exception:
            rock_mult = 1.0
        direct_pct += 12.5 * rock_mult

    spikes_layers = int(own_scs.get(SideCondition.SPIKES, 0) or 0)
    if is_grounded and spikes_layers > 0:
        direct_pct += {1: 12.5, 2: 16.67}.get(spikes_layers, 25.0)

    status_pen = 0.0
    tsp_layers = int(own_scs.get(SideCondition.TOXIC_SPIKES, 0) or 0)
    if (
        is_grounded
        and tsp_layers > 0
        and getattr(mon, "status", None) is None
        and "POISON" not in mon_types
        and "STEEL" not in mon_types
    ):
        status_pen = 16.0 if tsp_layers >= 2 else 10.0

    loses_speed_web = bool(is_grounded and SideCondition.STICKY_WEB in own_scs)

    bits: List[str] = []
    if direct_pct >= 1.0:
        bits.append(f"bẫy -{direct_pct:.0f}%")
    if status_pen > 0:
        bits.append("+độc")
    if loses_speed_web:
        bits.append("+Web")
    return (direct_pct, status_pen, ", ".join(bits), loses_speed_web)


def _tera_flip_bonus(me: Pokemon, opp: Optional[Pokemon], move: Move) -> bool:
    """Check if Terastallizing flips a >=2x weakness from opponent types into a resist (<=0.5x)."""
    tera_type = getattr(me, "tera_type", None)
    if tera_type is None or opp is None:
        return False
    _ = move
    for t in getattr(opp, "types", None) or []:
        if t is None:
            continue
        orig_mult = float(me.damage_multiplier(t))
        tera_mult = float(tera_type.damage_multiplier(t, type_chart=GenData.from_gen(9).type_chart))
        if orig_mult >= 2.0 and tera_mult <= 0.5:
            return True
    return False


def _compute_b2_lookahead(
    battle: AbstractBattle,
    label_map: Dict[str, Any],
    ranked: List[ScoredAction],
    me: Optional[Pokemon],
    opp: Optional[Pokemon],
    *,
    me_hp: float,
    opp_hp: float,
    in_max: float,
    we_outspeed: bool,
) -> Tuple[List[str], bool]:
    """Compute concise 2-ply lookahead notes (opponent bench switch-ins + 2-turn KO race)."""
    if me is None or opp is None:
        return ([], False)

    top_dmgs = [
        s
        for s in ranked
        if s.label in label_map
        and isinstance(label_map[s.label].order, Move)
        and label_map[s.label].order.category != MoveCategory.STATUS
    ]
    if not top_dmgs:
        return ([], False)

    notes: List[str] = []
    b2_alert = False

    top_item = top_dmgs[0]
    top_order = label_map[top_item.label]
    top_mv: Move = top_order.order
    top_est = estimate_damage_pct(
        top_mv,
        me,
        opp,
        battle=battle,
        mega=bool(getattr(top_order, "mega", False)),
        z_move=bool(getattr(top_order, "z_move", False)),
        terastallize=bool(getattr(top_order, "terastallize", False)),
        attacker_is_own=True,
    )
    has_prio = safe_move_priority(top_mv) > 0
    faster = we_outspeed or has_prio

    if top_est.min_pct < opp_hp <= top_est.min_pct * 2.0:
        if faster and in_max < me_hp:
            notes.append(f"{top_item.label}: Thắng kèo 2 lượt (ta đánh 2HKO và trụ được đòn địch)")
        elif not faster and in_max >= me_hp:
            notes.append(f"{top_item.label}: Bất lợi 2 lượt (địch nhanh hơn & có thể hạ ta trước)")

    # Check revealed alive opponent bench Pokémon that could switch in to wall top_mv
    opp_team = getattr(battle, "opponent_team", None) or {}
    opp_active_id = _norm_id(getattr(opp, "species", ""))
    best_wall: Optional[Tuple[Pokemon, float, float]] = None

    for b_opp in opp_team.values():
        if b_opp is opp or getattr(b_opp, "fainted", False):
            continue
        if _norm_id(getattr(b_opp, "species", "")) == opp_active_id:
            continue
        wall_est = estimate_damage_pct(
            top_mv,
            me,
            b_opp,
            battle=battle,
            mega=bool(getattr(top_order, "mega", False)),
            z_move=bool(getattr(top_order, "z_move", False)),
            terastallize=bool(getattr(top_order, "terastallize", False)),
            attacker_is_own=True,
        )
        if wall_est.max_pct <= 25.0:
            _, b_threat_max, _ = estimate_opponent_threat(me, b_opp, battle=battle, defender_is_own=True)
            if b_threat_max >= 45.0:
                if best_wall is None or (b_threat_max - wall_est.max_pct) > (best_wall[2] - best_wall[1]):
                    best_wall = (b_opp, wall_est.max_pct, b_threat_max)

    if best_wall is not None:
        wall_mon, wall_dmg, wall_threat = best_wall
        cov_hint = ""
        for alt in top_dmgs[1:4]:
            alt_ord = label_map[alt.label]
            alt_est = estimate_damage_pct(
                alt_ord.order,
                me,
                wall_mon,
                battle=battle,
                mega=bool(getattr(alt_ord, "mega", False)),
                z_move=bool(getattr(alt_ord, "z_move", False)),
                terastallize=bool(getattr(alt_ord, "terastallize", False)),
                attacker_is_own=True,
            )
            if alt_est.max_pct >= 45.0:
                cov_hint = f" (cân nhắc {alt.label} ~{alt_est.max_pct:.0f}% đón đầu)"
                b2_alert = True
                break
        notes.append(
            f"Nếu đánh {top_item.label}: địch có {wall_mon.species} dự bị đỡ (~{wall_dmg:.0f}%), "
            f"đe doạ lại ~{wall_threat:.0f}%{cov_hint}"
        )

    return (notes[:2], b2_alert)


_CHOICE_ITEMS = {"choiceband", "choicespecs", "choicescarf"}
_OFFENSE_ITEMS = _CHOICE_ITEMS | {"lifeorb", "boosterenergy"}
_REMOVAL_MOVES = {"defog", "rapidspin", "courtchange", "mortalspin", "tidyup"}
_HAZARD_MOVES = {"stealthrock", "spikes", "toxicspikes", "stickyweb"}


def analyze_battle_tactics(
    battle: AbstractBattle,
    label_map: Dict[str, Any],
    *,
    last_action: str = "",
    win_con: Tuple[str, ...] = (),
    sack: Tuple[str, ...] = (),
    opp_just_switched: bool = False,
) -> TacticalReport:
    """Compute Layer 1 tactical scores, B2 2-ply lookahead, win-con protection, and soft mask."""
    me = getattr(battle, "active_pokemon", None)
    opp = getattr(battle, "opponent_active_pokemon", None)
    opp_hp = _hp_pct(opp) if opp is not None else 100.0
    me_hp = _hp_pct(me) if me is not None else 100.0
    win_con_set = {_norm_id(s) for s in (win_con or ()) if _norm_id(s)}
    sack_set = {_norm_id(s) for s in (sack or ()) if _norm_id(s)}
    me_id = _norm_id(getattr(me, "species", "")) if me is not None else ""

    in_min, in_max, threat_label = (
        estimate_opponent_threat(me, opp, battle=battle, defender_is_own=True)
        if me is not None and opp is not None
        else (0.0, 0.0, "Chưa rõ")
    )
    trick_room = _has_trick_room(battle)
    me_spe = _effective_speed(me, is_own=True, battle=battle, own_side=True) if me is not None else 0.0
    opp_spe = _effective_speed(opp, is_own=False, battle=battle, own_side=False) if opp is not None else 0.0
    we_outspeed = _is_faster(me_spe, opp_spe, trick_room=trick_room)

    mega_prof = resolve_mega_profile(me) if me is not None else None
    mega_spe = (
        _effective_speed(me, is_own=True, base_override=mega_prof["base_stats"], battle=battle, own_side=True)
        if (me is not None and mega_prof is not None)
        else me_spe
    )

    opp_alive = sum(1 for m in (getattr(battle, "opponent_team", None) or {}).values() if not m.fainted)
    opp_alive = max(opp_alive, 1 if opp is not None else 0)
    me_alive = sum(1 for m in (getattr(battle, "team", None) or {}).values() if not m.fainted)

    own_scs = getattr(battle, "side_conditions", None) or {}
    own_hazards = sum(int(own_scs.get(sc, 0) or 0) for sc in _HAZARD_BY_SC)

    tera_type_obj = getattr(me, "tera_type", None) if me is not None else None
    tera_type_name = tera_type_obj.name.upper() if tera_type_obj is not None else "?"

    # First pass: compute base move estimates so gimmicks can compare against base move
    base_estimates: Dict[str, DamageEstimate] = {}
    for label, order in label_map.items():
        if isinstance(order.order, Move) and not (
            getattr(order, "mega", False)
            or getattr(order, "z_move", False)
            or getattr(order, "terastallize", False)
        ):
            if me is not None:
                base_estimates[order.order.id] = estimate_damage_pct(
                    order.order, me, opp, battle=battle, attacker_is_own=True
                )

    has_non_noop_move = False
    scored: List[ScoredAction] = []
    masked_actions: List[Tuple[str, str]] = []

    for label, order in label_map.items():
        if isinstance(order.order, Move):
            mv = order.order
            mv_id = _norm_id(getattr(mv, "id", ""))
            is_mega = bool(getattr(order, "mega", False))
            is_z = bool(getattr(order, "z_move", False))
            is_tera = bool(getattr(order, "terastallize", False))
            gimmick = "mega" if is_mega else ("zmove" if is_z else ("tera" if is_tera else ""))

            if mv_id == "recharge":
                has_non_noop_move = True
                scored.append(
                    ScoredAction(
                        label=label,
                        score=0.0,
                        summary=f"{label} -> Bắt buộc nạp lại lượt này",
                        is_noop=False,
                        gimmick=gimmick,
                    )
                )
                continue

            noop_field, noop_reason = check_field_noop(mv, battle, me, opp=opp)
            est = (
                estimate_damage_pct(
                    mv,
                    me,
                    opp,
                    battle=battle,
                    mega=is_mega,
                    z_move=is_z,
                    terastallize=is_tera,
                    attacker_is_own=True,
                )
                if me is not None
                else DamageEstimate(0.0, 0.0, 1.0, "", False)
            )

            if est.is_immune or noop_field:
                reason = est.note if est.is_immune else noop_reason
                masked_actions.append((label, reason))
                scored.append(
                    ScoredAction(
                        label=label,
                        score=-100.0,
                        summary=f"{label}: {reason}",
                        is_noop=True,
                        noop_reason=reason,
                        gimmick=gimmick,
                    )
                )
                continue

            has_non_noop_move = True
            faster = _is_faster(mega_spe, opp_spe, trick_room=trick_room) if is_mega else we_outspeed
            has_prio = safe_move_priority(mv) > 0
            tera_tag = f"[TERA: {tera_type_name}] " if is_tera else (f"[{gimmick.upper()}] " if gimmick else "")

            if mv.category == MoveCategory.STATUS:
                score = 22.0
                detail = "Trạng thái"
                if mv_id in _SETUP_MOVES:
                    if in_max >= me_hp:
                        score = 8.0
                        detail = "Setup rủi ro (đe doạ OHKO)"
                    elif me_hp >= 60.0 and in_max < 45.0:
                        score = 62.0
                        detail = "Setup thuận lợi (HP cao, ít áp lực)"
                    elif me_hp >= 50.0 and in_max < me_hp * 0.65:
                        score = 46.0
                        detail = "Setup khả thi (đủ HP trụ đòn)"
                    elif in_max < me_hp * 0.80:
                        score = 26.0
                        detail = "Setup cân nhắc (áp lực vừa)"
                    else:
                        score = 12.0
                        detail = "Setup rủi ro (đe doạ cao)"
                elif mv_id in _REMOVAL_MOVES and own_hazards > 0 and me_alive >= 2:
                    score = 54.0 + min(14.0, own_hazards * 4.0)
                    detail = f"Phá bẫy sân ta ({own_hazards} lớp)"
                elif getattr(mv, "side_condition", None) in _HAZARD_BY_SC:
                    score = 52.0 if opp_alive >= 3 else 20.0
                    detail = f"Đặt bẫy (địch còn {opp_alive})"
                elif mv_id in _HEAL_MOVES or float(getattr(mv, "heal", 0) or 0) > 0:
                    if faster or in_max < me_hp:
                        if me_hp <= 50.0:
                            score = 68.0
                            detail = f"Hồi máu gấp ({me_hp:.0f}% HP)"
                        elif me_hp <= 70.0:
                            score = 64.0 - (me_hp - 50.0) * 1.0
                            detail = f"Hồi máu giữ nhịp ({me_hp:.0f}% HP)"
                        elif me_hp <= 85.0:
                            score = 28.0
                            detail = f"Hồi nhẹ ({me_hp:.0f}% HP)"
                        else:
                            score = 16.0
                            detail = "HP vẫn cao"
                    else:
                        score = 10.0
                        detail = "Địch có thể hạ trước khi hồi"
                elif getattr(mv, "is_protect_move", False):
                    if last_action == label:
                        score = 5.0
                        detail = "Protect liên tiếp dễ hụt"
                    else:
                        score = 34.0
                        detail = "Chặn đòn / đọc bài"
                elif getattr(mv, "status", None) is not None or mv_id == "leechseed":
                    score = 48.0 if opp_hp >= 50.0 else 20.0
                    detail = "Gây bất lợi cho địch"

                scored.append(
                    ScoredAction(
                        label=label,
                        score=score,
                        summary=f"{label} -> {tera_tag}{detail}",
                        is_noop=False,
                        gimmick=gimmick,
                    )
                )
            else:
                acc = 1.0 if (is_z or mv.accuracy is True or float(mv.accuracy or 1.0) >= 1.0) else float(mv.accuracy)
                eff_dmg = min(est.max_pct, opp_hp * 1.15) * acc
                score = eff_dmg
                if est.min_pct >= opp_hp:
                    score += 65.0 + (20.0 if (faster or has_prio) else 0.0)
                elif est.max_pct >= opp_hp:
                    score += 36.0 + (10.0 if (faster or has_prio) else 0.0)
                elif est.min_pct * 2.0 >= opp_hp:
                    score += 18.0

                removal_note = ""
                if mv_id in _REMOVAL_MOVES and own_hazards > 0 and me_alive >= 2:
                    score += 24.0 + min(12.0, own_hazards * 4.0)
                    removal_note = f", phá {own_hazards} lớp bẫy"

                recoil = float(getattr(mv, "recoil", 0) or 0)
                if recoil > 0 and est.max_pct < opp_hp:
                    score -= recoil * 20.0

                base_est = base_estimates.get(mv.id)
                if is_mega:
                    score += 24.0
                elif is_z:
                    if base_est and base_est.min_pct >= opp_hp:
                        score -= 25.0  # Don't waste Z-Move when normal move already OHKOs
                    elif est.max_pct >= opp_hp and opp_hp >= 40.0:
                        score += 32.0
                    elif opp_hp <= 25.0:
                        score -= 18.0
                elif is_tera:
                    flips_ko = base_est is not None and base_est.max_pct < opp_hp <= est.max_pct
                    flips_def = me is not None and _tera_flip_bonus(me, opp, mv)
                    if flips_ko or flips_def:
                        score += 28.0
                    elif base_est and base_est.min_pct >= opp_hp:
                        score -= 18.0  # Don't burn Tera unnecessarily
                    else:
                        score -= 4.0

                spd_tag = "đi trước" if (faster or has_prio) else "đi sau"
                scored.append(
                    ScoredAction(
                        label=label,
                        score=score,
                        summary=(
                            f"{label} -> {tera_tag}{est.min_pct:.0f}-{est.max_pct:.0f}% HP "
                            f"({est.ko_tag}, {spd_tag}{removal_note})"
                        ),
                        is_noop=False,
                        gimmick=gimmick,
                    )
                )

        elif isinstance(order.order, Pokemon):
            mon = order.order
            sw_min, sw_max, _ = (
                estimate_opponent_threat(mon, opp, battle=battle, defender_is_own=True)
                if opp is not None
                else (0.0, 0.0, "")
            )
            best_counter = 0.0
            if opp is not None:
                for bmv in (getattr(mon, "moves", None) or {}).values():
                    if bmv.category == MoveCategory.STATUS:
                        continue
                    best_est = estimate_damage_pct(bmv, mon, opp, battle=battle, attacker_is_own=True)
                    if best_est.max_pct > best_counter:
                        best_counter = best_est.max_pct

            mon_hp = _hp_pct(mon)
            mon_id = _norm_id(getattr(mon, "species", ""))
            haz_pct, haz_status_pen, haz_note, web_drop = _estimate_switch_hazard_pct(mon, battle)
            mon_spe = _effective_speed(mon, is_own=True, battle=battle, own_side=True) * (
                _stage_mult(-1) if web_drop else 1.0
            )
            mon_outspeeds = _is_faster(mon_spe, opp_spe, trick_room=trick_room)
            exposure = haz_pct + sw_max * (1.0 if mon_outspeeds else 1.45) + haz_status_pen
            safety = max(-65.0, 65.0 - exposure) if (haz_pct + sw_max) < mon_hp else -45.0
            urgency = 25.0 if (in_max >= me_hp and me_hp > 30.0) else 0.0
            sw_score = safety + min(best_counter, 100.0) * 0.55 + urgency
            wincon_tag = ""
            if mon_id in win_con_set and (haz_pct + sw_max) >= 35.0 and best_counter < 85.0:
                sw_score -= 30.0
                wincon_tag = " [GIỮ WIN-CON]"

            me_in_grave_danger = (
                (in_max >= me_hp * 0.85)
                or (not we_outspeed and in_min * 2.0 >= me_hp)
                or (in_max >= 55.0 and not we_outspeed)
            )
            is_urgent = (
                ((me_in_grave_danger or opp_just_switched) and sw_max <= 35.0 and (haz_pct + sw_max) < mon_hp)
                or (in_max >= me_hp * 0.90 and (haz_pct + sw_max) <= 45.0 and best_counter >= 45.0)
            )
            haz_suffix = f", {haz_note}" if haz_note else ""
            sw_spd_tag = "nhanh hơn" if mon_outspeeds else "chậm hơn"

            scored.append(
                ScoredAction(
                    label=label,
                    score=sw_score,
                    summary=(
                        f"{label} -> chịu ~{sw_min:.0f}-{sw_max:.0f}%{haz_suffix}, "
                        f"phản công ~{best_counter:.0f}% ({sw_spd_tag}){wincon_tag}"
                    ),
                    is_noop=False,
                    gimmick="switch_urgent" if is_urgent else "",
                )
            )

    if me_id in sack_set and in_max >= me_hp and has_non_noop_move:
        for item in scored:
            if item.label.startswith("move:") and not item.is_noop:
                item.score += 8.0

    has_urgent_switch = any(item.gimmick == "switch_urgent" for item in scored)
    if last_action.startswith("switch:") and has_non_noop_move:
        for item in scored:
            if item.label.startswith("switch:") and item.gimmick != "switch_urgent":
                item.score -= 32.0
    for item in scored:
        if item.gimmick == "switch_urgent":
            item.gimmick = ""

    # Fallback: if all moves were marked no-op, evaluate switches alongside original keys
    non_noop_labels = {s.label for s in scored if not s.is_noop}
    if non_noop_labels:
        filtered_legal = [k for k in label_map.keys() if k in non_noop_labels]
    else:
        filtered_legal = list(label_map.keys())
        masked_actions = []

    ranked = sorted(
        [s for s in scored if s.label in set(filtered_legal)],
        key=lambda x: x.score,
        reverse=True,
    )

    b2_notes, b2_alert = _compute_b2_lookahead(
        battle,
        label_map,
        ranked,
        me,
        opp,
        me_hp=me_hp,
        opp_hp=opp_hp,
        in_max=in_max,
        we_outspeed=we_outspeed,
    )

    # Adaptive Thinking decision (triggered only on genuine turning points)
    should_think = False
    think_reason = ""
    if ranked and ranked[0].gimmick in ("tera", "zmove"):
        should_think = True
        think_reason = "Quyết định dùng Z-Move/Tera"
    elif b2_alert:
        should_think = True
        think_reason = "Kịch bản B2: địch có con đỡ bài"
    elif (
        len(ranked) >= 2
        and abs(ranked[0].score - ranked[1].score) <= 8.0
        and ranked[0].label.split(":", 1)[0] != ranked[1].label.split(":", 1)[0]
    ):
        should_think = True
        think_reason = "Kèo sát nút giữa 2 phương án"
    elif in_max >= me_hp and me_hp >= 35.0 and any(
        s.label.startswith("switch:") and s.score > 25.0 and abs(ranked[0].score - s.score) <= 15.0
        for s in ranked
    ):
        should_think = True
        think_reason = "Nguy cơ OHKO — cân nhắc đổi hay hy sinh"
    elif (
        getattr(battle, "turn", 0) >= 10
        and me_alive <= 2
        and opp_alive <= 2
        and len(ranked) >= 2
        and abs(ranked[0].score - ranked[1].score) <= 18.0
    ):
        should_think = True
        think_reason = "Giai đoạn cuối trận (Endgame)"

    lines: List[str] = ["PHÂN TÍCH CHIẾN THUẬT (TẦNG 1):"]
    lines.append(f"- Đe doạ từ địch lên {me.species if me else 'ta'}: {threat_label}")
    if ranked:
        top_display = list(ranked[:4])
        picked_labels = {x.label for x in top_display}
        best_sw = next(
            (s for s in ranked if s.label.startswith("switch:") and s.score > 0.0 and s.label not in picked_labels),
            None,
        )
        if best_sw is not None and len(top_display) < 6:
            top_display.append(best_sw)
            picked_labels.add(best_sw.label)
        best_util = next(
            (
                s
                for s in ranked
                if s.label in label_map
                and isinstance(label_map[s.label].order, Move)
                and (
                    label_map[s.label].order.category == MoveCategory.STATUS
                    or _norm_id(label_map[s.label].order.id) in _REMOVAL_MOVES
                )
                and s.score >= 30.0
                and s.label not in picked_labels
            ),
            None,
        )
        if best_util is not None and len(top_display) < 6:
            top_display.append(best_util)
            picked_labels.add(best_util.label)
        best_mv = next(
            (s for s in ranked if s.label.startswith("move:") and s.score > 0.0 and s.label not in picked_labels),
            None,
        )
        if best_mv is not None and len(top_display) < 6:
            top_display.append(best_mv)
            picked_labels.add(best_mv.label)

        lines.append("- TOP GỢI Ý:")
        for idx, item in enumerate(top_display[:6], 1):
            lines.append(f"  {idx}. {item.summary}")
    if b2_notes:
        lines.append("- DỰ BÁO 2 LƯỢT (B2):")
        for bn in b2_notes:
            lines.append(f"  * {bn}")
    if last_action.startswith("switch:") and has_non_noop_move and not has_urgent_switch:
        lines.append("- Lưu ý: Lượt trước vừa đổi Pokémon — hạn chế đổi tiếp để tránh mất nhịp!")
    if masked_actions:
        masked_preview = ", ".join(f"{lbl} ({rsn})" for lbl, rsn in masked_actions[:4])
        lines.append(f"- Đã ẩn chiêu vô hiệu: {masked_preview}")

    recommended_action = (
        ranked[0].label
        if ranked
        else (filtered_legal[0] if filtered_legal else "")
    )
    return TacticalReport(
        summary_text="\n".join(lines),
        filtered_legal_actions=filtered_legal,
        masked_actions=masked_actions,
        should_think=should_think,
        think_reason=think_reason,
        scored_actions=ranked,
        recommended_action=recommended_action,
    )


def classify_own_team_roles(battle: AbstractBattle) -> str:
    """Classify alive own-team Pokémon roles & cross-check matchups vs revealed opponents."""
    own_mons = [m for m in (getattr(battle, "team", None) or {}).values() if not m.fainted]
    if not own_mons:
        return ""

    opp_alive = [
        m for m in (getattr(battle, "opponent_team", None) or {}).values() if not m.fainted
    ]
    lines: List[str] = ["PHÂN TÍCH VAI TRÒ ĐỘI TA (LẬP PLAN):"]

    for mon in own_mons:
        hp = _hp_pct(mon)
        item = known_item(mon)
        ab = _norm_id(getattr(mon, "ability", None))
        bs = getattr(mon, "base_stats", None) or {}
        moves = getattr(mon, "moves", None) or {}
        move_ids = set(moves.keys())

        roles: List[str] = []
        is_sweeper = (
            bool(move_ids & _SETUP_MOVES)
            or item in _OFFENSE_ITEMS
            or (max(int(bs.get("atk") or 0), int(bs.get("spa") or 0)) >= 115 and int(bs.get("spe") or 0) >= 95)
        )
        is_hazard = bool(move_ids & (_HAZARD_MOVES | _REMOVAL_MOVES))
        is_tank_pivot = (
            bool(move_ids & _HEAL_MOVES)
            or any(getattr(mv, "self_switch", False) for mv in moves.values())
            or item == "leftovers"
            or ab == "regenerator"
        )

        if is_sweeper:
            roles.append("Sweeper/Setup")
        if is_hazard:
            roles.append("Hazard/Phá bẫy")
        if is_tank_pivot:
            roles.append("Tank/Pivot")
        if hp < 30.0:
            roles.append("YẾU - KHÔNG LÀM WIN-CON")
        elif not roles:
            roles.append("Sack" if hp < 50.0 else "Đánh trực diện")

        beats: List[str] = []
        threatened_by: List[str] = []
        for opp in opp_alive:
            best_hit = 0.0
            for mv in moves.values():
                if mv.category == MoveCategory.STATUS:
                    continue
                est = estimate_damage_pct(mv, mon, opp, battle=battle, attacker_is_own=True)
                if est.max_pct > best_hit:
                    best_hit = est.max_pct
            if best_hit >= 65.0 and len(beats) < 2:
                beats.append(opp.species)
            if "yếu" in defensive_risk(mon, opp) and len(threatened_by) < 2:
                threatened_by.append(opp.species)

        match_bits: List[str] = []
        if beats:
            match_bits.append("khắc: " + ", ".join(beats))
        if threatened_by:
            match_bits.append("bị đe doạ: " + ", ".join(threatened_by))
        match_str = f" | {'; '.join(match_bits)}" if match_bits else ""
        lines.append(f"- {mon.species} {hp:.0f}% [{' + '.join(roles)}{match_str}]")

    return "\n".join(lines)


def classify_opponent_archetype(
    opponent_team: Optional[Dict[str, Pokemon]],
    opp_side_conditions: Optional[Dict[Any, Any]] = None,
) -> str:
    """Deterministically classify revealed opponent team into setup_offense, hazard_stall, choice_pivot, or balanced."""
    mons = list((opponent_team or {}).values())
    if not mons:
        return "balanced"

    scores: Dict[str, int] = {"setup_offense": 0, "hazard_stall": 0, "choice_pivot": 0}
    if opp_side_conditions:
        scores["hazard_stall"] += 1

    for mon in mons:
        item = known_item(mon)
        ab = _norm_id(getattr(mon, "ability", None))
        moves = getattr(mon, "moves", None) or {}
        mids = set(moves.keys())

        if mids & _SETUP_MOVES or item in {"lifeorb", "boosterenergy", "focussash"}:
            scores["setup_offense"] += 2
        if mids & (_HAZARD_MOVES | _HEAL_MOVES) or item in {"leftovers", "heavydutyboots", "rockyhelmet"} or ab in {"regenerator", "unaware"}:
            scores["hazard_stall"] += 2
        if item in _CHOICE_ITEMS or any(getattr(mv, "self_switch", False) for mv in moves.values()):
            scores["choice_pivot"] += 2

        rb = randbats_info(mon.species)
        if rb and rb.get("roles"):
            roles_txt = " ".join(rb["roles"]).lower()
            if "setup" in roles_txt or "sweeper" in roles_txt:
                scores["setup_offense"] += 1
            if "wall" in roles_txt or "bulky" in roles_txt or "support" in roles_txt:
                scores["hazard_stall"] += 1
            if "fast" in roles_txt or "pivot" in roles_txt:
                scores["choice_pivot"] += 1

    best_arch, best_score = max(scores.items(), key=lambda kv: kv[1])
    return best_arch if best_score >= 2 else "balanced"


def detect_situation_tags(battle: AbstractBattle, *, needs_replan: bool = False) -> List[str]:
    """Return active tactical situation tags for structured KB retrieval."""
    tags: List[str] = []
    if needs_replan:
        tags.append("team_plan")

    if getattr(battle, "side_conditions", None) or getattr(battle, "opponent_side_conditions", None):
        tags.append("hazard")

    me = getattr(battle, "active_pokemon", None)
    opp = getattr(battle, "opponent_active_pokemon", None)
    if known_item(me) in _CHOICE_ITEMS or known_item(opp) in _CHOICE_ITEMS:
        tags.append("choice")

    if me is not None:
        own_mids = set((getattr(me, "moves", None) or {}).keys())
        if own_mids & _SETUP_MOVES or any(v > 0 for v in (getattr(me, "boosts", None) or {}).values()):
            tags.append("setup")
    if opp is not None and any(v > 0 for v in (getattr(opp, "boosts", None) or {}).values()):
        if "setup" not in tags:
            tags.append("setup")
        if _norm_id(getattr(opp, "ability", None)) == "unaware":
            tags.append("stall")

    if opp is not None:
        opp_mids = set((getattr(opp, "moves", None) or {}).keys())
        if (
            known_item(opp) == "leftovers"
            or _norm_id(getattr(opp, "ability", None)) in {"unaware", "regenerator"}
            or bool(opp_mids & _HEAL_MOVES)
        ):
            if "stall" not in tags:
                tags.append("stall")

    me_alive = sum(1 for m in (getattr(battle, "team", None) or {}).values() if not m.fainted)
    opp_alive = sum(1 for m in (getattr(battle, "opponent_team", None) or {}).values() if not m.fainted)
    if getattr(battle, "turn", 0) >= 8 and (me_alive <= 2 or opp_alive <= 2):
        tags.append("endgame")

    return tags
