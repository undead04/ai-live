"""Measure actual vLLM prompt-token usage for representative battle prompts."""

import argparse
import json
import math
import os
import sys
from typing import Any, Dict, List, Sequence, Tuple

import requests

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from src.agent import build_decision_output_schema  # noqa: E402
from src.llm import BaseLLMClient, VLLMOpenAIClient  # noqa: E402
from src.prompt_renderer import PROMPT_TOKEN_BUDGET, RenderedPrompt, render_prompt  # noqa: E402
from src.persona import BATTLE_SYSTEM_PROMPT  # noqa: E402


_BASE_OBSERVATION = "\n".join(
    (
        "Định dạng: gen9randombattle | Lượt 12 | Đối thủ: Opp",
        "TA: garchomp (DRAGON/GROUND) HP 72% | Trạng thái: - | Tera: GROUND",
        "  Stats Atk 200/Def 150/SpA 120/SpD 130/Spe 170",
        "ĐỊCH: rotomwash (ELECTRIC/WATER) HP 48% | Trạng thái: BRN | Chiêu đã lộ: hydro-pump",
        "Speed địch ước tính: 90-400 UNCERTAIN (item ẩn; có thể Scarf)",
        "PHÂN TÍCH CHIẾN THUẬT: Earthquake gây áp lực nhưng đối thủ có thể đổi.",
        "Chiêu khả dụng:",
        "- move:earthquake | GROUND | BP 100 | Ưu tiên +0",
        "- move:dragonclaw | DRAGON | BP 80 | Ưu tiên +0",
        "- move:rockslide | ROCK | BP 75 | Ưu tiên +0",
        "- move:protect | NORMAL | BP 0 | Ưu tiên +4",
        "Dự bị đội ta: scizor 80% (BUG/STEEL) | corviknight 55% (FLYING/STEEL)",
        "SỔ TRINH SÁT ĐỊCH: (địch còn 2/6 sống, 3 chưa lộ)",
        "- rotomwash (ELECTRIC/WATER) [TRÊN SÂN] HP 48% | Chiêu đã lộ: hydro-pump",
        "- garchomp (DRAGON/GROUND) HP 20% | Chiêu đã lộ: earthquake",
        "Thời tiết: rain (~2 lượt) | Sân: electricterrain (~2 lượt)",
        "Diễn biến trận (mới nhất cuối): T10: Garchomp vào sân; T11: Rotom-Wash dùng Hydro Pump; T12: Garchomp còn 72%",
        "Kỹ năng đặc biệt khả dụng: Terastallize GROUND",
    )
)

_BASE_ACTIONS = [
    "move:earthquake",
    "move:earthquake+tera",
    "move:dragonclaw",
    "move:dragonclaw+tera",
    "move:rockslide",
    "move:rockslide+tera",
    "move:protect",
    "move:protect+tera",
    "switch:scizor",
    "switch:corviknight",
    "switch:azumarill",
    "switch:klefki",
    "switch:rotomwash",
]


def _render_cases(target_tokens: int) -> List[Tuple[str, RenderedPrompt]]:
    typical = render_prompt(
        _BASE_OBSERVATION,
        _BASE_ACTIONS[:9],
        system_prompt=BATTLE_SYSTEM_PROMPT,
        game_goal="Thắng trận bằng cách giữ chủ lực và tận dụng matchup.",
        team_plan={
            "win_con": ["garchomp"],
            "pivot_support": ["scizor"],
            "sack": ["klefki"],
            "strategy": "Giữ Garchomp khỏe, dùng Scizor để pivot khi cần.",
        },
        debug_payload={
            "action_candidates": [
                {
                    "label": "move:earthquake",
                    "score": 92,
                    "summary": "move:earthquake: STAB, sát thương cao",
                },
                {
                    "label": "switch:scizor",
                    "score": 54,
                    "summary": "switch:scizor -> vào sân an toàn",
                },
            ]
        },
        max_tokens=target_tokens,
    )

    scout_end = "- garchomp (DRAGON/GROUND) HP 20% | Chiêu đã lộ: earthquake"
    pressure_scout = "\n".join(
        (
            "- gholdengo (STEEL/GHOST) HP 61% | Chiêu đã lộ: make-it-rain",
            "- dragonite (DRAGON/FLYING) HP 34% | Chiêu đã lộ: extreme-speed",
            "- great tusk (GROUND/FIGHTING) HP 76% | Chiêu đã lộ: rapid-spin",
            "- iron valiant (FAIRY/FIGHTING) HP 42% | Chiêu đã lộ: moonblast",
            "- kingambit (DARK/STEEL) HP 100% | Chưa lộ chiêu",
        )
    )
    if scout_end not in _BASE_OBSERVATION:
        raise RuntimeError("Benchmark fixture is missing the expected scout section.")
    pressure_observation = _BASE_OBSERVATION.replace(
        scout_end,
        scout_end + "\n" + pressure_scout,
        1,
    )
    pressure_observation += "\nDiễn biến gần đây: " + "; ".join(
        f"T{i}: Hai bên đổi Pokémon, trao đổi sát thương và cập nhật trạng thái."
        for i in range(1, 13)
    )
    pressure = render_prompt(
        pressure_observation,
        _BASE_ACTIONS,
        system_prompt=BATTLE_SYSTEM_PROMPT,
        game_goal="Thắng trận bằng cách giữ chủ lực và tận dụng matchup.",
        team_plan={
            "win_con": ["garchomp", "scizor"],
            "pivot_support": ["corviknight", "rotomwash"],
            "sack": ["klefki"],
            "strategy": (
                "Giữ Garchomp khỏe để xử lý các mục tiêu còn lại; dùng pivot an toàn, "
                "tránh lãng phí Tera và chỉ đổi khi không chịu sát thương bẫy chí mạng."
            ),
        },
        session_summary="Đã đổi qua lại nhiều lần; đối thủ còn các threat chưa bị lộ đầy đủ.",
        recent_actions=[
            "move:earthquake",
            "switch:scizor",
            "move:bulletpunch",
            "switch:garchomp",
            "move:protect",
            "move:earthquake",
            "switch:corviknight",
            "move:roost",
        ],
        needs_replan=True,
        replan_reason="Đối thủ vừa lộ counter cứng mới",
        debug_payload={
            "action_candidates": [
                {
                    "label": "switch:scizor",
                    "score": 78,
                    "summary": "switch:scizor -> chịu sát thương vừa phải",
                    "entry_hazard_dmg_pct": 12.5,
                    "faints_on_switch": False,
                },
                {
                    "label": "switch:klefki",
                    "score": 15,
                    "summary": "switch:klefki -> chết bởi Stealth Rock",
                    "entry_hazard_dmg_pct": 100,
                    "faints_on_switch": True,
                },
            ]
        },
        max_tokens=target_tokens,
    )
    return [("typical", typical), ("context_pressure", pressure)]


def run_benchmark(
    client: BaseLLMClient,
    *,
    repetitions: int = 1,
    target_tokens: int = PROMPT_TOKEN_BUDGET,
) -> Dict[str, Any]:
    """Call vLLM and summarize backend-reported input usage for each sample."""
    if repetitions < 1:
        raise ValueError("repetitions must be at least 1.")
    if target_tokens < 1:
        raise ValueError("target_tokens must be at least 1.")

    cases = _render_cases(target_tokens)
    measurements: List[Dict[str, Any]] = []
    for case_name, rendered in cases:
        output_schema = build_decision_output_schema(
            list(rendered.action_id_map),
            require_updated_plan=case_name == "context_pressure",
        )
        for repetition in range(1, repetitions + 1):
            result = client.chat(
                rendered.debug_payload["prompt_messages"],
                json_mode=True,
                enable_thinking=False,
                max_tokens=450,
                tier="fast",
                output_schema=output_schema,
            )
            raw_prompt_tokens = (result.usage or {}).get("prompt_tokens")
            try:
                actual_prompt_tokens = int(raw_prompt_tokens)
            except (TypeError, ValueError) as exc:
                raise RuntimeError(
                    "vLLM response did not include a numeric usage.prompt_tokens value."
                ) from exc
            if actual_prompt_tokens < 1:
                raise RuntimeError(
                    f"vLLM returned invalid usage.prompt_tokens={actual_prompt_tokens}."
                )
            measurements.append(
                {
                    "case": case_name,
                    "repetition": repetition,
                    "model": result.model or getattr(client, "model_id", ""),
                    "estimated_prompt_tokens": rendered.estimated_prompt_tokens,
                    "actual_prompt_tokens": actual_prompt_tokens,
                    "actual_minus_estimate": (
                        actual_prompt_tokens - rendered.estimated_prompt_tokens
                    ),
                    "within_budget": actual_prompt_tokens <= target_tokens,
                }
            )

    actual_values = sorted(
        int(item["actual_prompt_tokens"]) for item in measurements
    )
    p95_index = max(0, math.ceil(len(actual_values) * 0.95) - 1)
    return {
        "target_prompt_tokens": target_tokens,
        "sample_count": len(measurements),
        "mean_actual_prompt_tokens": round(sum(actual_values) / len(actual_values), 2),
        "p95_actual_prompt_tokens": actual_values[p95_index],
        "max_actual_prompt_tokens": actual_values[-1],
        "within_budget": all(item["within_budget"] for item in measurements),
        "measurements": measurements,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark actual vLLM prompt-token usage for battle prompts."
    )
    parser.add_argument(
        "--vllm-url",
        default=os.getenv("VLLM_API_URL", ""),
        help="OpenAI-compatible vLLM base URL (defaults to VLLM_API_URL).",
    )
    parser.add_argument(
        "--repetitions",
        type=int,
        default=1,
        help="Requests per representative prompt (default: 1).",
    )
    parser.add_argument(
        "--max-prompt-tokens",
        type=int,
        default=PROMPT_TOKEN_BUDGET,
        help=f"Maximum actual backend prompt tokens (default: {PROMPT_TOKEN_BUDGET}).",
    )
    args = parser.parse_args(argv)
    if not args.vllm_url.strip():
        parser.error("Provide --vllm-url or set VLLM_API_URL.")
    if args.repetitions < 1:
        parser.error("--repetitions must be at least 1.")
    if args.max_prompt_tokens < 1:
        parser.error("--max-prompt-tokens must be at least 1.")

    client = VLLMOpenAIClient(
        base_url=args.vllm_url,
        model_id=os.getenv("AI_MODEL_ID", "Qwen/Qwen3.5-4B"),
    )
    try:
        report = run_benchmark(
            client,
            repetitions=args.repetitions,
            target_tokens=args.max_prompt_tokens,
        )
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        print(f"[ERROR] Prompt-token benchmark failed: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["within_budget"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
