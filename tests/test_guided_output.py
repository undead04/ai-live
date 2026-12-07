"""Tests for dynamic guided decisions and safe action recovery."""

import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.agent import GameAgent, _switch_loop_warning, build_decision_output_schema
from src.llm import BaseLLMClient, LLMResult, RemoteColabClient, VLLMOpenAIClient
from src.prompt_renderer import render_prompt


def test_dynamic_schema_orders_fields_and_requires_plan_only_when_replanning() -> None:
    normal = build_decision_output_schema(["m1", "s1"], require_updated_plan=False)
    normal_props = normal["properties"]
    assert list(normal_props) == ["threat_analysis", "candidate_comparison", "action_id"]
    assert normal["required"] == list(normal_props)
    assert normal_props["action_id"]["enum"] == ["m1", "s1"]
    assert "updated_plan" not in normal_props
    assert "should_update_plan" not in normal_props
    assert "maxLength" not in json.dumps(normal)

    replan = build_decision_output_schema(["m1", "s1"], require_updated_plan=True)
    replan_props = replan["properties"]
    assert list(replan_props) == [
        "threat_analysis",
        "candidate_comparison",
        "action_id",
        "updated_plan",
    ]
    assert replan["required"] == list(replan_props)
    assert replan_props["action_id"]["enum"] == ["m1", "s1"]
    print("[OK] test_dynamic_schema_orders_fields_and_requires_plan_only_when_replanning")


def test_invalid_plan_does_not_discard_legal_action_or_clear_replan_trigger() -> None:
    class _InvalidPlanLLM(BaseLLMClient):
        model_id = "invalid-plan-llm"

        def chat(self, messages, *, output_schema=None, **kwargs):
            assert output_schema is not None
            return LLMResult(
                text=json.dumps(
                    {
                        "threat_analysis": "Đối thủ đang gây sức ép trực tiếp.",
                        "candidate_comparison": "Ice Beam hiệu quả hơn Protect ở lượt này.",
                        "action_id": "m2",
                        "updated_plan": {
                            "win_con": [],
                            "pivot_support": [],
                            "sack": [],
                            "strategy": "",
                        },
                    },
                    ensure_ascii=False,
                ),
                model=self.model_id,
            )

    agent = GameAgent(llm=_InvalidPlanLLM())
    agent.memory.team_plan = {
        "win_con": ["garchomp"],
        "pivot_support": [],
        "sack": [],
        "strategy": "Giữ Garchomp.",
    }

    decision = agent.decide(
        "Lượt 4",
        ["move:protect", "move:icebeam"],
        needs_replan=True,
        max_retries=0,
    )

    assert decision.action == "move:icebeam"
    assert decision.used_fallback is False
    assert agent.memory.team_plan["win_con"] == ["garchomp"]
    assert agent.memory.replan_pending is True
    print("[OK] test_invalid_plan_does_not_discard_legal_action_or_clear_replan_trigger")


def test_missing_plan_salvages_action_and_keeps_trigger_pending() -> None:
    class _MissingPlanLLM(BaseLLMClient):
        model_id = "missing-plan-llm"

        def chat(self, messages, *, output_schema=None, **kwargs):
            return LLMResult(
                text=json.dumps(
                    {
                        "threat_analysis": "Đối thủ có thể gây sát thương lớn.",
                        "candidate_comparison": "Earthquake tạo áp lực tốt hơn Protect.",
                        "action_id": "m2",
                    },
                    ensure_ascii=False,
                ),
                model=self.model_id,
            )

    agent = GameAgent(llm=_MissingPlanLLM())
    agent.memory.team_plan = {"win_con": ["garchomp"], "strategy": "Giữ Garchomp."}
    decision = agent.decide(
        "Lượt 5",
        ["move:protect", "move:earthquake"],
        needs_replan=True,
        max_retries=0,
    )
    assert decision.action == "move:earthquake"
    assert decision.used_fallback is False
    assert agent.memory.team_plan["win_con"] == ["garchomp"]
    assert agent.memory.replan_pending is True
    print("[OK] test_missing_plan_salvages_action_and_keeps_trigger_pending")


def test_truncated_guided_json_salvages_legal_action_id() -> None:
    class _TruncatedLLM(BaseLLMClient):
        model_id = "truncated-llm"

        def chat(self, messages, *, output_schema=None, **kwargs):
            assert output_schema is not None
            return LLMResult(
                text=(
                    '{"action_id":"m2","threat_analysis":"Đối thủ đang gây sức ép",'
                    '"candidate_comparison":"Ice Beam có lợi thế'
                ),
                model=self.model_id,
            )

    decision = GameAgent(llm=_TruncatedLLM()).decide(
        "Lượt 3",
        ["move:protect", "move:icebeam"],
        max_retries=0,
    )

    assert decision.action == "move:icebeam"
    assert decision.used_fallback is False
    assert decision.validation_errors
    print("[OK] test_truncated_guided_json_salvages_legal_action_id")


def test_malformed_json_and_unknown_action_use_legal_fallback() -> None:
    class _InvalidOutputLLM(BaseLLMClient):
        model_id = "invalid-output-llm"

        def __init__(self, response):
            self.response = response

        def chat(self, messages, **kwargs):
            return LLMResult(text=self.response, model=self.model_id)

    actions = ["move:protect", "move:icebeam"]
    for response in (
        "not JSON",
        json.dumps(
            {
                "threat_analysis": "Threat is understood.",
                "candidate_comparison": "Ice Beam is stronger.",
                "action_id": "not-a-legal-id",
            }
        ),
    ):
        decision = GameAgent(llm=_InvalidOutputLLM(response)).decide(
            "Lượt 3",
            actions,
            max_retries=0,
        )
        assert decision.action in actions
        assert decision.action == actions[0]
        assert decision.used_fallback is True
    print("[OK] test_malformed_json_and_unknown_action_use_legal_fallback")


def test_switch_loop_warning_is_added_to_prompt() -> None:
    history = [
        "switch:scizor",
        "switch:heatran",
        "switch:scizor",
        "switch:heatran",
    ]
    warning = _switch_loop_warning(history)
    assert warning
    rendered = render_prompt(
        "Lượt 9 | Trạng thái trận",
        ["move:protect"],
        switch_loop_warning=warning,
    )
    assert "SWITCH LOOP" in rendered.user_prompt
    assert "scizor" in rendered.user_prompt and "heatran" in rendered.user_prompt
    assert not _switch_loop_warning(["move:protect", *history[-3:]])
    print("[OK] test_switch_loop_warning_is_added_to_prompt")


def test_vllm_uses_schema_sampling_controls_and_hard_timeout() -> None:
    class _Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "choices": [{"message": {"content": '{"action_id":"m1"}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            }

    class _Session:
        def __init__(self):
            self.kwargs = None

        def post(self, url, **kwargs):
            self.kwargs = kwargs
            return _Response()

    client = VLLMOpenAIClient()
    session = _Session()
    client._local.session = session
    schema = build_decision_output_schema(["m1"], require_updated_plan=False)
    client.chat([], output_schema=schema, max_tokens=450)

    assert session.kwargs["timeout"] == 9
    payload = session.kwargs["json"]
    assert payload["response_format"]["type"] == "json_schema"
    assert payload["response_format"]["json_schema"]["schema"] == schema
    assert payload["temperature"] == 0.2
    assert payload["repetition_penalty"] == 1.02
    assert payload["max_tokens"] == 450
    print("[OK] test_vllm_uses_schema_sampling_controls_and_hard_timeout")


def test_timeout_skips_retries_and_avoids_lethal_switch_fallback() -> None:
    class _TimeoutLLM(BaseLLMClient):
        model_id = "timeout-llm"

        def __init__(self):
            self.calls = 0

        def chat(self, messages, **kwargs):
            self.calls += 1
            raise TimeoutError("backend timed out")

    llm = _TimeoutLLM()
    agent = GameAgent(llm=llm)
    decision = agent.decide(
        "Lượt 4",
        ["switch:scizor", "move:earthquake"],
        fallback_action="switch:scizor",
        max_retries=2,
        debug_payload={
            "action_candidates": [
                {"label": "switch:scizor", "score": 100, "faints_on_switch": True},
                {"label": "move:earthquake", "score": 70, "faints_on_switch": False},
            ]
        },
    )
    assert llm.calls == 1
    assert decision.retry_count == 0
    assert decision.used_fallback is True
    assert decision.action == "move:earthquake"
    print("[OK] test_timeout_skips_retries_and_avoids_lethal_switch_fallback")


def test_remote_colab_forwards_output_schema_and_surfaces_timeout() -> None:
    class _OkResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "text": '{"action_id":"m1"}',
                "model": "Qwen/Qwen3.5-9B",
                "used_thinking": False,
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            }

    class _TimeoutErrorResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "status": "error",
                "text": "",
                "error": "ReadTimeout('Read timed out.')",
            }

    class _Session:
        def __init__(self, resp):
            self.resp = resp
            self.kwargs = None

        def post(self, url, **kwargs):
            self.kwargs = kwargs
            return self.resp

    schema = build_decision_output_schema(["m1"], require_updated_plan=False)
    client = RemoteColabClient("https://example.trycloudflare.com")
    ok_session = _Session(_OkResponse())
    client._local.session = ok_session
    res = client.chat([], output_schema=schema, max_tokens=450)
    assert res.text == '{"action_id":"m1"}'
    assert ok_session.kwargs["timeout"] == 25.0
    assert ok_session.kwargs["json"]["output_schema"] == schema

    err_session = _Session(_TimeoutErrorResponse())
    client._local.session = err_session
    try:
        client.chat([], output_schema=schema, max_tokens=450)
        assert False, "Expected TimeoutError when Colab server returns timeout error"
    except TimeoutError:
        pass
    print("[OK] test_remote_colab_forwards_output_schema_and_surfaces_timeout")


def test_colab_server_disables_per_turn_schema_by_default() -> None:
    import importlib
    import types

    saved_mods = {}
    stub_names = ("fastapi", "pydantic", "uvicorn", "colab_ai_server")
    for name in stub_names:
        if name in sys.modules:
            saved_mods[name] = sys.modules[name]

    try:
        if "fastapi" not in sys.modules:
            fastapi_mod = types.ModuleType("fastapi")

            class _FakeFastAPI:
                def __init__(self, **kwargs):
                    pass

                def _noop_dec(self, *args, **kwargs):
                    return lambda fn: fn

                on_event = get = post = _noop_dec

            fastapi_mod.FastAPI = _FakeFastAPI
            sys.modules["fastapi"] = fastapi_mod
        if "pydantic" not in sys.modules:
            pydantic_mod = types.ModuleType("pydantic")

            class _FakeBaseModel:
                def __init__(self, **kwargs):
                    for k, v in kwargs.items():
                        setattr(self, k, v)

            pydantic_mod.BaseModel = _FakeBaseModel
            sys.modules["pydantic"] = pydantic_mod
        if "uvicorn" not in sys.modules:
            sys.modules["uvicorn"] = types.ModuleType("uvicorn")

        colab_srv = importlib.import_module("colab_ai_server")
        received_schemas = []

        class _SpyClient:
            def chat(self, messages, *, json_mode=True, enable_thinking=False, max_tokens=256, tier="fast", output_schema=None):
                received_schemas.append(output_schema)
                return LLMResult(text='{"action_id":"m1"}', model="spy", used_thinking=False, usage={})

        colab_srv._client = _SpyClient()
        colab_srv._load_error = None
        colab_srv._loading = False
        schema = build_decision_output_schema(["m1"], require_updated_plan=False)
        req = colab_srv.ChatRequest(
            messages=[{"role": "user", "content": "hi"}],
            json_mode=True,
            enable_thinking=False,
            max_tokens=256,
            tier="fast",
            output_schema=schema,
        )

        old_env = os.environ.pop("COLAB_USE_JSON_SCHEMA", None)
        try:
            colab_srv.chat(req)
            os.environ["COLAB_USE_JSON_SCHEMA"] = "1"
            colab_srv.chat(req)
        finally:
            if old_env is None:
                os.environ.pop("COLAB_USE_JSON_SCHEMA", None)
            else:
                os.environ["COLAB_USE_JSON_SCHEMA"] = old_env

        assert received_schemas == [None, schema]
    finally:
        for name in stub_names:
            if name in saved_mods:
                sys.modules[name] = saved_mods[name]
            else:
                sys.modules.pop(name, None)
    print("[OK] test_colab_server_disables_per_turn_schema_by_default")


if __name__ == "__main__":
    test_dynamic_schema_orders_fields_and_requires_plan_only_when_replanning()
    test_invalid_plan_does_not_discard_legal_action_or_clear_replan_trigger()
    test_missing_plan_salvages_action_and_keeps_trigger_pending()
    test_truncated_guided_json_salvages_legal_action_id()
    test_malformed_json_and_unknown_action_use_legal_fallback()
    test_switch_loop_warning_is_added_to_prompt()
    test_vllm_uses_schema_sampling_controls_and_hard_timeout()
    test_timeout_skips_retries_and_avoids_lethal_switch_fallback()
    test_remote_colab_forwards_output_schema_and_surfaces_timeout()
    test_colab_server_disables_per_turn_schema_by_default()
