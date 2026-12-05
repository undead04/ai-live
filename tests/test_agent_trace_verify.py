"""Unit tests for Spec 006: AgentTraceLogger, decision observability flags, and verify_agent DoD gates."""

import json
import os
import sys
import tempfile
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from scripts.verify_agent import verify_run
from src.agent import AgentDecision, GameAgent
from src.knowledge import BattleStatsStore
from src.llm import BaseLLMClient, LLMResult
from src.trace import AgentTraceLogger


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


def test_agent_decision_fallback_and_retrieved_rules() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        kb = BattleStatsStore(os.path.join(tmpdir, "obs.db"))
        try:
            agent = GameAgent(
                llm=_ScriptedLLMClient(
                    [
                        {"thought": "Đọc bài!", "action": "move:protect", "subgoal": "Giữ nhịp"},
                        {"thought": "Đoán bừa", "action": "move:nonexistent"},
                        "broken json {{{",
                    ]
                ),
                stats_store=kb,
            )

            d1 = agent.decide("Fake Out Protect", ["move:protect", "switch:garchomp"])
            assert d1.used_fallback is False
            assert d1.action == "move:protect"

            d2 = agent.decide("Turn 2", ["move:protect", "switch:garchomp"])
            assert d2.used_fallback is True
            assert d2.action == "move:protect"

            d3 = agent.decide("Turn 3", ["move:protect", "switch:garchomp"])
            assert d3.used_fallback is True
            assert d3.action == "move:protect"

            agent.learn_from_result("Thắng trận 1", won=True)
            assert kb.count() == 1
        finally:
            kb.close()
    print("[OK] test_agent_decision_fallback_and_retrieved_rules")


def test_trace_logger_jsonl_and_noop() -> None:
    noop = AgentTraceLogger(None)
    assert noop.enabled is False
    noop.log_session_start("ep0", "dummy")
    noop.close()

    with tempfile.TemporaryDirectory() as tmpdir:
        trace_path = os.path.join(tmpdir, "sub", "trace.jsonl")
        logger = AgentTraceLogger(trace_path, mode="w")
        assert logger.enabled is True

        dec = AgentDecision(
            thought="Đánh mạnh!",
            action="move:thunderbolt",
            used_fallback=False,
            raw='{"action":"move:thunderbolt"}',
        )
        logger.log_session_start("battle-gen9randombattle-1", "showdown", opponent="random", battle_idx=1)
        logger.log_turn(
            episode_id="battle-gen9randombattle-1",
            turn_idx=1,
            obs_text="SỔ TRINH SÁT ĐỊCH:\n- pikachu",
            legal_actions=["move:thunderbolt", "switch:garchomp"],
            decision=dec,
            latency_ms=123.45,
            battle_idx=1,
        )
        logger.log_battle_end(
            episode_id="battle-gen9randombattle-1",
            won=True,
            summary="Thắng sau 10 lượt",
            turns=1,
            fallbacks=0,
            has_scouting=True,
            battle_log="T1: Thắng!",
            duration_sec=2.5,
            battle_idx=1,
        )
        logger.close()

        rows = [json.loads(ln) for ln in open(trace_path, encoding="utf-8")]
        assert len(rows) == 3
        assert rows[0]["event"] == "session_start"
        assert rows[1]["event"] == "turn"
        assert rows[1]["used_fallback"] is False
        assert rows[1]["has_scouting"] is True
        assert rows[2]["event"] == "battle_end"
        assert "T1: Thắng!" in rows[2]["battle_log_tail"]
    print("[OK] test_trace_logger_jsonl_and_noop")


def _write_jsonl(path: str, items: List[Dict[str, Any]]) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        for item in items:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")


def test_verify_agent_pass_and_fail_gates() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        # 1. Clean Showdown trace -> PASSED (including forced switch after faint!)
        clean_trace = os.path.join(tmpdir, "clean.jsonl")
        _write_jsonl(
            clean_trace,
            [
                {"event": "session_start", "episode_id": "battle-gen9randombattle-1", "game": "showdown"},
                {
                    "event": "turn",
                    "episode_id": "battle-gen9randombattle-1",
                    "turn_idx": 1,
                    "legal_actions": ["move:protect", "switch:garchomp"],
                    "action": "switch:garchomp",
                    "used_fallback": False,
                    "latency_ms": 120.0,
                },
                {
                    "event": "turn",
                    "episode_id": "battle-gen9randombattle-1",
                    "turn_idx": 2,
                    "legal_actions": ["switch:pikachu"],  # forced switch (no move: option)
                    "action": "switch:pikachu",
                    "used_fallback": False,
                    "latency_ms": 150.0,
                },
                {
                    "event": "battle_end",
                    "episode_id": "battle-gen9randombattle-1",
                    "won": True,
                    "turns": 2,
                    "fallbacks": 0,
                    "has_scouting": True,
                    "log_lines": 5,
                },
            ],
        )
        ok_report = verify_run(trace_path=clean_trace, min_battles=1)
        assert ok_report["passed"] is True, ok_report

        # 2. High fallback rate + voluntary switch loop + missing scouting -> FAILED
        bad_trace = os.path.join(tmpdir, "bad.jsonl")
        _write_jsonl(
            bad_trace,
            [
                {"event": "session_start", "episode_id": "battle-gen9randombattle-2", "game": "showdown"},
                {
                    "event": "turn",
                    "episode_id": "battle-gen9randombattle-2",
                    "turn_idx": 1,
                    "legal_actions": ["move:tackle", "switch:garchomp"],
                    "action": "switch:garchomp",
                    "used_fallback": True,
                    "latency_ms": 100.0,
                },
                {
                    "event": "turn",
                    "episode_id": "battle-gen9randombattle-2",
                    "turn_idx": 2,
                    "legal_actions": ["move:earthquake", "switch:pikachu"],
                    "action": "switch:pikachu",  # voluntary consecutive switch!
                    "used_fallback": False,
                    "latency_ms": 100.0,
                },
                {
                    "event": "battle_end",
                    "episode_id": "battle-gen9randombattle-2",
                    "won": False,
                    "turns": 2,
                    "fallbacks": 1,
                    "has_scouting": False,
                    "log_lines": 2,
                },
            ],
        )
        bad_report = verify_run(trace_path=bad_trace, min_battles=1)
        assert bad_report["passed"] is False
        failed_names = {g["name"] for g in bad_report["gates"] if not g["passed"]}
        assert "fallback_rate" in failed_names
        assert "switch_loop_rate" in failed_names
        assert "scouting_coverage" in failed_names
        assert len(bad_report["offending_turns"]) >= 2
    print("[OK] test_verify_agent_pass_and_fail_gates")


def test_decision_validation_retry_and_smart_fallback() -> None:
    class _RetrySpyLLM(BaseLLMClient):
        model_id = "retry-spy"

        def __init__(self, payloads: List[Any]) -> None:
            self._payloads = list(payloads)
            self.calls: List[Dict[str, Any]] = []

        def chat(
            self, messages, *, json_mode=True, enable_thinking=False, max_tokens=256,
            tier="fast", output_schema=None
        ):
            idx = min(len(self.calls), len(self._payloads) - 1)
            self.calls.append({"enable_thinking": enable_thinking, "messages": messages})
            item = self._payloads[idx]
            txt = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
            return LLMResult(text=txt, model=self.model_id)

    # 1. Broken JSON / invalid action on attempt 0 -> valid on attempt 1 (retry_count == 1)
    llm1 = _RetrySpyLLM(
        [
            {"thought": "Thử đánh bừa", "action": "move:nonexistent"},
            {
                "thought": "Tung Thunderbolt dứt điểm ngay!",
                "action": "move:thunderbolt",
                "team_plan": {
                    "win_con": ["pikachu"],
                    "pivot_support": [],
                    "sack": [],
                    "strategy": "Giữ Pikachu để kết thúc trận.",
                },
            },
        ]
    )
    ag1 = GameAgent(llm=llm1)
    d1 = ag1.decide("Turn 1", ["move:protect", "move:thunderbolt"], fallback_action="move:thunderbolt")
    assert d1.retry_count == 1
    assert d1.used_fallback is False
    assert d1.action == "move:thunderbolt"
    assert len(d1.validation_errors) >= 1
    assert len(ag1.memory.session_turns) == 1

    # 2. CJK thought + missing team_plan on attempts 0..1 -> attempt 2 supplies team_plan
    llm2 = _RetrySpyLLM(
        [
            {"thought": "好的 tung đòn thôi!", "action": "move:thunderbolt"},
            {"thought": "Tung Thunderbolt ngay lượt này!", "action": "move:thunderbolt"},
            {
                "action": "move:thunderbolt",
                "thought": "Mở màn giữ chủ lực Garchomp cho cuối trận!",
                "team_plan": {"win_con": ["garchomp"], "pivot_support": ["corviknight"], "sack": [], "strategy": "Giữ Garchomp quét"},
            },
        ]
    )
    ag2 = GameAgent(llm=llm2)
    d2 = ag2.decide(
        "Turn 1",
        ["move:protect", "move:thunderbolt"],
        enable_thinking=True,
        needs_replan=True,
        fallback_action="move:thunderbolt",
    )
    assert d2.retry_count == 2
    assert d2.used_fallback is False
    assert d2.action == "move:thunderbolt"
    assert ag2.memory.team_plan["win_con"] == ["garchomp"]
    assert llm2.calls[0]["enable_thinking"] is False
    assert llm2.calls[1]["enable_thinking"] is False
    assert llm2.calls[2]["enable_thinking"] is False

    # 3. Pragmatic attempt #2: missing team_plan allowed if action + thought are valid
    llm3 = _RetrySpyLLM(
        [
            {"thought": "Thiếu plan", "action": "move:protect"},
            {"thought": "Vẫn thiếu plan", "action": "move:protect"},
            {"thought": "Đổi sang Garchomp ép nhịp ngay thôi!", "action": "switch:garchomp"},
        ]
    )
    ag3 = GameAgent(llm=llm3)
    d3 = ag3.decide(
        "Turn 1",
        ["move:protect", "switch:garchomp"],
        needs_replan=True,
        fallback_action="move:protect",
    )
    assert d3.retry_count == 2
    assert d3.used_fallback is False
    assert d3.action == "switch:garchomp"

    # 4. All 3 attempts fail -> fallback_action chosen (not legal_actions[0]) & 1 session_turn recorded
    llm4 = _RetrySpyLLM(["not json", "{bad", {"thought": "", "action": "move:invalid"}])
    ag4 = GameAgent(llm=llm4)
    d4 = ag4.decide(
        "Turn 1",
        ["move:protect", "switch:garchomp"],
        fallback_action="switch:garchomp",
    )
    assert len(llm4.calls) == 3
    assert d4.retry_count == 2
    assert d4.used_fallback is True
    assert d4.action == "switch:garchomp"
    assert len(d4.validation_errors) >= 3
    assert len(ag4.memory.session_turns) == 1

    # 5. Trace logger records retry_count and validation_errors
    with tempfile.TemporaryDirectory() as tmpdir:
        tp = os.path.join(tmpdir, "retry_trace.jsonl")
        logger = AgentTraceLogger(tp, mode="w")
        logger.log_turn(
            episode_id="ep-retry",
            turn_idx=1,
            obs_text="Test",
            legal_actions=["move:protect", "switch:garchomp"],
            decision=d4,
            latency_ms=88.0,
        )
        logger.close()
        row = json.loads(open(tp, encoding="utf-8").read().strip())
        assert row["retry_count"] == 2
        assert isinstance(row["validation_errors"], list) and len(row["validation_errors"]) >= 3
    print("[OK] test_decision_validation_retry_and_smart_fallback")


if __name__ == "__main__":
    test_agent_decision_fallback_and_retrieved_rules()
    test_trace_logger_jsonl_and_noop()
    test_verify_agent_pass_and_fail_gates()
    test_decision_validation_retry_and_smart_fallback()
    print("ALL AGENT TRACE & VERIFY TESTS PASSED!")
