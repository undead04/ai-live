"""Unit tests for Spec 010: compact short-term memory, compact scouting sheet, and own-team reserve status."""

import json
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from poke_env.battle.move import Move
from poke_env.battle.pokemon import Pokemon
from poke_env.battle.status import Status
from poke_env.player.battle_order import SingleBattleOrder

from src.agent import GameAgent
from src.battle_scouting import (
    _hp_pct as _scout_hp_pct,
    format_scouting_sheet,
    randbats_info,
    scout_line,
)
from src.game import DummyBattleGame
from src.llm import BaseLLMClient, LLMResult
from src.pokedex_knowledge import estimate_speed_range
from src.battle.game import ShowdownGame
from src.battle.orders import _build_label_map
from src.battle.formatting import _hp_pct as _showdown_hp_pct


class _SpyLLMClient(BaseLLMClient):
    model_id = "spy-llm"

    def __init__(self) -> None:
        self.messages_log = []

    def chat(
        self, messages, *, json_mode=True, enable_thinking=False, max_tokens=256,
        tier="fast", output_schema=None
    ):
        self.messages_log.append(messages)
        payload = {
            "thought": "Đánh chuẩn chỉ để giữ nhịp trận.",
            "action": "move:earthquake",
            "subgoal": "Hạ gục đối thủ",
            "lesson": "",
        }
        if output_schema and "updated_plan" in output_schema.get("properties", {}):
            payload["updated_plan"] = {
                "win_con": ["garchomp"],
                "pivot_support": [],
                "sack": [],
                "strategy": "Giữ Garchomp làm chủ lực.",
            }
        return LLMResult(text=json.dumps(payload, ensure_ascii=False), model=self.model_id)


def test_compact_short_term_memory_drops_subgoal_and_obs_copy() -> None:
    llm = _SpyLLMClient()
    agent = GameAgent(llm=llm)
    agent.memory.current_subgoal = "Mục tiêu cũ không nên vào prompt"

    long_obs = "Định dạng: gen9randombattle | Lượt 1 | " + ("X" * 240)
    agent.decide(long_obs, ["move:earthquake", "switch:scizor"])
    agent.decide("Lượt 2 bình thường", ["move:earthquake"])

    # Turn 1 record in session_turns must be compact and NOT copy observation text
    t1_user = agent.memory.session_turns[0]["user"]
    assert t1_user == "Lượt 1: chọn move:earthquake", f"Got: {t1_user!r}"
    assert "XXXX" not in t1_user

    # Prompt sent on Turn 2 must NOT contain "Mục tiêu trước mắt:"
    prompt_t2 = llm.messages_log[1][-1]["content"]
    assert "Mục tiêu trước mắt:" not in prompt_t2
    assert "Mục tiêu cũ không nên vào prompt" not in prompt_t2

    # KV-cache single user turn layout keeps compact [system, user] + action trail
    assert len(llm.messages_log[1]) == 2
    assert "Nước đi gần đây: move:earthquake" in prompt_t2
    print("[OK] test_compact_short_term_memory_drops_subgoal_and_obs_copy")


def test_compact_scouting_sheet_fainted_and_dedup() -> None:
    pikachu = Pokemon(gen=9, species="pikachu")
    pikachu.set_hp("0 fnt")
    fnt_line = scout_line(pikachu, None, is_active=False, randbats=True)
    assert "[NGẤT]" in fnt_line
    assert "Set khả dĩ" not in fnt_line
    assert "Chiêu có thể" not in fnt_line

    garchomp = Pokemon(gen=9, species="garchomp")
    garchomp.set_hp("80/100")
    garchomp.ability = "roughskin"
    garchomp.item = "choicescarf"
    me = Pokemon(gen=9, species="weavile")
    me.set_hp("100/100")

    act_line = scout_line(garchomp, me, is_active=True, randbats=True)
    assert "[TRÊN SÂN]" in act_line
    assert "Likely Randbats moves (chưa lộ):" in act_line
    assert "Base " not in act_line
    assert "Đe doạ ta:" not in act_line
    assert "Ta đánh:" not in act_line

    bench_line = scout_line(garchomp, me, is_active=False, randbats=True)
    assert "Đe doạ ta:" in bench_line
    cand_part = bench_line.split("Chiêu có thể:", 1)[1].split("|", 1)[0]
    assert len([c.strip() for c in cand_part.split(",") if c.strip()]) <= 5

    sheet = format_scouting_sheet(
        {"garchomp": garchomp, "pikachu": pikachu},
        garchomp,
        me,
        randbats=True,
    )
    assert "SỔ TRINH SÁT ĐỊCH:" in sheet
    assert "pikachu (ELECTRIC) [NGẤT]" in sheet
    likely = randbats_info("garchomp")
    assert likely is not None
    assert likely["likely_randbats_moves"][0] == "earthquake"
    print("[OK] test_compact_scouting_sheet_fainted_and_dedup")


def test_phase1_hp_priority_and_speed_uncertainty() -> None:
    low_hp = Pokemon(gen=9, species="garchomp")
    low_hp.set_hp("1/1000")
    assert _showdown_hp_pct(low_hp) == 1
    assert _scout_hp_pct(low_hp) == 1

    low_hp.set_hp("0 fnt")
    assert _showdown_hp_pct(low_hp) == 0
    assert _scout_hp_pct(low_hp) == 0

    speed_min, speed_max, uncertain = estimate_speed_range(low_hp, is_own=False)
    assert speed_min < speed_max
    assert uncertain is True
    low_hp.item = "choicescarf"
    _, _, known_item_uncertain = estimate_speed_range(low_hp, is_own=False)
    assert known_item_uncertain is False
    print("[OK] test_phase1_hp_priority_and_speed_uncertainty")


def test_switch_hazard_death_warning_in_observation() -> None:
    from poke_env.battle.side_condition import SideCondition

    sg = object.__new__(ShowdownGame)
    sg.battle_format = "gen9randombattle"
    sg._last_chosen_action = ""
    sg._battle_log = []
    sg._last_events = []
    sg._lock = DummyBattleGame()._lock

    active = Pokemon(gen=9, species="charizard")
    active.set_hp("100/100")
    flamethrower = Move("flamethrower", gen=9)
    active._moves["flamethrower"] = flamethrower

    opponent = Pokemon(gen=9, species="mamoswine")
    opponent.set_hp("100/100")
    opponent._moves["iciclecrash"] = Move("iciclecrash", gen=9)

    reserve = Pokemon(gen=9, species="volcarona")
    reserve.set_hp("40/100")
    battle = SimpleNamespace(
        turn=3,
        opponent_username="OppBot",
        active_pokemon=active,
        opponent_active_pokemon=opponent,
        team={"charizard": active, "volcarona": reserve},
        opponent_team={"mamoswine": opponent},
        weather={},
        fields={},
        side_conditions={SideCondition.STEALTH_ROCK: 1, SideCondition.SPIKES: 1},
        opponent_side_conditions={},
        can_mega_evolve=False,
        can_z_move=False,
        can_tera=False,
        force_switch=False,
        trapped=False,
    )
    labels = _build_label_map(
        [SingleBattleOrder(flamethrower), SingleBattleOrder(reserve)]
    )

    observation = sg._format_battle(battle, labels)
    assert "Entry hazard:" in observation
    assert "CHẾT NGAY KHI ĐỔI" in observation
    print("[OK] test_switch_hazard_death_warning_in_observation")


def test_own_team_reserve_status_with_item_ability_status_and_fainted() -> None:
    sg = object.__new__(ShowdownGame)
    sg.battle_format = "gen9randombattle"
    sg._last_chosen_action = ""
    sg._battle_log = []
    sg._last_events = []
    sg._lock = DummyBattleGame()._lock

    me = Pokemon(gen=9, species="weavile")
    me.set_hp("100/100")
    icicle = Move("iciclecrash", gen=9)
    ice_shard = Move("iceshard", gen=9)
    me._moves["iciclecrash"] = icicle
    me._moves["iceshard"] = ice_shard
    from poke_env.battle.pokemon_type import PokemonType
    me._terastallized_type = PokemonType.FIRE

    scizor = Pokemon(gen=9, species="scizor")
    scizor.set_hp("75/100")
    scizor.status = Status.PAR
    scizor.item = "heavydutyboots"
    scizor.ability = "technician"
    scizor._moves["bulletpunch"] = Move("bulletpunch", gen=9)

    klefki = Pokemon(gen=9, species="klefki")
    klefki.set_hp("0 fnt")

    opp = Pokemon(gen=9, species="garchomp")
    opp.set_hp("100/100")

    battle = SimpleNamespace(
        turn=4,
        opponent_username="OppBot",
        active_pokemon=me,
        opponent_active_pokemon=opp,
        team={"weavile": me, "scizor": scizor, "klefki": klefki},
        opponent_team={"garchomp": opp},
        weather={},
        fields={},
        side_conditions={},
        opponent_side_conditions={},
        can_mega_evolve=False,
        can_z_move=False,
        can_tera=False,
    )
    lmap = _build_label_map(
        [SingleBattleOrder(icicle), SingleBattleOrder(ice_shard), SingleBattleOrder(scizor)]
    )
    obs_text = sg._format_battle(battle, lmap)

    assert "Dự bị đội ta (còn 2/3 sống):" in obs_text
    assert "Tera type: FIRE" in obs_text
    assert "Ưu tiên +1" in obs_text
    assert "Speed địch ước tính:" in obs_text
    assert "UNCERTAIN (item ẩn; có thể Scarf)" in obs_text
    assert "scizor 75% (BUG/STEEL)" in obs_text
    assert "TT: PAR" in obs_text
    assert "Item: heavydutyboots" in obs_text
    assert "Ab: technician" in obs_text
    assert "Đã ngất: klefki" in obs_text
    print("[OK] test_own_team_reserve_status_with_item_ability_status_and_fainted")


def test_group_a_observation_strategic_context() -> None:
    from poke_env.battle.field import Field
    from poke_env.battle.side_condition import SideCondition
    from poke_env.battle.weather import Weather

    sg = object.__new__(ShowdownGame)
    sg.battle_format = "gen9randombattle"
    sg._last_chosen_action = ""
    sg._battle_log = []
    sg._last_events = []
    sg._lock = DummyBattleGame()._lock

    me = Pokemon(gen=9, species="garchomp")
    me.set_hp("100/100")
    me.item = "choiceband"
    eq = Move("earthquake", gen=9)
    me._moves["earthquake"] = eq

    # Bench with utility tags: Phá bẫy (rapidspin), Hồi máu (recover), Ưu tiên (bulletpunch)
    excadrill = Pokemon(gen=9, species="excadrill")
    excadrill.set_hp("90/100")
    excadrill._moves["rapidspin"] = Move("rapidspin", gen=9)
    excadrill._moves["ironhead"] = Move("ironhead", gen=9)

    scizor = Pokemon(gen=9, species="scizor")
    scizor.set_hp("80/100")
    scizor._moves["bulletpunch"] = Move("bulletpunch", gen=9)
    scizor._moves["roost"] = Move("roost", gen=9)

    p4 = Pokemon(gen=9, species="pikachu")
    p4.set_hp("100/100")
    p5 = Pokemon(gen=9, species="blissey")
    p5.set_hp("100/100")
    p6 = Pokemon(gen=9, species="corviknight")
    p6.set_hp("100/100")

    opp = Pokemon(gen=9, species="hydreigon")
    opp.set_hp("80/100")
    opp.item = "choicescarf"
    dp = Move("darkpulse", gen=9)
    dp._current_pp = 22
    dp._is_last_used = True
    opp._moves["darkpulse"] = dp

    opp_fainted = Pokemon(gen=9, species="tyranitar")
    opp_fainted.set_hp("0 fnt")

    battle = SimpleNamespace(
        turn=4,
        opponent_username="OppBot",
        active_pokemon=me,
        opponent_active_pokemon=opp,
        team={
            "garchomp": me,
            "excadrill": excadrill,
            "scizor": scizor,
            "pikachu": p4,
            "blissey": p5,
            "corviknight": p6,
        },
        opponent_team={"hydreigon": opp, "tyranitar": opp_fainted},
        weather={Weather.SUNNYDAY: 3},
        fields={Field.TRICK_ROOM: 2},
        side_conditions={SideCondition.SPIKES: 2, SideCondition.REFLECT: 2},
        opponent_side_conditions={SideCondition.TOXIC_SPIKES: 1},
        can_mega_evolve=False,
        can_z_move=False,
        can_tera=True,
        opponent_used_tera=False,
        force_switch=True,
        trapped=False,
    )
    lmap = _build_label_map([SingleBattleOrder(excadrill), SingleBattleOrder(scizor)])
    obs_text = sg._format_battle(battle, lmap)

    assert "[BẮT BUỘC ĐỔI SAU KHI NGẤT]" in obs_text
    assert "Vừa dùng: darkpulse [KHÓA CHOICE!]" in obs_text
    assert "darkpulse (22/24)" in obs_text
    assert "Tiện ích: Phá bẫy" in obs_text
    assert "Tiện ích: Hồi máu/Ưu tiên" in obs_text
    assert "SỔ TRINH SÁT ĐỊCH: (địch còn 5/6 sống, 4 chưa lộ)" in obs_text
    assert "SPIKES x2" in obs_text
    assert "TOXIC_SPIKES x1" in obs_text
    assert "REFLECT (~3 lượt)" in obs_text
    assert "TRICK_ROOM (~3 lượt)" in obs_text
    assert "SUNNYDAY (~4 lượt)" in obs_text
    assert "Địch Tera: CHƯA DÙNG (còn bài tẩy)" in obs_text

    from poke_env.battle.pokemon_type import PokemonType
    from src.battle.protocol import _extract_protocol_failure_events
    from src.tactics.analysis import classify_own_team_roles

    excadrill._terastallized_type = PokemonType.WATER
    scizor._terastallized_type = PokemonType.FIRE
    obs_text_tera = sg._format_battle(battle, lmap)
    assert "Tera: WATER" in obs_text_tera
    assert "Tera: FIRE" in obs_text_tera

    role_txt = classify_own_team_roles(battle)
    assert "Tera:WATER" in role_txt
    assert "Chiêu:" in role_txt and "rapidspin" in role_txt

    opp_evs, _ = _extract_protocol_failure_events(
        [["", "move", "p2a: Hydreigon", "Dark Pulse", "p1a: Garchomp"]],
        0,
        player_role="p1",
    )
    assert opp_evs == ["Hydreigon địch dùng Dark Pulse."]

    # Now mark opponent terastallized + trapped state
    opp.terastallize("STEEL")
    battle.force_switch = False
    battle.trapped = True
    battle.opponent_used_tera = True
    obs_text2 = sg._format_battle(battle, _build_label_map([SingleBattleOrder(eq)]))
    assert "[BỊ KHÓA SÂN - KHÔNG THỂ ĐỔI]" in obs_text2
    assert "[ĐÃ TERA]" in obs_text2
    assert "Địch Tera: ĐÃ DÙNG" in obs_text2
    print("[OK] test_group_a_observation_strategic_context")


if __name__ == "__main__":
    test_compact_short_term_memory_drops_subgoal_and_obs_copy()
    test_compact_scouting_sheet_fainted_and_dedup()
    test_phase1_hp_priority_and_speed_uncertainty()
    test_switch_hazard_death_warning_in_observation()
    test_own_team_reserve_status_with_item_ability_status_and_fainted()
    test_group_a_observation_strategic_context()
    print("ALL COMPACT MEMORY & TEAM STATUS TESTS PASSED!")
