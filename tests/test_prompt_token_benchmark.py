"""Tests for measuring backend-reported prompt-token usage."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.llm import BaseLLMClient, LLMResult
from scripts.benchmark_prompt_tokens import run_benchmark


class _UsageLLM(BaseLLMClient):
    model_id = "benchmark-test"

    def __init__(self, prompt_tokens):
        self.prompt_tokens = iter(prompt_tokens)
        self.calls = []

    def chat(self, messages, *, output_schema=None, **kwargs):
        assert output_schema is not None
        assert output_schema["properties"]["action_id"]["enum"]
        self.calls.append((messages, output_schema, kwargs))
        return LLMResult(
            text="{}",
            model=self.model_id,
            usage={"prompt_tokens": next(self.prompt_tokens)},
        )


def test_benchmark_reports_actual_usage_and_budget_result() -> None:
    client = _UsageLLM([1200, 1420])
    report = run_benchmark(client, repetitions=1, target_tokens=1400)

    assert len(client.calls) == 2
    assert report["sample_count"] == 2
    assert report["mean_actual_prompt_tokens"] == 1310
    assert report["p95_actual_prompt_tokens"] == 1420
    assert report["max_actual_prompt_tokens"] == 1420
    assert report["within_budget"] is False
    assert report["measurements"][0]["case"] == "typical"
    assert report["measurements"][1]["case"] == "context_pressure"
    assert report["measurements"][0]["actual_prompt_tokens"] == 1200
    assert report["measurements"][0]["estimated_prompt_tokens"] <= 1400
    assert client.calls[1][1]["required"][-1] == "updated_plan"
    print("[OK] test_benchmark_reports_actual_usage_and_budget_result")


def test_benchmark_rejects_missing_backend_usage() -> None:
    class _MissingUsageLLM(BaseLLMClient):
        def chat(self, messages, **kwargs):
            return LLMResult(text="{}")

    try:
        run_benchmark(_MissingUsageLLM())
    except RuntimeError as exc:
        assert "usage.prompt_tokens" in str(exc)
    else:
        raise AssertionError("Missing backend usage was silently accepted.")
    print("[OK] test_benchmark_rejects_missing_backend_usage")


if __name__ == "__main__":
    test_benchmark_reports_actual_usage_and_budget_result()
    test_benchmark_rejects_missing_backend_usage()
