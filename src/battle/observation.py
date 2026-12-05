"""Showdown battle observation rendering mixin."""

from typing import Dict, List, Optional
from poke_env.battle.abstract_battle import AbstractBattle
from poke_env.battle.move import Move
from poke_env.battle.move_category import MoveCategory
from poke_env.battle.pokemon import Pokemon
from poke_env.player.battle_order import SingleBattleOrder
from src.battle_scouting import format_scouting_sheet
from src.pokedex_knowledge import (
    _norm_id,
    best_move_summary,
    compare_speed,
    defensive_risk,
    describe_ability,
    describe_item,
    effective_move_multiplier,
    estimate_speed_range,
    fmt_move_effects,
    fmt_stats_brief,
    known_item,
)
from src.tactics.analysis import analyze_battle_tactics, classify_own_team_roles
from src.tactics.models import TacticalReport
from src.battle.formatting import (
    _CHOICE_ITEMS_SET,
    _fmt_active_effects,
    _is_mon_terastallized,
    _fmt_side_conditions,
    _fmt_timed_conditions,
    _fmt_bench_utility_tags,
    _fmt_types,
    _hp_pct,
)

class BattleObservationMixin:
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
            me_tera_type = getattr(me, "tera_type", None)
            tera_type_str = f" | Tera type: {me_tera_type.name}" if me_tera_type else ""
            risk_here = defensive_risk(me, opp) if opp is not None else ""
            risk_str = f" | Nguy cơ từ hệ địch: {risk_here}" if risk_here else ""
            lines.append(
                f"TA: {me.species} ({_fmt_types(me)}){me_tera_tag}{tera_type_str} HP {_hp_pct(me)}% | Trạng thái: {st}{boost_str}{extra_str}"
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
            opp_speed_min, opp_speed_max, opp_speed_uncertain = estimate_speed_range(
                opp, is_own=False, battle=battle, own_side=False
            )
            if opp_speed_min or opp_speed_max:
                certainty = " UNCERTAIN (item ẩn; có thể Scarf)" if opp_speed_uncertain else ""
                lines.append(
                    f"Speed địch ước tính: {opp_speed_min}-{opp_speed_max}{certainty}"
                )

        if tactical_report.summary_text:
            lines.append(tactical_report.summary_text)

        seen_base_moves: set[str] = set()
        move_lines: List[str] = []
        switch_parts: List[str] = []
        candidates_by_label = {
            candidate.label: candidate for candidate in tactical_report.scored_actions
        }
        for label, order in label_map.items():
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
                candidate = candidates_by_label.get(label)
                if candidate is not None:
                    if candidate.entry_hazard_dmg_pct > 0:
                        details.append(
                            f"Entry hazard: -{candidate.entry_hazard_dmg_pct:.0f}% HP"
                        )
                    if candidate.faints_on_switch:
                        details.append("CHẾT NGAY KHI ĐỔI")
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
