"""Formatting helpers for Showdown state and battle observations."""

from typing import Any, Dict, List, Optional, Tuple
from poke_env.battle.effect import Effect
from poke_env.battle.move_category import MoveCategory
from poke_env.battle.pokemon import Pokemon
from src.pokedex_knowledge import _norm_id, safe_move_priority

_RAW_VOLATILE_EFFECTS: Tuple[Tuple[str, str], ...] = (
    ("LEECH_SEED", "Leech Seed"),
    ("SUBSTITUTE", "Substitute"),
    ("TAUNT", "Taunt"),
    ("ENCORE", "Encore"),
    ("YAWN", "Yawn"),
    ("CONFUSION", "Confusion"),
    ("DISABLE", "Disable"),
    ("TORMENT", "Torment"),
    ("HEAL_BLOCK", "Heal Block"),
    ("CURSE", "Curse"),
    ("PERISH1", "Perish 1"),
    ("PERISH2", "Perish 2"),
    ("PERISH3", "Perish 3"),
    ("DESTINY_BOND", "Destiny Bond"),
    ("FOCUS_ENERGY", "Focus Energy"),
    ("MAGNET_RISE", "Magnet Rise"),
    ("PROTOSYNTHESIS", "Protosynthesis"),
    ("QUARK_DRIVE", "Quark Drive"),
)
_VOLATILE_EFFECT_LABELS: Tuple[Tuple[Effect, str], ...] = tuple(
    (getattr(Effect, attr), label)
    for attr, label in _RAW_VOLATILE_EFFECTS
    if getattr(Effect, attr, None) is not None
)
_CHOICE_ITEMS_SET = frozenset({"choiceband", "choicespecs", "choicescarf"})
_BENCH_REMOVAL_IDS = frozenset({"defog", "rapidspin", "courtchange", "mortalspin", "tidyup"})
_BENCH_HEAL_IDS = frozenset(
    {
        "recover", "roost", "softboiled", "synthesis", "morningsun",
        "moonlight", "slackoff", "shoreup", "milkdrink", "strengthsap", "wish",
    }
)
_SIDE_LAYER_NAMES = frozenset({"SPIKES", "TOXIC_SPIKES"})
_SIDE_TIMED_DURATIONS: Dict[str, int] = {
    "TAILWIND": 4,
    "REFLECT": 5,
    "LIGHT_SCREEN": 5,
    "AURORA_VEIL": 5,
}

def _fmt_active_effects(mon: Optional[Pokemon]) -> str:
    """Format notable active volatile effects for battle observation text."""
    if mon is None:
        return ""
    effects = getattr(mon, "effects", None) or {}
    if not effects:
        return ""
    names = [label for ef, label in _VOLATILE_EFFECT_LABELS if ef in effects]
    return f"[{', '.join(names)}]" if names else ""

def _is_mon_terastallized(mon: Optional[Pokemon]) -> bool:
    if mon is None:
        return False
    return bool(getattr(mon, "is_terastallized", False) or getattr(mon, "terastallized", False))

def _fmt_side_conditions(sc_map: Optional[Dict[Any, Any]], current_turn: int) -> str:
    """Format side conditions with stack counts (Spikes/Toxic Spikes) or remaining turns."""
    if not sc_map:
        return ""
    parts: List[str] = []
    cur_t = int(current_turn or 0)
    for sc, val in sc_map.items():
        name = getattr(sc, "name", None) or str(sc)
        if name in _SIDE_LAYER_NAMES and isinstance(val, (int, float)) and int(val) > 0:
            parts.append(f"{name} x{int(val)}")
        elif name in _SIDE_TIMED_DURATIONS and cur_t > 0 and isinstance(val, (int, float)) and 0 < int(val) <= cur_t:
            dur = _SIDE_TIMED_DURATIONS[name]
            rem = max(1, min(dur, dur - (cur_t - int(val))))
            parts.append(f"{name} (~{rem} lượt)")
        else:
            parts.append(name)
    return ", ".join(parts)

def _fmt_timed_conditions(
    cond_map: Optional[Dict[Any, Any]],
    current_turn: int,
    default_duration: int = 5,
) -> str:
    """Format active weather/field conditions with estimated remaining turns."""
    if not cond_map:
        return ""
    parts: List[str] = []
    cur_t = int(current_turn or 0)
    for cond, val in cond_map.items():
        name = getattr(cond, "name", None) or str(cond)
        if cur_t > 0 and isinstance(val, (int, float)) and 0 < int(val) <= cur_t:
            rem = max(1, min(default_duration, default_duration - (cur_t - int(val))))
            parts.append(f"{name} (~{rem} lượt)")
        else:
            parts.append(name)
    return ", ".join(parts)

def _fmt_bench_utility_tags(mon: Optional[Pokemon]) -> str:
    """Return compact utility role tags (Phá bẫy / Hồi máu / Ưu tiên) for a reserve Pokémon."""
    if mon is None:
        return ""
    moves = (getattr(mon, "moves", None) or {}).values()
    if not moves:
        return ""
    has_removal = False
    has_heal = False
    has_prio = False
    for mv in moves:
        mid = _norm_id(getattr(mv, "id", ""))
        if mid in _BENCH_REMOVAL_IDS:
            has_removal = True
        if mid in _BENCH_HEAL_IDS or float(getattr(mv, "heal", 0) or 0) > 0:
            has_heal = True
        if getattr(mv, "category", None) != MoveCategory.STATUS and safe_move_priority(mv) > 0:
            has_prio = True
    tags: List[str] = []
    if has_removal:
        tags.append("Phá bẫy")
    if has_heal:
        tags.append("Hồi máu")
    if has_prio:
        tags.append("Ưu tiên")
    return "Tiện ích: " + "/".join(tags) if tags else ""

def _fmt_types(mon: Pokemon) -> str:
    names = [t.name for t in (mon.types or []) if t is not None]
    return "/".join(names) if names else "?"

def _hp_pct(mon: Pokemon) -> int:
    fraction = float(mon.current_hp_fraction or 0.0)
    if fraction > 0.0 and not mon.fainted:
        return max(1, min(100, int(round(fraction * 100))))
    return max(0, min(100, int(round(fraction * 100))))
