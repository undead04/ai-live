"""FastAPI AI server running Qwen2.5-VL-7B on Google Colab GPU for Windows clients."""

import base64
import io
import os
import threading
from typing import Any, Dict, List
from fastapi import FastAPI
from PIL import Image
from pydantic import BaseModel
import uvicorn

from src.agent import DEFAULT_GAME_GOAL, QwenVLGameAgent

app = FastAPI(title="AI Live - Colab Vision-LLM Server")
_agent: QwenVLGameAgent | None = None
_load_error: str | None = None
_loading = True


class DecideRequest(BaseModel):
    image_b64: str
    grand_goal: str = DEFAULT_GAME_GOAL
    location: str = "Khởi động game"
    current_subgoal: str = "Vào game và bắt đầu cuộc phiêu lưu."
    completed_milestones: List[str] = []
    lessons: List[str] = []
    retrieved_knowledge: List[str] = []
    episodes: List[Dict[str, Any]] = []
    step_count: int = 0
    stuck_count: int = 0
    last_outcome: str = "initial"
    last_diff_pct: float = 0.0
    is_stuck: bool = False


def _load_model_bg() -> None:
    global _agent, _load_error, _loading
    model_id = os.getenv("AI_MODEL_ID", "Qwen/Qwen2.5-VL-7B-Instruct")
    max_pixels = int(os.getenv("MAX_VISION_PIXELS", str(320 * 288)))
    print(f"[ColabServer] Loading {model_id} in 4-bit (max_pixels={max_pixels})...", flush=True)
    try:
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
    return {
        "status": "ok",
        "model_loaded": True,
        "max_pixels": _agent.max_pixels,
        "dtype": _agent.compute_dtype_name,
        "attn_impl": _agent.attn_impl,
    }


@app.post("/decide")
def decide(req: DecideRequest) -> dict:
    if _load_error:
        return {
            "thought": f"Lỗi model trên Colab: {_load_error[:80]}",
            "location": req.location,
            "current_subgoal": req.current_subgoal,
            "completed_milestone": "",
            "lesson": "",
            "actions": ["A"],
        }
    if _loading or _agent is None:
        return {
            "thought": "Não AI trên Colab đang tải vào GPU, đợi 1-2 phút nha!",
            "location": req.location,
            "current_subgoal": req.current_subgoal,
            "completed_milestone": "",
            "lesson": "",
            "actions": ["A"],
        }

    raw = base64.b64decode(req.image_b64)
    img = Image.open(io.BytesIO(raw)).convert("RGB")

    # Sync 3-tier memory from Windows client before inference
    _agent.memory.grand_goal = req.grand_goal
    _agent.memory.location = req.location
    _agent.memory.current_subgoal = req.current_subgoal
    _agent.memory.completed_milestones = list(req.completed_milestones)
    _agent.memory.lessons = list(req.lessons)
    _agent.memory.retrieved_knowledge = list(req.retrieved_knowledge)
    _agent.memory.episodes = list(req.episodes)
    _agent.memory.step_count = req.step_count
    _agent.memory.stuck_count = req.stuck_count
    _agent.memory.last_outcome = req.last_outcome
    _agent.memory.last_diff_pct = req.last_diff_pct

    decision = _agent.decide(img, skip_frame_prep=True, skip_delta_update=True)
    return {
        "thought": decision.thought,
        "location": decision.location,
        "current_subgoal": decision.current_subgoal,
        "completed_milestone": decision.completed_milestone,
        "lesson": decision.lesson,
        "actions": decision.actions,
    }


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
