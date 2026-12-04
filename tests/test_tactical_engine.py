"""Unit tests for Spec 008: Layer 1 tactical engine, Mega/Z-Move/Tera, immunities, thinking & KB filter."""

import json
import os
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from poke_env.battle.field import Field
from poke_env.battle.move import Move
from poke_env.battle.pokemon import Pokemon
from poke_env.battle.pokemon_type import PokemonType
from poke_env.battle.side_condition import SideCondition
from poke_env.battle.status import Status
from poke_env.player.battle_order import SingleBattleOrder

from src.agent import AgentDecision, GameAgent
from src.llm import BaseLLMClient, LLMResult
from src.pokedex_knowledge import (
    compare_speed,
    effective_move_multiplier,
    fmt_move_effects,
)
from src.showdown_game import _build_label_map
from src.tactical_engine import (
    analyze_battle_tactics,
    check_field_noop,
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
    assert report.fast_path_action == ""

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

    # Clear faster single-best OHKO (Garchomp vs Magnezone 40% HP) activates 0ms fast_path_action
    magnezone = Pokemon(gen=9, species="magnezone")
    magnezone.set_hp("40/100")
    fp_battle = SimpleNamespace(
        turn=2,
        active_pokemon=garchomp,
        opponent_active_pokemon=magnezone,
        team={"garchomp": garchomp, "charizard": charizard},
        opponent_team={"magnezone": magnezone, "charizard": charizard},
        weather={},
        side_conditions={},
        opponent_side_conditions={},
    )
    fp_report = analyze_battle_tactics(
        fp_battle,
        _build_label_map([SingleBattleOrder(eq), SingleBattleOrder(eq, terastallize=True), SingleBattleOrder(dclaw), SingleBattleOrder(charizard)]),
    )
    assert fp_report.fast_path_action == "move:earthquake"
    print("[OK] test_tactical_soft_masking_anti_switch_loop_and_thinking")


def test_garbage_lesson_filter_and_trace_thinking() -> None:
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
    print("[OK] test_structured_cot_thinking_does_not_call_native_think")


def test_recharge_safe_handling_and_tera_speed_hazards() -> None:
    slaking = Pokemon(gen=9, species="slaking")
    slaking.set_hp("80/100")
    slaking._terastallized_type = PokemonType.FIRE
    garchomp = Pokemon(gen=9, species="garchomp")
    garchomp.set_hp("100/100")

    recharge = Move("recharge", gen=9)
    mult, note = effective_move_multiplier(recharge, slaking, garchomp)
    assert mult == 1.0 and "Recharge" in note
    assert "nạp lại" in fmt_move_effects(recharge).lower()
    est_rec = estimate_damage_pct(recharge, slaking, garchomp)
    assert est_rec.ko_tag == "NẠP LẠI"

    battle_rec = SimpleNamespace(
        turn=6,
        active_pokemon=slaking,
        opponent_active_pokemon=garchomp,
        team={"slaking": slaking},
        opponent_team={"garchomp": garchomp},
        weather={},
        fields={},
        side_conditions={},
        opponent_side_conditions={},
    )
    assert check_field_noop(recharge, battle_rec, slaking, garchomp) == (False, "")
    rec_rep = analyze_battle_tactics(battle_rec, {"move:recharge": SingleBattleOrder(recharge)})
    assert rec_rep.filtered_legal_actions == ["move:recharge"]

    # Trick Room & Tailwind speed inversion / boost
    slow_wall = Pokemon(gen=9, species="snorlax")  # Base Spe 30
    fast_mon = Pokemon(gen=9, species="jolteon")   # Base Spe 130
    tr_battle = SimpleNamespace(
        fields={Field.TRICK_ROOM: 3},
        side_conditions={},
        opponent_side_conditions={},
    )
    assert "Ta có lợi thế" in compare_speed(slow_wall, fast_mon, battle=tr_battle)
    tw_battle = SimpleNamespace(
        fields={},
        side_conditions={SideCondition.TAILWIND: 3},
        opponent_side_conditions={},
    )
    slow_wall_mid = Pokemon(gen=9, species="machamp")  # Base 55 -> 110 eff under Tailwind vs Base 80
    mid_opp = Pokemon(gen=9, species="venusaur")       # Base 80
    assert "Ta có lợi thế" in compare_speed(slow_wall_mid, mid_opp, battle=tw_battle)

    # Tera Type label + smooth heal (56% HP) + Hazard removal boost + Switch hazard/urgent
    charizard = Pokemon(gen=9, species="charizard")
    charizard.set_hp("56/100")
    charizard._terastallized_type = PokemonType.FIRE
    flamethrower = Move("flamethrower", gen=9)
    roost = Move("roost", gen=9)
    defog = Move("defog", gen=9)
    airslash = Move("airslash", gen=9)

    tank = Pokemon(gen=9, species="bronzong")
    tank.set_hp("100/100")
    tank.ability = "levitate"
    tank.item = "heavydutyboots"
    tank._moves["flashcannon"] = Move("flashcannon", gen=9)

    volcarona_sr_weak = Pokemon(gen=9, species="volcarona")
    volcarona_sr_weak.set_hp("100/100")

    ice_opp = Pokemon(gen=9, species="mamoswine")
    ice_opp.set_hp("100/100")
    ice_opp._moves["iciclecrash"] = Move("iciclecrash", gen=9)

    tactical_battle = SimpleNamespace(
        turn=4,
        active_pokemon=charizard,
        opponent_active_pokemon=ice_opp,
        team={"charizard": charizard, "bronzong": tank, "volcarona": volcarona_sr_weak},
        opponent_team={"mamoswine": ice_opp},
        weather={},
        fields={},
        side_conditions={SideCondition.STEALTH_ROCK: 1, SideCondition.SPIKES: 1},
        opponent_side_conditions={},
    )
    tmap = _build_label_map(
        [
            SingleBattleOrder(flamethrower),
            SingleBattleOrder(flamethrower, terastallize=True),
            SingleBattleOrder(airslash),
            SingleBattleOrder(roost),
            SingleBattleOrder(defog),
            SingleBattleOrder(tank),
            SingleBattleOrder(volcarona_sr_weak),
        ]
    )
    rep = analyze_battle_tactics(
        tactical_battle, tmap, last_action="switch:charizard", opp_just_switched=True
    )
    assert "[TERA: FIRE]" in rep.summary_text
    assert "Lưu ý: Lượt trước vừa đổi Pokémon" not in rep.summary_text
    assert "switch:" in rep.summary_text
    scores = {s.label: s.score for s in rep.scored_actions}
    assert scores["move:roost"] > 50.0, f"Expected smooth heal >50 at 56% HP, got {scores['move:roost']}"
    assert scores["move:defog"] >= 58.0, f"Expected boosted defog with hazards, got {scores['move:defog']}"
    volc_line = next(s.summary for s in rep.scored_actions if s.label == "switch:volcarona")
    assert "bẫy -" in volc_line
    print("[OK] test_recharge_safe_handling_and_tera_speed_hazards")


def test_ladder_tactics_anti_overswitch_boost_and_antisetup() -> None:
    # 1. Winning 2HKO matchup + boosted self (+2 Atk) must NOT get outscored by passive switch
    lucario = Pokemon(gen=9, species="lucario")
    lucario.set_hp("85/100")
    lucario._boosts["atk"] = 2
    cc = Move("closecombat", gen=9)
    uturn = Move("uturn", gen=9)

    snorlax = Pokemon(gen=9, species="snorlax")
    snorlax.set_hp("100/100")
    snorlax._moves["bodyslam"] = Move("bodyslam", gen=9)

    corv = Pokemon(gen=9, species="corviknight")
    corv.set_hp("100/100")
    corv._moves["bodypress"] = Move("bodypress", gen=9)

    b1 = SimpleNamespace(
        turn=4,
        active_pokemon=lucario,
        opponent_active_pokemon=snorlax,
        team={"lucario": lucario, "corviknight": corv},
        opponent_team={"snorlax": snorlax},
        weather={},
        fields={},
        side_conditions={},
        opponent_side_conditions={},
    )
    rep1 = analyze_battle_tactics(
        b1,
        _build_label_map([SingleBattleOrder(cc), SingleBattleOrder(uturn), SingleBattleOrder(corv)]),
    )
    s1 = {s.label: s.score for s in rep1.scored_actions}
    assert s1["move:closecombat"] > s1["switch:corviknight"] + 25.0
    assert "[MẤT BOOST]" in next(s.summary for s in rep1.scored_actions if s.label == "switch:corviknight")
    assert "pivot giữ nhịp" in next(s.summary for s in rep1.scored_actions if s.label == "move:uturn")

    # 2. Boosted opponent (+2 Calm Mind / SpA+SpD) triggers CẢNH BÁO SETUP and favors Haze/Clear Smog over passive switch
    toxapex = Pokemon(gen=9, species="toxapex")
    toxapex.set_hp("90/100")
    haze = Move("haze", gen=9)
    scald = Move("scald", gen=9)
    suicune = Pokemon(gen=9, species="suicune")
    suicune.set_hp("100/100")
    suicune._boosts["spa"] = 2
    suicune._boosts["spd"] = 2
    suicune._moves["scald"] = Move("scald", gen=9)
    b2 = SimpleNamespace(
        turn=8,
        active_pokemon=toxapex,
        opponent_active_pokemon=suicune,
        team={"toxapex": toxapex, "corviknight": corv},
        opponent_team={"suicune": suicune},
        weather={},
        fields={},
        side_conditions={},
        opponent_side_conditions={},
    )
    rep2 = analyze_battle_tactics(
        b2,
        _build_label_map([SingleBattleOrder(haze), SingleBattleOrder(scald), SingleBattleOrder(corv)]),
    )
    s2 = {s.label: s.score for s in rep2.scored_actions}
    assert "CẢNH BÁO SETUP" in rep2.summary_text
    assert rep2.should_think is True
    assert s2["move:haze"] > s2["switch:corviknight"]
    print("[OK] test_ladder_tactics_anti_overswitch_boost_and_antisetup")


def test_minimax_2ply_traps_and_races() -> None:
    # 1. Slower OHKO trap + 2HKO switch-in trap + safe counter switch
    abomasnow = Pokemon(gen=9, species="abomasnow")
    abomasnow.set_hp("50/100")
    blizz = Move("blizzard", gen=9)
    iceshard = Move("iceshard", gen=9)

    charizard = Pokemon(gen=9, species="charizard")
    charizard.set_hp("100/100")
    charizard._moves["flamethrower"] = Move("flamethrower", gen=9)

    blissey = Pokemon(gen=9, species="blissey")
    blissey.set_hp("100/100")
    blissey._moves["seismictoss"] = Move("seismictoss", gen=9)

    rotom = Pokemon(gen=9, species="rotomwash")
    rotom.set_hp("100/100")
    rotom._moves["hydropump"] = Move("hydropump", gen=9)

    b1 = SimpleNamespace(
        turn=3,
        active_pokemon=abomasnow,
        opponent_active_pokemon=charizard,
        team={"abomasnow": abomasnow, "blissey": blissey, "rotomwash": rotom},
        opponent_team={"charizard": charizard},
        weather={},
        fields={},
        side_conditions={},
        opponent_side_conditions={},
    )
    rep1 = analyze_battle_tactics(
        b1,
        _build_label_map(
            [
                SingleBattleOrder(blizz),
                SingleBattleOrder(iceshard),
                SingleBattleOrder(blissey),
                SingleBattleOrder(rotom),
            ]
        ),
    )
    blizz_sum = next(s.summary for s in rep1.scored_actions if s.label == "move:blizzard")
    bliss_sum = next(s.summary for s in rep1.scored_actions if s.label == "switch:blissey")
    assert "chết trước khi ra chiêu" in blizz_sum
    assert "2HKO" in bliss_sum
    s1 = {s.label: s.score for s in rep1.scored_actions}
    assert s1["move:iceshard"] > s1["move:blizzard"]
    assert s1["switch:rotomwash"] > s1["move:blizzard"]
    assert s1["switch:rotomwash"] > s1["switch:blissey"]

    # 2. Free-setup switch trap: switching a passive wall into Swords Dance Garchomp gets MM setup penalty
    heatran = Pokemon(gen=9, species="heatran")
    heatran.set_hp("40/100")
    flashc = Move("flashcannon", gen=9)
    garchomp = Pokemon(gen=9, species="garchomp")
    garchomp.set_hp("100/100")
    garchomp._moves["swordsdance"] = Move("swordsdance", gen=9)
    garchomp._moves["earthquake"] = Move("earthquake", gen=9)
    b2 = SimpleNamespace(
        turn=5,
        active_pokemon=heatran,
        opponent_active_pokemon=garchomp,
        team={"heatran": heatran, "blissey": blissey},
        opponent_team={"garchomp": garchomp},
        weather={},
        fields={},
        side_conditions={},
        opponent_side_conditions={},
    )
    rep2 = analyze_battle_tactics(
        b2,
        _build_label_map([SingleBattleOrder(flashc), SingleBattleOrder(blissey)]),
    )
    blissey_sum = next(s.summary for s in rep2.scored_actions if s.label == "switch:blissey")
    assert "Setup" in blissey_sum or "2HKO" in blissey_sum or "chết" in blissey_sum

    # 3. Losing heal loop: Recover while slower and taking >=55% avg damage gets penalized
    slowbro = Pokemon(gen=9, species="slowbro")
    slowbro.set_hp("50/100")
    recover = Move("recover", gen=9)
    scald = Move("scald", gen=9)
    hydreigon = Pokemon(gen=9, species="hydreigon")
    hydreigon.set_hp("100/100")
    hydreigon._moves["darkpulse"] = Move("darkpulse", gen=9)
    b3 = SimpleNamespace(
        turn=7,
        active_pokemon=slowbro,
        opponent_active_pokemon=hydreigon,
        team={"slowbro": slowbro},
        opponent_team={"hydreigon": hydreigon},
        weather={},
        fields={},
        side_conditions={},
        opponent_side_conditions={},
    )
    rep3 = analyze_battle_tactics(
        b3,
        _build_label_map([SingleBattleOrder(recover), SingleBattleOrder(scald)]),
    )
    rec_sum = next(s.summary for s in rep3.scored_actions if s.label == "move:recover")
    assert "vượt hồi máu" in rec_sum or "chết trước" in rec_sum
    print("[OK] test_minimax_2ply_traps_and_races")


def test_anti_stall_loop_breaker_and_sack_wincon_protection() -> None:
    from poke_env.battle.side_condition import SideCondition

    # 1. Anti-stall loop breaker when recent_actions has a stall/pivot loop
    me = Pokemon(gen=9, species="alomomola")
    me.set_hp("55/100")
    opp = Pokemon(gen=9, species="tinglu")
    opp.set_hp("100/100")
    ally = Pokemon(gen=9, species="ironmoth")
    ally.set_hp("45/100")

    wish = Move("wish", gen=9)
    protect = Move("protect", gen=9)
    flipturn = Move("flipturn", gen=9)
    stealthrock = Move("stealthrock", gen=9)
    willowisp = Move("willowisp", gen=9)
    rapidspin = Move("rapidspin", gen=9)
    recover = Move("recover", gen=9)
    scald = Move("scald", gen=9)

    me._moves = {
        "wish": wish,
        "protect": protect,
        "flipturn": flipturn,
        "stealthrock": stealthrock,
        "willowisp": willowisp,
        "rapidspin": rapidspin,
        "recover": recover,
        "scald": scald,
    }
    battle = SimpleNamespace(
        turn=10,
        active_pokemon=me,
        opponent_active_pokemon=opp,
        team={"p1a": me, "p1b": ally},
        opponent_team={"p2a": opp},
        side_conditions={SideCondition.STEALTH_ROCK: 1},
        opponent_side_conditions={},
        weather={},
        fields={},
        can_tera=False,
    )
    label_map = {
        "move:wish": SingleBattleOrder(wish),
        "move:protect": SingleBattleOrder(protect),
        "move:flipturn": SingleBattleOrder(flipturn),
        "move:stealthrock": SingleBattleOrder(stealthrock),
        "move:willowisp": SingleBattleOrder(willowisp),
        "move:rapidspin": SingleBattleOrder(rapidspin),
        "move:recover": SingleBattleOrder(recover),
        "move:scald": SingleBattleOrder(scald),
    }

    rep_base = analyze_battle_tactics(battle, label_map)
    scores_base = {s.label: s.score for s in rep_base.scored_actions}

    loop_recent = (
        "move:wish",
        "move:protect",
        "move:flipturn",
        "move:recover",
        "move:flipturn",
    )
    rep_loop = analyze_battle_tactics(
        battle,
        label_map,
        last_action="move:flipturn",
        recent_actions=loop_recent,
    )
    scores_loop = {s.label: s.score for s in rep_loop.scored_actions}
    assert scores_loop["move:recover"] < scores_base["move:recover"]
    assert scores_loop["move:wish"] < scores_base["move:wish"]
    assert scores_loop["move:protect"] < scores_base["move:protect"]
    assert scores_loop["move:flipturn"] < scores_base["move:flipturn"]

    # 2. sack_set Win-Con protection under OHKO threat
    pelipper = Pokemon(gen=9, species="pelipper")
    pelipper.set_hp("10/100")
    heatran = Pokemon(gen=9, species="heatran")
    heatran.set_hp("100/100")
    wincon = Pokemon(gen=9, species="garchomp")
    wincon.set_hp("100/100")
    eq = Move("earthquake", gen=9)
    wincon._moves.moves["earthquake"] = eq
    surf = Move("surf", gen=9)
    pelipper._moves.moves["surf"] = surf

    sack_battle = SimpleNamespace(
        turn=8,
        active_pokemon=pelipper,
        opponent_active_pokemon=heatran,
        team={"p1a": pelipper, "p1b": wincon},
        opponent_team={"p2a": heatran},
        side_conditions={},
        opponent_side_conditions={},
        weather={},
        fields={},
        can_tera=False,
    )
    sack_map = {
        "move:surf": SingleBattleOrder(surf),
        "switch:garchomp": SingleBattleOrder(wincon),
    }
    rep_sack = analyze_battle_tactics(
        sack_battle,
        sack_map,
        win_con=("garchomp",),
        sack=("pelipper",),
    )
    sc_sack = {s.label: s.score for s in rep_sack.scored_actions}
    assert sc_sack["move:surf"] > sc_sack["switch:garchomp"]
    print("[OK] test_anti_stall_loop_breaker_and_sack_wincon_protection")


def test_over_setup_and_hopeless_recover_loop_blocked() -> None:
    # 1. Lugia already at +3 SpA/+3 SpD should attack with Aeroblast instead of spamming Calm Mind
    lugia = Pokemon(gen=9, species="lugia")
    lugia.set_hp("100/100")
    lugia._boosts["spa"] = 3
    lugia._boosts["spd"] = 3
    calmmind = Move("calmmind", gen=9)
    aeroblast = Move("aeroblast", gen=9)
    recover = Move("recover", gen=9)
    lugia._moves.moves["calmmind"] = calmmind
    lugia._moves.moves["aeroblast"] = aeroblast
    lugia._moves.moves["recover"] = recover

    skarmory = Pokemon(gen=9, species="skarmory")
    skarmory.set_hp("100/100")
    skarmory._moves.moves["bravebird"] = Move("bravebird", gen=9)

    b_setup = SimpleNamespace(
        turn=4,
        active_pokemon=lugia,
        opponent_active_pokemon=skarmory,
        team={"p1a": lugia},
        opponent_team={"p2a": skarmory},
        side_conditions={},
        opponent_side_conditions={},
        weather={},
        fields={},
        can_tera=False,
    )
    rep_setup = analyze_battle_tactics(
        b_setup,
        _build_label_map([SingleBattleOrder(calmmind), SingleBattleOrder(aeroblast)]),
        last_action="move:calmmind",
        recent_actions=("move:calmmind", "move:calmmind", "move:calmmind"),
    )
    sc_setup = {s.label: s.score for s in rep_setup.scored_actions}
    assert sc_setup["move:aeroblast"] > sc_setup["move:calmmind"]
    assert sc_setup["move:calmmind"] <= 15.0

    # 2. Low-HP Lugia facing Tyranitar dealing >=50% damage must NOT loop Recover forever
    lugia_low = Pokemon(gen=9, species="lugia")
    lugia_low.set_hp("10/100")
    lugia_low._moves.moves["recover"] = recover
    lugia_low._moves.moves["aeroblast"] = aeroblast
    ttar = Pokemon(gen=9, species="tyranitar")
    ttar.set_hp("100/100")
    ttar._moves.moves["crunch"] = Move("crunch", gen=9)

    b_rec = SimpleNamespace(
        turn=10,
        active_pokemon=lugia_low,
        opponent_active_pokemon=ttar,
        team={"p1a": lugia_low},
        opponent_team={"p2a": ttar},
        side_conditions={},
        opponent_side_conditions={},
        weather={},
        fields={},
        can_tera=False,
    )
    rep_rec = analyze_battle_tactics(
        b_rec,
        _build_label_map([SingleBattleOrder(recover), SingleBattleOrder(aeroblast)]),
        last_action="move:recover",
        recent_actions=("move:recover", "move:recover", "move:recover"),
    )
    rec_entry = next(s for s in rep_rec.scored_actions if s.label == "move:recover")
    assert rec_entry.score <= 10.0
    assert "vô vọng" in rec_entry.summary or "thua kèo" in rec_entry.summary

    # 3. Defensive Tera flip note appears in +tera summary when Tera removes lethal weakness
    from poke_env.battle.pokemon_type import PokemonType

    abomasnow = Pokemon(gen=9, species="abomasnow")
    abomasnow.set_hp("100/100")
    abomasnow._terastallized_type = PokemonType.WATER
    blizzard = Move("blizzard", gen=9)
    abomasnow._moves.moves["blizzard"] = blizzard
    heatran = Pokemon(gen=9, species="heatran")
    heatran.set_hp("100/100")
    heatran._moves.moves["flamethrower"] = Move("flamethrower", gen=9)
    b_tera = SimpleNamespace(
        turn=3,
        active_pokemon=abomasnow,
        opponent_active_pokemon=heatran,
        team={"p1a": abomasnow},
        opponent_team={"p2a": heatran},
        side_conditions={},
        opponent_side_conditions={},
        weather={},
        fields={},
        can_tera=True,
    )
    rep_tera = analyze_battle_tactics(
        b_tera,
        _build_label_map([SingleBattleOrder(blizzard), SingleBattleOrder(blizzard, terastallize=True)]),
    )
    tera_sum = next(s.summary for s in rep_tera.scored_actions if s.label.endswith("+tera"))
    assert "Tera né điểm yếu" in tera_sum or "Tera lật OHKO" in tera_sum
    print("[OK] test_over_setup_and_hopeless_recover_loop_blocked")


if __name__ == "__main__":
    test_status_and_flag_ability_immunities()
    test_build_label_map_with_mega_zmove_tera()
    test_damage_estimation_normal_mega_zmove_tera()
    test_tactical_soft_masking_anti_switch_loop_and_thinking()
    test_garbage_lesson_filter_and_trace_thinking()
    test_structured_cot_thinking_does_not_call_native_think()
    test_recharge_safe_handling_and_tera_speed_hazards()
    test_ladder_tactics_anti_overswitch_boost_and_antisetup()
    test_minimax_2ply_traps_and_races()
    test_anti_stall_loop_breaker_and_sack_wincon_protection()
    test_over_setup_and_hopeless_recover_loop_blocked()
    print("ALL TACTICAL ENGINE TESTS PASSED!")
