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
from src.battle_scouting import format_scouting_sheet, scout_line
from src.game import DummyBattleGame
from src.llm import BaseLLMClient, LLMResult
from src.showdown_game import ShowdownGame, _build_label_map


class _SpyLLMClient(BaseLLMClient):
    model_id = "spy-llm"

    def __init__(self) -> None:
        self.messages_log = []

    def chat(self, messages, *, json_mode=True, enable_thinking=False, max_tokens=256, tier="fast"):
        self.messages_log.append(messages)
        payload = {
            "thought": "Đánh chuẩn chỉ thôi nào!",
            "action": "move:earthquake",
            "subgoal": "Hạ gục đối thủ",
            "lesson": "",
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

    # Turn 1 message in history uses compact user text
    hist_user = llm.messages_log[1][-3]["content"]
    assert hist_user == "Lượt 1: chọn move:earthquake"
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
    print("[OK] test_compact_scouting_sheet_fainted_and_dedup")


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
    me._moves["iciclecrash"] = icicle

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
    lmap = _build_label_map([SingleBattleOrder(icicle), SingleBattleOrder(scizor)])
    obs_text = sg._format_battle(battle, lmap)

    assert "Dự bị đội ta (còn 2/3 sống):" in obs_text
    assert "scizor 75% (BUG/STEEL)" in obs_text
    assert "TT: PAR" in obs_text
    assert "Item: heavydutyboots" in obs_text
    assert "Ab: technician" in obs_text
    assert "Đã ngất: klefki" in obs_text
    print("[OK] test_own_team_reserve_status_with_item_ability_status_and_fainted")


if __name__ == "__main__":
    test_compact_short_term_memory_drops_subgoal_and_obs_copy()
    test_compact_scouting_sheet_fainted_and_dedup()
    test_own_team_reserve_status_with_item_ability_status_and_fainted()
    print("ALL COMPACT MEMORY & TEAM STATUS TESTS PASSED!")
