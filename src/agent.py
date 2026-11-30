"""Vision-LLM Game AI Agent with anti-stuck detection and JSON action parsing."""

import base64
from dataclasses import dataclass, field
import hashlib
import io
import json
import random
import re
from typing import List
from PIL import Image

VALID_BUTTONS = {"UP", "DOWN", "LEFT", "RIGHT", "A", "B", "L", "R", "START", "SELECT"}

SYSTEM_PROMPT = """Bạn là một AI VTuber đang livestream chơi game Pokémon trên YouTube.
Nhiệm vụ của bạn:
1. Quan sát ảnh màn hình game hiện tại và ghi chú mục tiêu của bản thân.
2. Viết suy nghĩ nội tâm bằng tiếng Việt thật tự nhiên, hài hước, lôi cuốn (tối đa 2 câu ngắn) để hiển thị cho khán giả đọc.
3. Chọn 1 đến 5 nút bấm GBA/GameBoy tiếp theo để tiến triển trong game.

Các nút hợp lệ: UP, DOWN, LEFT, RIGHT, A, B, L, R, START, SELECT.
Quy tắc an toàn: Tuyệt đối chỉ nói về game, không nhắc nội dung nhạy cảm hay xúc phạm.

Trả về DUY NHẤT một JSON hợp lệ theo mẫu sau (không thêm giải thích ngoài JSON):
{
  "thought": "Suy nghĩ hài hước ngắn gọn bằng tiếng Việt",
  "notes": "Mục tiêu hiện tại (tối đa 12 từ)",
  "actions": ["UP", "A"]
}"""


@dataclass
class AgentDecision:
    thought: str
    notes: str
    actions: List[str]
    is_stuck: bool = False


@dataclass
class AgentMemory:
    notes: str = "Khám phá thế giới Pokémon và tìm đường đi tiếp."
    history: List[str] = field(default_factory=list)
    last_frame_hash: str = ""
    stuck_count: int = 0

    def to_dict(self) -> dict:
        return {
            "notes": self.notes,
            "history": self.history,
            "stuck_count": self.stuck_count,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "AgentMemory":
        return cls(
            notes=data.get("notes", "Khám phá thế giới Pokémon."),
            history=data.get("history", []),
            stuck_count=int(data.get("stuck_count", 0)),
        )


def _compute_frame_hash(image: Image.Image) -> str:
    tiny = image.convert("L").resize((40, 36))
    return hashlib.md5(tiny.tobytes()).hexdigest()


def _parse_decision_json(raw_text: str, fallback_notes: str) -> AgentDecision:
    """Extract JSON from model output and sanitize button names."""
    match = re.search(r"\{.*\}", raw_text, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(0))
            thought = str(data.get("thought", "")).strip()
            notes = str(data.get("notes", fallback_notes)).strip()
            raw_actions = data.get("actions", ["A"])
            if not isinstance(raw_actions, list):
                raw_actions = ["A"]
            actions = [
                str(btn).strip().upper()
                for btn in raw_actions
                if str(btn).strip().upper() in VALID_BUTTONS
            ][:5]
            if not actions:
                actions = ["A"]
            if not thought:
                thought = "Để xem bước tiếp theo nên đi đâu nào..."
            return AgentDecision(thought=thought, notes=notes or fallback_notes, actions=actions)
        except json.JSONDecodeError:
            pass

    return AgentDecision(
        thought="Ủa não hơi lag xíu, thử bấm A xem có gì xảy ra không!",
        notes=fallback_notes,
        actions=["A"],
    )


class BaseGameAgent:
    """Shared memory, anti-stuck tracking, and prompt formatting."""

    def __init__(self, anti_stuck_threshold: int = 3, max_history: int = 8) -> None:
        self.memory = AgentMemory()
        self.anti_stuck_threshold = anti_stuck_threshold
        self.max_history = max_history

    def update_stuck_state(self, frame: Image.Image) -> bool:
        frame_hash = _compute_frame_hash(frame)
        if frame_hash == self.memory.last_frame_hash:
            self.memory.stuck_count += 1
        else:
            self.memory.stuck_count = 0
        self.memory.last_frame_hash = frame_hash
        return self.memory.stuck_count >= self.anti_stuck_threshold

    def build_user_prompt(self, is_stuck: bool) -> str:
        recent = " -> ".join(self.memory.history[-self.max_history:]) or "Chưa có"
        stuck_hint = (
            "\nCẢNH BÁO KẸT ĐƯỜNG: Màn hình không đổi nhiều lượt rồi! "
            "Hãy đổi hướng đi khác hoặc bấm B / START để thoát menu."
            if is_stuck
            else ""
        )
        return (
            f"Mục tiêu hiện tại: {self.memory.notes}\n"
            f"Các bước vừa đi: {recent}"
            f"{stuck_hint}\n"
            "Hãy nhìn ảnh màn hình game và trả về JSON quyết định tiếp theo."
        )

    def record_decision(self, decision: AgentDecision) -> None:
        self.memory.notes = decision.notes
        self.memory.history.extend(decision.actions)
        self.memory.history = self.memory.history[-self.max_history * 2:]

    def decide(self, frame: Image.Image) -> AgentDecision:
        raise NotImplementedError


class MockAIAgent(BaseGameAgent):
    """Lightweight agent for dry-run layout & streaming tests without GPU."""

    _SAMPLE_THOUGHTS = [
        "Hình như phía trước có bụi cỏ, thử bước tới xem gặp con gì nào!",
        "Ủa đường này đúng chưa ta? Thôi cứ đi tiếp xem sao.",
        "Bấm A thử nói chuyện với nhân vật kia xem có cho đồ không!",
        "Đang tính toán chiến thuật đỉnh cao để phá đảo game đây.",
    ]

    def decide(self, frame: Image.Image) -> AgentDecision:
        is_stuck = self.update_stuck_state(frame)
        if is_stuck:
            actions = [random.choice(["LEFT", "RIGHT", "B"])]
            thought = "Ôi kẹt tường rồi! Để mình quay xe đi hướng khác thử."
        else:
            actions = random.choices(["UP", "DOWN", "LEFT", "RIGHT", "A"], k=3)
            thought = random.choice(self._SAMPLE_THOUGHTS)
        decision = AgentDecision(
            thought=thought,
            notes=self.memory.notes,
            actions=actions,
            is_stuck=is_stuck,
        )
        self.record_decision(decision)
        return decision


class QwenVLGameAgent(BaseGameAgent):
    """Qwen2.5-VL-7B-Instruct agent quantized in 4-bit for Colab T4/L4 GPUs."""

    def __init__(
        self,
        model_id: str = "Qwen/Qwen2.5-VL-7B-Instruct",
        anti_stuck_threshold: int = 3,
        max_history: int = 8,
    ) -> None:
        super().__init__(anti_stuck_threshold=anti_stuck_threshold, max_history=max_history)
        import torch
        from transformers import AutoProcessor, BitsAndBytesConfig, Qwen2_5_VLForConditionalGeneration

        bnb_config = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_compute_dtype=torch.float16,
            bnb_4bit_use_double_quant=True,
            bnb_4bit_quant_type="nf4",
        )
        self.processor = AutoProcessor.from_pretrained(model_id)
        self.model = Qwen2_5_VLForConditionalGeneration.from_pretrained(
            model_id,
            quantization_config=bnb_config,
            device_map="auto",
        )
        self.model.eval()

    def decide(self, frame: Image.Image) -> AgentDecision:
        import torch
        from qwen_vl_utils import process_vision_info

        is_stuck = self.update_stuck_state(frame)
        user_text = self.build_user_prompt(is_stuck)

        messages = [
            {"role": "system", "content": [{"type": "text", "text": SYSTEM_PROMPT}]},
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": frame},
                    {"type": "text", "text": user_text},
                ],
            },
        ]

        text_prompt = self.processor.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        image_inputs, video_inputs = process_vision_info(messages)
        inputs = self.processor(
            text=[text_prompt],
            images=image_inputs,
            videos=video_inputs,
            padding=True,
            return_tensors="pt",
        ).to(self.model.device)

        with torch.no_grad():
            generated_ids = self.model.generate(
                **inputs,
                max_new_tokens=180,
                do_sample=True,
                temperature=0.7,
            )

        trimmed = [
            out_ids[len(in_ids):]
            for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
        ]
        raw_output = self.processor.batch_decode(
            trimmed, skip_special_tokens=True, clean_up_tokenization_spaces=False
        )[0]

        decision = _parse_decision_json(raw_output, self.memory.notes)
        decision.is_stuck = is_stuck
        self.record_decision(decision)
        return decision


class RemoteColabAgent(BaseGameAgent):
    """Calls a remote Qwen2.5-VL FastAPI server running on Google Colab."""

    def __init__(
        self,
        api_url: str,
        anti_stuck_threshold: int = 3,
        max_history: int = 8,
        timeout: int = 25,
    ) -> None:
        super().__init__(anti_stuck_threshold=anti_stuck_threshold, max_history=max_history)
        self.api_url = api_url.rstrip("/")
        self.timeout = timeout

    def decide(self, frame: Image.Image) -> AgentDecision:
        import requests

        is_stuck = self.update_stuck_state(frame)
        buf = io.BytesIO()
        frame.convert("RGB").save(buf, format="JPEG", quality=85)
        img_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        payload = {
            "image_b64": img_b64,
            "notes": self.memory.notes,
            "history": self.memory.history[-self.max_history:],
            "is_stuck": is_stuck,
        }
        try:
            resp = requests.post(f"{self.api_url}/decide", json=payload, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            actions = [
                str(btn).strip().upper()
                for btn in data.get("actions", ["A"])
                if str(btn).strip().upper() in VALID_BUTTONS
            ][:5] or ["A"]
            decision = AgentDecision(
                thought=str(data.get("thought") or "Đang suy nghĩ nước đi tiếp theo..."),
                notes=str(data.get("notes") or self.memory.notes),
                actions=actions,
                is_stuck=is_stuck,
            )
        except Exception as exc:
            print(f"[RemoteColabAgent] Request failed ({exc}), using fallback action.")
            decision = AgentDecision(
                thought="Mạng nối tới Colab hơi lag xíu, mình thử bấm A xem sao!",
                notes=self.memory.notes,
                actions=["A"],
                is_stuck=is_stuck,
            )

        self.record_decision(decision)
        return decision
