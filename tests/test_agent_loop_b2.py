"""Unit tests for Spec 009: Agent Loop Option A (Team Plan + Re-plan) & Option B2 (2-ply Lookahead)."""

import json
import os
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from poke_env.battle.move import Move
from poke_env.battle.pokemon import Pokemon
from poke_env.player.battle_order import SingleBattleOrder

from src.agent import AgentDecision, AgentMemory, GameAgent
from src.game import DummyBattleGame
from src.llm import BaseLLMClient, LLMResult
from src.showdown_game import ShowdownGame, _build_label_map
from src.tactical_engine import analyze_battle_tactics
from src.trace import AgentTraceLogger


class _PlanScriptLLM(BaseLLMClient):
    model_id = "plan-script-llm"

    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = []

    def chat(self, messages, *, json_mode=True, enable_thinking=False, max_tokens=256, tier="fast"):
        idx = min(len(self.calls), len(self.payloads) - 1)
        self.calls.append({"messages": messages, "max_tokens": max_tokens})
        return LLMResult(text=json.dumps(self.payloads[idx], ensure_ascii=False), model=self.model_id)


def test_team_plan_creation_locking_and_session_compaction() -> None:
    llm = _PlanScriptLLM(
        [
            {
                "thought": "Lập kế hoạch giữ Scizor!",
                "action": "move:stealthrock",
                "subgoal": "Đặt bẫy",
                "team_plan": {
                    "win_con": ["Scizor"],
                    "pivot_support": ["Blissey"],
                    "sack": ["Klefki"],
                    "strategy": "Giữ Scizor quét cuối trận.",
                },
            },
            {
                "thought": "Đổi bừa team plan xem có bị ghi đè không.",
                "action": "move:playrough",
                "subgoal": "Ép máu",
                "team_plan": {
                    "win_con": ["Klefki"],
                    "strategy": "Kế hoạch giả không được phép ghi đè!",
                },
            },
            {
                "thought": "Lượt 3 bình thường.",
                "action": "move:playrough",
                "subgoal": "Giữ nhịp",
            },
            {
                "thought": "Re-plan sau biến cố!",
                "action": "move:playrough",
                "subgoal": "Chuyển chủ lực",
                "team_plan": {
                    "win_con": ["Garchomp"],
                    "pivot_support": ["Blissey"],
                    "sack": [],
                    "strategy": "Scizor ngất, chuyển sang Garchomp quét.",
                },
            },
        ]
    )
    agent = GameAgent(llm=llm)

    # Turn 1: team_plan is empty -> unlocked & saved
    agent.decide("Obs turn 1", ["move:stealthrock", "move:playrough"])
    assert agent.memory.team_plan["win_con"] == ["scizor"]
    assert agent.memory.team_plan["sack"] == ["klefki"]
    assert agent.memory.team_plan_version == 1
    assert llm.calls[0]["max_tokens"] == 380

    # Turn 2: needs_replan=False -> unsolicited team_plan MUST be ignored (locked!)
    agent.decide("Obs turn 2", ["move:playrough"], needs_replan=False)
    assert agent.memory.team_plan["win_con"] == ["scizor"]
    assert agent.memory.team_plan_version == 1
    user_t2 = llm.calls[1]["messages"][-1]["content"]
    assert "KẾ HOẠCH ĐỘI HÌNH (TEAM PLAN - ĐÃ KHÓA):" in user_t2
    assert "scizor" in user_t2

    # Turn 3: check session_turns[-2:] compaction (only last 2 turns kept in messages)
    agent.decide("Obs turn 3", ["move:playrough"], needs_replan=False)
    # 1 system + 2 recent turns * 2 (user+assistant) + 1 current user = 6 messages
    assert len(llm.calls[2]["messages"]) == 6

    # Turn 4: needs_replan=True -> plan unlocks and updates cleanly
    agent.decide(
        "Obs turn 4",
        ["move:playrough"],
        needs_replan=True,
        replan_reason="Win-Con Scizor bị hạ gục",
    )
    assert agent.memory.team_plan["win_con"] == ["garchomp"]
    assert agent.memory.team_plan_version == 2
    assert "Win-Con Scizor bị hạ gục" in llm.calls[3]["messages"][-1]["content"]

    # Roundtrip persistence + episode reset
    restored = AgentMemory.from_dict(agent.memory.to_dict())
    assert restored.team_plan["win_con"] == ["garchomp"]
    assert restored.team_plan_version == 2
    agent.start_episode("battle-gen9randombattle-999")
    assert agent.memory.team_plan == {}
    assert agent.memory.team_plan_version == 0
    print("[OK] test_team_plan_creation_locking_and_session_compaction")


def test_showdown_replan_three_triggers() -> None:
    sg = object.__new__(ShowdownGame)
    sg._lock = DummyBattleGame()._lock
    sg._win_con = ()
    sg._sack = ()
    sg._has_team_plan = False
    sg._broken_wincon_reported = set()
    sg._seen_opp_for_plan = set()
    sg._endgame_replanned = False

    scizor = Pokemon(gen=9, species="scizor")
    scizor.set_hp("100/100")
    blissey = Pokemon(gen=9, species="blissey")
    blissey.set_hp("100/100")
    klefki = Pokemon(gen=9, species="klefki")
    klefki.set_hp("100/100")

    pikachu = Pokemon(gen=9, species="pikachu")
    pikachu.set_hp("100/100")

    battle = SimpleNamespace(
        turn=1,
        team={"scizor": scizor, "blissey": blissey, "klefki": klefki},
        opponent_team={"pikachu": pikachu},
    )

    # Trigger 0: Turn 1 without plan
    need0, rsn0 = sg._detect_replan_trigger_unlocked(battle)
    assert need0 is True and "đầu trận" in rsn0

    # Sync plan -> Turn 2 with nothing new -> False
    sg.set_tactical_context({"win_con": ["scizor"], "sack": ["klefki"], "has_team_plan": True})
    battle.turn = 2
    need_calm, _ = sg._detect_replan_trigger_unlocked(battle)
    assert need_calm is False

    # Trigger 2: Opponent reveals Fire-type counter to Scizor (Charizard)
    charizard = Pokemon(gen=9, species="charizard")
    charizard.set_hp("100/100")
    battle.opponent_team["charizard"] = charizard
    battle.turn = 3
    need_cnt, rsn_cnt = sg._detect_replan_trigger_unlocked(battle)
    assert need_cnt is True and "charizard" in rsn_cnt.lower()

    # Trigger 1: Win-Con drops below 20% HP
    scizor.set_hp("10/100")
    battle.turn = 4
    need_brk, rsn_brk = sg._detect_replan_trigger_unlocked(battle)
    assert need_brk is True and "scizor" in rsn_brk.lower()

    # Trigger 3: Endgame transition (turn >= 8 and <= 2 alive own Pokémon)
    klefki.set_hp("0 fnt")
    battle.turn = 8
    need_end, rsn_end = sg._detect_replan_trigger_unlocked(battle)
    assert need_end is True and "Endgame" in rsn_end
    print("[OK] test_showdown_replan_three_triggers")


def test_b2_lookahead_and_wincon_protection() -> None:
    # Active Weavile vs Garchomp: Ice Beam OHKOs Garchomp, but Heatran is revealed on opponent bench!
    weavile = Pokemon(gen=9, species="weavile")
    weavile.set_hp("100/100")
    icebeam = Move("icebeam", gen=9)
    lowkick = Move("lowkick", gen=9)
    eq_cov = Move("earthquake", gen=9)

    garchomp_opp = Pokemon(gen=9, species="garchomp")
    garchomp_opp.set_hp("100/100")
    heatran_opp = Pokemon(gen=9, species="heatran")
    heatran_opp.set_hp("100/100")

    # Own bench: Win-Con Scizor (weak x4 to Fire from Garchomp/Heatran? No, Charizard active threatens Scizor!)
    scizor_wc = Pokemon(gen=9, species="scizor")
    scizor_wc.set_hp("100/100")

    battle = SimpleNamespace(
        turn=5,
        active_pokemon=weavile,
        opponent_active_pokemon=garchomp_opp,
        team={"weavile": weavile, "scizor": scizor_wc},
        opponent_team={"garchomp": garchomp_opp, "heatran": heatran_opp},
        weather={},
        side_conditions={},
        opponent_side_conditions={},
    )
    lmap = _build_label_map(
        [
            SingleBattleOrder(icebeam),
            SingleBattleOrder(eq_cov),
            SingleBattleOrder(lowkick),
            SingleBattleOrder(scizor_wc),
        ]
    )
    rep = analyze_battle_tactics(battle, lmap, win_con=("scizor",))
    assert "DỰ BÁO 2 LƯỢT (B2):" in rep.summary_text
    assert "heatran" in rep.summary_text.lower()
    assert "earthquake" in rep.summary_text.lower()
    assert rep.should_think is True

    # Test win_con switch penalty when bench Win-Con faces >=35% incoming damage
    charizard_opp = Pokemon(gen=9, species="charizard")
    charizard_opp.set_hp("100/100")
    battle_fire = SimpleNamespace(
        turn=4,
        active_pokemon=weavile,
        opponent_active_pokemon=charizard_opp,
        team={"weavile": weavile, "scizor": scizor_wc},
        opponent_team={"charizard": charizard_opp},
        weather={},
        side_conditions={},
        opponent_side_conditions={},
    )
    rep_no_wc = analyze_battle_tactics(battle_fire, lmap, win_con=())
    rep_with_wc = analyze_battle_tactics(battle_fire, lmap, win_con=("scizor",))
    s_no = {s.label: s.score for s in rep_no_wc.scored_actions}["switch:scizor"]
    s_wc = {s.label: s.score for s in rep_with_wc.scored_actions}["switch:scizor"]
    assert s_wc < s_no
    assert "[GIỮ WIN-CON]" in rep_with_wc.summary_text
    print("[OK] test_b2_lookahead_and_wincon_protection")


def test_dummy_context_and_trace_replan_fields() -> None:
    dbg = DummyBattleGame()
    dbg.set_tactical_context({"win_con": ["garchomp"], "has_team_plan": True})

    with tempfile.TemporaryDirectory() as tmpdir:
        tp = os.path.join(tmpdir, "plan_trace.jsonl")
        logger = AgentTraceLogger(tp, mode="w")
        dec = AgentDecision(thought="Chốt kế hoạch!", action="move:earthquake", raw="{}")
        logger.log_turn(
            episode_id="battle-gen9randombattle-10",
            turn_idx=1,
            obs_text="SỔ TRINH SÁT ĐỊCH:\n- pikachu",
            legal_actions=["move:earthquake"],
            decision=dec,
            latency_ms=100.0,
            has_team_plan=True,
            needs_replan=True,
            replan_reason="Lập kế hoạch đội hình đầu trận",
        )
        logger.close()
        row = json.loads(open(tp, encoding="utf-8").read().strip())
        assert row["has_team_plan"] is True
        assert row["needs_replan"] is True
        assert "đầu trận" in row["replan_reason"]
    print("[OK] test_dummy_context_and_trace_replan_fields")


if __name__ == "__main__":
    test_team_plan_creation_locking_and_session_compaction()
    test_showdown_replan_three_triggers()
    test_b2_lookahead_and_wincon_protection()
    test_dummy_context_and_trace_replan_fields()
    print("ALL AGENT LOOP A+B2 TESTS PASSED!")
