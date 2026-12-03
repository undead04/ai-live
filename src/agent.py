"""Generic game-playing LLM agent with rolling memory and self-learning knowledge base."""

from dataclasses import dataclass, field
import functools
import json
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple
from PIL import Image

from src.knowledge import VALID_LESSON_TAGS, SelfLearningKnowledgeBase, _normalize_tag
from src.llm import BaseLLMClient, image_to_data_url, parse_json_loose
from src.persona import DEFAULT_PERSONA, build_system_prompt

DEFAULT_GAME_GOAL = (
    "Thắng càng nhiều trận đấu Pokémon càng tốt, học từ mỗi trận để chơi giỏi hơn."
)

DEFAULT_SYSTEM_PROMPT = build_system_prompt(DEFAULT_PERSONA)


@dataclass
class AgentDecision:
    thought: str
    action: str
    lesson: str = ""
    subgoal: str = ""
    model: str = ""
    used_thinking: bool = False
    raw: str = ""
    used_fallback: bool = False
    retry_count: int = 0
    validation_errors: List[str] = field(default_factory=list)
    retrieved_rules: List[str] = field(default_factory=list)


@dataclass
class AgentMemory:
    grand_goal: str = DEFAULT_GAME_GOAL
    current_subgoal: str = ""
    team_plan: Dict[str, Any] = field(default_factory=dict)
    team_plan_version: int = 0
    team_plan_history: List[Dict[str, Any]] = field(default_factory=list)
    session_turns: List[Dict[str, str]] = field(default_factory=list)
    session_summary: str = ""
    lessons: List[str] = field(default_factory=list)
    history: List[str] = field(default_factory=list)
    step_count: int = 0
    episode_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "grand_goal": self.grand_goal,
            "current_subgoal": self.current_subgoal,
            "team_plan": dict(self.team_plan),
            "team_plan_version": self.team_plan_version,
            "team_plan_history": list(self.team_plan_history[-4:]),
            "session_turns": self.session_turns[-16:],
            "session_summary": self.session_summary,
            "lessons": self.lessons[-5:],
            "history": self.history[-24:],
            "step_count": self.step_count,
            "episode_id": self.episode_id,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any], default_goal: str = DEFAULT_GAME_GOAL) -> "AgentMemory":
        raw_turns = data.get("session_turns") or []
        clean_turns: List[Dict[str, str]] = []
        for item in raw_turns[-16:]:
            if isinstance(item, dict) and ("user" in item or "assistant" in item):
                clean_turns.append(
                    {
                        "user": str(item.get("user") or ""),
                        "assistant": str(item.get("assistant") or ""),
                    }
                )
        raw_plan = data.get("team_plan")
        clean_plan = dict(raw_plan) if isinstance(raw_plan, dict) else {}
        raw_hist = data.get("team_plan_history") or []
        clean_hist = [dict(x) for x in raw_hist[-4:] if isinstance(x, dict)]
        return cls(
            grand_goal=str(data.get("grand_goal") or default_goal),
            current_subgoal=str(data.get("current_subgoal") or data.get("notes") or ""),
            team_plan=clean_plan,
            team_plan_version=int(data.get("team_plan_version") or 0),
            team_plan_history=clean_hist,
            session_turns=clean_turns,
            session_summary=str(data.get("session_summary") or ""),
            lessons=[str(x) for x in (data.get("lessons") or [])[-5:] if x],
            history=[str(x) for x in (data.get("history") or [])[-24:] if x],
            step_count=int(data.get("step_count") or 0),
            episode_id=str(data.get("episode_id") or ""),
        )


def _norm_action_part(val: str) -> str:
    return re.sub(r"[^a-z0-9+]", "", (val or "").lower())


def _action_norm_key(act: str) -> str:
    if ":" in act:
        pfx, rest = act.split(":", 1)
        return f"{pfx.strip().lower()}:{_norm_action_part(rest)}"
    return _norm_action_part(act)


def _match_legal_action(candidate: str, legal_actions: List[str]) -> Optional[str]:
    clean = candidate.strip()
    if not clean:
        return None
    if clean in legal_actions:
        return clean
    lower_map = {act.lower(): act for act in legal_actions}
    if clean.lower() in lower_map:
        return lower_map[clean.lower()]

    norm_map = {_action_norm_key(act): act for act in legal_actions}
    if ":" in clean:
        norm_full = _action_norm_key(clean)
        return norm_map.get(norm_full)

    bare = _norm_action_part(clean)
    if not bare:
        return None
    for candidate_key in (f"move:{bare}", f"switch:{bare}", bare):
        if candidate_key in norm_map:
            return norm_map[candidate_key]
    return None


def _validate_decision_payload(
    data: Dict[str, Any],
    legal_actions: List[str],
    *,
    replan_active: bool = False,
    allow_missing_team_plan: bool = False,
) -> List[str]:
    """Validate parsed LLM JSON payload for legal action, clean Vietnamese thought, and optional team_plan."""
    errors: List[str] = []
    raw_action = str(data.get("action") or "").strip()
    if _match_legal_action(raw_action, legal_actions) is None:
        errors.append(f"action '{raw_action}' không nằm trong LEGAL_ACTIONS")

    thought = str(data.get("thought") or "").strip()
    if len(thought) < 5:
        errors.append("thought rỗng hoặc quá ngắn (cần >=5 ký tự)")
    elif re.search(r"[\u4e00-\u9fff]", thought):
        errors.append("thought chứa ký tự tiếng Trung (chỉ dùng tiếng Việt)")

    if replan_active and not allow_missing_team_plan:
        if not _normalize_team_plan(data.get("team_plan")):
            errors.append("thiếu team_plan hợp lệ (cần win_con, pivot_support, sack, strategy)")

    return errors


def _truncate(text: str, max_chars: int) -> str:
    clean = " ".join(str(text).split())
    if len(clean) <= max_chars:
        return clean
    return clean[: max_chars - 1].rstrip() + "…"


_TYPE_TOKENS = {
    "fire", "water", "grass", "electric", "ground", "flying", "bug", "fighting",
    "fairy", "psychic", "steel", "dark", "ghost", "dragon", "ice", "rock",
    "poison", "normal", "nước", "lửa", "đất", "cỏ", "điện", "bay", "băng",
    "đá", "thép", "ma", "rồng", "tiên", "độc", "côn", "giác", "tâm", "bóng",
}

_CLAIM_KEYWORDS = (
    "type", "hệ", "hủy diệt", "huỷ diệt", "vũ khí", "khắc",
    "mạnh với", "yếu với", "hiệu quả", "x2", "x4", "chống lại",
)


_BLATANT_TYPE_SPAM = (
    "vũ khí", "hủy diệt", "huỷ diệt", "hiệu quả kép", "type là",
)

_MECHANIC_KEYWORDS = {
    "ability", "item", "hazard", "stealth", "spikes", "toxicspikes", "stickyweb",
    "boots", "heavydutyboots", "choice", "scarf", "band", "specs", "leftovers",
    "lifeorb", "regenerator", "levitate", "unaware", "intimidate", "flashfire",
    "waterabsorb", "stormdrain", "protect", "substitute", "tera", "trick",
    "tailwind", "setup", "pivot", "priority", "bẫy", "hồi máu", "tốc độ",
    "ưu tiên", "archetype", "stall", "offense", "willowisp", "thunderwave", "toxic",
}


def _is_type_chart_claim(text: str) -> bool:
    """Reject generic type-matchup spam while keeping real mechanics/ability/item/hazard lessons."""
    lower = (text or "").lower()
    if not lower.strip():
        return False
    if any(marker in lower for marker in _BLATANT_TYPE_SPAM):
        return True
    tokens = set(re.findall(r"\w+", lower))
    if tokens & _MECHANIC_KEYWORDS:
        return False
    type_hits = len(tokens & _TYPE_TOKENS)
    return type_hits >= 2 or (type_hits >= 1 and any(kw in lower for kw in _CLAIM_KEYWORDS))


_GARBAGE_EXACT = {"mặc định", "mac dinh", "không có", "khong co", "none", "n/a", "null", "empty"}
_ANTI_PATTERN_SUBSTRINGS = (
    "đổi pokémon thường xuyên",
    "đổi pokemon thường xuyên",
)
_RAND_SETS_PATH = Path(__file__).resolve().parent.parent / "data" / "showdown" / "randbats_gen9_sets.json"


@functools.lru_cache(maxsize=1)
def _load_species_vocab() -> Set[str]:
    """Load normalized Pokémon species tokens (>=4 chars) to block species-specific lessons."""
    try:
        raw = json.loads(_RAND_SETS_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {str(k).lower() for k in raw.keys() if len(str(k)) >= 4}
    except (OSError, ValueError, TypeError):
        pass
    return set()


def _contains_pokemon_species(text: str) -> bool:
    """Return True if text names a specific Pokémon species instead of general role/mechanics."""
    vocab = _load_species_vocab()
    if not vocab:
        return False
    tokens = set(re.findall(r"[a-z0-9]+", (text or "").lower()))
    return bool(tokens & vocab)


def _is_garbage_lesson(text: str) -> bool:
    """Reject placeholders, overly short lines, CJK leaks, switch-spam, and species-specific claims."""
    clean = " ".join(str(text or "").split()).strip()
    if len(clean) < 15:
        return True
    lower = clean.lower().strip("\"'.,!?;:")
    if lower in _GARBAGE_EXACT:
        return True
    if re.search(r"[\u4e00-\u9fff]", clean):
        return True
    if any(pat in lower for pat in _ANTI_PATTERN_SUBSTRINGS):
        return True
    if _contains_pokemon_species(clean):
        return True
    return False


def _normalize_species_list(raw: Any) -> List[str]:
    if isinstance(raw, str):
        items = [x.strip() for x in raw.split(",") if x.strip()]
    elif isinstance(raw, list):
        items = [str(x).strip() for x in raw if str(x).strip()]
    else:
        return []
    out: List[str] = []
    for item in items:
        clean = re.sub(r"[^a-z0-9]", "", item.lower())
        if clean and clean not in out:
            out.append(clean)
    return out[:3]


def _normalize_team_plan(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    win_con = _normalize_species_list(raw.get("win_con"))
    pivot_support = _normalize_species_list(raw.get("pivot_support"))
    sack = _normalize_species_list(raw.get("sack"))
    strategy = _truncate(str(raw.get("strategy") or "").strip(), 140)
    if not (win_con or pivot_support or sack or strategy):
        return {}
    return {
        "win_con": win_con,
        "pivot_support": pivot_support,
        "sack": sack,
        "strategy": strategy,
    }


def _format_team_plan(plan: Dict[str, Any]) -> str:
    if not plan:
        return ""
    bits: List[str] = []
    if plan.get("win_con"):
        bits.append("Win-Con (giữ máu): " + ", ".join(plan["win_con"]))
    if plan.get("pivot_support"):
        bits.append("Pivot/Tank: " + ", ".join(plan["pivot_support"]))
    if plan.get("sack"):
        bits.append("Có thể hy sinh: " + ", ".join(plan["sack"]))
    if plan.get("strategy"):
        bits.append("Chiến lược: " + str(plan["strategy"]))
    return " | ".join(bits)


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
        self._episode_lessons: List[Tuple[str, str, str]] = []
        self._episode_retrieved_ids: Set[int] = set()
        self._episode_retrieved_counts: Dict[int, int] = {}
        self.last_reflection_lessons: List[str] = []

    def start_episode(self, episode_id: str) -> None:
        """Reset short-term session memory for a new battle while preserving long-term stats."""
        self.memory.episode_id = str(episode_id or "")
        self.memory.session_turns.clear()
        self.memory.session_summary = ""
        self.memory.history.clear()
        self.memory.current_subgoal = ""
        self.memory.team_plan = {}
        self.memory.team_plan_version = 0
        self.memory.team_plan_history.clear()
        self._episode_lessons.clear()
        self._episode_retrieved_ids.clear()
        self._episode_retrieved_counts.clear()

    def _build_messages(
        self,
        observation_text: str,
        legal_actions: List[str],
        recalled: List[str],
        image: Optional[Image.Image],
        enable_thinking: bool = False,
        native_thinking: bool = False,
        replan_active: bool = False,
        replan_reason: str = "",
        team_profile_line: str = "",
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

        recent_turns = [
            turn for turn in self.memory.session_turns[-2:] if turn.get("user") and turn.get("assistant")
        ]
        for turn in recent_turns:
            messages.append({"role": "user", "content": turn["user"]})
            messages.append({"role": "assistant", "content": turn["assistant"]})

        parts = [f"Mục tiêu chính: {self.memory.grand_goal}"]
        plan_txt = _format_team_plan(self.memory.team_plan)
        if plan_txt:
            parts.append(f"KẾ HOẠCH ĐỘI HÌNH (TEAM PLAN - ĐÃ KHÓA): {plan_txt}")
        if team_profile_line:
            parts.append(team_profile_line)
        if recalled:
            parts.append("KINH NGHIỆM ĐÃ HỌC:\n" + "\n".join(f"- {item}" for item in recalled))
        if self.memory.history:
            parts.append("Nước đi gần đây: " + " -> ".join(self.memory.history[-8:]))
        if recent_turns:
            parts.append(
                'Lưu ý thoại: Đổi cách mở đầu và sắc thái câu "thought" khác 2 lượt trước; '
                "chỉ nhắc x2/x4/OHKO/+tera khi đúng dữ liệu Tầng 1 của nước đi chọn."
            )
        parts.append(f"Trạng thái hiện tại:\n{observation_text}")
        parts.append("LEGAL_ACTIONS: " + " | ".join(legal_actions))
        if replan_active:
            why = f" ({replan_reason})" if replan_reason else ""
            parts.append(
                f'(CẬP NHẬT TEAM PLAN{why}: ngoài "action", "thought", '
                'hãy thêm "team_plan": {"win_con": ["<tên pokémon chủ lực>"], '
                '"pivot_support": ["<tên tank/support>"], "sack": ["<tên có thể hy sinh>"], '
                '"strategy": "1 câu kế hoạch tổng quát"}.)'
            )
        if enable_thinking:
            if native_thinking:
                parts.append("(Suy luận NGẮN GỌN tối đa 2-3 câu trong phần suy nghĩ rồi xuất JSON ngay.)")
            else:
                parts.append(
                    '(Lượt bước ngoặt: trả về JSON xuất "action" và "thought" TRƯỚC, '
                    'sau đó thêm "analysis" thật ngắn 1-2 câu (<=25 từ) phân tích kèo/tốc độ/Tera.)'
                )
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
        compact_user = f"Lượt {self.memory.step_count + 1}: chọn {decision.action}"
        compact_assistant = (
            f'{{"action": "{decision.action}", "thought": "{_truncate(decision.thought, 90)}"}}'
        )
        self.memory.session_turns.append({"user": compact_user, "assistant": compact_assistant})
        if len(self.memory.session_turns) > 16:
            evicted = self.memory.session_turns[:-16]
            self.memory.session_turns = self.memory.session_turns[-16:]
            evicted_note = "; ".join(t["user"] for t in evicted[-4:])
            self.memory.session_summary = _truncate(
                f"{self.memory.session_summary} | {evicted_note}".strip(" |"),
                900,
            )

        if decision.subgoal:
            self.memory.current_subgoal = decision.subgoal
        self.memory.history.append(decision.action)
        self.memory.history = self.memory.history[-24:]
        self.memory.step_count += 1

        if decision.lesson and not _is_type_chart_claim(decision.lesson) and not _is_garbage_lesson(decision.lesson):
            if len(self._episode_lessons) < 3 and decision.lesson not in [c for _, c, _ in self._episode_lessons]:
                self._episode_lessons.append((observation_text[:200], decision.lesson, "general"))

    def decide(
        self,
        observation_text: str,
        legal_actions: List[str],
        image: Optional[Image.Image] = None,
        enable_thinking: bool = False,
        native_thinking: bool = False,
        needs_replan: bool = False,
        replan_reason: str = "",
        situation_tags: Optional[List[str]] = None,
        opp_archetype: str = "",
        max_retries: int = 2,
        fallback_action: Optional[str] = None,
    ) -> AgentDecision:
        if not legal_actions:
            raise ValueError("legal_actions must not be empty.")

        replan_active = bool(needs_replan or not self.memory.team_plan)
        require_team_plan = bool(needs_replan)
        best_fallback = _match_legal_action(str(fallback_action or ""), legal_actions) or legal_actions[0]

        eff_tags = list(situation_tags or [])
        if replan_active and "team_plan" not in eff_tags:
            eff_tags.insert(0, "team_plan")

        recalled: List[str] = []
        team_profile_line = ""
        if self.knowledge_base is not None:
            if hasattr(self.knowledge_base, "retrieve_with_ids"):
                try:
                    pairs = self.knowledge_base.retrieve_with_ids(
                        self.topic, observation_text, limit=4, tags=eff_tags
                    )
                except TypeError:
                    pairs = self.knowledge_base.retrieve_with_ids(
                        self.topic, observation_text, limit=4
                    )
                for rid, txt in pairs:
                    self._episode_retrieved_ids.add(rid)
                    self._episode_retrieved_counts[rid] = self._episode_retrieved_counts.get(rid, 0) + 1
                    recalled.append(txt)
            else:
                recalled = self.knowledge_base.retrieve(self.topic, observation_text, limit=4)
            if opp_archetype and hasattr(self.knowledge_base, "format_team_profile"):
                team_profile_line = self.knowledge_base.format_team_profile(opp_archetype)

        messages = self._build_messages(
            observation_text,
            legal_actions,
            recalled,
            image,
            enable_thinking=enable_thinking,
            native_thinking=native_thinking,
            replan_active=replan_active,
            replan_reason=replan_reason,
            team_profile_line=team_profile_line,
        )

        raw_text = ""
        used_thinking = False
        model_name = getattr(self.llm, "model_id", "")
        send_native = bool(enable_thinking and native_thinking)
        if replan_active and enable_thinking:
            budget = 512
        elif enable_thinking:
            budget = 440
        elif replan_active:
            budget = 380
        else:
            budget = 300

        retries_allowed = max(0, int(max_retries))
        all_validation_errors: List[str] = []
        last_err_summary = ""
        decision: Optional[AgentDecision] = None

        for attempt in range(retries_allowed + 1):
            is_retry = attempt > 0
            cur_messages = list(messages)
            if is_retry:
                plan_hint = ', "team_plan": {"win_con":[...],"pivot_support":[...],"sack":[...],"strategy":"..."}' if require_team_plan else ""
                legal_preview = " | ".join(legal_actions[:14])
                cur_messages.append({"role": "assistant", "content": raw_text or "{}"})
                cur_messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Đầu ra vừa rồi bị lỗi: {last_err_summary}.\n"
                            f"LEGAL_ACTIONS: {legal_preview}\n"
                            f'Hãy trả về DUY NHẤT 1 JSON hợp lệ NGẮN GỌN đặt "action" và "thought" lên đầu: '
                            f'{{"action": "<chọn 1 mục từ LEGAL_ACTIONS>", "thought": "1 câu tiếng Việt tự nhiên (10-20 từ)"{plan_hint}}}'
                        ),
                    }
                )

            try:
                result = self.llm.chat(
                    cur_messages,
                    json_mode=True,
                    enable_thinking=(False if is_retry else send_native),
                    max_tokens=max(budget, 320) if is_retry else budget,
                    tier="fast" if is_retry else ("smart" if send_native else "fast"),
                )
                raw_text = result.text
                model_name = result.model or model_name
                data = parse_json_loose(raw_text)
                used_thinking = bool(
                    (not is_retry and result.used_thinking)
                    or (enable_thinking and bool(str(data.get("analysis") or "").strip()))
                )

                val_errors = _validate_decision_payload(
                    data,
                    legal_actions,
                    replan_active=require_team_plan,
                    allow_missing_team_plan=(attempt >= retries_allowed),
                )
                if not val_errors:
                    matched = _match_legal_action(str(data.get("action") or ""), legal_actions) or best_fallback
                    thought = str(data.get("thought") or "").strip()
                    subgoal = str(data.get("subgoal") or data.get("current_subgoal") or "").strip()
                    lesson = str(data.get("lesson") or "").strip()
                    if replan_active:
                        parsed_plan = _normalize_team_plan(data.get("team_plan"))
                        if parsed_plan:
                            self.memory.team_plan = parsed_plan
                            self.memory.team_plan_version += 1
                            self.memory.team_plan_history.append(
                                {
                                    "version": self.memory.team_plan_version,
                                    "turn": self.memory.step_count + 1,
                                    "reason": replan_reason or "Lượt 1",
                                    "plan": dict(parsed_plan),
                                }
                            )
                            self.memory.team_plan_history = self.memory.team_plan_history[-4:]

                    decision = AgentDecision(
                        thought=thought,
                        action=matched,
                        lesson=lesson,
                        subgoal=subgoal,
                        model=model_name,
                        used_thinking=used_thinking,
                        raw=raw_text,
                        used_fallback=False,
                        retry_count=attempt,
                        validation_errors=list(all_validation_errors),
                        retrieved_rules=list(recalled),
                    )
                    break

                all_validation_errors.extend(val_errors)
                last_err_summary = "; ".join(val_errors)
                if attempt < retries_allowed:
                    continue

                # Exhausted retries: salvage valid legal action if only thought failed
                matched = _match_legal_action(str(data.get("action") or ""), legal_actions)
                raw_thought = re.sub(r"[\u4e00-\u9fff]+", "", str(data.get("thought") or "")).strip()
                subgoal = str(data.get("subgoal") or data.get("current_subgoal") or "").strip()
                lesson = str(data.get("lesson") or "").strip()
                if matched is not None:
                    safe_thought = raw_thought if len(raw_thought) >= 5 else f"Quyết định tung {matched} ngay lượt này!"
                    decision = AgentDecision(
                        thought=safe_thought,
                        action=matched,
                        lesson=lesson,
                        subgoal=subgoal,
                        model=model_name,
                        used_thinking=used_thinking,
                        raw=raw_text,
                        used_fallback=False,
                        retry_count=attempt,
                        validation_errors=list(all_validation_errors),
                        retrieved_rules=list(recalled),
                    )
                else:
                    fb_thought = (
                        f"{raw_thought} (chọn an toàn {best_fallback})"
                        if raw_thought
                        else f"Đầu ra chưa khớp lựa chọn, đánh an toàn bằng {best_fallback}!"
                    )
                    decision = AgentDecision(
                        thought=fb_thought,
                        action=best_fallback,
                        lesson=lesson,
                        subgoal=subgoal,
                        model=model_name,
                        used_thinking=used_thinking,
                        raw=raw_text,
                        used_fallback=True,
                        retry_count=attempt,
                        validation_errors=list(all_validation_errors),
                        retrieved_rules=list(recalled),
                    )
            except Exception as exc:
                err_txt = f"LLM error: {exc}"
                all_validation_errors.append(err_txt)
                last_err_summary = err_txt
                if attempt >= retries_allowed:
                    print(f"[GameAgent] LLM error ({exc}), falling back to {best_fallback}", flush=True)
                    decision = AgentDecision(
                        thought=f"Kết nối AI hơi lag xíu, chọn nhanh {best_fallback}!",
                        action=best_fallback,
                        model=model_name,
                        used_thinking=False,
                        raw=raw_text,
                        used_fallback=True,
                        retry_count=attempt,
                        validation_errors=list(all_validation_errors),
                        retrieved_rules=list(recalled),
                    )

        if decision is None:
            decision = AgentDecision(
                thought=f"Đầu ra chưa hợp lệ, chọn nhanh {best_fallback}!",
                action=best_fallback,
                model=model_name,
                used_thinking=False,
                raw=raw_text,
                used_fallback=True,
                retry_count=retries_allowed,
                validation_errors=list(all_validation_errors),
                retrieved_rules=list(recalled),
            )

        self._record_turn(observation_text, decision)
        return decision

    def _reflect_on_battle_tagged(
        self, summary: str, won: bool, battle_log: str
    ) -> List[Tuple[str, str]]:
        """Extract up to 2 tagged tactical lessons (won vs lost aware, no species names) from battle + team plans."""
        if not battle_log.strip() or self.llm is None:
            return []
        try:
            tags_str = "|".join(sorted(VALID_LESSON_TAGS))
            if won:
                outcome_rule = (
                    "Trận này TA THẮNG: hãy rút tối đa 2 yếu tố then chốt giúp giành thắng lợi hoặc giữ nhịp thắng "
                    "(vd giữ Win-Con, đọc Item/Ability/Speed, tận dụng Tera/bẫy). "
                    "TUYỆT ĐỐI KHÔNG bịa chuyện đội hình sụp đổ, mất chủ lực hay lỗi thua trận."
                )
            else:
                outcome_rule = (
                    "Trận này TA THUA: chỉ rút tối đa 2 sai lầm chí mạng CÓ THẬT trong nhật ký trận "
                    "(vd bỏ mặc bẫy/setup, đoán sai Item/Ability/tốc độ, mất chủ lực sớm hoặc dùng Tera lãng phí)."
                )
            sys_msg = (
                "Bạn là huấn luyện viên Pokémon. Đọc nhật ký trận và lịch sử TEAM PLAN để rút tối đa "
                "2 bài học CHIẾN THUẬT tổng quát ngắn (<=25 từ). "
                f"{outcome_rule} "
                "CẤM nhắc tên loài Pokémon cụ thể; tập trung vào cơ chế Ability, Item, tốc độ, bẫy, setup, hồi máu, Tera hoặc kiểu đội hình địch, và CẤM viết bảng khắc hệ. "
                f'Trả về DUY NHẤT JSON {{"lessons": [{{"tag": "{tags_str}", "content": "..."}}]}}'
            )
            outcome_label = "Thắng" if won else "Thua"
            plan_lines: List[str] = []
            for entry in self.memory.team_plan_history[-4:]:
                ver = entry.get("version", "?")
                rsn = entry.get("reason", "")
                p_txt = _format_team_plan(entry.get("plan") or {})
                if p_txt:
                    plan_lines.append(f"- v{ver} ({rsn}): {p_txt}")
            plan_block = (
                "Chuỗi TEAM PLAN đã dùng:\n" + "\n".join(plan_lines) + "\n"
                if plan_lines
                else ""
            )
            user_msg = (
                f"Kết quả: {outcome_label}\n{summary}\n{plan_block}Nhật ký trận:\n{battle_log[-3000:]}"
            )
            res = self.llm.chat(
                [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": user_msg},
                ],
                json_mode=True,
                enable_thinking=False,
                max_tokens=240,
                tier="fast",
            )
            data = parse_json_loose(res.text)
            raw_lessons = data.get("lessons")
            if not isinstance(raw_lessons, list):
                return []
            out: List[Tuple[str, str]] = []
            seen_txt: Set[str] = set()
            for item in raw_lessons:
                if isinstance(item, dict):
                    tag = _normalize_tag(item.get("tag"))
                    clean = str(item.get("content") or "").strip()
                else:
                    tag = "team_plan" if plan_lines else "general"
                    clean = str(item or "").strip()
                if (
                    not _is_type_chart_claim(clean)
                    and not _is_garbage_lesson(clean)
                    and clean not in seen_txt
                ):
                    seen_txt.add(clean)
                    out.append((tag, clean))
                if len(out) >= 2:
                    break
            return out
        except Exception:
            return []

    def _reflect_on_battle(self, summary: str, won: bool, battle_log: str) -> List[str]:
        """Compatibility wrapper returning reflected lesson strings."""
        return [content for _, content in self._reflect_on_battle_tagged(summary, won, battle_log)]

    def learn_from_result(
        self,
        summary: str,
        won: bool,
        battle_log: str = "",
        telemetry: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Record match outcome, reward/penalize retrieved lessons, reflect with tags, and update team_profiles."""
        lessons_to_commit: List[Tuple[str, str, str]] = list(self._episode_lessons)
        existing_texts = {c for _, c, _ in lessons_to_commit}
        reflected_pairs = self._reflect_on_battle_tagged(summary, won, battle_log)
        self.last_reflection_lessons = [content for _, content in reflected_pairs]
        for ref_tag, ref_lesson in reflected_pairs:
            if ref_lesson not in existing_texts:
                lessons_to_commit.append((f"Tổng kết trận: {summary[:150]}", ref_lesson, ref_tag))
                existing_texts.add(ref_lesson)

        if self.knowledge_base is not None:
            self.knowledge_base.record_battle(
                topic=self.topic,
                won=won,
                summary=summary,
                step=self.memory.step_count,
            )
            if telemetry and telemetry.get("archetype") and hasattr(self.knowledge_base, "record_team_profile"):
                self.knowledge_base.record_team_profile(
                    str(telemetry["archetype"]),
                    won=won,
                    opp_turns=int(telemetry.get("opp_turns") or 0),
                    opp_switches=int(telemetry.get("opp_switches") or 0),
                    opp_tactical_moves=int(telemetry.get("opp_tactical_moves") or 0),
                    tera_turn=int(telemetry.get("tera_turn") or 0),
                )
            if self._episode_retrieved_ids:
                if len(self._episode_retrieved_counts) <= 3:
                    target_ids = self._episode_retrieved_ids
                else:
                    ranked_rids = sorted(
                        self._episode_retrieved_counts.items(),
                        key=lambda kv: kv[1],
                        reverse=True,
                    )
                    target_ids = {rid for rid, _ in ranked_rids[:3]}
                self.knowledge_base.reinforce_ids(
                    target_ids,
                    0.5 if won else -0.5,
                )
            if won:
                for sit, lesson_text, l_tag in lessons_to_commit:
                    try:
                        self.knowledge_base.record_lesson(
                            topic=self.topic,
                            situation=sit,
                            content=lesson_text,
                            outcome="reflection",
                            step=self.memory.step_count,
                            tag=l_tag,
                        )
                    except TypeError:
                        self.knowledge_base.record_lesson(
                            topic=self.topic,
                            situation=sit,
                            content=lesson_text,
                            outcome="reflection",
                            step=self.memory.step_count,
                        )
                    if hasattr(self.knowledge_base, "promote_if_pending"):
                        try:
                            self.knowledge_base.promote_if_pending(self.topic, lesson_text, tag=l_tag)
                        except TypeError:
                            self.knowledge_base.promote_if_pending(self.topic, lesson_text)
                    if lesson_text not in self.memory.lessons:
                        self.memory.lessons.append(lesson_text)
                        self.memory.lessons = self.memory.lessons[-5:]
            else:
                if hasattr(self.knowledge_base, "record_pending_lesson"):
                    for sit, lesson_text, l_tag in lessons_to_commit:
                        try:
                            self.knowledge_base.record_pending_lesson(
                                topic=self.topic,
                                situation=sit,
                                content=lesson_text,
                                tag=l_tag,
                            )
                        except TypeError:
                            self.knowledge_base.record_pending_lesson(
                                topic=self.topic,
                                situation=sit,
                                content=lesson_text,
                            )

        self._episode_lessons.clear()
        self._episode_retrieved_ids.clear()
        self._episode_retrieved_counts.clear()
