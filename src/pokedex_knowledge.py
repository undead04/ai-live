"""Deterministic static Pokédex knowledge (Immunities, Move effects, Stats, Matchups)."""

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from poke_env.battle.field import Field
from poke_env.battle.move import Move
from poke_env.battle.move_category import MoveCategory
from poke_env.battle.pokemon import Pokemon
from poke_env.battle.side_condition import SideCondition
from poke_env.battle.status import Status


def _safe_move_attr(move: Move, attr: str, default: Any = None) -> Any:
    """Safely read optional poke_env Move properties (e.g. Move('recharge') lacks 'flags'/'priority')."""
    try:
        return getattr(move, attr)
    except (KeyError, AttributeError, TypeError):
        return default


def safe_move_flags(move: Move) -> set[str]:
    """Return lowercase move flags set safely, returning empty set on incomplete move entries."""
    raw = _safe_move_attr(move, "flags", None)
    if not raw:
        return set()
    try:
        return {str(x) for x in raw}
    except TypeError:
        return set()


def safe_move_priority(move: Move) -> int:
    """Return integer move priority safely, defaulting to 0 on missing metadata."""
    raw = _safe_move_attr(move, "priority", 0)
    try:
        return int(raw or 0)
    except (TypeError, ValueError):
        return 0


def _norm_id(val: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]", "", (val or "").lower())


MOLD_BREAKER_ABILITIES = {"moldbreaker", "teravolt", "turboblaze"}

EXPLOSION_MOVES = {"explosion", "selfdestruct", "mindblown", "mistyexplosion"}
PARALYSIS_ELECTRIC_MOVES = {"thunderwave"}

ABILITY_FLAG_IMMUNITIES: Dict[str, str] = {
    "soundproof": "sound",
    "bulletproof": "bullet",
    "windrider": "wind",
    "overcoat": "powder",
}

ABILITY_TYPE_IMMUNITIES: Dict[str, str] = {
    "levitate": "GROUND",
    "eartheater": "GROUND",
    "flashfire": "FIRE",
    "wellbakedbody": "FIRE",
    "waterabsorb": "WATER",
    "stormdrain": "WATER",
    "dryskin": "WATER",
    "voltabsorb": "ELECTRIC",
    "lightningrod": "ELECTRIC",
    "motordrive": "ELECTRIC",
    "sapsipper": "GRASS",
}

ABILITY_TYPE_RESISTANCES: Dict[str, Dict[str, float]] = {
    "thickfat": {"FIRE": 0.5, "ICE": 0.5},
    "heatproof": {"FIRE": 0.5},
    "purifyingsalt": {"GHOST": 0.5},
    "fluffy": {"FIRE": 2.0},
}

ITEM_SPEED_MULT: Dict[str, float] = {
    "choicescarf": 1.5,
    "ironball": 0.5,
}

ITEM_TYPE_IMMUNITIES: Dict[str, str] = {
    "airballoon": "GROUND",
}

GROUNDING_ITEMS = {"ironball"}


def known_item(mon: Optional[Pokemon]) -> str:
    """Return normalized item ID if revealed/present, else empty string."""
    if mon is None:
        return ""
    nid = _norm_id(getattr(mon, "item", None))
    if not nid or nid == "unknownitem":
        return ""
    return nid


def effective_move_multiplier(
    move: Move,
    attacker: Optional[Pokemon],
    defender: Optional[Pokemon],
) -> Tuple[float, str]:
    """Compute effective multiplier & Vietnamese warning considering type chart, Items, and Abilities."""
    if defender is None:
        return (1.0, "")
    if _norm_id(_safe_move_attr(move, "id", "")) == "recharge":
        return (1.0, "Đang nạp lại (Recharge)")

    ignores_ability = (attacker is not None) and (_norm_id(attacker.ability) in MOLD_BREAKER_ABILITIES)
    atk_ab = _norm_id(attacker.ability) if attacker is not None else ""
    def_ab = _norm_id(defender.ability)
    def_item = known_item(defender)
    is_grounded = def_item in GROUNDING_ITEMS
    poss = [_norm_id(a) for a in (defender.possible_abilities or []) if a] if not def_ab else []
    flags = safe_move_flags(move)
    mtype = move.type.name.upper() if _safe_move_attr(move, "type", None) else ""
    def_types = {t.name.upper() for t in (defender.types or []) if t is not None}

    if move.category == MoveCategory.STATUS:
        target_obj = _safe_move_attr(move, "target", None)
        target_name = getattr(target_obj, "name", "") if target_obj is not None else ""
        targets_foe = target_name not in {"SELF", "ALLY_SIDE", "FOE_SIDE", "ALL", "ALLY_TEAM", "ALLIES"}
        is_reflectable = (
            ("reflectable" in flags)
            or (_safe_move_attr(move, "status", None) is not None)
            or (_safe_move_attr(move, "side_condition", None) is not None)
        )

        if not ignores_ability:
            if targets_foe and def_ab == "goodasgold":
                return (0.0, "MIỄN NHIỄM DO ABILITY (goodasgold)")
            if is_reflectable and def_ab == "magicbounce":
                return (1.0, "CẨN THẬN: địch có magicbounce (phản chiêu trạng thái)")
            if targets_foe and "goodasgold" in poss:
                return (1.0, "CẨN THẬN: địch có thể có goodasgold")
            if is_reflectable and "magicbounce" in poss:
                return (1.0, "CẨN THẬN: địch có thể có magicbounce")

        if targets_foe and atk_ab == "prankster" and "DARK" in def_types:
            return (0.0, "MIỄN NHIỄM (địch hệ DARK chặn Prankster)")

        if targets_foe and "powder" in flags:
            if "GRASS" in def_types:
                return (0.0, "MIỄN NHIỄM (chiêu bột vô hiệu với hệ GRASS)")
            if def_item == "safetygoggles":
                return (0.0, "MIỄN NHIỄM DO ITEM (safetygoggles)")
            if not ignores_ability and def_ab == "overcoat":
                return (0.0, "MIỄN NHIỄM DO ABILITY (overcoat)")

        if targets_foe and "sound" in flags and not ignores_ability and def_ab == "soundproof":
            return (0.0, "MIỄN NHIỄM DO ABILITY (soundproof)")

        if move.id == "leechseed" and "GRASS" in def_types:
            return (0.0, "MIỄN NHIỄM (địch hệ GRASS)")

        mv_status = getattr(move, "status", None)
        if targets_foe and mv_status is not None:
            if getattr(defender, "status", None) is not None:
                return (0.0, f"MIỄN NHIỄM (địch đã bị {defender.status.name})")
            if not ignores_ability and def_ab in ("purifyingsalt", "comatose"):
                return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")

            if mv_status == Status.PAR:
                if "ELECTRIC" in def_types:
                    return (0.0, "MIỄN NHIỄM (địch hệ ELECTRIC miễn PAR)")
                if move.id in PARALYSIS_ELECTRIC_MOVES:
                    if "GROUND" in def_types:
                        return (0.0, "MIỄN NHIỄM (địch hệ GROUND)")
                    if not ignores_ability and def_ab in ("voltabsorb", "lightningrod", "motordrive"):
                        return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")
                if not ignores_ability and def_ab == "limber":
                    return (0.0, "MIỄN NHIỄM DO ABILITY (limber)")
            elif mv_status == Status.BRN:
                if "FIRE" in def_types:
                    return (0.0, "MIỄN NHIỄM (địch hệ FIRE miễn BRN)")
                if not ignores_ability and def_ab in ("waterveil", "waterbubble", "thermalexchange"):
                    return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")
            elif mv_status in (Status.PSN, Status.TOX):
                if atk_ab != "corrosion" and ("POISON" in def_types or "STEEL" in def_types):
                    return (0.0, "MIỄN NHIỄM (hệ POISON/STEEL miễn độc)")
                if not ignores_ability and def_ab in ("immunity", "pastelveil"):
                    return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")
            elif mv_status == Status.SLP:
                if not ignores_ability and def_ab in ("insomnia", "vitalspirit", "sweetveil"):
                    return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")

        return (1.0, "")

    mult = float(defender.damage_multiplier(move))
    if mult == 0.0:
        return (0.0, "MIỄN NHIỄM")

    if not (is_grounded and mtype == "GROUND"):
        if ITEM_TYPE_IMMUNITIES.get(def_item) == mtype:
            return (0.0, f"MIỄN NHIỄM DO ITEM ({def_item})")

    if not ignores_ability:
        if def_ab:
            if ABILITY_TYPE_IMMUNITIES.get(def_ab) == mtype and not (is_grounded and mtype == "GROUND"):
                return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")
            for ab_name, req_flag in ABILITY_FLAG_IMMUNITIES.items():
                if def_ab == ab_name and req_flag in flags:
                    return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")
            if def_ab == "damp" and move.id in EXPLOSION_MOVES:
                return (0.0, "MIỄN NHIỄM DO ABILITY (damp)")
            if def_ab == "wonderguard" and mult < 2.0:
                return (0.0, "MIỄN NHIỄM DO ABILITY (wonderguard)")
            if def_ab in ABILITY_TYPE_RESISTANCES and mtype in ABILITY_TYPE_RESISTANCES[def_ab]:
                mult *= ABILITY_TYPE_RESISTANCES[def_ab][mtype]
                return (mult, f"Hiệu quả x{mult:g} (Ability {def_ab})")
        else:
            imm_ab = next(
                (
                    a
                    for a in poss
                    if ABILITY_TYPE_IMMUNITIES.get(a) == mtype and not (is_grounded and mtype == "GROUND")
                ),
                None,
            )
            if imm_ab:
                return (
                    mult,
                    f"Hiệu quả x{mult:g} | CẨN THẬN: địch có thể có {imm_ab} (miễn nhiễm {mtype})",
                )
            res_ab = next((a for a in poss if mtype in ABILITY_TYPE_RESISTANCES.get(a, {})), None)
            if res_ab:
                return (mult, f"Hiệu quả x{mult:g} | CẨN THẬN: địch có thể có {res_ab}")

    if is_grounded and mtype == "GROUND":
        return (mult, f"Hiệu quả x{mult:g} với địch (tiếp đất do {def_item})")
    return (mult, f"Hiệu quả x{mult:g} với địch")


def fmt_move_effects(mv: Move) -> str:
    """Format static Move mechanics (priority, boosts, status, heal, hazards, switch) in Vietnamese."""
    if _norm_id(_safe_move_attr(mv, "id", "")) == "recharge":
        return "Đang nạp lại (bắt buộc nghỉ lượt này)"

    tags: List[str] = []
    prio = safe_move_priority(mv)
    if prio:
        tags.append(f"Ưu tiên {prio:+d}")
    if _safe_move_attr(mv, "is_protect_move", False):
        tags.append("Chặn đòn lượt này")

    boost_dict: Dict[str, int] = {}
    for src in (_safe_move_attr(mv, "boosts", None), _safe_move_attr(mv, "self_boost", None)):
        if isinstance(src, dict):
            for k, v in src.items():
                if v and k not in boost_dict:
                    boost_dict[k] = int(v)
    if boost_dict:
        tags.append("Boost " + " ".join(f"{k}{v:+d}" for k, v in boost_dict.items()))

    mv_status = _safe_move_attr(mv, "status", None)
    if mv_status:
        tags.append(f"Gây {mv_status.name}")
    mv_heal = _safe_move_attr(mv, "heal", 0)
    if mv_heal:
        tags.append(f"Hồi {int(round(float(mv_heal) * 100))}% HP")
    mv_drain = _safe_move_attr(mv, "drain", 0)
    if mv_drain:
        tags.append(f"Hút {int(round(float(mv_drain) * 100))}% sát thương")
    mv_recoil = _safe_move_attr(mv, "recoil", 0)
    if mv_recoil:
        tags.append(f"Giật {int(round(float(mv_recoil) * 100))}%")
    mv_sc = _safe_move_attr(mv, "side_condition", None)
    if mv_sc:
        tags.append(f"Đặt {mv_sc.name}")
    mv_weather = _safe_move_attr(mv, "weather", None)
    if mv_weather:
        tags.append(f"Thời tiết {mv_weather.name}")
    mv_terrain = _safe_move_attr(mv, "terrain", None)
    if mv_terrain:
        tags.append(f"Sân {mv_terrain.name}")
    if _safe_move_attr(mv, "self_switch", False):
        tags.append("Tự đổi sau khi đánh")
    if _safe_move_attr(mv, "force_switch", False):
        tags.append("Ép địch đổi")

    return ", ".join(tags)


def fmt_stats_brief(mon: Pokemon, is_own: bool = True) -> str:
    """Format compact Atk/Def/SpA/SpD/Spe line using real stats when available or base_stats."""
    stats = mon.stats or {}
    keys = ("atk", "def", "spa", "spd", "spe")
    if is_own and all(stats.get(k) is not None for k in keys):
        return (
            f"Stats Atk {stats['atk']}/Def {stats['def']}/SpA {stats['spa']}/"
            f"SpD {stats['spd']}/Spe {stats['spe']}"
        )
    bs = mon.base_stats or {}
    prefix = f"Lv.{mon.level} " if getattr(mon, "level", None) else ""
    return (
        f"{prefix}Base Atk {bs.get('atk', '?')}/Def {bs.get('def', '?')}/"
        f"SpA {bs.get('spa', '?')}/SpD {bs.get('spd', '?')}/Spe {bs.get('spe', '?')}"
    )


def _stage_mult(stage: int) -> float:
    return (2.0 + stage) / 2.0 if stage >= 0 else 2.0 / (2.0 - stage)


def compare_speed(me: Pokemon, opp: Optional[Pokemon], battle: Optional[Any] = None) -> str:
    """Compare relative speed advantage between own and opponent active Pokémon, including items, Tailwind & Trick Room."""
    if opp is None:
        return ""
    me_base = int((me.base_stats or {}).get("spe") or 0)
    opp_base = int((opp.base_stats or {}).get("spe") or 0)
    if not me_base or not opp_base:
        return ""

    me_eff = me_base * _stage_mult(int((me.boosts or {}).get("spe") or 0))
    opp_eff = opp_base * _stage_mult(int((opp.boosts or {}).get("spe") or 0))
    if me.status == Status.PAR:
        me_eff *= 0.5
    if opp.status == Status.PAR:
        opp_eff *= 0.5

    me_item = known_item(me)
    opp_item = known_item(opp)
    me_item_mult = ITEM_SPEED_MULT.get(me_item, 1.0)
    opp_item_mult = ITEM_SPEED_MULT.get(opp_item, 1.0)
    me_eff *= me_item_mult
    opp_eff *= opp_item_mult

    field_notes: List[str] = []
    trick_room = False
    if battle is not None:
        own_scs = getattr(battle, "side_conditions", None) or {}
        opp_scs = getattr(battle, "opponent_side_conditions", None) or {}
        if SideCondition.TAILWIND in own_scs:
            me_eff *= 2.0
            field_notes.append("Ta có Tailwind")
        if SideCondition.TAILWIND in opp_scs:
            opp_eff *= 2.0
            field_notes.append("Địch có Tailwind")
        fields = getattr(battle, "fields", None) or {}
        if Field.TRICK_ROOM in fields:
            trick_room = True
            field_notes.append("Trick Room (chậm đi trước)")

    try:
        from src.tactics.smogon_calc import calculate_smogon_stats

        sm_me = calculate_smogon_stats(me, battle=battle, own_side=True)
        sm_opp = calculate_smogon_stats(opp, battle=battle, own_side=False)
        if sm_me is not None:
            me_eff = sm_me[0]["spe"]
        if sm_opp is not None:
            opp_eff = sm_opp[0]["spe"]
    except Exception:
        pass

    item_notes: List[str] = []
    if me_item_mult != 1.0:
        item_notes.append(f"Ta: {me_item} x{me_item_mult:g}")
    if opp_item_mult != 1.0:
        item_notes.append(f"Địch: {opp_item} x{opp_item_mult:g}")
    item_suffix = f" | Item: {', '.join(item_notes)}" if item_notes else ""
    field_suffix = f" | {', '.join(field_notes)}" if field_notes else ""

    if trick_room:
        if me_eff < opp_eff * 0.95:
            return f"Tốc độ: Ta có lợi thế (Base Spe {me_base} vs {opp_base}){item_suffix}{field_suffix}"
        if opp_eff < me_eff * 0.95:
            return f"Tốc độ: Địch có lợi thế (Base Spe {me_base} vs {opp_base}){item_suffix}{field_suffix}"
    else:
        if me_eff > opp_eff * 1.05:
            return f"Tốc độ: Ta có lợi thế (Base Spe {me_base} vs {opp_base}){item_suffix}{field_suffix}"
        if opp_eff > me_eff * 1.05:
            return f"Tốc độ: Địch có lợi thế (Base Spe {me_base} vs {opp_base}){item_suffix}{field_suffix}"
    return f"Tốc độ: Ngang nhau (Base Spe {me_base} vs {opp_base}){item_suffix}{field_suffix}"


def estimate_speed_range(
    mon: Pokemon,
    *,
    is_own: bool,
    battle: Optional[Any] = None,
    own_side: Optional[bool] = None,
) -> Tuple[int, int, bool]:
    """Estimate effective Speed bounds; unknown opponent items widen the range and mark it uncertain."""
    stats = getattr(mon, "stats", None) or {}
    if is_own and stats.get("spe") is not None:
        low = high = float(stats["spe"])
    else:
        base = int((getattr(mon, "base_stats", None) or {}).get("spe") or 0)
        if not base:
            return (0, 0, True)
        level = int(getattr(mon, "level", None) or 80)

        def stat_value(iv: int, ev: int, nature: float) -> float:
            core = math.floor((2 * base + iv + ev // 4) * level / 100)
            return math.floor((core + 5) * nature)

        low = float(stat_value(0, 0, 0.9))
        high = float(stat_value(31, 252, 1.1))

    stage_mult = _stage_mult(int((getattr(mon, "boosts", None) or {}).get("spe") or 0))
    low *= stage_mult
    high *= stage_mult
    if getattr(mon, "status", None) == Status.PAR:
        low *= 0.5
        high *= 0.5

    item = known_item(mon)
    uncertain_item = not is_own and not item
    if item:
        item_mult = ITEM_SPEED_MULT.get(item, 1.0)
        low *= item_mult
        high *= item_mult
    elif uncertain_item:
        low *= ITEM_SPEED_MULT["ironball"]
        high *= ITEM_SPEED_MULT["choicescarf"]

    if battle is not None:
        side_is_own = is_own if own_side is None else own_side
        conditions = (
            getattr(battle, "side_conditions", None)
            if side_is_own
            else getattr(battle, "opponent_side_conditions", None)
        ) or {}
        if SideCondition.TAILWIND in conditions:
            low *= 2.0
            high *= 2.0
        # Apply weather/terrain/ability speed multipliers (Chlorophyll, Swift Swim, Sand Rush, Paradox, etc.)
        try:
            from src.tactics.smogon_calc import calculate_smogon_stats

            sm_no_item = calculate_smogon_stats(mon, battle=battle, own_side=side_is_own, ignore_item=True)
            if sm_no_item is not None:
                st_map, raw_map = sm_no_item
                # Factor out stage/PAR/Tailwind already applied above by comparing against pure ability/weather/terrain
                base_expected = raw_map["spe"] * stage_mult * (0.5 if getattr(mon, "status", None) == Status.PAR else 1.0) * (2.0 if SideCondition.TAILWIND in conditions else 1.0)
                if base_expected > 0:
                    extra_mult = st_map["spe"] / base_expected
                    if abs(extra_mult - 1.0) > 0.05:
                        low *= extra_mult
                        high *= extra_mult
        except Exception:
            pass

    return (int(math.floor(low)), int(math.ceil(high)), uncertain_item)


def defensive_risk(defender: Pokemon, attacker: Optional[Pokemon]) -> str:
    """Evaluate worst defensive type multiplier of defender against attacker's types, Items & Abilities."""
    if attacker is None:
        return ""
    def_ab = _norm_id(defender.ability)
    def_item = known_item(defender)
    is_grounded = def_item in GROUNDING_ITEMS
    ignores = _norm_id(attacker.ability) in MOLD_BREAKER_ABILITIES
    mults: List[float] = []
    for t in attacker.types or []:
        if t is None:
            continue
        m = float(defender.damage_multiplier(t))
        tname = t.name.upper()
        if m > 0.0:
            if not (is_grounded and tname == "GROUND") and ITEM_TYPE_IMMUNITIES.get(def_item) == tname:
                m = 0.0
            elif not ignores and def_ab:
                if ABILITY_TYPE_IMMUNITIES.get(def_ab) == tname and not (is_grounded and tname == "GROUND"):
                    m = 0.0
                elif tname in ABILITY_TYPE_RESISTANCES.get(def_ab, {}):
                    m *= ABILITY_TYPE_RESISTANCES[def_ab][tname]
        mults.append(m)
    if not mults:
        return ""
    max_m = max(mults)
    if max_m >= 2.0:
        return f"yếu x{max_m:g}"
    if max_m == 0.0:
        return "miễn nhiễm x0"
    if max_m < 1.0:
        return f"kháng x{max_m:g}"
    return "x1"


def best_move_summary(mon: Pokemon, opp: Optional[Pokemon]) -> str:
    """Summarize the strongest damaging move a bench Pokémon has against the active opponent."""
    if opp is None or not mon.moves:
        return ""
    best_score = -1.0
    best_mv: Optional[Move] = None
    best_mult = 1.0
    best_stab = False
    for mv in mon.moves.values():
        if mv.category == MoveCategory.STATUS or (mv.base_power or 0) <= 0:
            continue
        mult, _ = effective_move_multiplier(mv, mon, opp)
        stab = mv.type in (mon.types or [])
        score = float(mv.base_power) * mult * (1.5 if stab else 1.0)
        if score > best_score:
            best_score = score
            best_mv = mv
            best_mult = mult
            best_stab = stab

    if best_mv is None or best_score <= 0.0:
        return "không có chiêu hiệu quả"
    stab_txt = " STAB" if best_stab else ""
    return f"đánh tốt nhất: {best_mv.id} (x{best_mult:g}{stab_txt})"
