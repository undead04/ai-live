"""Generic game-playing LLM agent with rolling memory and battle statistics."""

from dataclasses import dataclass, field
import json
import re
import threading
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image

from src.knowledge import BattleStatsStore
from src.llm import BaseLLMClient, image_to_data_url, parse_json_loose
from src.persona import (
    BATTLE_SYSTEM_PROMPT,
    COMMENTARY_SYSTEM_PROMPT,
    DEFAULT_PERSONA,
    build_system_prompt,
    format_display_action,
    sanitize_commentary_reason,
)

DEFAULT_GAME_GOAL = (
    "Thắng càng nhiều trận đấu Pokémon càng tốt, học từ mỗi trận để chơi giỏi hơn."
)

DEFAULT_SYSTEM_PROMPT = build_system_prompt(DEFAULT_PERSONA)

VALID_COMMENTARY_MOODS: Tuple[str, ...] = (
    "idle",
    "thinking",
    "hype",
    "panic",
    "smug",
    "salty",
    "ko",
)


@dataclass
class AgentDecision:
    thought: str
    action: str
    subgoal: str = ""
    model: str = ""
    used_thinking: bool = False
    raw: str = ""
    used_fallback: bool = False
    retry_count: int = 0
    validation_errors: List[str] = field(default_factory=list)
    reason: str = ""


@dataclass
class CommentaryResult:
    thought: str
    mood: str = "thinking"
    model: str = ""
    raw: str = ""
    used_fallback: bool = False
    subtitle_vi: str = ""


@dataclass
class AgentMemory:
    grand_goal: str = DEFAULT_GAME_GOAL
    current_subgoal: str = ""
    team_plan: Dict[str, Any] = field(default_factory=dict)
    team_plan_version: int = 0
    session_turns: List[Dict[str, str]] = field(default_factory=list)
    session_summary: str = ""
    history: List[str] = field(default_factory=list)
    step_count: int = 0
    episode_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "grand_goal": self.grand_goal,
            "current_subgoal": self.current_subgoal,
            "team_plan": dict(self.team_plan),
            "team_plan_version": self.team_plan_version,
            "session_turns": self.session_turns[-16:],
            "session_summary": self.session_summary,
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
        return cls(
            grand_goal=str(data.get("grand_goal") or default_goal),
            current_subgoal=str(data.get("current_subgoal") or data.get("notes") or ""),
            team_plan=clean_plan,
            team_plan_version=int(data.get("team_plan_version") or 0),
            session_turns=clean_turns,
            session_summary=str(data.get("session_summary") or ""),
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

    expl = str(data.get("reason") or data.get("thought") or "").strip()
    if len(expl) < 5:
        errors.append("reason/thought rỗng hoặc quá ngắn (cần >=5 ký tự)")
    elif re.search(r"[\u4e00-\u9fff]", expl):
        errors.append("reason/thought chứa ký tự tiếng Trung (chỉ dùng tiếng Việt)")

    if replan_active and not allow_missing_team_plan:
        if not _normalize_team_plan(data.get("team_plan")):
            errors.append("thiếu team_plan hợp lệ (cần win_con, pivot_support, sack, strategy)")

    return errors


def _truncate(text: str, max_chars: int) -> str:
    clean = " ".join(str(text).split())
    if len(clean) <= max_chars:
        return clean
    return clean[: max_chars - 1].rstrip() + "…"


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
    """Decision-making agent connecting a BaseLLMClient, rolling memory, and battle stats."""

    def __init__(
        self,
        llm: BaseLLMClient,
        stats_store: Optional[BattleStatsStore] = None,
        game_goal: str = DEFAULT_GAME_GOAL,
        system_prompt: str = BATTLE_SYSTEM_PROMPT,
        topic: str = "battle",
        commentary_system_prompt: str = COMMENTARY_SYSTEM_PROMPT,
    ) -> None:
        self.llm = llm
        self.stats_store = stats_store
        self.system_prompt = system_prompt
        self.commentary_system_prompt = commentary_system_prompt
        self.topic = topic
        self.memory = AgentMemory(grand_goal=game_goal)
        self._commentary_turns: List[Dict[str, str]] = []
        self._commentary_lock = threading.Lock()

    def start_episode(self, episode_id: str) -> None:
        """Reset short-term session memory for a new battle while preserving long-term stats."""
        self.memory.episode_id = str(episode_id or "")
        self.memory.session_turns.clear()
        self.memory.session_summary = ""
        self.memory.history.clear()
        self.memory.current_subgoal = ""
        self.memory.team_plan = {}
        self.memory.team_plan_version = 0
        with self._commentary_lock:
            self._commentary_turns.clear()

    def _build_messages(
        self,
        observation_text: str,
        legal_actions: List[str],
        image: Optional[Image.Image],
        enable_thinking: bool = False,
        replan_active: bool = False,
        replan_reason: str = "",
    ) -> List[Dict[str, Any]]:
        # KV-cache friendly ordering: Static system -> Episode-stable context -> Dynamic turn state
        messages: List[Dict[str, Any]] = [{"role": "system", "content": self.system_prompt}]

        parts = [f"Mục tiêu chính: {self.memory.grand_goal}"]
        plan_txt = _format_team_plan(self.memory.team_plan)
        if plan_txt:
            parts.append(f"KẾ HOẠCH ĐỘI HÌNH (TEAM PLAN - ĐÃ KHÓA): {plan_txt}")
        if self.memory.session_summary:
            parts.append(f"Tóm tắt các lượt trước: {self.memory.session_summary}")
        if self.memory.history:
            parts.append("Nước đi gần đây: " + " -> ".join(self.memory.history[-8:]))
        parts.append(f"Trạng thái hiện tại:\n{observation_text}")
        parts.append("LEGAL_ACTIONS: " + " | ".join(legal_actions))
        if replan_active:
            why = f" ({replan_reason})" if replan_reason else ""
            parts.append(
                f'(CẬP NHẬT TEAM PLAN{why}: ngoài "action", "reason", '
                'hãy thêm "team_plan": {"win_con": ["<tên pokémon chủ lực>"], '
                '"pivot_support": ["<tên tank/support>"], "sack": ["<tên có thể hy sinh>"], '
                '"strategy": "1 câu kế hoạch tổng quát"}.)'
            )
        if enable_thinking:
            parts.append(
                '(Lượt bước ngoặt: trả về JSON xuất "action" và "reason" TRƯỚC, '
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
        _ = observation_text
        compact_user = f"Lượt {self.memory.step_count + 1}: chọn {decision.action}"
        compact_expl = _truncate(decision.reason or decision.thought, 90)
        compact_assistant = (
            f'{{"action": "{decision.action}", "reason": "{compact_expl}"}}'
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

    def decide(
        self,
        observation_text: str,
        legal_actions: List[str],
        image: Optional[Image.Image] = None,
        enable_thinking: bool = False,
        needs_replan: bool = False,
        replan_reason: str = "",
        max_retries: int = 2,
        fallback_action: Optional[str] = None,
    ) -> AgentDecision:
        if not legal_actions:
            raise ValueError("legal_actions must not be empty.")

        replan_active = bool(needs_replan or not self.memory.team_plan)
        require_team_plan = bool(needs_replan)
        best_fallback = _match_legal_action(str(fallback_action or ""), legal_actions) or legal_actions[0]

        messages = self._build_messages(
            observation_text,
            legal_actions,
            image,
            enable_thinking=enable_thinking,
            replan_active=replan_active,
            replan_reason=replan_reason,
        )

        raw_text = ""
        used_thinking = False
        model_name = getattr(self.llm, "model_id", "")
        if replan_active and enable_thinking:
            budget = 280
        elif enable_thinking:
            budget = 220
        elif replan_active:
            budget = 240
        else:
            budget = 110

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
                            f'Hãy trả về DUY NHẤT 1 JSON hợp lệ NGẮN GỌN đặt "action" và "reason" lên đầu: '
                            f'{{"action": "<chọn 1 mục từ LEGAL_ACTIONS>", "reason": "1 câu kỹ thuật ngắn bằng tiếng Việt"{plan_hint}}}'
                        ),
                    }
                )

            try:
                result = self.llm.chat(
                    cur_messages,
                    json_mode=True,
                    enable_thinking=False,
                    max_tokens=max(budget, 320) if is_retry else budget,
                    tier="fast" if is_retry else ("smart" if enable_thinking else "fast"),
                )
                raw_text = result.text
                model_name = result.model or model_name
                data = parse_json_loose(raw_text)
                used_thinking = bool(enable_thinking and bool(str(data.get("analysis") or "").strip()))

                val_errors = _validate_decision_payload(
                    data,
                    legal_actions,
                    replan_active=require_team_plan,
                    allow_missing_team_plan=(attempt >= retries_allowed),
                )
                if not val_errors:
                    matched = _match_legal_action(str(data.get("action") or ""), legal_actions) or best_fallback
                    reason = str(data.get("reason") or "").strip()
                    thought = str(data.get("thought") or reason).strip()
                    subgoal = str(data.get("subgoal") or data.get("current_subgoal") or "").strip()
                    if replan_active:
                        parsed_plan = _normalize_team_plan(data.get("team_plan"))
                        if parsed_plan:
                            self.memory.team_plan = parsed_plan
                            self.memory.team_plan_version += 1

                    decision = AgentDecision(
                        thought=thought,
                        action=matched,
                        subgoal=subgoal,
                        model=model_name,
                        used_thinking=used_thinking,
                        raw=raw_text,
                        used_fallback=False,
                        retry_count=attempt,
                        validation_errors=list(all_validation_errors),
                        reason=reason,
                    )
                    break

                all_validation_errors.extend(val_errors)
                last_err_summary = "; ".join(val_errors)
                if attempt < retries_allowed:
                    continue

                # Exhausted retries: salvage valid legal action if only explanation failed
                matched = _match_legal_action(str(data.get("action") or ""), legal_actions)
                raw_expl = re.sub(
                    r"[\u4e00-\u9fff]+",
                    "",
                    str(data.get("reason") or data.get("thought") or ""),
                ).strip()
                raw_thought = re.sub(
                    r"[\u4e00-\u9fff]+",
                    "",
                    str(data.get("thought") or raw_expl),
                ).strip()
                subgoal = str(data.get("subgoal") or data.get("current_subgoal") or "").strip()
                if matched is not None:
                    safe_thought = raw_thought if len(raw_thought) >= 5 else f"Quyết định tung {matched} ngay lượt này!"
                    safe_reason = raw_expl if len(raw_expl) >= 5 else safe_thought
                    decision = AgentDecision(
                        thought=safe_thought,
                        action=matched,
                        subgoal=subgoal,
                        model=model_name,
                        used_thinking=used_thinking,
                        raw=raw_text,
                        used_fallback=False,
                        retry_count=attempt,
                        validation_errors=list(all_validation_errors),
                        reason=safe_reason,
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
                        subgoal=subgoal,
                        model=model_name,
                        used_thinking=used_thinking,
                        raw=raw_text,
                        used_fallback=True,
                        retry_count=attempt,
                        validation_errors=list(all_validation_errors),
                        reason=raw_expl or fb_thought,
                    )
            except Exception as exc:
                err_txt = f"LLM error: {exc}"
                all_validation_errors.append(err_txt)
                last_err_summary = err_txt
                if attempt >= retries_allowed:
                    print(f"[GameAgent] LLM error ({exc}), falling back to {best_fallback}", flush=True)
                    fb_msg = f"Kết nối AI hơi lag xíu, chọn nhanh {best_fallback}!"
                    decision = AgentDecision(
                        thought=fb_msg,
                        action=best_fallback,
                        model=model_name,
                        used_thinking=False,
                        raw=raw_text,
                        used_fallback=True,
                        retry_count=attempt,
                        validation_errors=list(all_validation_errors),
                        reason=fb_msg,
                    )

        if decision is None:
            fb_msg = f"Đầu ra chưa hợp lệ, chọn nhanh {best_fallback}!"
            decision = AgentDecision(
                thought=fb_msg,
                action=best_fallback,
                model=model_name,
                used_thinking=False,
                raw=raw_text,
                used_fallback=True,
                retry_count=retries_allowed,
                validation_errors=list(all_validation_errors),
                reason=fb_msg,
            )

        self._record_turn(observation_text, decision)
        return decision

    def commentate(
        self,
        action: str,
        reason: str = "",
        turn_events: str = "",
        battle_snapshot: str = "",
        max_tokens: int = 220,
        event_tag: str = "",
    ) -> CommentaryResult:
        """Generate natural English VTuber commentary, Vietnamese subtitle, and mood (Stream 2)."""
        # Block-cache compaction: keep strictly append-only up to 10 turns, then rebase keeping last 2
        with self._commentary_lock:
            if len(self._commentary_turns) >= 10:
                self._commentary_turns = self._commentary_turns[-2:]
            turns_snapshot = list(self._commentary_turns)
            ep_snapshot = self.memory.episode_id

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": self.commentary_system_prompt}
        ]
        for turn in turns_snapshot:
            messages.append({"role": "user", "content": turn["user"]})
            messages.append({"role": "assistant", "content": turn["assistant"]})

        clean_action = format_display_action(action) or action
        clean_reason = sanitize_commentary_reason(reason)
        user_parts: List[str] = []
        if battle_snapshot.strip():
            user_parts.append(f"Tình hình sân đấu:\n{battle_snapshot.strip()}")
        if turn_events.strip():
            user_parts.append(f"Diễn biến mới nhất:\n{turn_events.strip()}")
        user_parts.append(f"Nước đi vừa chọn: {clean_action}")
        if clean_reason:
            user_parts.append(f"Ngữ cảnh diễn biến: {clean_reason}")
        if event_tag.strip():
            user_parts.append(
                f"Nhịp cảm xúc: {event_tag.strip()} (phản ứng tự nhiên như streamer, tuyệt đối không đọc chỉ số kỹ thuật)"
            )
        user_text = "\n\n".join(user_parts)
        messages.append({"role": "user", "content": user_text})

        model_name = getattr(self.llm, "model_id", "")
        raw_text = ""
        fb_idx = len(turns_snapshot) % len(DEFAULT_PERSONA.mock_thoughts)
        fallback_line = DEFAULT_PERSONA.mock_thoughts[fb_idx]
        fallback_vi = (
            DEFAULT_PERSONA.mock_thoughts_vi[fb_idx]
            if fb_idx < len(DEFAULT_PERSONA.mock_thoughts_vi)
            else fallback_line
        )
        try:
            result = self.llm.chat(
                messages,
                json_mode=True,
                enable_thinking=False,
                max_tokens=max_tokens,
                tier="fast",
            )
            raw_text = result.text
            model_name = result.model or model_name
            data = parse_json_loose(raw_text)
            thought = re.sub(r"[\u4e00-\u9fff]+", "", str(data.get("thought") or "")).strip()
            subtitle_vi = re.sub(r"[\u4e00-\u9fff]+", "", str(data.get("subtitle_vi") or "")).strip()
            if not subtitle_vi and thought in DEFAULT_PERSONA.mock_thoughts:
                m_idx = DEFAULT_PERSONA.mock_thoughts.index(thought)
                if m_idx < len(DEFAULT_PERSONA.mock_thoughts_vi):
                    subtitle_vi = DEFAULT_PERSONA.mock_thoughts_vi[m_idx]
            mood = str(data.get("mood") or "").strip().lower()
            if mood not in VALID_COMMENTARY_MOODS:
                mood = "thinking"
            if len(thought) >= 5:
                assistant_payload: Dict[str, str] = {"thought": thought, "mood": mood}
                if subtitle_vi:
                    assistant_payload["subtitle_vi"] = subtitle_vi
                assistant_json = json.dumps(assistant_payload, ensure_ascii=False)
                with self._commentary_lock:
                    if self.memory.episode_id == ep_snapshot:
                        self._commentary_turns.append({"user": user_text, "assistant": assistant_json})
                return CommentaryResult(
                    thought=thought,
                    mood=mood,
                    model=model_name,
                    raw=raw_text,
                    used_fallback=False,
                    subtitle_vi=subtitle_vi,
                )
            return CommentaryResult(
                thought=fallback_line,
                mood=mood,
                model=model_name,
                raw=raw_text,
                used_fallback=True,
                subtitle_vi=fallback_vi,
            )
        except Exception:
            return CommentaryResult(
                thought=fallback_line,
                mood="thinking",
                model=model_name,
                raw=raw_text,
                used_fallback=True,
                subtitle_vi=fallback_vi,
            )

    def learn_from_result(
        self,
        summary: str,
        won: bool,
        battle_log: str = "",
    ) -> None:
        """Record completed match outcome into BattleStatsStore."""
        _ = battle_log
        if self.stats_store is not None:
            self.stats_store.record_battle(
                topic=self.topic,
                won=won,
                summary=summary,
                step=self.memory.step_count,
            )
