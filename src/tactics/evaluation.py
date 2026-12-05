"""Hazard, switch, and minimax evaluation helpers."""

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

from src.tactics.constants import (
    _TYPE_BOOST_ITEMS,
    _SETUP_MOVES,
    _HEAL_MOVES,
    _HAZARD_BY_SC,
    _SCREEN_SCS,
    _SUN_WEATHERS,
    _RAIN_WEATHERS,
    _FIXED_LEVEL_MOVES,
    _POWDER_MOVES,
    _STATUS_MOVE_FALLBACK,
    _CHOICE_ITEMS,
    _OFFENSE_ITEMS,
    _REMOVAL_MOVES,
    _HAZARD_MOVES,
    _ANTI_SETUP_STATUS,
    _ANTI_SETUP_DAMAGE,
    _PIVOT_MOVES,
    _PROTECT_MOVES,
    _STALL_PASSIVE_MOVES,
)
from src.tactics.models import DamageEstimate, ActionCandidate, ScoredAction, TacticalReport
from src.tactics.damage import (
    resolve_z_move_power,
    resolve_mega_profile,
    _stage_mult,
    _estimate_stat,
    _has_trick_room,
    _effective_speed,
    _is_faster,
    _hp_pct,
    _expected_hits,
    _ko_label,
    estimate_damage_pct,
    estimate_opponent_threat,
    check_field_noop,
)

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
        tera_mult = float(t.damage_multiplier(tera_type, type_chart=GenData.from_gen(9).type_chart))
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

def _opponent_can_setup(opp: Optional[Pokemon], opp_boost_sum: int) -> bool:
    """Return True if the opponent active Pokémon is likely carrying a setup move."""
    if opp is None:
        return False
    if opp_boost_sum >= 1:
        return True
    opp_moves = set((getattr(opp, "moves", None) or {}).keys())
    if opp_moves & _SETUP_MOVES:
        return True
    rb = randbats_info(getattr(opp, "species", "") or "")
    if rb and rb.get("roles"):
        roles_txt = " ".join(rb["roles"]).lower()
        if "setup" in roles_txt or "sweeper" in roles_txt:
            return True
    return False

def _evaluate_action_minimax_2ply(
    battle: AbstractBattle,
    order: Any,
    me: Optional[Pokemon],
    opp: Optional[Pokemon],
    *,
    me_hp: float,
    opp_hp: float,
    in_min: float,
    in_max: float,
    we_outspeed: bool,
    trick_room: bool,
    opp_spe: float,
    best_own_dmg: float,
    opp_can_setup: bool,
    revealed_opp_bench: List[Pokemon],
) -> Tuple[float, str]:
    """Evaluate worst-case / expected 2-ply outcome for top tactical candidates."""
    if me is None or opp is None:
        return (0.0, "")

    in_avg = (in_min + in_max) * 0.5
    inner = getattr(order, "order", None)

    if isinstance(inner, Move):
        mv: Move = inner
        mv_id = _norm_id(getattr(mv, "id", ""))
        if mv_id == "recharge":
            return (0.0, "")
        faster = we_outspeed or (safe_move_priority(mv) > 0)

        if mv.category == MoveCategory.STATUS:
            if not faster and in_min >= me_hp:
                return (-28.0, "MM: chết trước khi dùng trạng thái")
            if mv_id in _SETUP_MOVES and (me_hp - in_avg) > 0.0:
                if best_own_dmg * 1.5 >= opp_hp and (we_outspeed or in_avg < (me_hp - in_avg)):
                    return (16.0, "MM: Setup xong lật kèo hạ lượt sau")
            elif mv_id in _HEAL_MOVES or float(getattr(mv, "heal", 0) or 0) > 0:
                if in_avg >= 55.0 and mv_id != "roost":
                    return (-16.0, "MM: địch đánh vượt hồi máu")
                if in_avg <= 38.0 and me_hp <= 65.0:
                    return (8.0, "MM: hồi máu vượt sát thương địch")
            return (0.0, "")

        est = estimate_damage_pct(
            mv,
            me,
            opp,
            battle=battle,
            mega=bool(getattr(order, "mega", False)),
            z_move=bool(getattr(order, "z_move", False)),
            terastallize=bool(getattr(order, "terastallize", False)),
            attacker_is_own=True,
        )
        d_avg = (est.min_pct + est.max_pct) * 0.5
        b1_val = 0.0
        note = ""

        if faster:
            if est.min_pct >= opp_hp:
                return (22.0, "MM: hạ trước không mất máu")
            if d_avg >= opp_hp:
                b1_val = 14.0
                note = "MM: khả năng hạ trước"
            else:
                rem_me = me_hp - in_avg
                rem_opp = opp_hp - d_avg
                if rem_me <= 0.0:
                    b1_val = -10.0
                    note = "MM: đánh trước rồi bị hạ phản đòn"
                elif d_avg >= rem_opp:
                    b1_val = 14.0
                    note = "MM: thắng kèo 2 lượt"
                elif in_avg >= rem_me:
                    b1_val = -12.0
                    note = "MM: thua kèo 2 lượt"
        else:
            if in_min >= me_hp:
                b1_val = -42.0
                note = "MM: chết trước khi ra chiêu"
            elif in_avg >= me_hp:
                b1_val = -26.0
                note = "MM: nguy cơ chết trước"
            else:
                rem_me = me_hp - in_avg
                rem_opp = opp_hp - d_avg
                if rem_opp <= 0.0:
                    b1_val = 16.0
                    note = "MM: trụ đòn và hạ gục"
                elif in_avg >= rem_me and d_avg < rem_opp:
                    b1_val = -14.0
                    note = "MM: thua kèo 2 lượt"

        # Branch 2: opponent switches into best revealed wall on our move
        if revealed_opp_bench:
            worst_wall_pen = 0.0
            for b_opp in revealed_opp_bench:
                wall_est = estimate_damage_pct(
                    mv,
                    me,
                    b_opp,
                    battle=battle,
                    mega=bool(getattr(order, "mega", False)),
                    z_move=bool(getattr(order, "z_move", False)),
                    terastallize=bool(getattr(order, "terastallize", False)),
                    attacker_is_own=True,
                )
                if wall_est.max_pct <= 25.0:
                    _, b_threat_max, _ = estimate_opponent_threat(me, b_opp, battle=battle, defender_is_own=True)
                    if b_threat_max >= 45.0:
                        pen = min(22.0, (b_threat_max - wall_est.max_pct) * 0.35)
                        if pen > worst_wall_pen:
                            worst_wall_pen = pen
            if worst_wall_pen > 0.0:
                if mv_id in _PIVOT_MOVES or getattr(mv, "self_switch", False):
                    b1_val += 8.0
                else:
                    b1_val = b1_val * 0.72 - worst_wall_pen * 0.28

        return (max(-45.0, min(30.0, b1_val)), note)

    if isinstance(inner, Pokemon):
        mon: Pokemon = inner
        mon_hp = _hp_pct(mon)
        haz_pct, _, _, web_drop = _estimate_switch_hazard_pct(mon, battle)
        sw_min, sw_max, _ = estimate_opponent_threat(mon, opp, battle=battle, defender_is_own=True)
        sw_avg = (sw_min + sw_max) * 0.5
        mon_spe = _effective_speed(mon, is_own=True, battle=battle, own_side=True) * (
            _stage_mult(-1) if web_drop else 1.0
        )
        mon_outspeeds = _is_faster(mon_spe, opp_spe, trick_room=trick_room)
        best_counter = 0.0
        for bmv in (getattr(mon, "moves", None) or {}).values():
            if bmv.category == MoveCategory.STATUS:
                continue
            best_est = estimate_damage_pct(bmv, mon, opp, battle=battle, attacker_is_own=True)
            if best_est.max_pct > best_counter:
                best_counter = best_est.max_pct

        rem_mon = mon_hp - (haz_pct + sw_avg)
        b1_val = 0.0
        b1_note = ""
        if rem_mon <= 0.0:
            b1_val = -35.0
            b1_note = "MM: đổi vào chết ngay"
        elif not mon_outspeeds and sw_avg >= rem_mon:
            b1_val = -26.0
            b1_note = "MM: đổi vào dính 2HKO chưa kịp đánh"
        elif mon_outspeeds and best_counter >= opp_hp:
            b1_val = 16.0
            b1_note = "MM: đổi an toàn và ép hạ lượt sau"
        elif rem_mon >= mon_hp * 0.65 and best_counter >= 55.0:
            b1_val = 8.0

        b2_val = b1_val
        b2_note = b1_note
        if opp_can_setup:
            mon_moves = set((getattr(mon, "moves", None) or {}).keys())
            has_anti_setup = bool(mon_moves & (_ANTI_SETUP_STATUS | _ANTI_SETUP_DAMAGE))
            if not (mon_outspeeds and best_counter >= opp_hp) and not has_anti_setup:
                if -18.0 < b1_val:
                    b2_val = -18.0
                    b2_note = "MM: đổi tặng lượt cho địch Setup"

        final_val = min(b1_val, b2_val)
        final_note = b2_note if b2_val < b1_val else b1_note
        return (max(-45.0, min(30.0, final_val)), final_note)

    return (0.0, "")

def _extract_action_move_id(action: str) -> str:
    """Extract normalized move ID from an action label like 'move:flipturn+tera'."""
    act = str(action or "").strip()
    if not act.startswith("move:"):
        return ""
    body = act.split(":", 1)[1].split("+", 1)[0]
    return _norm_id(body)

def _apply_stall_loop_penalty(
    score: float,
    detail: str,
    recent_stall_cnt: int,
    repeat_cnt: int,
    *,
    max_pen: float,
    stall_step: float,
    floor: float,
) -> Tuple[float, str]:
    """Penalize repeated stall/recovery moves over recent turns to avoid endless loops."""
    if recent_stall_cnt >= 3 or repeat_cnt >= 2:
        pen = min(
            max_pen,
            stall_step * max(0, recent_stall_cnt - 2) + 8.0 * max(0, repeat_cnt - 1),
        )
        return (max(floor, score - pen), f"{detail} (tránh lặp stall)")
    return (score, detail)
