"""Shared data contracts for tactical calculations."""

from dataclasses import dataclass, field
from typing import List, Tuple

@dataclass
class DamageEstimate:
    min_pct: float
    max_pct: float
    mult: float
    ko_tag: str
    is_immune: bool
    note: str = ""

@dataclass
class ActionCandidate:
    label: str
    score: float
    summary: str
    is_noop: bool
    noop_reason: str = ""
    gimmick: str = ""
    advisor_tags: List[str] = field(default_factory=list)
    entry_hazard_dmg_pct: float = 0.0
    faints_on_switch: bool = False

@dataclass
class TacticalReport:
    summary_text: str
    filtered_legal_actions: List[str]
    masked_actions: List[Tuple[str, str]]
    should_think: bool
    think_reason: str
    scored_actions: List[ActionCandidate] = field(default_factory=list)
    recommended_action: str = ""
ScoredAction = ActionCandidate
