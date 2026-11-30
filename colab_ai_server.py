"""FastAPI AI server running Qwen2.5-VL-7B on Google Colab GPU for Windows clients."""

import base64
import io
import os
from typing import List
from fastapi import FastAPI
from PIL import Image
from pydantic import BaseModel
import uvicorn

from src.agent import QwenVLGameAgent

app = FastAPI(title="AI Live - Colab Vision-LLM Server")
_agent: QwenVLGameAgent | None = None


class DecideRequest(BaseModel):
    image_b64: str
    notes: str = "Khám phá thế giới Pokémon."
    history: List[str] = []
    is_stuck: bool = False


@app.on_event("startup")
def load_model() -> None:
    global _agent
    model_id = os.getenv("AI_MODEL_ID", "Qwen/Qwen2.5-VL-7B-Instruct")
    print(f"[ColabServer] Loading {model_id} in 4-bit...")
    _agent = QwenVLGameAgent(model_id=model_id)
    print("[ColabServer] Model ready!")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "model_loaded": _agent is not None}


@app.post("/decide")
def decide(req: DecideRequest) -> dict:
    assert _agent is not None, "Model not loaded yet"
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
