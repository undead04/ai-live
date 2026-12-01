"""Generic game-playing LLM agent with rolling memory and self-learning knowledge base."""

from dataclasses import dataclass, field
import time
from typing import Any, Dict, List, Optional
from PIL import Image

from src.knowledge import SelfLearningKnowledgeBase
from src.llm import BaseLLMClient, image_to_data_url, parse_json_loose

DEFAULT_GAME_GOAL = (
    "Thắng càng nhiều trận đấu Pokémon càng tốt, học từ mỗi trận để chơi giỏi hơn."
)

DEFAULT_SYSTEM_PROMPT = """Bạn là AI VTuber đang thi đấu Pokémon chiến thuật.

NHIỆM VỤ:
- Đọc kỹ tình huống trận đấu, kinh nghiệm đã học và danh sách LEGAL_ACTIONS.
- Chọn CHÍNH XÁC 1 hành động hợp lệ từ danh sách LEGAL_ACTIONS (copy nguyên văn).
- Chỉ bình luận về trận đấu, vui nhộn và tự nhiên bằng tiếng Việt.

Trả về DUY NHẤT 1 JSON hợp lệ:
{
  "thought": "1 câu bình luận tiếng Việt dí dỏm (<=20 từ)",
  "action": "<chính xác 1 mục trong LEGAL_ACTIONS>",
  "subgoal": "mục tiêu chiến thuật trước mắt (<=10 từ)",
  "lesson": "bài học chiến thuật thật sự mới hoặc \"\""
}"""


@dataclass
class AgentDecision:
    thought: str
    action: str
    lesson: str = ""
    subgoal: str = ""
    model: str = ""
    used_thinking: bool = False
    raw: str = ""


@dataclass
class AgentMemory:
    grand_goal: str = DEFAULT_GAME_GOAL
    current_subgoal: str = ""
    session_turns: List[Dict[str, str]] = field(default_factory=list)
    session_summary: str = ""
    lessons: List[str] = field(default_factory=list)
    history: List[str] = field(default_factory=list)
    step_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "grand_goal": self.grand_goal,
            "current_subgoal": self.current_subgoal,
            "session_turns": self.session_turns[-10:],
            "session_summary": self.session_summary,
            "lessons": self.lessons[-5:],
            "history": self.history[-16:],
            "step_count": self.step_count,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any], default_goal: str = DEFAULT_GAME_GOAL) -> "AgentMemory":
        raw_turns = data.get("session_turns") or []
        clean_turns: List[Dict[str, str]] = []
        for item in raw_turns[-10:]:
            if isinstance(item, dict) and ("user" in item or "assistant" in item):
                clean_turns.append(
                    {
                        "user": str(item.get("user") or ""),
                        "assistant": str(item.get("assistant") or ""),
                    }
                )
        return cls(
            grand_goal=str(data.get("grand_goal") or default_goal),
            current_subgoal=str(data.get("current_subgoal") or data.get("notes") or ""),
            session_turns=clean_turns,
            session_summary=str(data.get("session_summary") or ""),
            lessons=[str(x) for x in (data.get("lessons") or [])[-5:] if x],
            history=[str(x) for x in (data.get("history") or [])[-16:] if x],
            step_count=int(data.get("step_count") or 0),
        )


def _match_legal_action(candidate: str, legal_actions: List[str]) -> Optional[str]:
    clean = candidate.strip()
    if not clean:
        return None
    if clean in legal_actions:
        return clean
    lower_map = {act.lower(): act for act in legal_actions}
    return lower_map.get(clean.lower())


def _truncate(text: str, max_chars: int) -> str:
    clean = " ".join(str(text).split())
    if len(clean) <= max_chars:
        return clean
    return clean[: max_chars - 1].rstrip() + "…"


class GameAgent:
    """Decision-making agent connecting a BaseLLMClient, rolling memory, and Knowledge Base."""

    def __init__(
        self,
        llm: BaseLLMClient,
        knowledge_base: Optional[SelfLearningKnowledgeBase] = None,
        game_goal: str = DEFAULT_GAME_GOAL,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
        topic: str = "battle",
    ) -> None:
        self.llm = llm
        self.knowledge_base = knowledge_base
        self.system_prompt = system_prompt
        self.topic = topic
        self.memory = AgentMemory(grand_goal=game_goal)

    def _build_messages(
        self,
        observation_text: str,
        legal_actions: List[str],
        recalled: List[str],
        image: Optional[Image.Image],
    ) -> List[Dict[str, Any]]:
        messages: List[Dict[str, Any]] = [{"role": "system", "content": self.system_prompt}]

        if self.memory.session_summary:
            messages.append(
                {
                    "role": "user",
                    "content": f"Tóm tắt các lượt trước: {self.memory.session_summary}",
                }
            )
            messages.append({"role": "assistant", "content": "Đã hiểu bối cảnh trước đó."})

        for turn in self.memory.session_turns[-4:]:
            if turn.get("user") and turn.get("assistant"):
                messages.append({"role": "user", "content": turn["user"]})
                messages.append({"role": "assistant", "content": turn["assistant"]})

        parts = [f"Mục tiêu chính: {self.memory.grand_goal}"]
        if self.memory.current_subgoal:
            parts.append(f"Mục tiêu trước mắt: {self.memory.current_subgoal}")
        if recalled:
            parts.append("KINH NGHIỆM ĐÃ HỌC:\n" + "\n".join(f"- {item}" for item in recalled))
        if self.memory.history:
            parts.append("Nước đi gần đây: " + " -> ".join(self.memory.history[-4:]))
        parts.append(f"Trạng thái hiện tại:\n{observation_text}")
        parts.append("LEGAL_ACTIONS: " + " | ".join(legal_actions))
        user_text = "\n\n".join(parts)

        if image is not None:
            content: Any = [
                {"type": "image_url", "image_url": {"url": image_to_data_url(image)}},
                {"type": "text", "text": user_text},
            ]
        else:
            content = user_text

        messages.append({"role": "user", "content": content})
        return messages

    def _record_turn(self, observation_text: str, decision: AgentDecision) -> None:
        compact_user = f"Trạng thái: {_truncate(observation_text, 180)} | Chọn: {decision.action}"
        compact_assistant = (
            f'{{"action": "{decision.action}", "thought": "{_truncate(decision.thought, 90)}"}}'
        )
        self.memory.session_turns.append({"user": compact_user, "assistant": compact_assistant})
        if len(self.memory.session_turns) > 10:
            evicted = self.memory.session_turns[:-10]
            self.memory.session_turns = self.memory.session_turns[-10:]
            evicted_note = "; ".join(t["user"] for t in evicted[-3:])
            self.memory.session_summary = _truncate(
                f"{self.memory.session_summary} | {evicted_note}".strip(" |"),
                260,
            )

        if decision.subgoal:
            self.memory.current_subgoal = decision.subgoal
        self.memory.history.append(decision.action)
        self.memory.history = self.memory.history[-16:]
        self.memory.step_count += 1

        if decision.lesson and self.knowledge_base is not None:
            self.knowledge_base.record_lesson(
                topic=self.topic,
                situation=observation_text[:200],
                content=decision.lesson,
                outcome="reflection",
                step=self.memory.step_count,
            )
            if decision.lesson not in self.memory.lessons:
                self.memory.lessons.append(decision.lesson)
                self.memory.lessons = self.memory.lessons[-5:]

    def decide(
        self,
        observation_text: str,
        legal_actions: List[str],
        image: Optional[Image.Image] = None,
        enable_thinking: bool = False,
    ) -> AgentDecision:
        if not legal_actions:
            raise ValueError("legal_actions must not be empty.")

        recalled = (
            self.knowledge_base.retrieve(self.topic, observation_text, limit=4)
            if self.knowledge_base is not None
            else []
        )
        messages = self._build_messages(observation_text, legal_actions, recalled, image)

        raw_text = ""
        used_thinking = False
        model_name = getattr(self.llm, "model_id", "")

        try:
            result = self.llm.chat(
                messages,
                json_mode=True,
                enable_thinking=enable_thinking,
                max_tokens=256,
                tier="smart" if enable_thinking else "fast",
            )
            raw_text = result.text
            used_thinking = result.used_thinking
            model_name = result.model or model_name
            data = parse_json_loose(raw_text)

            raw_action = str(data.get("action") or "")
            matched = _match_legal_action(raw_action, legal_actions)
            thought = str(data.get("thought") or "").strip()
            subgoal = str(data.get("subgoal") or data.get("current_subgoal") or "").strip()
            lesson = str(data.get("lesson") or "").strip()

            if matched is None:
                matched = legal_actions[0]
                if not thought:
                    thought = f"Đầu ra chưa khớp lựa chọn, đánh an toàn bằng {matched}!"
                else:
                    thought = f"{thought} (chọn mặc định {matched})"
            elif not thought:
                thought = f"Quyết định tung {matched} ngay lượt này!"

            decision = AgentDecision(
                thought=thought,
                action=matched,
                lesson=lesson,
                subgoal=subgoal,
                model=model_name,
                used_thinking=used_thinking,
                raw=raw_text,
            )
        except Exception as exc:
            print(f"[GameAgent] LLM error ({exc}), falling back to {legal_actions[0]}", flush=True)
            decision = AgentDecision(
                thought=f"Kết nối AI hơi lag xíu, chọn nhanh {legal_actions[0]}!",
                action=legal_actions[0],
                model=model_name,
                used_thinking=False,
                raw=raw_text,
            )

        self._record_turn(observation_text, decision)
        return decision

    def learn_from_result(self, summary: str, won: bool) -> None:
        """Record an episode outcome lesson and reinforce or decay recent tactical lessons."""
        outcome_label = "Thắng" if won else "Thua"
        lesson_text = f"{outcome_label} trận: {_truncate(summary, 160)}"
        if self.knowledge_base is not None:
            self.knowledge_base.record_lesson(
                topic=self.topic,
                situation="Kết quả trận đấu",
                content=lesson_text,
                outcome="reflection",
                step=self.memory.step_count,
            )
            self.knowledge_base.reinforce_recent(self.topic, 0.5 if won else -0.5)
        if lesson_text not in self.memory.lessons:
            self.memory.lessons.append(lesson_text)
            self.memory.lessons = self.memory.lessons[-5:]
