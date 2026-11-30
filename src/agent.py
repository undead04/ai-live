"""Vision-LLM Game AI Agent with 3-tier memory, quest goals, and anti-stuck detection."""

import base64
from dataclasses import dataclass, field
import io
import json
import random
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple
from PIL import Image

from src.knowledge import SelfLearningKnowledgeBase
from src.vision import classify_visual_delta, prepare_ai_vision_frame

VALID_BUTTONS = {"UP", "DOWN", "LEFT", "RIGHT", "A", "B", "L", "R", "START", "SELECT"}
_DIRECTIONAL_BUTTONS = {"UP", "DOWN", "LEFT", "RIGHT"}
_EXPLORE_PATTERNS = [
    ["RIGHT", "RIGHT", "UP"],
    ["DOWN", "DOWN", "LEFT"],
    ["UP", "UP", "RIGHT"],
    ["LEFT", "LEFT", "DOWN"],
]

DEFAULT_GAME_GOAL = (
    "Khám phá thế giới Pokémon, nhận Pokémon khởi đầu, luyện cấp, "
    "thu thập 8 Huy hiệu Gym và vô địch Liên đoàn Pokémon."
)

SYSTEM_PROMPT = """Bạn là một AI VTuber đang livestream tự chơi game GBA/GameBoy (như Pokémon) trên YouTube.

QUY TẮC QUAN TRỌNG NHẤT — NHÌN ẢNH TRƯỚC, BỘ NHỚ SAU:
- Luôn tin tưởng ẢNH MÀN HÌNH HIỆN TẠI hơn là vị trí cũ trong Sổ Tay.
- Nếu Sổ Tay cũ ghi "Màn hình tiêu đề" hay "Đọc thông báo", nhưng trong ảnh bạn thấy NHÂN VẬT ĐANG ĐỨNG TRONG PHÒNG/BẢN ĐỒ, phải cập nhật "location" và "screen_type" ngay lập tức!

PHÂN LOẠI MÀN HÌNH (screen_type) & HÀNH ĐỘNG ĐÚNG:
1. "title" (Màn hình logo game / Start / Intro mở đầu): Bấm START hoặc A.
2. "dialog" (Có khung hộp thoại chữ trắng/đen ở dưới màn hình): Bấm A (hoặc B) để đọc tiếp.
3. "overworld" (Thấy nhân vật đứng trong phòng/đường đi và KHÔNG có hộp thoại chữ ở dưới):
   - TUYỆT ĐỐI KHÔNG đứng yên bấm A liên tục!
   - Ảnh có kẻ LƯỚI TỌA ĐỘ 3x3 (A1..C3: hàng trên A1-B1-C1, giữa A2-B2-C2, dưới A3-B3-C3). Nhân vật thường ở quanh ô B2.
   - Tìm ô chứa cầu thang/cửa ra/thảm đỏ (vd: cầu thang ở C1 -> đi RIGHT, UP; thảm đỏ ở B3 -> đi DOWN) và ưu tiên lối ra đã biết trong Sổ Tay.
   - BẮT BUỘC chọn 2 đến 4 phím mũi tên (UP, DOWN, LEFT, RIGHT).
4. "menu" (Đang mở túi đồ / Menu ngoài ý muốn): Bấm B để thoát.
5. "battle" (Đang đấu Pokémon): Chọn FIGHT và tung chiêu (A / phím mũi tên).

Chú ý đọc "Kết quả đo thực tế lượt trước" trong Sổ Tay: nếu vừa bị BỊ CHẶN thì ĐỪNG lặp lại hướng đó!

Các nút hợp lệ: UP, DOWN, LEFT, RIGHT, A, B, L, R, START, SELECT.
Quy tắc an toàn: Tuyệt đối chỉ nói về game, không nhắc nội dung nhạy cảm hay xúc phạm.

Trả về DUY NHẤT một JSON hợp lệ (không thêm chữ ngoài JSON):
{
  "screen_type": "title | dialog | overworld | battle | menu",
  "location": "Vị trí thực tế trong ảnh (vd: Phòng ngủ, Tầng 1, Thị trấn, Trận đấu)",
  "current_subgoal": "Mục tiêu trước mắt cần làm ngay (tối đa 12 từ)",
  "completed_milestone": "Cột mốc quan trọng vừa hoàn thành (hoặc \"\" nếu chưa có)",
  "lesson": "Bài học thật sự mới (hoặc \"\" nếu không có)",
  "thought": "Suy nghĩ nội tâm hài hước bằng tiếng Việt cho khán giả đọc (1-2 câu)",
  "actions": ["RIGHT", "RIGHT", "UP"]
}"""


@dataclass
class AgentDecision:
    thought: str
    location: str
    current_subgoal: str
    actions: List[str]
    screen_type: str = "overworld"
    completed_milestone: str = ""
    lesson: str = ""
    is_stuck: bool = False

    @property
    def notes(self) -> str:
        return f"[{self.location}] {self.current_subgoal}"


@dataclass
class AgentMemory:
    grand_goal: str = DEFAULT_GAME_GOAL
    location: str = "Khởi động game"
    current_subgoal: str = "Vào game và bắt đầu cuộc phiêu lưu."
    completed_milestones: List[str] = field(default_factory=list)
    lessons: List[str] = field(default_factory=list)
    episodes: List[Dict[str, Any]] = field(default_factory=list)
    retrieved_knowledge: List[str] = field(default_factory=list)
    history: List[str] = field(default_factory=list)
    step_count: int = 0
    last_frame_hash: str = ""
    stuck_count: int = 0
    last_outcome: str = "initial"
    last_diff_pct: float = 0.0

    @property
    def notes(self) -> str:
        return f"[{self.location}] {self.current_subgoal}"

    def to_dict(self) -> dict:
        return {
            "grand_goal": self.grand_goal,
            "location": self.location,
            "current_subgoal": self.current_subgoal,
            "completed_milestones": self.completed_milestones,
            "lessons": self.lessons,
            "episodes": self.episodes,
            "history": self.history,
            "step_count": self.step_count,
            "stuck_count": self.stuck_count,
            "last_outcome": self.last_outcome,
            "last_diff_pct": self.last_diff_pct,
        }

    @classmethod
    def from_dict(cls, data: dict, default_goal: str = DEFAULT_GAME_GOAL) -> "AgentMemory":
        return cls(
            grand_goal=str(data.get("grand_goal") or default_goal),
            location=str(data.get("location") or "Đang khám phá"),
            current_subgoal=str(
                data.get("current_subgoal")
                or data.get("notes")
                or "Tiếp tục hành trình trong game."
            ),
            completed_milestones=list(data.get("completed_milestones", []))[-12:],
            lessons=list(data.get("lessons", []))[-5:],
            episodes=list(data.get("episodes", []))[-5:],
            history=list(data.get("history", []))[-16:],
            step_count=int(data.get("step_count", 0)),
            stuck_count=int(data.get("stuck_count", 0)),
            last_outcome=str(data.get("last_outcome") or "initial"),
            last_diff_pct=float(data.get("last_diff_pct", 0.0)),
        )


def _sanitize_actions(raw_actions: Any) -> List[str]:
    if not isinstance(raw_actions, list):
        return ["A"]
    actions = [
        str(btn).strip().upper()
        for btn in raw_actions
        if str(btn).strip().upper() in VALID_BUTTONS
    ][:5]
    return actions or ["A"]


def _word_tokens(text: str) -> Set[str]:
    return {tok for tok in re.findall(r"\w+", text.lower()) if len(tok) >= 2}


def _is_near_duplicate(text: str, existing: List[str], threshold: float = 0.65) -> bool:
    t_new = _word_tokens(text)
    if not t_new:
        return True
    for old in existing:
        t_old = _word_tokens(old)
        if not t_old:
            continue
        if (len(t_new & t_old) / len(t_new | t_old)) >= threshold:
            return True
    return False


def _parse_decision_json(
    raw_text: str,
    fallback_location: str,
    fallback_subgoal: str,
) -> AgentDecision:
    """Extract structured JSON decision from LLM output safely."""
    match = re.search(r"\{.*\}", raw_text, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(0))
            thought = str(data.get("thought", "")).strip()
            screen_type = str(data.get("screen_type", "overworld")).strip().lower() or "overworld"
            location = str(data.get("location", "")).strip() or fallback_location
            subgoal = (
                str(data.get("current_subgoal") or data.get("notes") or "").strip()
                or fallback_subgoal
            )
            milestone = str(data.get("completed_milestone", "")).strip()
            lesson = str(data.get("lesson", "")).strip()
            actions = _sanitize_actions(data.get("actions", ["A"]))
            if not thought:
                thought = "Để xem bước tiếp theo nên đi đâu nào..."
            return AgentDecision(
                thought=thought,
                location=location,
                current_subgoal=subgoal,
                actions=actions,
                screen_type=screen_type,
                completed_milestone=milestone,
                lesson=lesson,
            )
        except json.JSONDecodeError:
            pass

    return AgentDecision(
        thought="Ủa não hơi lag xíu, thử bấm A xem có gì xảy ra không!",
        location=fallback_location,
        current_subgoal=fallback_subgoal,
        actions=["A"],
    )


def _truncate(text: str, max_chars: int) -> str:
    clean = " ".join(str(text).split())
    if len(clean) <= max_chars:
        return clean
    return clean[: max_chars - 1].rstrip() + "…"


def build_system_prompt(grand_goal: str) -> str:
    """Keep the entire system message static across turns for prefix KV-cache reuse."""
    goal = _truncate(grand_goal or DEFAULT_GAME_GOAL, 220)
    return f"{SYSTEM_PROMPT}\n\nMục tiêu hoàn thành game: {goal}"


def format_memory_prompt(memory: AgentMemory, is_stuck: bool) -> str:
    """Build a strictly budgeted 3-tier prompt ordered semi-static -> volatile."""
    milestones_str = (
        "\n".join(f"  - {_truncate(m, 60)}" for m in memory.completed_milestones[-6:])
        if memory.completed_milestones
        else "  - (Chưa có)"
    )
    knowledge_items = memory.retrieved_knowledge[:4] or [
        f"[{memory.location}] {l}" for l in memory.lessons[-4:]
    ]
    lessons_str = (
        "\n".join(f"  - {_truncate(item, 95)}" for item in knowledge_items[:4])
        if knowledge_items
        else "  - (Chưa có)"
    )
    if memory.episodes:
        ep_lines = []
        for ep in memory.episodes[-4:]:
            acts = ",".join(ep.get("actions", []))
            outcome = ep.get("outcome", "ok")
            loc = _truncate(ep.get("location", "?"), 24)
            thought = _truncate(ep.get("thought", ""), 60)
            ep_lines.append(
                f"  #{ep.get('step', '?')} [{loc}] Nút=[{acts}] ({outcome}) | {thought}"
            )
        episodes_str = "\n".join(ep_lines)
    else:
        episodes_str = "  - (Lượt đầu tiên)"

    outcome_map = {
        "blocked": f"BỊ CHẶN (ảnh chỉ đổi {memory.last_diff_pct:.1f}% -> nút vừa bấm vô ích)",
        "moved": f"ĐÃ DI CHUYỂN/TƯƠNG TÁC (ảnh đổi {memory.last_diff_pct:.1f}%)",
        "scene_change": f"CHUYỂN CẢNH MỚI (ảnh đổi {memory.last_diff_pct:.1f}%!)",
        "initial": "Lượt khởi đầu",
    }
    feedback_line = outcome_map.get(memory.last_outcome, f"Đổi {memory.last_diff_pct:.1f}%")

    stuck_hint = (
        f"\n⚠️ KẸT ĐƯỜNG ({memory.stuck_count} lượt không đổi): "
        "Đổi hướng khác hoặc bấm B / START!"
        if is_stuck
        else ""
    )

    return (
        f"Kết quả đo thực tế lượt trước: {feedback_line}\n"
        f"Cột mốc đã xong:\n{milestones_str}\n"
        f"Kiến thức & Lối ra tự học (RAG):\n{lessons_str}\n"
        f"Vị trí: {_truncate(memory.location, 48)} | "
        f"Mục tiêu gần: {_truncate(memory.current_subgoal, 80)}\n"
        f"4 lượt gần nhất:\n{episodes_str}"
        f"{stuck_hint}\n"
        f"[Lượt #{memory.step_count + 1}] Nhìn ảnh lưới A1-C3 và trả về JSON."
    )


class BaseGameAgent:
    """Shared 3-tier memory, anti-stuck tracking, and prompt formatting."""

    def __init__(
        self,
        game_goal: str = DEFAULT_GAME_GOAL,
        anti_stuck_threshold: int = 3,
        max_history: int = 8,
        knowledge_base: Optional[SelfLearningKnowledgeBase] = None,
    ) -> None:
        self.memory = AgentMemory(grand_goal=game_goal)
        self.anti_stuck_threshold = anti_stuck_threshold
        self.max_history = max_history
        self.knowledge_base = knowledge_base
        self._prev_frame: Optional[Image.Image] = None
        self._last_actions: List[str] = []
        self._last_location: str = ""

    def refresh_retrieved_knowledge(self) -> List[str]:
        if self.knowledge_base is not None:
            self.memory.retrieved_knowledge = self.knowledge_base.retrieve(
                self.memory.location,
                self.memory.current_subgoal,
                limit=4,
            )
        else:
            self.memory.retrieved_knowledge = [
                f"[{self.memory.location}] {l}" for l in self.memory.lessons[-4:]
            ]
        return self.memory.retrieved_knowledge

    def observe_frame(self, frame: Image.Image) -> Tuple[bool, str, float]:
        """Measure visual delta from previous turn and ground past actions in reality."""
        outcome, ratio = classify_visual_delta(self._prev_frame, frame)
        self.memory.last_outcome = outcome
        self.memory.last_diff_pct = round(ratio * 100.0, 1)

        if self.memory.episodes:
            self.memory.episodes[-1]["outcome"] = outcome

        if self.knowledge_base is not None and self._last_actions and outcome == "blocked":
            act_str = ",".join(self._last_actions)
            self.knowledge_base.record_rule(
                self._last_location or self.memory.location,
                self.memory.current_subgoal,
                self._last_actions,
                "blocked",
                f"Bấm {act_str} bị chặn, không đổi hình",
                self.memory.step_count,
            )

        if outcome == "blocked":
            self.memory.stuck_count += 1
        else:
            self.memory.stuck_count = 0

        self._prev_frame = frame.copy()
        return self.memory.stuck_count >= self.anti_stuck_threshold, outcome, ratio

    def build_user_prompt(self, is_stuck: bool) -> str:
        return format_memory_prompt(self.memory, is_stuck)

    def _apply_anti_stuck_override(self, decision: AgentDecision) -> AgentDecision:
        """Break memory echo loops by forcing directional exploration when stuck."""
        if not decision.is_stuck:
            return decision

        prev_actions = self.memory.episodes[-1].get("actions", []) if self.memory.episodes else []
        only_non_dir = all(btn not in _DIRECTIONAL_BUTTONS for btn in decision.actions)
        if decision.actions == prev_actions or only_non_dir:
            pattern = _EXPLORE_PATTERNS[self.memory.step_count % len(_EXPLORE_PATTERNS)]
            decision.actions = list(pattern)
            decision.thought = "Bị kẹt chỗ cũ rồi, mình thử đi hướng khác khám phá xem sao!"
            decision.lesson = ""
        return decision

    def record_decision(self, decision: AgentDecision, observed_outcome: str = "moved") -> None:
        self.memory.step_count += 1
        prev_location = self._last_location or self.memory.location
        self.memory.location = decision.location
        self.memory.current_subgoal = decision.current_subgoal

        if (
            decision.completed_milestone
            and decision.completed_milestone not in self.memory.completed_milestones
        ):
            self.memory.completed_milestones.append(decision.completed_milestone)
            self.memory.completed_milestones = self.memory.completed_milestones[-12:]

        should_reflect = (
            observed_outcome in ("scene_change", "blocked") or self.memory.step_count % 5 == 0
        )

        if (
            should_reflect
            and decision.lesson
            and not _is_near_duplicate(decision.lesson, self.memory.lessons)
        ):
            self.memory.lessons.append(decision.lesson)
            self.memory.lessons = self.memory.lessons[-5:]

        if self.knowledge_base is not None:
            if observed_outcome == "scene_change" and self._last_actions and prev_location:
                self.knowledge_base.record_transition(
                    prev_location, decision.location, self._last_actions, self.memory.step_count
                )
                self.knowledge_base.record_rule(
                    prev_location,
                    decision.current_subgoal,
                    self._last_actions,
                    "scene_change",
                    f"Đi {','.join(self._last_actions)} chuyển sang [{decision.location}]",
                    self.memory.step_count,
                )
            if should_reflect and decision.lesson:
                self.knowledge_base.record_rule(
                    decision.location,
                    decision.current_subgoal,
                    decision.actions,
                    observed_outcome if observed_outcome != "initial" else "moved",
                    decision.lesson,
                    self.memory.step_count,
                )
            if decision.completed_milestone:
                self.knowledge_base.record_rule(
                    decision.location,
                    decision.current_subgoal,
                    decision.actions,
                    "scene_change",
                    f"Đã hoàn thành cột mốc: {decision.completed_milestone}",
                    self.memory.step_count,
                )

        self.memory.episodes.append(
            {
                "step": self.memory.step_count,
                "location": decision.location,
                "actions": decision.actions,
                "thought": decision.thought[:90],
                "outcome": "stuck" if decision.is_stuck else observed_outcome,
            }
        )
        self.memory.episodes = self.memory.episodes[-5:]

        self.memory.history.extend(decision.actions)
        self.memory.history = self.memory.history[-self.max_history * 2:]
        self._last_actions = list(decision.actions)
        self._last_location = decision.location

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
        is_stuck, outcome, _ = self.observe_frame(frame)
        if is_stuck:
            actions = [random.choice(["LEFT", "RIGHT", "B"])]
            thought = "Ôi kẹt tường rồi! Để mình quay xe đi hướng khác thử."
            lesson = "Hướng vừa rồi bị kẹt, cần rẽ sang hướng khác."
        else:
            actions = random.choices(["UP", "DOWN", "LEFT", "RIGHT", "A"], k=3)
            thought = random.choice(self._SAMPLE_THOUGHTS)
            lesson = ""
        decision = AgentDecision(
            thought=thought,
            location=self.memory.location,
            current_subgoal=self.memory.current_subgoal,
            actions=actions,
            lesson=lesson,
            is_stuck=is_stuck,
        )
        self.record_decision(decision, observed_outcome=outcome)
        return decision


class QwenVLGameAgent(BaseGameAgent):
    """Qwen2.5-VL-7B-Instruct agent quantized in 4-bit with bounded vision tokens & SDPA."""

    def __init__(
        self,
        model_id: str = "Qwen/Qwen2.5-VL-7B-Instruct",
        game_goal: str = DEFAULT_GAME_GOAL,
        anti_stuck_threshold: int = 2,
        max_history: int = 8,
        knowledge_base: Optional[SelfLearningKnowledgeBase] = None,
        min_pixels: int = 160 * 144,
        max_pixels: int = 320 * 288,
    ) -> None:
        super().__init__(
            game_goal=game_goal,
            anti_stuck_threshold=anti_stuck_threshold,
            max_history=max_history,
            knowledge_base=knowledge_base,
        )
        import torch
        from transformers import AutoProcessor, BitsAndBytesConfig, Qwen2_5_VLForConditionalGeneration

        self.min_pixels = min_pixels
        self.max_pixels = max_pixels

        use_bf16 = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
        compute_dtype = torch.bfloat16 if use_bf16 else torch.float16
        self.compute_dtype_name = "bfloat16" if use_bf16 else "float16"

        bnb_config = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_compute_dtype=compute_dtype,
            bnb_4bit_use_double_quant=True,
            bnb_4bit_quant_type="nf4",
        )
        self.processor = AutoProcessor.from_pretrained(
            model_id,
            min_pixels=min_pixels,
            max_pixels=max_pixels,
        )

        self.attn_impl = "sdpa"
        try:
            self.model = Qwen2_5_VLForConditionalGeneration.from_pretrained(
                model_id,
                quantization_config=bnb_config,
                device_map="auto",
                attn_implementation="sdpa",
            )
        except Exception:
            self.attn_impl = "eager"
            self.model = Qwen2_5_VLForConditionalGeneration.from_pretrained(
                model_id,
                quantization_config=bnb_config,
                device_map="auto",
            )
        self.model.eval()

    def decide(
        self,
        frame: Image.Image,
        skip_frame_prep: bool = False,
        skip_delta_update: bool = False,
    ) -> AgentDecision:
        import torch
        from qwen_vl_utils import process_vision_info

        t0 = time.perf_counter()
        if skip_delta_update:
            is_stuck = self.memory.stuck_count >= self.anti_stuck_threshold
            outcome = self.memory.last_outcome
        else:
            is_stuck, outcome, _ = self.observe_frame(frame)
        vision_frame = frame.convert("RGB") if skip_frame_prep else prepare_ai_vision_frame(frame, draw_grid=True)
        if self.knowledge_base is not None:
            self.refresh_retrieved_knowledge()
        system_text = build_system_prompt(self.memory.grand_goal)
        user_text = self.build_user_prompt(is_stuck)

        messages = [
            {"role": "system", "content": [{"type": "text", "text": system_text}]},
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": vision_frame},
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

        with torch.inference_mode():
            generated_ids = self.model.generate(
                **inputs,
                max_new_tokens=180,
                do_sample=True,
                temperature=0.6,
                use_cache=True,
            )

        in_tokens = int(inputs.input_ids.shape[1])
        out_tokens = int(generated_ids.shape[1] - in_tokens)
        dt = time.perf_counter() - t0
        print(f"[QwenVL] in={in_tokens} out={out_tokens} tok in {dt:.2f}s", flush=True)

        trimmed = [
            out_ids[len(in_ids):]
            for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
        ]
        raw_output = self.processor.batch_decode(
            trimmed, skip_special_tokens=True, clean_up_tokenization_spaces=False
        )[0]

        decision = _parse_decision_json(
            raw_output,
            fallback_location=self.memory.location,
            fallback_subgoal=self.memory.current_subgoal,
        )
        decision.is_stuck = is_stuck
        decision = self._apply_anti_stuck_override(decision)
        self.record_decision(decision, observed_outcome=outcome)
        return decision


class RemoteColabAgent(BaseGameAgent):
    """Calls a remote Qwen2.5-VL FastAPI server running on Google Colab."""

    def __init__(
        self,
        api_url: str,
        game_goal: str = DEFAULT_GAME_GOAL,
        anti_stuck_threshold: int = 3,
        max_history: int = 8,
        timeout: int = 30,
        knowledge_base: Optional[SelfLearningKnowledgeBase] = None,
    ) -> None:
        super().__init__(
            game_goal=game_goal,
            anti_stuck_threshold=anti_stuck_threshold,
            max_history=max_history,
            knowledge_base=knowledge_base,
        )
        self.api_url = api_url.rstrip("/")
        self.timeout = timeout

    def decide(self, frame: Image.Image) -> AgentDecision:
        import requests

        is_stuck, outcome, _ = self.observe_frame(frame)
        retrieved = self.refresh_retrieved_knowledge()
        vision_frame = prepare_ai_vision_frame(frame, draw_grid=True)
        buf = io.BytesIO()
        vision_frame.save(buf, format="PNG")
        img_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        payload = {
            "image_b64": img_b64,
            "grand_goal": self.memory.grand_goal,
            "location": self.memory.location,
            "current_subgoal": self.memory.current_subgoal,
            "completed_milestones": self.memory.completed_milestones,
            "lessons": self.memory.lessons,
            "retrieved_knowledge": retrieved,
            "episodes": self.memory.episodes,
            "step_count": self.memory.step_count,
            "stuck_count": self.memory.stuck_count,
            "last_outcome": self.memory.last_outcome,
            "last_diff_pct": self.memory.last_diff_pct,
            "is_stuck": is_stuck,
        }
        try:
            resp = requests.post(f"{self.api_url}/decide", json=payload, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            decision = AgentDecision(
                thought=str(data.get("thought") or "Đang suy nghĩ nước đi tiếp theo..."),
                location=str(data.get("location") or self.memory.location),
                current_subgoal=str(
                    data.get("current_subgoal") or data.get("notes") or self.memory.current_subgoal
                ),
                actions=_sanitize_actions(data.get("actions", ["A"])),
                screen_type=str(data.get("screen_type", "overworld")).strip().lower() or "overworld",
                completed_milestone=str(data.get("completed_milestone", "")).strip(),
                lesson=str(data.get("lesson", "")).strip(),
                is_stuck=is_stuck,
            )
        except Exception as exc:
            print(f"[RemoteColabAgent] Request failed ({exc}), using fallback action.")
            decision = AgentDecision(
                thought="Mạng nối tới Colab hơi lag xíu, mình thử bấm A xem sao!",
                location=self.memory.location,
                current_subgoal=self.memory.current_subgoal,
                actions=["A"],
                is_stuck=is_stuck,
            )

        decision = self._apply_anti_stuck_override(decision)
        self.record_decision(decision, observed_outcome=outcome)
        return decision
