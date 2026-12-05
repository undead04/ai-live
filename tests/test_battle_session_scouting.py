"""Unit tests for Spec 005: per-battle session, opponent scouting sheet, battle log diff, reflection & pending lessons."""

import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from poke_env.battle.pokemon import Pokemon
from poke_env.battle.status import Status

import src.battle_scouting as bs
from src.agent import AgentMemory, GameAgent
from src.battle_scouting import (
    diff_opponent_reveals,
    format_scouting_sheet,
    scout_line,
    snapshot_opponent_team,
)
from src.game import DummyBattleGame
from src.knowledge import BattleStatsStore
from src.llm import BaseLLMClient, LLMResult


class _ScriptedLLMClient(BaseLLMClient):
    """Returns predetermined raw text or JSON dicts on each chat() call."""

    def __init__(self, payloads: List[Any]) -> None:
        self.model_id = "scripted-test"
        self._payloads = list(payloads)
        self._idx = 0

    def chat(
        self,
        messages: List[Dict[str, Any]],
        *,
        json_mode: bool = True,
        enable_thinking: bool = False,
        max_tokens: int = 256,
        tier: str = "fast",
        output_schema: Optional[Dict[str, Any]] = None,
    ) -> LLMResult:
        item = self._payloads[min(self._idx, len(self._payloads) - 1)]
        self._idx += 1
        text = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
        return LLMResult(text=text, model=self.model_id)


def test_start_episode_and_memory_roundtrip() -> None:
    agent = GameAgent(
        llm=_ScriptedLLMClient(
            [{"thought": "Mở màn tốt.", "action": "move:a", "subgoal": "G1"}]
        )
    )
    agent.memory.grand_goal = "Win all"
    agent.decide("Obs", ["move:a", "move:b"])
    assert len(agent.memory.session_turns) == 1
    assert agent.memory.step_count == 1
    assert agent.memory.current_subgoal == "G1"

    agent.start_episode("battle-gen9-100")
    assert agent.memory.episode_id == "battle-gen9-100"
    assert agent.memory.session_turns == []
    assert agent.memory.session_summary == ""
    assert agent.memory.history == []
    assert agent.memory.current_subgoal == ""
    assert agent.memory.grand_goal == "Win all"
    assert agent.memory.step_count == 1

    restored = AgentMemory.from_dict(agent.memory.to_dict())
    assert restored.episode_id == "battle-gen9-100"
    assert restored.step_count == 1
    print("[OK] test_start_episode_and_memory_roundtrip")


def test_battle_stats_recording() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        store = BattleStatsStore(os.path.join(tmpdir, "stats.db"))
        try:
            agent = GameAgent(
                llm=_ScriptedLLMClient([{"thought": "Giữ chủ lực.", "action": "move:protect"}]),
                stats_store=store,
            )
            agent.decide("Turn 1", ["move:protect"])
            agent.learn_from_result("Thua sau 10 lượt", won=False)
            agent.decide("Turn 1", ["move:protect"])
            agent.learn_from_result("Thắng sau 8 lượt", won=True)
            st = store.get_battle_stats("battle")
            assert st["total"] == 2 and st["wins"] == 1 and st["losses"] == 1
        finally:
            store.close()
    print("[OK] test_battle_stats_recording")


def test_scouting_sheet_and_randbats() -> None:
    garchomp = Pokemon(gen=9, species="garchomp")
    garchomp.ability = "roughskin"
    garchomp.item = "choicescarf"
    garchomp._add_move("earthquake")

    pikachu = Pokemon(gen=9, species="pikachu")
    line = scout_line(garchomp, pikachu, is_active=True, randbats=True)
    assert "garchomp" in line
    assert "[TRÊN SÂN]" in line
    assert "choicescarf" in line
    assert "roughskin" in line
    assert "Chiêu đã lộ: earthquake" in line
    assert "Set khả dĩ:" in line
    assert "stealthrock" in line
    cand_part = line.split("Likely Randbats moves (chưa lộ):", 1)[1].split("|", 1)[0]
    assert "earthquake" not in cand_part
    assert len([move for move in cand_part.split(",") if move.strip()]) <= 5

    sheet = format_scouting_sheet({"garchomp": garchomp}, garchomp, pikachu, randbats=True)
    assert sheet.startswith("SỔ TRINH SÁT ĐỊCH:")
    print("[OK] test_scouting_sheet_and_randbats")


def test_diff_opponent_reveals() -> None:
    g1 = Pokemon(gen=9, species="garchomp")
    snap0 = snapshot_opponent_team({})
    snap1 = snapshot_opponent_team({"garchomp": g1})
    ev1 = diff_opponent_reveals(snap0, snap1)
    assert any("Phát hiện garchomp của địch" in e for e in ev1)

    g1.ability = "roughskin"
    g1.item = "airballoon"
    g1._add_move("earthquake")
    snap2 = snapshot_opponent_team({"garchomp": g1})
    ev2 = diff_opponent_reveals(snap1, snap2)
    assert any("lộ Ability roughskin" in e for e in ev2)
    assert any("lộ Item airballoon" in e for e in ev2)
    assert any("địch dùng earthquake" in e for e in ev2)

    g1.item = ""
    g1.status = Status.FNT
    snap3 = snapshot_opponent_team({"garchomp": g1})
    ev3 = diff_opponent_reveals(snap2, snap3)
    assert any("mất/dùng hết item airballoon" in e for e in ev3)
    assert any("bị hạ gục!" in e for e in ev3)
    print("[OK] test_diff_opponent_reveals")


def test_missing_randbats_json_graceful_fallback() -> None:
    orig_dir = bs._DATA_DIR
    try:
        bs._DATA_DIR = Path("__nonexistent_randbats_dir__")
        bs._load_randbats_sets.cache_clear()
        garchomp = Pokemon(gen=9, species="garchomp")
        line = scout_line(garchomp, None, is_active=False, randbats=True)
        assert "garchomp" in line
        assert "Set khả dĩ" not in line
    finally:
        bs._DATA_DIR = orig_dir
        bs._load_randbats_sets.cache_clear()
    print("[OK] test_missing_randbats_json_graceful_fallback")


def test_dummy_battle_game_session_hooks() -> None:
    game = DummyBattleGame()
    obs = game.observe()
    tag = (obs.info or {}).get("battle_tag", "")
    assert isinstance(tag, str) and tag.startswith("dummy-")
    assert isinstance(game.battle_log(), str)
    print("[OK] test_dummy_battle_game_session_hooks")


if __name__ == "__main__":
    test_start_episode_and_memory_roundtrip()
    test_battle_stats_recording()
    test_scouting_sheet_and_randbats()
    test_diff_opponent_reveals()
    test_missing_randbats_json_graceful_fallback()
    test_dummy_battle_game_session_hooks()
    print("ALL BATTLE SESSION & SCOUTING TESTS PASSED!")
