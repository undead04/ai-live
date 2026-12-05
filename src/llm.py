"""Generic LLM / Vision-LLM client backends, OpenAI message helpers, and loose JSON parsing."""

import base64
from dataclasses import dataclass, field
import io
import json
import os
import random
import re
import threading
import time
from typing import Any, Dict, List, Optional
from PIL import Image

from src.persona import DEFAULT_PERSONA


@dataclass
class LLMResult:
    text: str
    model: str = ""
    used_thinking: bool = False
    usage: Dict[str, Any] = field(default_factory=dict)


def image_to_data_url(img: Image.Image) -> str:
    """Encode a PIL image as a PNG data URL for OpenAI-format multimodal messages."""
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _data_url_to_image(url: str) -> Optional[Image.Image]:
    if not url.startswith("data:image/"):
        return None
    _, _, b64_part = url.partition(",")
    if not b64_part:
        return None
    raw = base64.b64decode(b64_part)
    return Image.open(io.BytesIO(raw)).convert("RGB")


def _extract_text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "\n".join(parts)
    return str(content or "")


def parse_json_loose(text: str) -> Dict[str, Any]:
    """Extract a JSON object from LLM output, stripping <think> tags, fences, and recovering truncated fields."""
    if not text:
        return {}
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"<think>.*?(?=\{)", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.replace("```", "").strip()

    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    if "{" not in cleaned:
        return {}

    recovered: Dict[str, Any] = {}
    for key_m, val_m in re.findall(r'"([a-zA-Z0-9_]+)"\s*:\s*"((?:[^"\\]|\\.)*)"', cleaned):
        try:
            recovered[key_m] = json.loads(f'"{val_m}"')
        except json.JSONDecodeError:
            recovered[key_m] = val_m
    return recovered


class BaseLLMClient:
    """Abstract interface for OpenAI-format chat completion backends."""

    model_id: str = ""
    smart_model_id: str = ""
    smart_base_url: str = ""
    compute_dtype_name: str = "unknown"
    attn_impl: str = "unknown"
    max_pixels: int = 320 * 288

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
        raise NotImplementedError


class VLLMOpenAIClient(BaseLLMClient):
    """OpenAI-compatible vLLM dual-model router with thinking toggle and empty-output retry."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8001/v1",
        model_id: str = "Qwen/Qwen3.5-4B",
        smart_base_url: str = "",
        smart_model_id: str = "Qwen/Qwen3.5-4B",
        timeout: float = 9.0,
        temperature: float = 0.2,
        repetition_penalty: float = 1.02,
    ) -> None:
        import requests

        self.base_url = base_url.rstrip("/")
        self.model_id = model_id
        self.smart_base_url = smart_base_url.rstrip("/") if smart_base_url else ""
        self.smart_model_id = smart_model_id or model_id
        self.timeout = timeout
        self.temperature = temperature
        self.repetition_penalty = repetition_penalty
        self.compute_dtype_name = "vllm"
        self.attn_impl = "vllm-paged"
        self._local = threading.local()

    def _get_session(self):
        sess = getattr(self._local, "session", None)
        if sess is None:
            import requests

            sess = requests.Session()
            self._local.session = sess
        return sess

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
        t0 = time.perf_counter()
        if tier == "smart" and self.smart_base_url:
            target_url = self.smart_base_url
            target_model = self.smart_model_id
        else:
            target_url = self.base_url
            target_model = self.model_id

        lower_id = target_model.lower()
        supports_thinking = ("qwen3.5" in lower_id) or ("thinking" in lower_id)

        payload: Dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "max_tokens": min(max_tokens, 450),
            "temperature": self.temperature,
            "repetition_penalty": self.repetition_penalty,
        }
        if supports_thinking:
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        if output_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "battle_decision",
                    "strict": True,
                    "schema": output_schema,
                },
            }
        elif json_mode:
            payload["response_format"] = {"type": "json_object"}

        sess = self._get_session()
        resp = sess.post(
            f"{target_url}/chat/completions",
            json=payload,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        msg = data["choices"][0]["message"]
        raw_output = (msg.get("content") or "").strip()

        usage = data.get("usage", {})
        in_tok = usage.get("prompt_tokens", "?")
        out_tok = usage.get("completion_tokens", "?")
        dt = time.perf_counter() - t0
        print(
            f"[vLLM:{tier}|think=0] model={target_model} "
            f"in={in_tok} out={out_tok} tok in {dt:.2f}s",
            flush=True,
        )
        return LLMResult(
            text=raw_output,
            model=target_model,
            used_thinking=False,
            usage=usage if isinstance(usage, dict) else {},
        )


class TransformersQwenClient(BaseLLMClient):
    """Local HuggingFace Transformers Qwen-VL / Qwen3.5 client with smart quantization & SDPA."""

    def __init__(
        self,
        model_id: str = "Qwen/Qwen3-VL-4B-Instruct-FP8",
        max_pixels: int = 320 * 288,
        min_pixels: int = 160 * 144,
    ) -> None:
        import torch
        from transformers import AutoProcessor, BitsAndBytesConfig

        self.model_id = model_id
        self.min_pixels = min_pixels
        self.max_pixels = max_pixels

        use_bf16 = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
        compute_dtype = torch.bfloat16 if use_bf16 else torch.float16
        self.compute_dtype_name = "bfloat16" if use_bf16 else "float16"

        is_fp8 = model_id.upper().endswith("-FP8") or "-FP8" in model_id.upper()
        env_4bit = os.getenv("LOAD_IN_4BIT")
        vram_gb = (
            torch.cuda.get_device_properties(0).total_memory / (1024**3)
            if torch.cuda.is_available()
            else 0.0
        )
        is_large_non_fp8 = (not is_fp8) and any(tag in model_id.upper() for tag in ("7B", "8B", "9B", "14B", "32B"))
        use_4bit = (
            env_4bit == "1"
            if env_4bit is not None
            else (is_large_non_fp8 and vram_gb < 20.0)
        )

        load_kwargs: Dict[str, Any] = {"device_map": "auto"}
        if use_4bit:
            load_kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_compute_dtype=compute_dtype,
                bnb_4bit_use_double_quant=True,
                bnb_4bit_quant_type="nf4",
            )
        elif not is_fp8:
            load_kwargs["torch_dtype"] = compute_dtype

        self.processor = AutoProcessor.from_pretrained(
            model_id,
            min_pixels=min_pixels,
            max_pixels=max_pixels,
        )

        try:
            from transformers import AutoModelForImageTextToText

            model_cls = AutoModelForImageTextToText
        except ImportError:
            from transformers import Qwen2_5_VLForConditionalGeneration

            model_cls = Qwen2_5_VLForConditionalGeneration

        self.attn_impl = "sdpa"
        try:
            self.model = model_cls.from_pretrained(
                model_id, attn_implementation="sdpa", **load_kwargs
            )
        except Exception:
            self.attn_impl = "eager"
            self.model = model_cls.from_pretrained(model_id, **load_kwargs)
        self.model.eval()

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
        import torch
        from qwen_vl_utils import process_vision_info

        t0 = time.perf_counter()
        qwen_messages: List[Dict[str, Any]] = []
        has_images = False
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if isinstance(content, list):
                converted_parts: List[Dict[str, Any]] = []
                for item in content:
                    if not isinstance(item, dict):
                        continue
                    item_type = item.get("type")
                    if item_type == "image_url":
                        url = str((item.get("image_url") or {}).get("url") or "")
                        pil_img = _data_url_to_image(url)
                        if pil_img is not None:
                            converted_parts.append({"type": "image", "image": pil_img})
                            has_images = True
                    elif item_type == "image" and item.get("image") is not None:
                        converted_parts.append(item)
                        has_images = True
                    elif item_type == "text":
                        converted_parts.append({"type": "text", "text": str(item.get("text") or "")})
                qwen_messages.append({"role": role, "content": converted_parts})
            elif role == "system":
                qwen_messages.append({"role": "system", "content": [{"type": "text", "text": str(content)}]})
            else:
                qwen_messages.append({"role": role, "content": str(content)})

        text_prompt = self.processor.apply_chat_template(
            qwen_messages, tokenize=False, add_generation_prompt=True
        )
        proc_kwargs: Dict[str, Any] = {
            "text": [text_prompt],
            "padding": True,
            "return_tensors": "pt",
        }
        if has_images:
            image_inputs, video_inputs = process_vision_info(qwen_messages)
            if image_inputs:
                proc_kwargs["images"] = image_inputs
            if video_inputs:
                proc_kwargs["videos"] = video_inputs

        inputs = self.processor(**proc_kwargs).to(self.model.device)

        with torch.inference_mode():
            generated_ids = self.model.generate(
                **inputs,
                max_new_tokens=max_tokens,
                do_sample=True,
                temperature=0.4,
                use_cache=True,
            )

        in_tokens = int(inputs.input_ids.shape[1])
        out_tokens = int(generated_ids.shape[1] - in_tokens)
        dt = time.perf_counter() - t0
        print(f"[TransformersQwen] in={in_tokens} out={out_tokens} tok in {dt:.2f}s", flush=True)

        trimmed = [
            out_ids[len(in_ids):]
            for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
        ]
        raw_output = self.processor.batch_decode(
            trimmed, skip_special_tokens=True, clean_up_tokenization_spaces=False
        )[0]
        return LLMResult(
            text=raw_output.strip(),
            model=self.model_id,
            used_thinking=False,
            usage={"prompt_tokens": in_tokens, "completion_tokens": out_tokens},
        )


class RemoteColabClient(BaseLLMClient):
    """Calls a remote Colab FastAPI /chat endpoint with HTTP Keep-Alive."""

    def __init__(self, api_url: str, timeout: int = 60) -> None:
        import requests

        self.api_url = api_url.rstrip("/")
        self.model_id = "colab-remote"
        self.timeout = timeout
        self.compute_dtype_name = "remote"
        self.attn_impl = "http"
        self._local = threading.local()

    def _get_session(self):
        sess = getattr(self._local, "session", None)
        if sess is None:
            import requests

            sess = requests.Session()
            self._local.session = sess
        return sess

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
        payload = {
            "messages": messages,
            "json_mode": json_mode,
            "enable_thinking": enable_thinking,
            "max_tokens": max_tokens,
            "tier": tier,
        }
        resp = self._get_session().post(f"{self.api_url}/chat", json=payload, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        return LLMResult(
            text=str(data.get("text") or ""),
            model=str(data.get("model") or self.model_id),
            used_thinking=bool(data.get("used_thinking", False)),
            usage=dict(data.get("usage") or {}),
        )


class MockLLMClient(BaseLLMClient):
    """Lightweight mock LLM client for offline pipeline & stream testing without GPU."""

    _SAMPLE_THOUGHTS = list(DEFAULT_PERSONA.mock_thoughts)
    _SAMPLE_LESSONS = [
        "Ưu tiên chiêu có lợi thế khắc hệ khi đối thủ còn ít máu.",
        "Dùng Protect đúng nhịp giúp đọc chiêu và giữ lợi thế sân.",
        "Đổi Pokémon kịp thời khi bất lợi hệ giúp bảo toàn chủ lực.",
    ]

    def __init__(self) -> None:
        self.model_id = "mock-llm"
        self.compute_dtype_name = "mock"
        self.attn_impl = "mock"
        self._calls = 0

    @staticmethod
    def _extract_legal_actions(messages: List[Dict[str, Any]]) -> List[str]:
        for msg in reversed(messages):
            if msg.get("role") != "user":
                continue
            text = _extract_text_from_content(msg.get("content", ""))
            for line in text.splitlines():
                stripped = line.strip()
                if stripped.startswith("- "):
                    parts = [part.strip() for part in stripped[2:].split("|")]
                    if len(parts) >= 2 and re.fullmatch(r"[msa]\d+(?:_[a-z0-9_]+)?", parts[0]):
                        return [parts[0]]
                if stripped.startswith("Action IDs hợp lệ:"):
                    raw = stripped.split(":", 1)[1]
                    actions = [
                        part.split("=", 1)[0].strip()
                        for part in raw.split("|")
                        if "=" in part
                    ]
                    if actions:
                        return actions
                if stripped.startswith("LEGAL_ACTIONS:"):
                    raw = stripped.split(":", 1)[1]
                    actions = [part.strip() for part in raw.split("|") if part.strip()]
                    if actions:
                        return actions
        return []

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
        self._calls += 1
        legal = self._extract_legal_actions(messages)
        if not legal:
            all_text = "\n".join(
                _extract_text_from_content(m.get("content", "")) for m in messages
            ).lower()
            if '"mood"' in all_text or "7 mood" in all_text or "bình luận" in all_text:
                payload = {
                    "thought": random.choice(self._SAMPLE_THOUGHTS),
                    "mood": random.choice(["idle", "thinking", "hype", "panic", "smug", "salty"]),
                }
                return LLMResult(
                    text=json.dumps(payload, ensure_ascii=False),
                    model=self.model_id,
                    used_thinking=False,
                    usage={"prompt_tokens": 0, "completion_tokens": 0},
                )
        chosen = random.choice(legal) if legal else "move:Attack"
        lesson = random.choice(self._SAMPLE_LESSONS) if (self._calls % 3 == 0) else ""
        reason = f"Chọn {chosen} vì phù hợp nhịp đấu và tối ưu trao đổi máu hiện tại."
        payload = {
            "action_id": chosen,
            "reason": reason,
            "thought": random.choice(self._SAMPLE_THOUGHTS),
            "subgoal": f"Thực hiện {chosen} để áp đảo đối thủ.",
            "lesson": lesson,
        }
        return LLMResult(
            text=json.dumps(payload, ensure_ascii=False),
            model=self.model_id,
            used_thinking=enable_thinking,
            usage={"prompt_tokens": 0, "completion_tokens": 0},
        )
