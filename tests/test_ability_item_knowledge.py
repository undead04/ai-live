"""Unit tests for two-tier Ability & Item knowledge (Showdown text fallback + speed/immunity rules)."""

import os
from pathlib import Path
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from poke_env.battle.move import Move
from poke_env.battle.pokemon import Pokemon

from src.pokedex_knowledge import (
    compare_speed,
    defensive_risk,
    effective_move_multiplier,
    known_item,
)


def test_known_item_extraction() -> None:
    garchomp = Pokemon(gen=9, species="garchomp")
    assert known_item(garchomp) == ""
    garchomp.item = "choicescarf"
    assert known_item(garchomp) == "choicescarf"
    print("[OK] test_known_item_extraction")


def test_compare_speed_with_items() -> None:
    me = Pokemon(gen=9, species="garchomp")  # Base Spe 102
    opp = Pokemon(gen=9, species="garchomp")

    assert "Ngang nhau" in compare_speed(me, opp)

    me.item = "choicescarf"
    res_scarf = compare_speed(me, opp)
    assert "Ta có lợi thế" in res_scarf
    assert "choicescarf" in res_scarf

    me.item = "ironball"
    res_ball = compare_speed(me, opp)
    assert "Địch có lợi thế" in res_ball
    assert "ironball" in res_ball
    print("[OK] test_compare_speed_with_items")


def test_air_balloon_iron_ball_and_mold_breaker() -> None:
    eq = Move("earthquake", gen=9)

    garchomp = Pokemon(gen=9, species="garchomp")
    garchomp.item = "airballoon"

    excadrill = Pokemon(gen=9, species="excadrill")
    excadrill.ability = "moldbreaker"

    # Air Balloon grants GROUND immunity and Mold Breaker does NOT bypass items
    mult, note = effective_move_multiplier(eq, excadrill, garchomp)
    assert mult == 0.0
    assert "MIỄN NHIỄM DO ITEM" in note and "airballoon" in note

    # Iron Ball grounds Levitate holders
    rotom = Pokemon(gen=9, species="rotomwash")
    rotom.ability = "levitate"
    rotom.item = "ironball"
    mult_rotom, note_rotom = effective_move_multiplier(eq, excadrill, rotom)
    assert mult_rotom > 0.0
    assert "MIỄN NHIỄM" not in note_rotom

    # Air Balloon removes GROUND weakness vs Ground/Flying attacker (Flying is x1, Ground is x0)
    landorus = Pokemon(gen=9, species="landorus")  # GROUND/FLYING
    risk = defensive_risk(garchomp, landorus)
    assert risk == "x1"
    # Specifically verify GROUND type from pure Ground attacker is immune
    hippowdon = Pokemon(gen=9, species="hippowdon")
    assert defensive_risk(garchomp, hippowdon) == "miễn nhiễm x0"
    # Iron Ball removes Air Balloon immunity
    garchomp.item = "ironball"
    assert defensive_risk(garchomp, hippowdon) == "x1"
    print("[OK] test_air_balloon_iron_ball_and_mold_breaker")


if __name__ == "__main__":
    test_known_item_extraction()
    test_compare_speed_with_items()
    test_air_balloon_iron_ball_and_mold_breaker()
    print("ALL ABILITY & ITEM KNOWLEDGE TESTS PASSED!")
