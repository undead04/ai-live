"""Unit tests for Spec 008: Layer 1 tactical engine, Mega/Z-Move/Tera, immunities, thinking & KB filter."""

import json
import os
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from poke_env.battle.move import Move
from poke_env.battle.pokemon import Pokemon
from poke_env.battle.pokemon_type import PokemonType
from poke_env.battle.side_condition import SideCondition
from poke_env.battle.status import Status
from poke_env.player.battle_order import SingleBattleOrder

from src.agent import AgentDecision, GameAgent, _is_garbage_lesson
from src.llm import BaseLLMClient, LLMResult
from src.pokedex_knowledge import effective_move_multiplier
from src.showdown_game import _build_label_map
from src.tactical_engine import (
    analyze_battle_tactics,
    estimate_damage_pct,
    resolve_mega_profile,
    resolve_z_move_power,
)
from src.trace import AgentTraceLogger


def test_status_and_flag_ability_immunities() -> None:
    twave = Move("thunderwave", gen=9)
    wisp = Move("willowisp", gen=9)
    toxic = Move("toxic", gen=9)
    spore = Move("spore", gen=9)
    hvoice = Move("hypervoice", gen=9)
    sball = Move("shadowball", gen=9)
    heatwave = Move("heatwave", gen=9)
    boom = Move("explosion", gen=9)
    tackle = Move("tackle", gen=9)

    attacker = Pokemon(gen=9, species="pikachu")
    garchomp = Pokemon(gen=9, species="garchomp")  # DRAGON/GROUND
    jolteon = Pokemon(gen=9, species="jolteon")    # ELECTRIC
    charizard = Pokemon(gen=9, species="charizard")  # FIRE/FLYING
    scizor = Pokemon(gen=9, species="scizor")      # BUG/STEEL
    venusaur = Pokemon(gen=9, species="venusaur")  # GRASS/POISON

    assert effective_move_multiplier(twave, attacker, garchomp)[0] == 0.0
    assert effective_move_multiplier(twave, attacker, jolteon)[0] == 0.0
    assert effective_move_multiplier(wisp, attacker, charizard)[0] == 0.0
    assert effective_move_multiplier(toxic, attacker, scizor)[0] == 0.0
    assert effective_move_multiplier(toxic, attacker, venusaur)[0] == 0.0
    assert effective_move_multiplier(spore, attacker, venusaur)[0] == 0.0

    # Already statused target is immune to new status move
    snorlax = Pokemon(gen=9, species="snorlax")
    snorlax.status = Status.PAR
    assert effective_move_multiplier(wisp, attacker, snorlax)[0] == 0.0

    # Flag-based ability immunities
    kommoo = Pokemon(gen=9, species="kommoo")
    kommoo.ability = "soundproof"
    assert effective_move_multiplier(hvoice, attacker, kommoo)[0] == 0.0

    chesnaught = Pokemon(gen=9, species="chesnaught")
    chesnaught.ability = "bulletproof"
    assert effective_move_multiplier(sball, attacker, chesnaught)[0] == 0.0

    bramble = Pokemon(gen=9, species="brambleghast")
    bramble.ability = "windrider"
    assert effective_move_multiplier(heatwave, attacker, bramble)[0] == 0.0

    quagsire = Pokemon(gen=9, species="quagsire")
    quagsire.ability = "damp"
    assert effective_move_multiplier(boom, attacker, quagsire)[0] == 0.0

    shedinja = Pokemon(gen=9, species="shedinja")
    shedinja.ability = "wonderguard"
    assert effective_move_multiplier(tackle, attacker, shedinja)[0] == 0.0
    print("[OK] test_status_and_flag_ability_immunities")


def test_build_label_map_with_mega_zmove_tera() -> None:
    tbolt = Move("thunderbolt", gen=9)
    cc = Move("closecombat", gen=9)
    charizard = Pokemon(gen=9, species="charizard")

    orders = [
        SingleBattleOrder(charizard),
        SingleBattleOrder(tbolt),
        SingleBattleOrder(tbolt, mega=True),
        SingleBattleOrder(tbolt, z_move=True),
        SingleBattleOrder(tbolt, terastallize=True),
        SingleBattleOrder(cc, dynamax=True),  # Must remain filtered out
    ]
    lmap = _build_label_map(orders)
    keys = list(lmap.keys())
    assert keys == [
        "move:thunderbolt",
        "move:thunderbolt+mega",
        "move:thunderbolt+zmove",
        "move:thunderbolt+tera",
        "switch:charizard",
    ], f"Unexpected keys: {keys}"
    print("[OK] test_build_label_map_with_mega_zmove_tera")


def test_damage_estimation_normal_mega_zmove_tera() -> None:
    scizor = Pokemon(gen=9, species="scizor")
    scizor.ability = "technician"
    bpunch = Move("bulletpunch", gen=9)
    cc = Move("closecombat", gen=9)
    tyranitar = Pokemon(gen=9, species="tyranitar")

    # Mega Scizor gains higher Base Atk (130 -> 150)
    mega_prof = resolve_mega_profile(scizor)
    assert mega_prof is not None and mega_prof["species"] == "scizormega"
    est_base = estimate_damage_pct(bpunch, scizor, tyranitar, mega=False)
    est_mega = estimate_damage_pct(bpunch, scizor, tyranitar, mega=True)
    assert est_mega.max_pct > est_base.max_pct > 0.0

    # Z-Move increases BP substantially over base move
    assert resolve_z_move_power(cc) == 190
    est_cc = estimate_damage_pct(cc, scizor, tyranitar, z_move=False)
    est_zcc = estimate_damage_pct(cc, scizor, tyranitar, z_move=True)
    assert est_zcc.max_pct > est_cc.max_pct * 1.4

    # Tera matching original type boosts STAB from 1.5x to 2.0x
    garchomp = Pokemon(gen=9, species="garchomp")
    garchomp._terastallized_type = PokemonType.GROUND
    eq = Move("earthquake", gen=9)
    heatran = Pokemon(gen=9, species="heatran")
    est_eq = estimate_damage_pct(eq, garchomp, heatran, terastallize=False)
    est_tera = estimate_damage_pct(eq, garchomp, heatran, terastallize=True)
    assert est_tera.max_pct > est_eq.max_pct * 1.25
    print("[OK] test_damage_estimation_normal_mega_zmove_tera")


def test_tactical_soft_masking_anti_switch_loop_and_thinking() -> None:
    garchomp = Pokemon(gen=9, species="garchomp")
    garchomp.set_hp("100/100")
    eq = Move("earthquake", gen=9)
    dclaw = Move("dragonclaw", gen=9)
    srock = Move("stealthrock", gen=9)
    rotom = Pokemon(gen=9, species="rotomwash")
    rotom.ability = "levitate"
    rotom.set_hp("85/100")
    charizard = Pokemon(gen=9, species="charizard")
    charizard.set_hp("100/100")

    battle = SimpleNamespace(
        turn=10,
        active_pokemon=garchomp,
        opponent_active_pokemon=rotom,
        team={"garchomp": garchomp, "charizard": charizard},
        opponent_team={"rotomwash": rotom},
        weather={},
        side_conditions={},
        opponent_side_conditions={SideCondition.STEALTH_ROCK: 1},
    )
    label_map = _build_label_map(
        [
            SingleBattleOrder(eq),
            SingleBattleOrder(srock),
            SingleBattleOrder(dclaw),
            SingleBattleOrder(dclaw, z_move=True),
            SingleBattleOrder(charizard),
        ]
    )

    report = analyze_battle_tactics(battle, label_map, last_action="switch:garchomp")
    assert "move:earthquake" not in report.filtered_legal_actions
    assert "move:stealthrock" not in report.filtered_legal_actions
    assert "move:dragonclaw" in report.filtered_legal_actions
    assert len(report.filtered_legal_actions) >= 1
    assert report.should_think is True
    assert report.think_reason != ""

    # Anti-switch-loop: switch score should be heavily penalized compared to non-noop move
    scores = {s.label: s.score for s in report.scored_actions}
    assert scores["move:dragonclaw"] > scores["switch:charizard"]

    # Fallback safety: even if ALL actions are no-ops, filtered_legal_actions is never empty
    all_noop_map = _build_label_map([SingleBattleOrder(eq), SingleBattleOrder(srock)])
    noop_report = analyze_battle_tactics(battle, all_noop_map)
    assert noop_report.filtered_legal_actions == ["move:earthquake", "move:stealthrock"]

    # Normal clear-OHKO turn where +tera is #2/#3 must NOT trigger slow thinking mode
    jolteon = Pokemon(gen=9, species="jolteon")
    jolteon.set_hp("25/100")  # Clearly OHKO'd by normal Earthquake
    garchomp._terastallized_type = PokemonType.GROUND
    garchomp.set_hp("100/100")
    easy_battle = SimpleNamespace(
        turn=2,
        active_pokemon=garchomp,
        opponent_active_pokemon=jolteon,
        team={"garchomp": garchomp, "charizard": charizard, "rotomwash": rotom},
        opponent_team={"jolteon": jolteon, "rotomwash": rotom, "charizard": charizard},
        weather={},
        side_conditions={},
        opponent_side_conditions={},
    )
    easy_map = _build_label_map(
        [
            SingleBattleOrder(eq),
            SingleBattleOrder(eq, terastallize=True),
            SingleBattleOrder(dclaw),
            SingleBattleOrder(charizard),
        ]
    )
    easy_report = analyze_battle_tactics(easy_battle, easy_map)
    assert easy_report.scored_actions[0].label == "move:earthquake"
    assert easy_report.should_think is False, f"Unexpected thinking on clear turn: {easy_report.think_reason}"
    print("[OK] test_tactical_soft_masking_anti_switch_loop_and_thinking")


def test_garbage_lesson_filter_and_trace_thinking() -> None:
    assert _is_garbage_lesson("") is True
    assert _is_garbage_lesson("mặc định") is True
    assert _is_garbage_lesson("ngắn quá") is True
    assert _is_garbage_lesson("Đừng để Justified tăng Atk khi đánh mạnh là thượng策.") is True
    assert _is_garbage_lesson("Đổi Pokémon thường xuyên để tránh bị hạ gục liên tiếp.") is True
    assert _is_garbage_lesson("Giữ Protect để đọc đòn Fake Out ở lượt đầu.") is False

    with tempfile.TemporaryDirectory() as tmpdir:
        trace_path = os.path.join(tmpdir, "think_trace.jsonl")
        logger = AgentTraceLogger(trace_path, mode="w")
        dec = AgentDecision(
            thought="Bật Z-Move kết liễu luôn!",
            action="move:closecombat+zmove",
            used_thinking=True,
            raw='{"action":"move:closecombat+zmove"}',
        )
        logger.log_turn(
            episode_id="battle-gen7randombattle-1",
            turn_idx=3,
            obs_text="SỔ TRINH SÁT ĐỊCH:\n- tyranitar",
            legal_actions=["move:closecombat+zmove"],
            decision=dec,
            latency_ms=420.5,
            think_reason="Quyết định dùng Mega/Z-Move/Tera",
        )
        logger.close()
        row = json.loads(open(trace_path, encoding="utf-8").read().strip())
        assert row["used_thinking"] is True
        assert "Mega/Z-Move/Tera" in row["think_reason"]
    print("[OK] test_garbage_lesson_filter_and_trace_thinking")


class _CaptureThinkClient(BaseLLMClient):
    model_id = "capture-think"

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def chat(self, messages, *, json_mode=True, enable_thinking=False, max_tokens=256, tier="fast"):
        self.calls.append(
            {
                "enable_thinking": enable_thinking,
                "max_tokens": max_tokens,
                "tier": tier,
                "user_text": messages[-1]["content"],
            }
        )
        payload = {
            "analysis": "Ta nhanh hơn và OHKO chắc chắn.",
            "thought": "Tung đòn ngay!",
            "action": "move:earthquake",
            "subgoal": "Kết liễu",
            "lesson": "",
        }
        return LLMResult(
            text=json.dumps(payload, ensure_ascii=False),
            model=self.model_id,
            used_thinking=enable_thinking,
        )


def test_structured_cot_thinking_does_not_call_native_think() -> None:
    stub = _CaptureThinkClient()
    agent = GameAgent(llm=stub)

    d_cot = agent.decide(
        "Trạng thái test",
        ["move:earthquake", "switch:charizard"],
        enable_thinking=True,
    )
    assert stub.calls[0]["enable_thinking"] is False
    assert '"analysis"' in stub.calls[0]["user_text"]
    assert d_cot.action == "move:earthquake"
    assert d_cot.used_thinking is True

    d_native = agent.decide(
        "Trạng thái test",
        ["move:earthquake", "switch:charizard"],
        enable_thinking=True,
        native_thinking=True,
    )
    assert stub.calls[1]["enable_thinking"] is True
    assert d_native.used_thinking is True
    print("[OK] test_structured_cot_thinking_does_not_call_native_think")


if __name__ == "__main__":
    test_status_and_flag_ability_immunities()
    test_build_label_map_with_mega_zmove_tera()
    test_damage_estimation_normal_mega_zmove_tera()
    test_tactical_soft_masking_anti_switch_loop_and_thinking()
    test_garbage_lesson_filter_and_trace_thinking()
    test_structured_cot_thinking_does_not_call_native_think()
    print("ALL TACTICAL ENGINE TESTS PASSED!")
