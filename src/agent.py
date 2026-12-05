"""Generic game-playing LLM agent with rolling memory and battle statistics."""

from dataclasses import dataclass, field
import json
import re
import threading
from typing import Any, Dict, List, Literal, Optional, Tuple
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model, model_validator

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
from src.prompt_renderer import RenderedPrompt, render_prompt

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
DECISION_MAX_TOKENS = 450
SWITCH_LOOP_LENGTH = 4


class _UpdatedTeamPlanOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    win_con: List[str] = Field(description="Pokémon chủ lực cần giữ để kết thúc trận.")
    pivot_support: List[str] = Field(description="Pokémon hỗ trợ hoặc pivot.")
    sack: List[str] = Field(description="Pokémon có thể hy sinh chiến thuật.")
    strategy: str = Field(description="Kế hoạch chiến thuật tổng thể.")

    @model_validator(mode="after")
    def require_plan_content(self) -> "_UpdatedTeamPlanOutput":
        if not (self.win_con or self.pivot_support or self.sack or self.strategy.strip()):
            raise ValueError("updated_plan phải chứa ít nhất một mục tiêu hoặc chiến lược.")
        return self


def _build_decision_output_model(
    valid_action_ids: List[str],
    *,
    require_updated_plan: bool,
) -> type[BaseModel]:
    action_ids = tuple(str(action_id) for action_id in valid_action_ids)
    if not action_ids:
        raise ValueError("valid_action_ids must not be empty.")

    fields: Dict[str, Any] = {
        "threat_analysis": (
            str,
            Field(description="Phân tích mối đe dọa hiện tại trong 1-2 câu tiếng Việt."),
        ),
        "candidate_comparison": (
            str,
            Field(description="So sánh lựa chọn và phản biện gợi ý heuristic trong 2-3 câu tiếng Việt."),
        ),
        "action_id": (
            Literal.__getitem__(action_ids),
            Field(description="Chọn chính xác một action_id hợp lệ."),
        ),
    }
    if require_updated_plan:
        fields["updated_plan"] = (
            _UpdatedTeamPlanOutput,
            Field(description="Team Plan cập nhật, gồm đủ win_con, pivot_support, sack và strategy."),
        )
    return create_model(
        "BattleDecisionOutput",
        __config__=ConfigDict(extra="forbid"),
        **fields,
    )


def build_decision_output_schema(
    valid_action_ids: List[str],
    *,
    require_updated_plan: bool,
) -> Dict[str, Any]:
    """Create the per-turn Pydantic JSON schema with the legal action IDs."""
    return _build_decision_output_model(
        valid_action_ids,
        require_updated_plan=require_updated_plan,
    ).model_json_schema()


def _normalize_decision_payload(
    data: Dict[str, Any],
    *,
    require_updated_plan: bool,
    action_id_map: Dict[str, str],
) -> Dict[str, Any]:
    """Map legacy backend fields to the strict battle-decision contract."""
    action_id = str(data.get("action_id") or data.get("action") or "").strip()
    if action_id not in action_id_map:
        action_id = next(
            (key for key, action in action_id_map.items() if action.lower() == action_id.lower()),
            action_id,
        )
    normalized: Dict[str, Any] = {
        "threat_analysis": str(
            data.get("threat_analysis") or data.get("reason") or data.get("thought") or ""
        ).strip(),
        "candidate_comparison": str(
            data.get("candidate_comparison") or data.get("reason") or data.get("thought") or ""
        ).strip(),
        "action_id": action_id,
    }
    if require_updated_plan:
        plan = data.get("updated_plan")
        if not isinstance(plan, dict):
            plan = data.get("team_plan")
            if isinstance(plan, dict):
                plan = {
                    "win_con": plan.get("win_con") or [],
                    "pivot_support": plan.get("pivot_support") or [],
                    "sack": plan.get("sack") or [],
                    "strategy": plan.get("strategy") or "",
                }
        normalized["updated_plan"] = plan
    return normalized


def _switch_loop_warning(history: List[str]) -> str:
    if len(history) < SWITCH_LOOP_LENGTH:
        return ""
    recent = history[-SWITCH_LOOP_LENGTH:]
    species = [
        action.split(":", 1)[1].strip().lower()
        for action in recent
        if action.startswith("switch:")
    ]
    if len(species) != SWITCH_LOOP_LENGTH:
        return ""
    if species[0] == species[1] or species[0] != species[2] or species[1] != species[3]:
        return ""
    return (
        f"SWITCH LOOP phát hiện giữa {species[0]} và {species[1]}: "
        "tránh đổi qua lại nếu không có lợi ích chiến thuật rõ ràng."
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
    prompt_tokens: Optional[int] = None
    prompt_tokens_estimate: int = 0
    llm_input_debug: Dict[str, Any] = field(default_factory=dict)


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
    team_plan_updated_turn: int = 0
    replan_pending: bool = False
    replan_reason: str = ""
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
            "team_plan_updated_turn": self.team_plan_updated_turn,
            "replan_pending": self.replan_pending,
            "replan_reason": self.replan_reason,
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
            team_plan_updated_turn=int(data.get("team_plan_updated_turn") or 0),
            replan_pending=bool(data.get("replan_pending", False)),
            replan_reason=str(data.get("replan_reason") or ""),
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


def _match_action_reference(
    candidate: str,
    legal_actions: List[str],
    action_id_map: Optional[Dict[str, str]] = None,
) -> Optional[str]:
    action = (action_id_map or {}).get(candidate.strip(), candidate)
    return _match_legal_action(action, legal_actions)


def _validate_decision_payload(
    data: Dict[str, Any],
    *,
    decision_model: type[BaseModel],
) -> List[str]:
    """Validate the strict dynamic decision output and user-facing Vietnamese."""
    errors: List[str] = []
    try:
        decision_model.model_validate(data)
    except ValidationError as exc:
        errors.extend(
            f"{'.'.join(str(part) for part in item['loc']) or 'output'}: {item['msg']}"
            for item in exc.errors()
        )
    for field_name in ("threat_analysis", "candidate_comparison"):
        text = str(data.get(field_name) or "").strip()
        if len(text) < 5:
            errors.append(f"{field_name} quá ngắn (cần >=5 ký tự)")
        elif re.search(r"[\u4e00-\u9fff]", text):
            errors.append(f"{field_name} chứa ký tự tiếng Trung (chỉ dùng tiếng Việt)")
    if "updated_plan" in data and not _normalize_team_plan(data.get("updated_plan")):
        errors.append("updated_plan không chứa mục tiêu Pokémon hoặc chiến lược hợp lệ")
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


def _extract_turn_number(observation_text: str, debug_payload: Optional[Dict[str, Any]]) -> int:
    raw_turn = (debug_payload or {}).get("turn")
    try:
        turn = int(raw_turn)
        if turn > 0:
            return turn
    except (TypeError, ValueError):
        pass
    match = re.search(r"\b(?:lượt|turn)\s*#?\s*(\d+)", observation_text, re.IGNORECASE)
    return int(match.group(1)) if match else 0


def _safe_fallback_action(
    legal_actions: List[str],
    recommended_action: Optional[str],
    debug_payload: Optional[Dict[str, Any]],
) -> str:
    candidates = (debug_payload or {}).get("action_candidates") or []
    ranked: List[Tuple[float, Dict[str, Any]]] = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        try:
            score = float(candidate.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        ranked.append((score, candidate))

    for _, candidate in sorted(ranked, key=lambda item: item[0], reverse=True):
        action = _match_legal_action(str(candidate.get("label") or ""), legal_actions)
        if action and not candidate.get("faints_on_switch"):
            return action

    if ranked:
        for action in legal_actions:
            matching = next(
                (
                    item
                    for _, item in ranked
                    if _match_legal_action(str(item.get("label") or ""), legal_actions) == action
                ),
                None,
            )
            if matching is None or not matching.get("faints_on_switch"):
                return action
        return _match_legal_action(str(recommended_action or ""), legal_actions) or legal_actions[0]

    return _match_legal_action(str(recommended_action or ""), legal_actions) or legal_actions[0]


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
        self.memory.team_plan_updated_turn = 0
        self.memory.replan_pending = False
        self.memory.replan_reason = ""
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
        debug_payload: Optional[Dict[str, Any]] = None,
        rendered_prompt: Optional[RenderedPrompt] = None,
        switch_loop_warning: str = "",
    ) -> List[Dict[str, Any]]:
        messages: List[Dict[str, Any]] = [{"role": "system", "content": self.system_prompt}]
        rendered = rendered_prompt or render_prompt(
            observation_text,
            legal_actions,
            system_prompt=self.system_prompt,
            game_goal=self.memory.grand_goal,
            team_plan=self.memory.team_plan,
            session_summary=self.memory.session_summary,
            recent_actions=self.memory.history,
            needs_replan=replan_active,
            replan_reason=replan_reason,
            enable_thinking=enable_thinking,
            debug_payload=debug_payload,
            switch_loop_warning=switch_loop_warning,
        )
        user_text = rendered.user_prompt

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
        debug_payload: Optional[Dict[str, Any]] = None,
    ) -> AgentDecision:
        if not legal_actions:
            raise ValueError("legal_actions must not be empty.")

        current_turn = _extract_turn_number(observation_text, debug_payload)
        if needs_replan:
            self.memory.replan_pending = True
            self.memory.replan_reason = str(replan_reason or "Cần cập nhật Team Plan")
        if current_turn == 1 and not self.memory.team_plan:
            self.memory.replan_pending = True
            self.memory.replan_reason = self.memory.replan_reason or "Lập kế hoạch đội hình đầu trận"
        if (
            self.memory.team_plan
            and current_turn > 0
            and self.memory.team_plan_updated_turn > 0
            and current_turn - self.memory.team_plan_updated_turn > 6
        ):
            self.memory.replan_pending = True
            self.memory.replan_reason = "Đã quá 6 lượt từ lần cập nhật Team Plan"

        require_team_plan = self.memory.replan_pending
        replan_active = require_team_plan
        active_replan_reason = str(
            replan_reason or self.memory.replan_reason or ""
        )
        best_fallback = _safe_fallback_action(legal_actions, fallback_action, debug_payload)
        switch_warning = _switch_loop_warning(self.memory.history)
        rendered = render_prompt(
            observation_text,
            legal_actions,
            system_prompt=self.system_prompt,
            game_goal=self.memory.grand_goal,
            team_plan=self.memory.team_plan,
            session_summary=self.memory.session_summary,
            recent_actions=self.memory.history,
            needs_replan=replan_active,
            replan_reason=active_replan_reason,
            enable_thinking=enable_thinking,
            debug_payload=debug_payload,
            switch_loop_warning=switch_warning,
        )
        decision_model = _build_decision_output_model(
            list(rendered.action_id_map),
            require_updated_plan=require_team_plan,
        )
        output_schema = decision_model.model_json_schema()
        rendered.debug_payload["output_schema"] = output_schema
        rendered.debug_payload["replan_trigger"] = active_replan_reason if require_team_plan else ""
        rendered.debug_payload["switch_loop_warning"] = switch_warning
        messages = self._build_messages(
            observation_text,
            legal_actions,
            image,
            enable_thinking=enable_thinking,
            replan_active=replan_active,
            replan_reason=active_replan_reason,
            debug_payload=debug_payload,
            rendered_prompt=rendered,
            switch_loop_warning=switch_warning,
        )

        raw_text = ""
        used_thinking = False
        model_name = getattr(self.llm, "model_id", "")
        budget = DECISION_MAX_TOKENS

        retries_allowed = max(0, int(max_retries))
        all_validation_errors: List[str] = []
        last_err_summary = ""
        decision: Optional[AgentDecision] = None
        prompt_tokens: Optional[int] = None

        for attempt in range(retries_allowed + 1):
            is_retry = attempt > 0
            cur_messages = list(messages)
            if is_retry:
                plan_hint = (
                    ', "updated_plan": {"win_con":[...],"pivot_support":[...],"sack":[...],"strategy":"..."}'
                    if require_team_plan
                    else ""
                )
                legal_preview = " | ".join(
                    f"{action_id}={action}"
                    for action_id, action in rendered.action_id_map.items()
                )
                cur_messages.append({"role": "assistant", "content": raw_text or "{}"})
                cur_messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Đầu ra vừa rồi bị lỗi: {last_err_summary}.\n"
                            f"Action IDs hợp lệ: {legal_preview}\n"
                            "Hãy tuân thủ JSON Schema được cung cấp; giữ nội dung ngắn gọn và "
                            f"đặt action_id hợp lệ: {plan_hint}"
                        ),
                    }
                )

            try:
                result = self.llm.chat(
                    cur_messages,
                    json_mode=True,
                    enable_thinking=False,
                    max_tokens=budget,
                    tier="fast" if is_retry else ("smart" if enable_thinking else "fast"),
                    output_schema=output_schema,
                )
                raw_text = result.text
                model_name = result.model or model_name
                usage_prompt_tokens = (result.usage or {}).get("prompt_tokens")
                if usage_prompt_tokens is not None:
                    try:
                        prompt_tokens = int(usage_prompt_tokens)
                    except (TypeError, ValueError):
                        prompt_tokens = None
                raw_data = parse_json_loose(raw_text)
                data = _normalize_decision_payload(
                    raw_data,
                    require_updated_plan=require_team_plan,
                    action_id_map=rendered.action_id_map,
                )
                used_thinking = bool(
                    enable_thinking and bool(str(data.get("threat_analysis") or "").strip())
                )
                val_errors = _validate_decision_payload(
                    data,
                    decision_model=decision_model,
                )
                if not val_errors:
                    matched = (
                        _match_action_reference(
                            str(data.get("action_id") or ""),
                            legal_actions,
                            rendered.action_id_map,
                        )
                        or best_fallback
                    )
                    reason = str(data.get("candidate_comparison") or "").strip()
                    thought = str(data.get("threat_analysis") or reason).strip()
                    subgoal = str(raw_data.get("subgoal") or raw_data.get("current_subgoal") or "").strip()
                    parsed_plan = _normalize_team_plan(data.get("updated_plan"))
                    if replan_active:
                        if parsed_plan:
                            self.memory.team_plan = parsed_plan
                            self.memory.team_plan_version += 1
                            self.memory.team_plan_updated_turn = (
                                current_turn or self.memory.step_count + 1
                            )
                            self.memory.replan_pending = False
                            self.memory.replan_reason = ""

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
                matched = _match_action_reference(
                    str(data.get("action_id") or ""),
                    legal_actions,
                    rendered.action_id_map,
                )
                raw_expl = re.sub(
                    r"[\u4e00-\u9fff]+",
                    "",
                    str(data.get("candidate_comparison") or ""),
                ).strip()
                raw_thought = re.sub(
                    r"[\u4e00-\u9fff]+",
                    "",
                    str(data.get("threat_analysis") or raw_expl),
                ).strip()
                if matched is not None:
                    safe_thought = (
                        raw_thought
                        if len(raw_thought) >= 5
                        else f"Quyết định tung {matched} ngay lượt này!"
                    )
                    safe_reason = raw_expl if len(raw_expl) >= 5 else safe_thought
                    decision = AgentDecision(
                        thought=safe_thought,
                        action=matched,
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
                is_timeout = isinstance(exc, TimeoutError) or "timeout" in type(exc).__name__.lower()
                if is_timeout or attempt >= retries_allowed:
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
                    if is_timeout:
                        break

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
        decision.prompt_tokens = prompt_tokens
        decision.prompt_tokens_estimate = rendered.estimated_prompt_tokens
        decision.llm_input_debug = rendered.debug_payload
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
