# Quickstart: LLM-Only Battle Brain

## Prerequisites

- Python environment and project dependencies installed.
- A configured LLM backend for live decisions, or mock mode for offline validation.
- Local Showdown on port 8000 only for integration/E2E checks.

## Validate the Decision Path

1. Run `.venv\Scripts\python tests\test_core.py`.
2. Run `.venv\Scripts\python tests\test_tactical_engine.py`.
3. Run `.venv\Scripts\python tests\test_prompt_renderer.py`.
4. Run `.venv\Scripts\python tests\test_guided_output.py`.
5. Run `.venv\Scripts\python tests\test_prompt_token_benchmark.py` (offline aggregation checks with mocked usage).
6. Run `.venv\Scripts\python -m compileall -q src colab_ai_server.py tests scripts`.
6. Configure vLLM and start Showdown:
   ```powershell
   $env:VLLM_API_URL = "http://127.0.0.1:8001/v1"
   .venv\Scripts\python -m src.main --game showdown
   ```

Expected outcomes: vLLM receives a per-turn `json_schema` whose `action_id` is restricted to that turn's legal action IDs. `threat_analysis`, `candidate_comparison`, and `action_id` are always required in that order; `updated_plan` is present and required only when Python sets the replan trigger. Triggers remain pending until an updated plan validates, but a valid action is still executed when its plan is missing or invalid. A vLLM timeout falls back immediately to a high-ranked legal action that avoids lethal entry hazards when possible. The client uses temperature 0.2, repetition penalty 1.02, a 9-second request timeout, and at most 450 output tokens.

Switch-loop warnings are included in the prompt when the last four actions alternate between two switches. JSONL traces retain the prompt/debug payload, the generated output schema, the active replan trigger, and backend-reported `prompt_tokens` when available.

## Benchmark Actual vLLM Prompt Tokens

Set `VLLM_API_URL` (or pass `--vllm-url`) to the OpenAI-compatible vLLM `/v1` base URL, then run:

```powershell
.venv\Scripts\python scripts\benchmark_prompt_tokens.py --repetitions 2 --max-prompt-tokens 2000
```

The script sends representative typical and context-heavy battle prompts with the production battle system prompt and dynamic JSON schemas. It reports the renderer estimate beside actual `usage.prompt_tokens`, including mean, p95, and maximum. It exits with status 1 if any measured prompt exceeds the target, and status 2 if the endpoint fails or omits actual usage. This is a live inference check; it requires a reachable vLLM server and may generate a decision response for each sample.

## Validate Documentation and Removed Entry Points

- Confirm the README and architecture docs describe LLM-directed decisions and no longer document standalone policy training.
- Confirm no active CLI/environment option refers to the removed policy and no policy checkpoint/trainer/test remains.
- Run `tests/test_showdown_e2e.py` only when the local Showdown server is available.