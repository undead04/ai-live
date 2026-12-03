"""Unit tests for KB anti-poisoning, type-chart claim filtering, episode gating, and credit assignment."""

import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.agent import GameAgent, _is_type_chart_claim
from src.knowledge import SelfLearningKnowledgeBase
from src.llm import BaseLLMClient, LLMResult


class _ScriptedLLMClient(BaseLLMClient):
    model_id = "scripted-llm"

    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.idx = 0

    def chat(self, messages, *, json_mode=True, enable_thinking=False, max_tokens=256, tier="fast"):
        item = self.payloads[min(self.idx, len(self.payloads) - 1)]
        self.idx += 1
        return LLMResult(text=json.dumps(item, ensure_ascii=False), model=self.model_id)


def test_duplicate_does_not_inflate_score() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        kb = SelfLearningKnowledgeBase(os.path.join(tmpdir, "dup.db"))
        try:
            inserted = kb.record_lesson(
                topic="battle",
                situation="Opening turn",
                content="Giữ Protect để đọc đòn Fake Out ở lượt đầu",
                outcome="reflection",
                step=1,
            )
            assert inserted is True
            for step in range(2, 7):
                dup = kb.record_lesson(
                    topic="battle",
                    situation="Opening turn",
                    content="Giữ Protect để đọc đòn Fake Out ở lượt đầu"
                    if step % 2 == 0
                    else "Giữ Protect để đọc đòn Fake Out trong lượt đầu",
                    outcome="reflection",
                    step=step,
                )
                assert dup is False

            assert kb.count() == 1
            score, uses = kb._conn.execute("SELECT score, uses FROM rules").fetchone()
            assert abs(score - 2.0) < 1e-6, f"Expected score=2.0, got {score}"
            assert uses == 6, f"Expected uses=6, got {uses}"
        finally:
            kb.close()
    print("[OK] test_duplicate_does_not_inflate_score")


def test_type_chart_claim_filter() -> None:
    poisoned = [
        "Ground type là vũ khí hủy diệt với Water type!",
        "Grass type là vũ khí hủy diệt với Flying type!",
        "Nước là vũ khí mạnh mẽ với Fairy type!",
        "Đòn Steel hiệu quả kép với Fairy type!",
        "Grass mạnh với Flying",
    ]
    for sentence in poisoned:
        assert _is_type_chart_claim(sentence) is True, f"Should block: {sentence}"

    valid = [
        "Giữ Protect để đọc đòn Fake Out ở lượt đầu",
        "Tận dụng Regenerator bằng cách rút về khi thấp máu",
        "Không dùng Ground lên Pokémon có Levitate",
    ]
    for sentence in valid:
        assert _is_type_chart_claim(sentence) is False, f"Should allow: {sentence}"
    print("[OK] test_type_chart_claim_filter")


def test_outcome_gated_learning_and_credit_assignment() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        kb = SelfLearningKnowledgeBase(os.path.join(tmpdir, "gate.db"))
        try:
            kb.add_fact("battle", "Luôn kiểm tra Ability trước khi chọn chiêu.")
            kb.record_lesson(
                topic="battle",
                situation="Low HP",
                content="Giữ Protect để đọc đòn Fake Out ở lượt đầu",
                outcome="reflection",
                step=1,
            )
            fact_id = kb._conn.execute("SELECT id FROM rules WHERE kind = 'fact'").fetchone()[0]
            seed_id = kb._conn.execute("SELECT id FROM rules WHERE kind = 'lesson'").fetchone()[0]

            # Battle 1: loses -> buffered tactical lesson discarded, retrieved seed penalized (-0.5), fact untouched
            llm_loss = _ScriptedLLMClient(
                [
                    {
                        "thought": "Thử chiến thuật mới.",
                        "action": "move:protect",
                        "subgoal": "Đọc đòn",
                        "lesson": "Ground type là vũ khí hủy diệt với Water type!",
                    },
                    {
                        "thought": "Rút về giữ máu.",
                        "action": "switch:garchomp",
                        "subgoal": "Giữ chủ lực",
                        "lesson": "Rút chủ lực về khi đối thủ có chiêu ưu tiên",
                    },
                ]
            )
            agent = GameAgent(llm=llm_loss, knowledge_base=kb)
            agent.decide("Fake Out Protect Low HP", ["move:protect", "switch:garchomp"])
            agent.decide("Low HP Fake Out", ["move:protect", "switch:garchomp"])
            agent.learn_from_result("Thua vs OppBot sau 10 lượt", won=False)

            assert kb.count() == 2, f"Lost battle must not persist buffered lessons (count={kb.count()})"
            seed_score = kb._conn.execute("SELECT score FROM rules WHERE id = ?", (seed_id,)).fetchone()[0]
            fact_score = kb._conn.execute("SELECT score FROM rules WHERE id = ?", (fact_id,)).fetchone()[0]
            assert abs(seed_score - 1.5) < 1e-6, f"Expected 1.5, got {seed_score}"
            assert abs(fact_score - 5.0) < 1e-6, f"Expected fact 5.0, got {fact_score}"
            stats1 = kb.get_battle_stats("battle")
            assert stats1["total"] == 1 and stats1["wins"] == 0 and stats1["losses"] == 1

            # Battle 2: wins -> valid buffered lesson committed, banned claim skipped, retrieved seed rewarded (+0.5)
            agent.llm = _ScriptedLLMClient(
                [
                    {
                        "thought": "Đọc bài tốt!",
                        "action": "move:protect",
                        "subgoal": "Giữ nhịp",
                        "lesson": "Tận dụng Regenerator bằng cách rút về khi thấp máu",
                    },
                    {
                        "thought": "Dứt điểm!",
                        "action": "move:thunderbolt",
                        "subgoal": "Hạ gục",
                        "lesson": "Water type là vũ khí hủy diệt với Fire type!",
                    },
                ]
            )
            agent.decide("Fake Out Protect Low HP", ["move:protect", "move:thunderbolt"])
            agent.decide("Fake Out Protect", ["move:protect", "move:thunderbolt"])
            agent.learn_from_result("Thắng vs OppBot sau 8 lượt", won=True)

            assert kb.count() == 3, f"Expected 1 fact + 2 lessons, got {kb.count()}"
            contents = [r[0] for r in kb._conn.execute("SELECT content FROM rules").fetchall()]
            assert "Tận dụng Regenerator bằng cách rút về khi thấp máu" in contents
            assert all("hủy diệt" not in c for c in contents)
            assert all(not c.startswith("Thắng trận:") and not c.startswith("Thua trận:") for c in contents)

            seed_score_after = kb._conn.execute("SELECT score FROM rules WHERE id = ?", (seed_id,)).fetchone()[0]
            assert abs(seed_score_after - 2.0) < 1e-6
            stats2 = kb.get_battle_stats("battle")
            assert stats2["total"] == 2 and stats2["wins"] == 1 and stats2["losses"] == 1
        finally:
            kb.close()
    print("[OK] test_outcome_gated_learning_and_credit_assignment")


def test_clear_lessons_keeps_facts() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        kb = SelfLearningKnowledgeBase(os.path.join(tmpdir, "clear.db"))
        try:
            kb.add_fact("battle", "Fact tĩnh không được xoá.")
            kb.record_lesson("battle", "s1", "Giữ Protect để đọc Fake Out ở lượt đầu.", step=1)
            kb.record_lesson("battle", "s2", "Rút chủ lực có Regenerator về khi còn ít máu.", step=2)
            assert kb.count() == 3
            removed = kb.clear_lessons()
            assert removed == 2
            assert kb.count() == 1
        finally:
            kb.close()
    print("[OK] test_clear_lessons_keeps_facts")


if __name__ == "__main__":
    test_duplicate_does_not_inflate_score()
    test_type_chart_claim_filter()
    test_outcome_gated_learning_and_credit_assignment()
    test_clear_lessons_keeps_facts()
    print("ALL KB ANTI-POISONING TESTS PASSED!")
