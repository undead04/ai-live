"""FastAPI AI server exposing a generic /chat endpoint backed by vLLM or Transformers."""

import os
import threading
import time
from typing import Any, Dict, List, Optional, Union
from fastapi import FastAPI
from pydantic import BaseModel
import uvicorn

from src.llm import TransformersQwenClient, VLLMOpenAIClient

app = FastAPI(title="AI Live - Colab Vision-LLM Server")
_client: Union[TransformersQwenClient, VLLMOpenAIClient, None] = None
_load_error: str | None = None
_loading = True
USE_JSON_SCHEMA = os.getenv("COLAB_USE_JSON_SCHEMA", "0").strip().lower() in ("1", "true", "yes")


class ChatRequest(BaseModel):
    messages: List[Dict[str, Any]]
    json_mode: bool = True
    enable_thinking: bool = False
    max_tokens: int = 256
    tier: str = "fast"
    output_schema: Optional[Dict[str, Any]] = None


def _load_model_bg() -> None:
    global _client, _load_error, _loading
    model_id = os.getenv("AI_MODEL_ID", "Qwen/Qwen3.5-9B")
    smart_model_id = os.getenv("AI_SMART_MODEL_ID", "Qwen/Qwen3.5-9B")
    vllm_url = os.getenv("VLLM_API_URL", "").strip()
    vllm_smart_url = os.getenv("VLLM_SMART_API_URL", "").strip()
    max_pixels = int(os.getenv("MAX_VISION_PIXELS", str(320 * 288)))
    try:
        if vllm_url:
            print(
                f"[ColabServer] Connecting to vLLM fast=({model_id} @ {vllm_url}) "
                f"smart=({smart_model_id} @ {vllm_smart_url or 'single-model'})...",
                flush=True,
            )
            _client = VLLMOpenAIClient(
                base_url=vllm_url,
                model_id=model_id,
                smart_base_url=vllm_smart_url,
                smart_model_id=smart_model_id,
                timeout=float(os.getenv("VLLM_TIMEOUT_SEC", "35.0")),
            )
            print(f"[ColabServer] vLLM router ready! backend={_client.attn_impl}", flush=True)
        else:
            print(f"[ColabServer] Loading {model_id} via Transformers (max_pixels={max_pixels})...", flush=True)
            _client = TransformersQwenClient(model_id=model_id, max_pixels=max_pixels)
            print(
                f"[ColabServer] Model ready! dtype={_client.compute_dtype_name}, attn={_client.attn_impl}",
                flush=True,
            )
    except Exception as exc:
        _load_error = repr(exc)
        print(f"[ColabServer] ERROR loading model: {_load_error}", flush=True)
    finally:
        _loading = False


@app.on_event("startup")
def start_model_loader() -> None:
    if os.getenv("VLLM_API_URL", "").strip():
        _load_model_bg()
    else:
        threading.Thread(target=_load_model_bg, daemon=True).start()


@app.get("/")
@app.get("/health")
def health() -> dict:
    if _load_error:
        return {"status": "error", "error": _load_error}
    if _loading or _client is None:
        return {"status": "loading", "message": "Model is still downloading/loading into GPU..."}
    smart_url = getattr(_client, "smart_base_url", "")
    return {
        "status": "ok",
        "model_loaded": True,
        "fast_model": getattr(_client, "model_id", ""),
        "smart_model": getattr(_client, "smart_model_id", "") if smart_url else "",
        "dual_model": bool(smart_url),
        "max_pixels": getattr(_client, "max_pixels", 320 * 288),
        "dtype": _client.compute_dtype_name,
        "attn_impl": _client.attn_impl,
    }


@app.post("/chat")
def chat(req: ChatRequest) -> dict:
    if _load_error:
        return {"status": "error", "text": "", "error": _load_error}
    if _loading or _client is None:
        return {"status": "loading", "text": "", "error": "Model is still loading"}

    t0 = time.perf_counter()
    try:
        use_json_schema = os.getenv("COLAB_USE_JSON_SCHEMA", "").strip().lower()
        schema_enabled = (use_json_schema in ("1", "true", "yes")) if use_json_schema else USE_JSON_SCHEMA
        res = _client.chat(
            req.messages,
            json_mode=req.json_mode,
            enable_thinking=req.enable_thinking,
            max_tokens=req.max_tokens,
            tier=req.tier,
            output_schema=req.output_schema if schema_enabled else None,
        )
        ms = int((time.perf_counter() - t0) * 1000)
        print(
            f"[Chat] tier={req.tier} thinking={res.used_thinking} "
            f"latency={ms}ms usage={res.usage}",
            flush=True,
        )
        return {
            "text": res.text,
            "model": res.model,
            "used_thinking": res.used_thinking,
            "usage": res.usage,
        }
    except Exception as exc:
        print(f"[Chat] ERROR: {repr(exc)}", flush=True)
        return {"status": "error", "text": "", "error": repr(exc)}


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
