"""End-to-end test for ShowdownGame against a local Pokémon Showdown server."""

import os
import random
import socket
import sys
import tempfile
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.agent import GameAgent
from src.knowledge import BattleStatsStore
from src.llm import MockLLMClient
from src.showdown_game import ShowdownGame


def _server_running(host: str = "localhost", port: int = 8000) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1.0):
            return True
    except OSError:
        return False


def test_showdown_full_battle() -> None:
    if not _server_running("localhost", 8000):
        print("[SKIP] Showdown server not running on localhost:8000")
        return

    with tempfile.TemporaryDirectory() as tmpdir:
        kb = BattleStatsStore(os.path.join(tmpdir, "showdown_e2e.db"))
        game = ShowdownGame(opponent="random", username=f"AriaE2E{random.randint(100, 999)}")
        agent = GameAgent(llm=MockLLMClient(), stats_store=kb)
        finished = 0
        checked_obs_text = False
        checked_frame = False
        deadline = time.monotonic() + 240.0

        try:
            while time.monotonic() < deadline:
                obs = game.observe()
                if obs.done:
                    res = game.result()
                    assert res is not None
                    won, summary = res
                    agent.learn_from_result(summary, won)
                    game.reset()
                    finished += 1
                    print(f"[Battle] {summary}")
                    break

                if not obs.legal_actions:
                    time.sleep(0.2)
                    continue

                if not checked_obs_text:
                    assert ("Chiêu khả dụng" in obs.text) or ("Dự bị" in obs.text), obs.text
                    checked_obs_text = True

                if not checked_frame:
                    frame = game.get_frame()
                    assert frame.size == (640, 480)
                    checked_frame = True

                decision = agent.decide(obs.text, obs.legal_actions, image=obs.frame)
                assert decision.action in obs.legal_actions

                step_obs = game.step(decision.action)
                if step_obs.done:
                    res = game.result()
                    assert res is not None
                    won, summary = res
                    agent.learn_from_result(summary, won)
                    game.reset()
                    finished += 1
                    print(f"[Battle] {summary}")
                    break

            assert finished >= 1, "Expected at least 1 finished battle within 240s"
            assert checked_obs_text, "Expected formatted battle observation text"
            assert checked_frame, "Expected rendered 640x480 battle frame"
        finally:
            game.close()
            kb.close()

    print("[OK] test_showdown_full_battle")


if __name__ == "__main__":
    test_showdown_full_battle()
