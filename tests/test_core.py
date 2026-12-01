"""Core unit and integration tests for KB, JSON parser, GameAgent, DummyBattleGame, and Renderer."""

import os
import sys
import tempfile

# Ensure repo root is importable when running `python tests/test_core.py`
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.agent import GameAgent
from src.game import DummyBattleGame
from src.knowledge import SelfLearningKnowledgeBase
from src.llm import BaseLLMClient, LLMResult, MockLLMClient, parse_json_loose
from src.renderer import StreamRenderer


class _GarbageLLMClient(BaseLLMClient):
    model_id = "garbage-llm"

    def chat(self, messages, *, json_mode=True, enable_thinking=False, max_tokens=256, tier="fast"):
        return LLMResult(text="not json at all <<<>>>", model=self.model_id)


def test_knowledge_base() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "kb_test.db")
        kb = SelfLearningKnowledgeBase(db_path)
        try:
            assert kb.count() == 0
            inserted = kb.record_lesson(
                topic="battle",
                situation="Pikachu vs Charizard",
                content="Ưu tiên dùng Thunderbolt khi đối đầu hệ Nước hoặc Bay.",
                outcome="reflection",
                step=1,
            )
            assert inserted is True
            assert kb.count() == 1

            # Similar lesson in same topic should deduplicate and reinforce instead of adding a new row
            dup = kb.record_lesson(
                topic="battle",
                situation="Pikachu vs Gyarados",
                content="Ưu tiên dùng Thunderbolt khi gặp hệ Nước hoặc Bay.",
                outcome="reflection",
                step=2,
            )
            assert dup is False
            assert kb.count() == 1

            kb.add_fact("type_chart", "Hệ Điện đánh siêu hiệu quả lên hệ Nước và hệ Bay.")
            assert kb.count() == 2

            recalled = kb.retrieve("battle", "Charizard Thunderbolt", limit=4)
            assert len(recalled) >= 1
            assert any("Thunderbolt" in item for item in recalled)

            # Decay score below threshold deletes the rule
            row_id = kb._conn.execute("SELECT id FROM rules WHERE kind = 'lesson' LIMIT 1").fetchone()[0]
            kb.adjust_score(row_id, -10.0)
            assert kb.count() == 1
        finally:
            kb.close()
    print("[OK] test_knowledge_base")


def test_parse_json_loose() -> None:
    fenced = '```json\n{"thought": "Đánh mạnh!", "action": "move:Thunderbolt"}\n```'
    d1 = parse_json_loose(fenced)
    assert d1["action"] == "move:Thunderbolt"
    assert d1["thought"] == "Đánh mạnh!"

    think_prefixed = '<think>hmm maybe thunderbolt</think>{"thought": "Chắc chắn thắng", "action": "move:Protect"}'
    d2 = parse_json_loose(think_prefixed)
    assert d2["action"] == "move:Protect"

    truncated = '{"thought": "Thử chiêu nhanh", "action": "move:Quick Attack", "subgoal": "Hạ gục'
    d3 = parse_json_loose(truncated)
    assert d3["thought"] == "Thử chiêu nhanh"
    assert d3["action"] == "move:Quick Attack"
    print("[OK] test_parse_json_loose")


def test_agent_and_dummy_battle_loop() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        kb = SelfLearningKnowledgeBase(os.path.join(tmpdir, "loop.db"))
        try:
            agent = GameAgent(llm=MockLLMClient(), knowledge_base=kb)
            game = DummyBattleGame()
            resets = 0
            for _ in range(30):
                obs = game.observe()
                decision = agent.decide(obs.text, obs.legal_actions, image=obs.frame)
                assert decision.action in obs.legal_actions
                step_obs = game.step(decision.action)
                if step_obs.done:
                    res = game.result()
                    assert res is not None
                    won, summary = res
                    agent.learn_from_result(summary, won)
                    game.reset()
                    resets += 1
            assert agent.memory.step_count == 30
            assert resets >= 1
        finally:
            kb.close()
    print("[OK] test_agent_and_dummy_battle_loop")


def test_agent_fallback_on_garbage() -> None:
    agent = GameAgent(llm=_GarbageLLMClient(), knowledge_base=None)
    legal = ["move:Thunderbolt", "move:Protect"]
    decision = agent.decide("Pikachu HP 100 vs Dragonite HP 100", legal)
    assert decision.action == legal[0]
    print("[OK] test_agent_fallback_on_garbage")


def test_renderer_output_size() -> None:
    game = DummyBattleGame()
    renderer = StreamRenderer(1280, 720)
    renderer.set_thought("Đang kiểm tra khung hình 720p!")
    rgb_bytes = renderer.render(
        game_frame=game.get_frame(),
        notes="Mục tiêu: Giành chiến thắng",
        recent_actions=["move:Thunderbolt", "move:Protect"],
        status_label="PLAYING",
        step_count=5,
        kb_facts=2,
        scene="BATTLE",
        brain_label="MOCK-AI",
        session_turns=3,
    )
    assert isinstance(rgb_bytes, bytes)
    assert len(rgb_bytes) == 1280 * 720 * 3
    print("[OK] test_renderer_output_size")


if __name__ == "__main__":
    test_knowledge_base()
    test_parse_json_loose()
    test_agent_and_dummy_battle_loop()
    test_agent_fallback_on_garbage()
    test_renderer_output_size()
    print("ALL CORE TESTS PASSED!")
