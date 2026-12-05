"""Unit tests for static Pokédex knowledge, Ability awareness, Move effects, and switch ordering."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from poke_env.battle.move import Move
from poke_env.battle.pokemon import Pokemon
from poke_env.player.battle_order import SingleBattleOrder

from src.pokedex_knowledge import (
    best_move_summary,
    compare_speed,
    defensive_risk,
    describe_ability,
    effective_move_multiplier,
    fmt_move_effects,
    fmt_stats_brief,
    summarize_pokemon_profile,
)
from src.battle.orders import _build_label_map


def test_ability_immunities_and_moldbreaker() -> None:
    eq = Move("earthquake", gen=9)
    willowisp = Move("willowisp", gen=9)

    rotom = Pokemon(gen=9, species="rotomwash")
    garchomp = Pokemon(gen=9, species="garchomp")
    mult, note = effective_move_multiplier(eq, garchomp, rotom)
    assert mult == 0.0
    assert "MIỄN NHIỄM DO ABILITY" in note and "levitate" in note

    excadrill = Pokemon(gen=9, species="excadrill")
    excadrill.ability = "moldbreaker"
    mult_mb, note_mb = effective_move_multiplier(eq, excadrill, rotom)
    assert mult_mb == 2.0
    assert "MIỄN NHIỄM" not in note_mb

    gholdengo = Pokemon(gen=9, species="gholdengo")
    mult_st, note_st = effective_move_multiplier(willowisp, garchomp, gholdengo)
    assert mult_st == 0.0
    assert "MIỄN NHIỄM DO ABILITY" in note_st and "goodasgold" in note_st
    print("[OK] test_ability_immunities_and_moldbreaker")


def test_possible_abilities_warning() -> None:
    eq = Move("earthquake", gen=9)
    bronzong = Pokemon(gen=9, species="bronzong")
    garchomp = Pokemon(gen=9, species="garchomp")
    assert bronzong.ability is None
    mult, note = effective_move_multiplier(eq, garchomp, bronzong)
    assert mult == 2.0
    assert "CẨN THẬN" in note and "levitate" in note
    print("[OK] test_possible_abilities_warning")


def test_move_effects_formatting() -> None:
    assert "Boost atk+2" in fmt_move_effects(Move("swordsdance", gen=9))
    assert "STEALTH_ROCK" in fmt_move_effects(Move("stealthrock", gen=9))
    assert "Gây BRN" in fmt_move_effects(Move("willowisp", gen=9))
    assert "Tự đổi sau khi đánh" in fmt_move_effects(Move("uturn", gen=9))
    assert "Hồi 50% HP" in fmt_move_effects(Move("recover", gen=9))
    prot = fmt_move_effects(Move("protect", gen=9))
    assert "Ưu tiên +4" in prot and "Chặn đòn" in prot
    assert "Ưu tiên +1" in fmt_move_effects(Move("quickattack", gen=9))
    assert "Giật 33%" in fmt_move_effects(Move("flareblitz", gen=9))
    assert "Hút 50%" in fmt_move_effects(Move("gigadrain", gen=9))
    print("[OK] test_move_effects_formatting")


def test_stats_speed_and_defensive_risk() -> None:
    pikachu = Pokemon(gen=9, species="pikachu")
    garchomp = Pokemon(gen=9, species="garchomp")
    rotom = Pokemon(gen=9, species="rotomwash")

    assert "Base Atk" in fmt_stats_brief(garchomp, is_own=False)
    assert "Spe 102" in fmt_stats_brief(garchomp, is_own=False)
    spd = compare_speed(pikachu, garchomp)
    assert "Địch có lợi thế" in spd
    assert compare_speed(pikachu, None) == ""

    dugtrio = Pokemon(gen=9, species="dugtrio")
    assert defensive_risk(pikachu, garchomp) == "yếu x2"
    assert defensive_risk(rotom, garchomp) == "x1"
    assert defensive_risk(rotom, dugtrio) == "miễn nhiễm x0"
    assert defensive_risk(pikachu, None) == ""
    print("[OK] test_stats_speed_and_defensive_risk")


def test_bench_best_move_and_order_priority() -> None:
    pikachu = Pokemon(gen=9, species="pikachu")
    tbolt = Move("thunderbolt", gen=9)
    qa = Move("quickattack", gen=9)
    pikachu._moves["thunderbolt"] = tbolt
    pikachu._moves["quickattack"] = qa
    gyarados = Pokemon(gen=9, species="gyarados")

    best = best_move_summary(pikachu, gyarados)
    assert "thunderbolt" in best and "x4 STAB" in best

    garchomp = Pokemon(gen=9, species="garchomp")
    valid_orders = [
        SingleBattleOrder(pikachu),
        SingleBattleOrder(garchomp),
        SingleBattleOrder(tbolt),
        SingleBattleOrder(tbolt, terastallize=True),
        SingleBattleOrder(qa),
    ]
    label_map = _build_label_map(valid_orders)
    keys = list(label_map.keys())
    assert keys[:3] == ["move:thunderbolt", "move:thunderbolt+tera", "move:quickattack"]
    assert keys[3:] == ["switch:pikachu", "switch:garchomp"]
    print("[OK] test_bench_best_move_and_order_priority")


def test_summarize_pokemon_profile() -> None:
    assert "miễn nhiễm đòn GROUND" in describe_ability("levitate")
    garchomp_prof = summarize_pokemon_profile("garchomp", gen=9)
    assert "DRAGON/GROUND" in garchomp_prof
    assert "ICE x4" in garchomp_prof
    assert "Rough Skin" in garchomp_prof

    rotom_prof = summarize_pokemon_profile("rotomwash", gen=9)
    assert "Levitate" in rotom_prof
    assert "ELECTRIC/WATER" in rotom_prof
    print("[OK] test_summarize_pokemon_profile")


if __name__ == "__main__":
    test_ability_immunities_and_moldbreaker()
    test_possible_abilities_warning()
    test_move_effects_formatting()
    test_stats_speed_and_defensive_risk()
    test_bench_best_move_and_order_priority()
    test_summarize_pokemon_profile()
    print("ALL BATTLE KNOWLEDGE TESTS PASSED!")
