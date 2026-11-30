"""FastAPI AI server running Qwen2.5-VL-7B on Google Colab GPU for Windows clients."""

import base64
import io
import os
import threading
from typing import List
from fastapi import FastAPI
from PIL import Image
from pydantic import BaseModel
import uvicorn

from src.agent import QwenVLGameAgent

app = FastAPI(title="AI Live - Colab Vision-LLM Server")
_agent: QwenVLGameAgent | None = None
_load_error: str | None = None
_loading = True


class DecideRequest(BaseModel):
    image_b64: str
    notes: str = "Khám phá thế giới Pokémon."
    history: List[str] = []
    is_stuck: bool = False


def _load_model_bg() -> None:
    global _agent, _load_error, _loading
    model_id = os.getenv("AI_MODEL_ID", "Qwen/Qwen2.5-VL-7B-Instruct")
    print(f"[ColabServer] Loading {model_id} in 4-bit (may take 1-3 mins on first run)...", flush=True)
    try:
        _agent = QwenVLGameAgent(model_id=model_id)
        print("[ColabServer] Model ready!", flush=True)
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
    return {"status": "ok", "model_loaded": True}


@app.post("/decide")
def decide(req: DecideRequest) -> dict:
    if _load_error:
        return {
            "thought": f"Lỗi model trên Colab: {_load_error[:80]}",
            "notes": req.notes,
            "actions": ["A"],
        }
    if _loading or _agent is None:
        return {
            "thought": "Não AI trên Colab đang tải vào GPU, đợi 1-2 phút nha!",
            "notes": req.notes,
            "actions": ["A"],
        }

    raw = base64.b64decode(req.image_b64)
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    _agent.memory.notes = req.notes
    _agent.memory.history = list(req.history)
    _agent.memory.stuck_count = _agent.anti_stuck_threshold if req.is_stuck else 0

    decision = _agent.decide(img)
    return {
        "thought": decision.thought,
        "notes": decision.notes,
        "actions": decision.actions,
    }


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
