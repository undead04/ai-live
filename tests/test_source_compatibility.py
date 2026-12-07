"""Compatibility checks for stable top-level and domain source paths."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


def test_legacy_and_domain_paths_resolve_to_the_same_contracts() -> None:
    from src.agent import GameAgent
    from src.battle.game import ShowdownGame
    from src.battle.observation import BattleObservationMixin
    from src.battle.orders import _build_label_map as domain_build_label_map
    from src.battle.protocol import (
        _extract_protocol_failure_events as domain_extract_protocol_failure_events,
    )
    from src.battle.server import _resolve_server_configuration
    from src.battle.formatting import _fmt_active_effects
    from src.llm import BaseLLMClient
    from src.tactics.analysis import analyze_battle_tactics
    from src.tactics.damage import estimate_damage_pct
    from src.tactics.models import ActionCandidate, DamageEstimate

    assert GameAgent
    assert BaseLLMClient
    assert ActionCandidate("move:test", 0.0, "", False).label == "move:test"
    assert DamageEstimate(0.0, 0.0, 1.0, "", False).is_immune is False
    assert callable(analyze_battle_tactics)
    assert callable(estimate_damage_pct)
    assert callable(domain_build_label_map)
    assert callable(domain_extract_protocol_failure_events)
    assert callable(_fmt_active_effects)
    assert callable(_resolve_server_configuration)
    assert issubclass(ShowdownGame, BattleObservationMixin)
    assert ShowdownGame._format_battle is BattleObservationMixin._format_battle
    print("[OK] test_legacy_and_domain_paths_resolve_to_the_same_contracts")


if __name__ == "__main__":
    test_legacy_and_domain_paths_resolve_to_the_same_contracts()
