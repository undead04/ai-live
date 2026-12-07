"""Tests for compact battle prompt rendering and replayable debug payloads."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.prompt_renderer import BATTLE_SYSTEM_PROMPT, MESSAGE_OVERHEAD_TOKENS, PROMPT_TOKEN_BUDGET, render_prompt
from src.agent import GameAgent
from src.llm import BaseLLMClient, LLMResult
from src.trace import AgentTraceLogger
import json
import tempfile


def _observation(log: str = "T10: cuối trận", extra_bench: str = "") -> str:
    return "\n".join(
        [
            "Định dạng: gen9randombattle | Lượt 10 | Đối thủ: Opp",
            "TA: garchomp (DRAGON/GROUND) HP 75% | Trạng thái: -",
            "  Stats Atk 200/Def 150/SpA 120/SpD 130/Spe 170",
            "ĐỊCH: rotomwash (ELECTRIC/WATER) HP 40% | Trạng thái: BRN | Chiêu đã lộ: hydro-pump",
            "  Base Atk 50/Def 100/SpA 105/SpD 107/Spe 86",
            "Speed địch ước tính: 90-400 UNCERTAIN (item ẩn; có thể Scarf)",
            "PHÂN TÍCH CHIẾN THUẬT: Ta có lợi thế matchup.",
            "- TOP GỢI Ý:",
            "  1. move:earthquake -> OHKO chắc chắn",
            "PHÂN TÍCH VAI TRÒ ĐỘI TA (LẬP PLAN):",
            "- garchomp 75% [Sweeper/Setup | Tera:GROUND]",
            "Chiêu khả dụng:",
            "- move:earthquake | GROUND | BP 100 | Ưu tiên +0",
            "- move:earthquake [TERA] | GROUND | BP 100 | TERA",
            "Dự bị đội ta (còn 2/3 sống): scizor 80% (BUG/STEEL) [đánh tốt nhất: bulletpunch] | corviknight 55% (FLYING/STEEL) | Đã ngất: klefki",
            "SỔ TRINH SÁT ĐỊCH: (địch còn 2/6 sống, 3 chưa lộ)",
            "- rotomwash (ELECTRIC/WATER) [TRÊN SÂN] HP 40% | Chiêu đã lộ: hydro-pump",
            "- garchomp (DRAGON/GROUND) HP 20% | Chiêu đã lộ: earthquake",
            "Thời tiết: rain (~2 lượt) | Bẫy ta: STEALTH_ROCK x1",
            f"Diễn biến trận (mới nhất cuối): {log}",
            "Kỹ năng đặc biệt khả dụng: Terastallize GROUND",
            extra_bench,
        ]
    )


def test_prompt_has_ordered_nonduplicated_sections_and_stable_action_ids() -> None:
    legal = [
        "move:earthquake",
        "move:earthquake+tera",
        "switch:scizor",
        "switch:corviknight",
    ]
    rendered = render_prompt(
        _observation(),
        legal,
        system_prompt="Static system prompt",
        game_goal="Thắng trận",
        team_plan={"win_con": ["garchomp"], "strategy": "Giữ máu chủ lực"},
        session_summary="Đã thắng matchup trước",
        recent_actions=["move:earthquake", "switch:scizor"],
        debug_payload={
            "turn": 10,
            "battle_tag": "battle-1",
            "action_candidates": [
                {
                    "label": "move:earthquake",
                    "score": -100,
                    "summary": "move:earthquake: MIỄN NHIỄM do Levitate",
                    "is_noop": True,
                },
                {
                    "label": "switch:scizor",
                    "score": 40,
                    "summary": "switch:scizor -> chịu 20%",
                    "entry_hazard_dmg_pct": 12.5,
                    "faints_on_switch": False,
                },
            ],
        },
    )
    text = rendered.user_prompt
    headings = [
        "# STATE",
        "# CURRENT PLAN",
        "# ACTIVE MATCHUP",
        "# ACTIONS",
        "# OPPONENT SCOUTED BENCH",
        "# RECENT LOG",
    ]
    offsets = [text.index(heading) for heading in headings]
    assert offsets == sorted(offsets)
    assert rendered.action_id_map == {
        "m1": "move:earthquake",
        "m1_tera": "move:earthquake+tera",
        "s1": "switch:scizor",
        "s2": "switch:corviknight",
    }
    assert "rotomwash (ELECTRIC/WATER) [TRÊN SÂN]" not in text
    assert text.count("garchomp (DRAGON/GROUND) HP 20%") == 1
    assert "m1 | move:earthquake" in text
    earthquake_row = next(line for line in text.splitlines() if "m1 | move:earthquake" in line)
    assert "[HEUR #" in earthquake_row and "MIỄN NHIỄM" in earthquake_row
    assert "m1_tera | move:earthquake+tera" in text
    assert "- garchomp 75% [Sweeper/Setup | Tera:GROUND]" in text
    assert "Đội ta đã ngất: klefki" in text
    switch_row = next(line for line in text.splitlines() if "s1 | switch:scizor" in line)
    assert "Entry hazard -12% HP" in switch_row
    assert "action_id" in text.lower()
    assert rendered.debug_payload["observation_text"] == _observation()
    assert rendered.debug_payload["action_id_map"] == rendered.action_id_map
    assert rendered.debug_payload["prompt_messages"][1]["content"] == rendered.user_prompt
    assert rendered.debug_payload["prompt_messages"][0]["content"] == "Static system prompt"
    assert rendered.estimated_prompt_tokens <= PROMPT_TOKEN_BUDGET
    assert rendered.estimated_prompt_tokens == (
        rendered.system_prompt_tokens
        + rendered.user_prompt_tokens
        + MESSAGE_OVERHEAD_TOKENS
    )
    print("[OK] test_prompt_has_ordered_nonduplicated_sections_and_stable_action_ids")


def test_prompt_budget_trims_optional_sections_but_preserves_actions() -> None:
    legal = [f"move:move{i}" for i in range(1, 13)] + ["switch:reserve"]
    huge_log = "; ".join(f"T{i}: opponent used a move and battle state changed" for i in range(1, 90))
    huge_bench = "\n".join(
        f"- bench{i} (WATER/STEEL) HP 100% | moves: " + ("long-description " * 20)
        for i in range(20)
    )
    rendered = render_prompt(
        _observation(log=huge_log, extra_bench=huge_bench),
        legal,
        system_prompt="Static system prompt " * 80,
    )
    assert rendered.estimated_prompt_tokens <= PROMPT_TOKEN_BUDGET
    for action_id, action in rendered.action_id_map.items():
        assert action_id in rendered.user_prompt
        assert action in rendered.user_prompt
    assert "# ACTIONS" in rendered.user_prompt
    assert "# STATE" in rendered.user_prompt
    assert len(rendered.debug_payload["observation_text"]) > len(rendered.user_prompt)
    print("[OK] test_prompt_budget_trims_optional_sections_but_preserves_actions")


def test_prompt_budget_drops_action_details_before_dropping_legal_actions() -> None:
    legal = [f"move:move{i}" for i in range(1, 9)] + [
        f"switch:reserve{i}" for i in range(1, 6)
    ]
    candidates = [
        {
            "label": action,
            "score": rank,
            "summary": f"{action}: " + ("tactical evaluation and damage tradeoff " * 12),
        }
        for rank, action in enumerate(legal)
    ]
    rendered = render_prompt(
        "Battle state",
        legal,
        system_prompt=BATTLE_SYSTEM_PROMPT,
        debug_payload={"action_candidates": candidates},
        max_tokens=1400,
    )

    assert rendered.estimated_prompt_tokens <= 1400
    for action_id, action in rendered.action_id_map.items():
        assert f"- {action_id} | {action}" in rendered.user_prompt
    assert "tactical evaluation and damage tradeoff" not in rendered.user_prompt
    print("[OK] test_prompt_budget_drops_action_details_before_dropping_legal_actions")


def test_prompt_budget_fails_explicitly_when_legal_action_cannot_fit() -> None:
    try:
        render_prompt(
            "Battle state",
            ["move:" + ("x" * 5_000)],
            max_tokens=50,
        )
    except ValueError as exc:
        assert "exceeds the 50-token budget" in str(exc)
    else:
        raise AssertionError("Oversized required action unexpectedly passed the prompt budget.")
    print("[OK] test_prompt_budget_fails_explicitly_when_legal_action_cannot_fit")


def test_agent_resolves_action_id_and_trace_records_vllm_usage_and_debug() -> None:
    class _ActionIdLLM(BaseLLMClient):
        model_id = "vllm-test"

        def chat(self, messages, **kwargs):
            user_text = messages[-1]["content"]
            assert "m2 | move:icebeam" in user_text
            return LLMResult(
                text=json.dumps(
                    {"action_id": "m2", "reason": "Ice Beam gây sát thương siêu hiệu quả."},
                    ensure_ascii=False,
                ),
                model=self.model_id,
                usage={"prompt_tokens": 987, "completion_tokens": 45},
            )

    debug = {"battle_tag": "battle-test", "turn": 7}
    agent = GameAgent(llm=_ActionIdLLM())
    decision = agent.decide(
        _observation(),
        ["move:earthquake", "move:icebeam"],
        debug_payload=debug,
    )
    assert decision.action == "move:icebeam"
    assert decision.prompt_tokens == 987
    assert decision.llm_input_debug["battle_tag"] == "battle-test"
    assert decision.llm_input_debug["output_schema"]["properties"]["action_id"]["enum"] == [
        "m1",
        "m2",
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        trace_path = os.path.join(tmpdir, "trace.jsonl")
        logger = AgentTraceLogger(trace_path, mode="w")
        logger.log_turn(
            episode_id="battle-test",
            turn_idx=7,
            obs_text=_observation(),
            legal_actions=["move:earthquake", "move:icebeam"],
            decision=decision,
            latency_ms=20,
        )
        logger.close()
        row = __import__("json").loads(open(trace_path, encoding="utf-8").read())
    assert row["prompt_tokens"] == 987
    assert row["llm_input_debug"]["battle_tag"] == "battle-test"
    assert "output_schema" in row["llm_input_debug"]
    print("[OK] test_agent_resolves_action_id_and_trace_records_vllm_usage_and_debug")


if __name__ == "__main__":
    test_prompt_has_ordered_nonduplicated_sections_and_stable_action_ids()
    test_prompt_budget_trims_optional_sections_but_preserves_actions()
    test_prompt_budget_drops_action_details_before_dropping_legal_actions()
    test_prompt_budget_fails_explicitly_when_legal_action_cannot_fit()
    test_agent_resolves_action_id_and_trace_records_vllm_usage_and_debug()
