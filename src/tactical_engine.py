"""Compatibility facade for the responsibility-based tactical engine."""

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

from src.tactics.models import (
    DamageEstimate,
    ActionCandidate,
    TacticalReport,
    ScoredAction,
)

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

from src.tactics.evaluation import (
    _estimate_switch_hazard_pct,
    _tera_flip_bonus,
    _compute_b2_lookahead,
    _opponent_can_setup,
    _evaluate_action_minimax_2ply,
    _extract_action_move_id,
    _apply_stall_loop_penalty,
)

from src.tactics.analysis import (
    analyze_battle_tactics,
    classify_own_team_roles,
)
