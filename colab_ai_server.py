"""FastAPI AI server running Dual-Model vLLM (Qwen3-VL-4B Fast + Qwen3.5 Smart) or Transformers on Colab."""

import base64
import io
import os
import threading
from typing import Any, Dict, List, Union
from fastapi import FastAPI
from PIL import Image
from pydantic import BaseModel
import uvicorn

from src.agent import DEFAULT_GAME_GOAL, QwenVLGameAgent, VLLMOpenAIGameAgent

app = FastAPI(title="AI Live - Colab Dual-Model Vision-LLM Server")
_agent: Union[QwenVLGameAgent, VLLMOpenAIGameAgent, None] = None
_load_error: str | None = None
_loading = True


class DecideRequest(BaseModel):
    image_b64: str
    needs_frame_prep: bool = False
    grand_goal: str = DEFAULT_GAME_GOAL
    location: str = "Khởi động game"
    current_subgoal: str = "Vào game và bắt đầu cuộc phiêu lưu."
    screen_type: str = "overworld"
    session_id: str = ""
    session_turns: List[Dict[str, str]] = []
    session_summary: str = ""
    rpg_context: str = ""
    open_directions: List[str] = []
    void_directions: List[str] = []
    completed_milestones: List[str] = []
    lessons: List[str] = []
    retrieved_knowledge: List[str] = []
    episodes: List[Dict[str, Any]] = []
    step_count: int = 0
    stuck_count: int = 0
    last_outcome: str = "initial"
    last_diff_pct: float = 0.0
    state_hash: str = ""
    visit_count: int = 1
    changed_cells: List[str] = []
    blocked_actions: List[str] = []
    untried_buttons: List[str] = []
    is_stuck: bool = False


def _load_model_bg() -> None:
    global _agent, _load_error, _loading
    model_id = os.getenv("AI_MODEL_ID", "Qwen/Qwen3-VL-4B-Instruct-FP8")
    smart_model_id = os.getenv("AI_SMART_MODEL_ID", "Qwen/Qwen3.5-4B")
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
            _agent = VLLMOpenAIGameAgent(
                vllm_base_url=vllm_url,
                model_id=model_id,
                smart_vllm_base_url=vllm_smart_url,
                smart_model_id=smart_model_id,
            )
            print(f"[ColabServer] vLLM dual-router ready! backend={_agent.attn_impl}", flush=True)
        else:
            print(f"[ColabServer] Loading {model_id} via Transformers (max_pixels={max_pixels})...", flush=True)
            _agent = QwenVLGameAgent(model_id=model_id, max_pixels=max_pixels)
            print(
                f"[ColabServer] Model ready! dtype={_agent.compute_dtype_name}, attn={_agent.attn_impl}",
                flush=True,
            )
    except Exception as exc:
        _load_error = repr(exc)
        print(f"[ColabServer] ERROR loading model: {_load_error}", flush=True)
    finally:
        _loading = False


@app.on_event("startup")
def start_model_loader() -> None:
    threading.Thread(target=_load_model_bg, daemon=True).start()


@app.get("/")
@app.get("/health")
def health() -> dict:
    if _load_error:
        return {"status": "error", "error": _load_error}
    if _loading or _agent is None:
        return {"status": "loading", "message": "Model is still downloading/loading into GPU..."}
    smart_url = getattr(_agent, "smart_base_url", "")
    return {
        "status": "ok",
        "model_loaded": True,
        "fast_model": getattr(_agent, "model_id", ""),
        "smart_model": getattr(_agent, "smart_model_id", "") if smart_url else "",
        "dual_model": bool(smart_url),
        "max_pixels": _agent.max_pixels,
        "dtype": _agent.compute_dtype_name,
        "attn_impl": _agent.attn_impl,
    }


@app.post("/decide")
def decide(req: DecideRequest) -> dict:
    if _load_error:
        return {
            "screen_type": req.screen_type,
            "thought": f"Lỗi model trên Colab: {_load_error[:80]}",
            "location": req.location,
            "current_subgoal": req.current_subgoal,
            "completed_milestone": "",
            "lesson": "",
            "actions": ["A"],
            "tool": "press_buttons",
            "tool_arg": "",
            "model_tier": "fast",
            "used_thinking": False,
        }
    if _loading or _agent is None:
        return {
            "screen_type": req.screen_type,
            "thought": "Não AI trên Colab đang tải vào GPU, đợi 1-2 phút nha!",
            "location": req.location,
            "current_subgoal": req.current_subgoal,
            "completed_milestone": "",
            "lesson": "",
            "actions": ["A"],
            "tool": "press_buttons",
            "tool_arg": "",
            "model_tier": "fast",
            "used_thinking": False,
        }

    raw = base64.b64decode(req.image_b64)
    img = Image.open(io.BytesIO(raw)).convert("RGB")

    # Sync rolling multi-turn session & dual-brain memory from Windows client
    _agent.memory.grand_goal = req.grand_goal
    _agent.memory.location = req.location
    _agent.memory.current_subgoal = req.current_subgoal
    _agent.memory.screen_type = req.screen_type
    if req.session_id:
        _agent.memory.session_id = req.session_id
    _agent.memory.session_turns = list(req.session_turns)
    _agent.memory.session_summary = req.session_summary
    _agent.memory.rpg_context = req.rpg_context
    _agent.memory.open_directions = list(req.open_directions)
    _agent.memory.void_directions = list(req.void_directions)
    _agent.memory.completed_milestones = list(req.completed_milestones)
    _agent.memory.lessons = list(req.lessons)
    _agent.memory.retrieved_knowledge = list(req.retrieved_knowledge)
    _agent.memory.episodes = list(req.episodes)
    _agent.memory.step_count = req.step_count
    _agent.memory.stuck_count = req.stuck_count
    _agent.memory.last_outcome = req.last_outcome
    _agent.memory.last_diff_pct = req.last_diff_pct
    _agent.memory.last_state_hash = req.state_hash
    _agent.memory.last_visit_count = req.visit_count
    _agent.memory.last_changed_cells = list(req.changed_cells)
    _agent.memory.blocked_actions_here = list(req.blocked_actions)
    _agent.memory.untried_buttons_here = list(req.untried_buttons)

    decision = _agent.decide(
        img,
        skip_frame_prep=not req.needs_frame_prep,
        skip_delta_update=True,
    )
    return {
        "screen_type": decision.screen_type,
        "thought": decision.thought,
        "location": decision.location,
        "current_subgoal": decision.current_subgoal,
        "completed_milestone": decision.completed_milestone,
        "lesson": decision.lesson,
        "actions": decision.actions,
        "tool": decision.tool,
        "tool_arg": decision.tool_arg,
        "model_tier": decision.model_tier,
        "used_thinking": decision.used_thinking,
    }


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
