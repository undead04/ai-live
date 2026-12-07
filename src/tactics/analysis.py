"""Battle-level tactical scoring and team-role summaries."""

from typing import Any, Dict, List, Tuple
from poke_env.battle.abstract_battle import AbstractBattle
from poke_env.battle.move import Move
from poke_env.battle.move_category import MoveCategory
from poke_env.battle.pokemon import Pokemon
from src.battle_scouting import randbats_info
from src.pokedex_knowledge import (
    _norm_id,
    defensive_risk,
    known_item,
    safe_move_priority,
)

from src.tactics.constants import (
    _SETUP_MOVES,
    _HEAL_MOVES,
    _HAZARD_BY_SC,
    _OFFENSE_ITEMS,
    _REMOVAL_MOVES,
    _HAZARD_MOVES,
    _ANTI_SETUP_STATUS,
    _ANTI_SETUP_DAMAGE,
    _PIVOT_MOVES,
    _STALL_PASSIVE_MOVES,
)
from src.tactics.models import DamageEstimate, ScoredAction, TacticalReport
from src.tactics.damage import (
    resolve_mega_profile,
    _stage_mult,
    _has_trick_room,
    _effective_speed,
    _is_faster,
    _hp_pct,
    estimate_damage_pct,
    estimate_end_of_turn_chip_pct,
    estimate_opponent_threat,
    check_field_noop,
)
from src.tactics.evaluation import (
    _estimate_switch_hazard_pct,
    _tera_flip_bonus,
    _compute_b2_lookahead,
    _opponent_can_setup,
    _evaluate_action_minimax_2ply,
    _extract_action_move_id,
    _apply_stall_loop_penalty,
)
from src.tactics.whatif import simulate_whatif

def analyze_battle_tactics(
    battle: AbstractBattle,
    label_map: Dict[str, Any],
    *,
    last_action: str = "",
    recent_actions: Tuple[str, ...] = (),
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

    own_boost_sum = sum(
        max(0, int(v or 0))
        for k, v in (getattr(me, "boosts", None) or {}).items()
        if k in ("atk", "spa", "spe", "def", "spd")
    ) if me is not None else 0
    own_off_boost = (
        max(
            0,
            int((getattr(me, "boosts", None) or {}).get("atk", 0) or 0),
            int((getattr(me, "boosts", None) or {}).get("spa", 0) or 0),
        )
        if me is not None
        else 0
    )
    opp_boost_sum = sum(
        max(0, int(v or 0))
        for k, v in (getattr(opp, "boosts", None) or {}).items()
        if k in ("atk", "spa", "spe", "def", "spd")
    ) if opp is not None else 0
    opp_off_boost = sum(
        max(0, int(v or 0))
        for k, v in (getattr(opp, "boosts", None) or {}).items()
        if k in ("atk", "spa", "spe")
    ) if opp is not None else 0
    best_own_dmg = max(
        (est.max_pct for est in base_estimates.values() if not est.is_immune),
        default=0.0,
    )
    we_winning_matchup = (
        (best_own_dmg >= opp_hp)
        or (we_outspeed and best_own_dmg * 2.0 >= opp_hp and in_max < me_hp * 0.85)
        or (best_own_dmg >= 48.0 and in_max < me_hp * 0.50)
    )

    recent_move_ids = [_extract_action_move_id(a) for a in (recent_actions or ())[-6:]]
    recent_stall_cnt = sum(1 for m in recent_move_ids if m in _STALL_PASSIVE_MOVES or m in _PIVOT_MOVES)
    recent_pivot_cnt = sum(1 for m in recent_move_ids if m in _PIVOT_MOVES)
    recent_move_counts_4: Dict[str, int] = {}
    for m in recent_move_ids[-4:]:
        if m:
            recent_move_counts_4[m] = recent_move_counts_4.get(m, 0) + 1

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
                if mv_id in _ANTI_SETUP_STATUS and opp_boost_sum >= 1:
                    score = 72.0 + min(26.0, opp_boost_sum * 12.0)
                    detail = f"Phá setup địch (+{opp_boost_sum} boost)!"
                elif mv_id in _PIVOT_MOVES and me_alive >= 2 and in_max < me_hp:
                    if recent_pivot_cnt >= 2 or recent_stall_cnt >= 3:
                        pen = min(26.0, 10.0 * recent_pivot_cnt + 6.0 * max(0, recent_stall_cnt - 2))
                        score = max(8.0, 38.0 - pen)
                        detail = "Pivot lặp (giảm ưu tiên)"
                    else:
                        score = 38.0 + 14.0
                        detail = "Pivot giữ nhịp"
                elif mv_id in _SETUP_MOVES:
                    if in_max >= me_hp:
                        score = 8.0
                        detail = "Setup rủi ro (đe doạ OHKO)"
                    elif me_hp >= 60.0 and in_max < 45.0:
                        score = 68.0 if opp_off_boost == 0 else 54.0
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
                    if own_off_boost >= 3 or (own_boost_sum >= 5 and best_own_dmg >= 45.0):
                        score = min(score, 12.0)
                        detail = f"Đã đủ boost (+{own_off_boost}) — nên tấn công thay vì tham setup!"
                    elif own_off_boost >= 2 and best_own_dmg >= opp_hp * 0.5:
                        score = min(score, 24.0)
                        detail = f"Đã có +{own_off_boost} boost — ưu tiên dứt điểm"
                    if recent_move_counts_4.get(mv_id, 0) >= 2:
                        score = max(6.0, score - 18.0)
                        detail = f"{detail} (tránh lặp setup)"
                elif mv_id in _REMOVAL_MOVES and own_hazards > 0 and me_alive >= 2:
                    score = 54.0 + min(14.0, own_hazards * 4.0)
                    detail = f"Phá bẫy sân ta ({own_hazards} lớp)"
                elif getattr(mv, "side_condition", None) in _HAZARD_BY_SC:
                    if opp_alive >= 3 and opp_off_boost == 0:
                        score = 56.0
                    elif opp_alive >= 3:
                        score = 40.0
                    else:
                        score = 20.0
                    detail = f"Đặt bẫy (địch còn {opp_alive})"
                elif mv_id in _HEAL_MOVES or float(getattr(mv, "heal", 0) or 0) > 0:
                    in_avg = (in_min + in_max) * 0.5
                    rep_heal = recent_move_counts_4.get(mv_id, 0)
                    if (faster and in_min >= 48.0) or (me_hp + 50.0 <= in_max):
                        score = 2.0 if rep_heal >= 1 else 6.0
                        detail = "Hồi máu vô vọng (địch đánh vượt mức hồi — nên đánh hoặc đổi!)"
                    elif in_avg >= 48.0 and (recent_stall_cnt >= 2 or rep_heal >= 1):
                        score = 4.0
                        detail = "Vòng lặp hồi máu thua kèo — đổi hoặc tấn công ngay!"
                    else:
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
                        score, detail = _apply_stall_loop_penalty(
                            score,
                            detail,
                            recent_stall_cnt,
                            rep_heal,
                            max_pen=56.0,
                            stall_step=14.0,
                            floor=4.0,
                        )
                elif mv_id == "wish":
                    has_injured_ally = any(
                        (not m.fainted) and (m is not me) and _hp_pct(m) < 65.0
                        for m in (getattr(battle, "team", None) or {}).values()
                    )
                    score = 52.0 if me_hp <= 60.0 else (36.0 if has_injured_ally else 18.0)
                    detail = "Wish hồi máu"
                    score, detail = _apply_stall_loop_penalty(
                        score,
                        detail,
                        recent_stall_cnt,
                        recent_move_counts_4.get("wish", 0),
                        max_pen=56.0,
                        stall_step=14.0,
                        floor=4.0,
                    )
                elif getattr(mv, "is_protect_move", False):
                    if last_action == label:
                        score = 5.0
                        detail = "Protect liên tiếp dễ hụt"
                    else:
                        score = 34.0
                        detail = "Chặn đòn / đọc bài"
                        score, detail = _apply_stall_loop_penalty(
                            score,
                            detail,
                            recent_stall_cnt,
                            recent_move_counts_4.get(mv_id, 0),
                            max_pen=26.0,
                            stall_step=10.0,
                            floor=5.0,
                        )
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
                    removal_note += f", phá {own_hazards} lớp bẫy"
                if mv_id in _ANTI_SETUP_DAMAGE and opp_boost_sum >= 1:
                    score += 26.0 + min(20.0, opp_boost_sum * 10.0)
                    removal_note += ", phá setup"
                elif opp_off_boost >= 1 and est.max_pct >= 30.0:
                    score += min(18.0, opp_off_boost * 8.0)
                if (mv_id in _PIVOT_MOVES or getattr(mv, "self_switch", False)) and me_alive >= 2 and est.max_pct < opp_hp:
                    if recent_pivot_cnt >= 2 or (recent_stall_cnt >= 3 and est.max_pct < 20.0):
                        pen = min(24.0, 10.0 * recent_pivot_cnt + (8.0 if est.max_pct < 20.0 else 0.0))
                        score -= pen
                        removal_note += ", tránh lặp pivot"
                    else:
                        score += 14.0
                        removal_note += ", pivot giữ nhịp"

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
                        score += 28.0 + (14.0 if opp_off_boost >= 1 else 0.0)
                        if flips_ko and flips_def:
                            removal_note += ", Tera lật OHKO + né điểm yếu"
                        elif flips_def:
                            removal_note += ", Tera né điểm yếu"
                        elif flips_ko:
                            removal_note += ", Tera lật OHKO"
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
            safety = max(-65.0, 42.0 - exposure) if (haz_pct + sw_max) < mon_hp else -55.0
            if in_max >= me_hp and me_hp > 30.0:
                urgency = 30.0
            elif in_max >= me_hp * 0.70 and best_own_dmg < 40.0:
                urgency = 16.0
            else:
                urgency = 0.0
            sw_score = safety + min(best_counter, 100.0) * 0.42 + urgency
            wincon_tag = ""
            if we_winning_matchup and has_non_noop_move:
                sw_score -= 26.0
            if own_boost_sum >= 1 and in_max < me_hp and has_non_noop_move:
                sw_score -= min(45.0, own_boost_sum * 20.0)
                wincon_tag += " [MẤT BOOST]"
            if opp_off_boost >= 1 and best_counter < opp_hp and sw_max > 25.0:
                sw_score -= min(28.0, opp_off_boost * 12.0)
            if mon_id in win_con_set and (haz_pct + sw_max) >= 35.0 and best_counter < 85.0:
                sw_score -= 30.0
                wincon_tag += " [GIỮ WIN-CON]"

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
            survival_tag = ""
            if opp is not None:
                if (haz_pct + sw_max) >= mon_hp:
                    survival_tag = " [NGẤT KHI ĐỔI VÀO!]"
                elif not mon_outspeeds and sw_max > 0.0 and (haz_pct + 2.0 * sw_max) >= mon_hp:
                    survival_tag = " [CHẾT TRƯỚC KHI ĐÁNH!]"
                    sw_score -= 18.0

            scored.append(
                ScoredAction(
                    label=label,
                    score=sw_score,
                    summary=(
                        f"{label} -> chịu ~{sw_min:.0f}-{sw_max:.0f}%{haz_suffix}, "
                        f"phản công ~{best_counter:.0f}% ({sw_spd_tag}){wincon_tag}{survival_tag}"
                    ),
                    is_noop=False,
                    gimmick="switch_urgent" if is_urgent else "",
                    entry_hazard_dmg_pct=haz_pct,
                    faints_on_switch=haz_pct >= mon_hp,
                )
            )

    if me_id in sack_set and in_max >= me_hp and has_non_noop_move:
        for item in scored:
            if item.label.startswith("move:") and not item.is_noop:
                item.score += 16.0
            elif item.label.startswith("switch:"):
                sw_species = _norm_id(item.label.split(":", 1)[1])
                if sw_species in win_con_set:
                    item.score -= 26.0
                elif item.gimmick != "switch_urgent":
                    item.score -= 18.0

    has_urgent_switch = any(item.gimmick == "switch_urgent" for item in scored)
    if last_action.startswith("switch:") and has_non_noop_move:
        for item in scored:
            if item.label.startswith("switch:") and item.gimmick != "switch_urgent":
                item.score -= 32.0
    for item in scored:
        if item.gimmick == "switch_urgent":
            item.gimmick = ""

    # poke-env already supplies the legal set; tactical analysis annotates but never hides it.
    filtered_legal = list(label_map.keys())

    ranked = sorted(
        [s for s in scored if s.label in set(filtered_legal)],
        key=lambda x: x.score,
        reverse=True,
    )

    if ranked and me is not None and opp is not None:
        opp_can_setup = _opponent_can_setup(opp, opp_boost_sum)
        opp_active_id = _norm_id(getattr(opp, "species", ""))
        revealed_opp_bench = [
            bm
            for bm in (getattr(battle, "opponent_team", None) or {}).values()
            if bm is not opp
            and not getattr(bm, "fainted", False)
            and _norm_id(getattr(bm, "species", "")) != opp_active_id
        ]
        for cand in ranked[:6]:
            if cand.label not in label_map:
                continue
            mm_delta, mm_note = _evaluate_action_minimax_2ply(
                battle,
                label_map[cand.label],
                me,
                opp,
                me_hp=me_hp,
                opp_hp=opp_hp,
                in_min=in_min,
                in_max=in_max,
                we_outspeed=we_outspeed,
                trick_room=trick_room,
                opp_spe=opp_spe,
                best_own_dmg=best_own_dmg,
                opp_can_setup=opp_can_setup,
                revealed_opp_bench=revealed_opp_bench,
            )
            cand.score += mm_delta
            if mm_note:
                cand.summary = f"{cand.summary} | {mm_note}"
        ranked = sorted(ranked, key=lambda x: x.score, reverse=True)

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

    opp_is_heal_wall = False
    if opp is not None:
        opp_mids = {_norm_id(k) for k in (getattr(opp, "moves", None) or {}).keys()}
        opp_ab_id = _norm_id(getattr(opp, "ability", None))
        rb_opp = randbats_info(getattr(opp, "species", "") or "")
        rb_roles = " ".join(rb_opp.get("roles") or []).lower() if rb_opp else ""
        opp_is_heal_wall = (
            bool(opp_mids & _STALL_PASSIVE_MOVES)
            or opp_ab_id in {"unaware", "regenerator", "poisonheal"}
            or any(tok in rb_roles for tok in ("wall", "stall", "bulky"))
        )
    is_wall_or_setup_crisis = (opp is not None) and (
        (opp_boost_sum >= 1 and best_own_dmg < opp_hp)
        or (opp_is_heal_wall and best_own_dmg < 45.0)
    )

    # Adaptive Thinking decision (triggered on genuine turning points or wall/setup crisis)
    should_think = False
    think_reason = ""
    if ranked and ranked[0].gimmick in ("tera", "zmove"):
        should_think = True
        think_reason = "Quyết định dùng Z-Move/Tera"
    elif b2_alert:
        should_think = True
        think_reason = "Kịch bản B2: địch có con đỡ bài"
    elif is_wall_or_setup_crisis:
        should_think = True
        think_reason = f"Địch đang Setup/Wall khó xuyên ({opp.species}) — cần chiến thuật phá thế"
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
    elif opp_off_boost >= 2:
        should_think = True
        think_reason = f"Địch đang Setup (+{opp_off_boost} công/tốc) — cần chặn sweep"

    lines: List[str] = ["PHÂN TÍCH CHIẾN THUẬT (TẦNG 1):"]
    lines.append(f"- Đe doạ từ địch lên {me.species if me else 'ta'}: {threat_label}")
    if opp_boost_sum >= 1:
        lines.append(
            f"- CẢNH BÁO SETUP: Địch đang có +{opp_boost_sum} boost — ưu tiên phá setup hoặc dồn sát thương, tránh đổi thụ động!"
        )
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
    if me is not None:
        own_eot = estimate_end_of_turn_chip_pct(me, battle)
        if own_eot >= 6.0 and me_hp <= own_eot + 15.0:
            lines.append(f"- Cảnh báo chip cuối lượt (ta): -{own_eot:.0f}% HP (còn {me_hp:.0f}% HP)")
    if opp is not None:
        opp_eot = estimate_end_of_turn_chip_pct(opp, battle)
        if opp_eot >= 6.0 and opp_hp <= opp_eot + 5.0:
            lines.append(f"- Địch sắp ngất vì chip cuối lượt (-{opp_eot:.0f}% HP, còn {opp_hp:.0f}% HP)")
        if _opponent_can_setup(opp, opp_off_boost):
            top_sw = next((s for s in ranked if s.label.startswith("switch:") and not s.faints_on_switch), None)
            if top_sw is not None and top_sw.label in label_map:
                sw_mon = getattr(label_map[top_sw.label], "order", None)
                if isinstance(sw_mon, Pokemon):
                    wi_setup = simulate_whatif(
                        battle,
                        own_mon=sw_mon,
                        opp_mon=opp,
                        opp_boosts={"atk": 1, "spa": 1},
                        entry_hazard_pct=top_sw.entry_hazard_dmg_pct,
                    )
                    if not wi_setup.survives_before_acting:
                        lines.append(
                            f"- Cảnh báo Setup (+1): Nếu {opp.species} +1, {sw_mon.species} đổi vào có thể bị hạ "
                            f"({wi_setup.incoming_min_pct:.0f}-{wi_setup.incoming_max_pct:.0f}% HP)"
                        )

    if win_con_set:
        bench_opps = [
            m for m in (getattr(battle, "opponent_team", None) or {}).values()
            if m is not opp and not getattr(m, "fainted", False)
        ]
        own_wcs = [
            m for m in (getattr(battle, "team", None) or {}).values()
            if _norm_id(getattr(m, "species", "")) in win_con_set and not getattr(m, "fainted", False)
        ]
        bench_warns = 0
        for wc_mon in own_wcs:
            for b_opp in bench_opps:
                if bench_warns >= 2:
                    break
                wi_bench = simulate_whatif(battle, own_mon=wc_mon, opp_mon=b_opp)
                if not wi_bench.survives_before_acting:
                    lines.append(
                        f"- Cảnh báo Bench địch: {b_opp.species} đe doạ Win-con {wc_mon.species} "
                        f"({wi_bench.incoming_min_pct:.0f}-{wi_bench.incoming_max_pct:.0f}% HP)"
                    )
                    bench_warns += 1
    if last_action.startswith("switch:") and has_non_noop_move and not has_urgent_switch:
        lines.append("- Lưu ý: Lượt trước vừa đổi Pokémon — hạn chế đổi tiếp để tránh mất nhịp!")
    if masked_actions:
        masked_preview = ", ".join(f"{lbl} ({rsn})" for lbl, rsn in masked_actions[:4])
        lines.append(f"- Cảnh báo action ít/không hiệu quả: {masked_preview}")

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

        tera_obj = getattr(mon, "tera_type", None)
        tera_part = f" | Tera:{tera_obj.name}" if tera_obj is not None else ""
        move_names = [str(mid) for mid in list(moves.keys())[:4] if mid]
        moves_part = f" | Chiêu: {', '.join(move_names)}" if move_names else ""
        match_bits: List[str] = []
        if beats:
            match_bits.append("khắc: " + ", ".join(beats))
        if threatened_by:
            match_bits.append("bị đe doạ: " + ", ".join(threatened_by))
        match_str = f" | {'; '.join(match_bits)}" if match_bits else ""
        lines.append(f"- {mon.species} {hp:.0f}% [{' + '.join(roles)}{tera_part}{moves_part}{match_str}]")

    return "\n".join(lines)
