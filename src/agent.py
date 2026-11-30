"""Vision-LLM Game AI Agent with System 1/2 dual brain, Tabu Mask, Novelty, and vLLM/Qwen3-VL support."""

import base64
from dataclasses import dataclass, field
import io
import json
import os
import random
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple
from PIL import Image

from src.knowledge import SelfLearningKnowledgeBase
from src.vision import (
    analyze_open_directions,
    analyze_visual_delta,
    compute_state_hash,
    detect_dialog_box_heuristic,
    hamming_distance,
    measure_idle_noise,
    prepare_ai_vision_frame,
)

VALID_BUTTONS = {"UP", "DOWN", "LEFT", "RIGHT", "A", "B", "L", "R", "START", "SELECT"}
_DIRECTIONAL_BUTTONS = {"UP", "DOWN", "LEFT", "RIGHT"}
_EXPLORE_PATTERNS = [
    ["RIGHT", "RIGHT", "RIGHT"],
    ["DOWN", "DOWN", "DOWN"],
    ["LEFT", "LEFT", "LEFT"],
    ["UP", "UP", "UP"],
    ["START", "A"],
    ["B", "DOWN", "A"],
]
_MACRO_PATTERN = re.compile(r"^([A-Z]+)\s*[*xX]\s*(\d+)$")

DEFAULT_GAME_GOAL = (
    "Khám phá thế giới Pokémon, nhận Pokémon khởi đầu, luyện cấp, "
    "thu thập 8 Huy hiệu Gym và vô địch Liên đoàn Pokémon."
)

VALID_TOOLS = {"explore_map", "goto_exit", "interact", "press_buttons"}

SYSTEM_PROMPT = """Bạn là AI VTuber tự chơi game GBA/GameBoy (như Pokémon).

NHÌN ẢNH & BẢN ĐỒ 2D TRƯỚC, BỘ NHỚ SAU:
- Ảnh có lưới 3x3 (A1..C3; nhân vật quanh B2). Quy ước phím: UP=lên hàng 1, DOWN=xuống hàng 3, LEFT=sang trái cột A, RIGHT=sang phải cột C. Vùng đen/xám trơn phẳng là ngoài map (không đi được).
- Nếu có "Bản đồ 2D" (@=bạn, .=đã đi, #=tường, E=cửa, ?=chưa đi): hãy ưu tiên dùng TOOL cấp cao để hệ thống A*/BFS tự dẫn đường chính xác!
- Các `tool` hỗ trợ:
  1. "explore_map": Tự tìm đường 2D khám phá ô `?` chưa đi và né tường/cầu thang lặp (dùng nhiều nhất ở "overworld").
  2. "goto_exit": Đi bằng A* tới cửa/cầu thang đã biết (`tool_arg`: tên map đích hoặc `""`).
  3. "interact": Quay mặt và bấm A nói chuyện NPC/kiểm tra đồ (`tool_arg`: `"UP"|"DOWN"|"LEFT"|"RIGHT"` hoặc `""`).
  4. "press_buttons": Bấm trực tiếp chuỗi nút `actions` (dùng cho `title`, `dialog`, `naming`, `menu`, `battle`, hoặc tinh chỉnh).

Phân loại `screen_type`: "title" | "dialog" | "naming" (nhập tên -> tới END/OK hoặc START+A) | "menu" (B thoát) | "overworld" | "battle" (FIGHT & chiêu).
CẤM lặp nút trong mục "ĐÃ THỬ VÔ ÍCH". Nếu vừa bị lặp giữa 2 phòng/cầu thang, TUYỆT ĐỐI đổi hướng hoặc chọn `tool: "explore_map"`.
Nút hợp lệ: UP, DOWN, LEFT, RIGHT, A, B, L, R, START, SELECT (hỗ trợ `"RIGHT*4"`). Chỉ nói về game.

Trả về DUY NHẤT 1 JSON ngắn gọn:
{
  "screen_type": "title | dialog | naming | menu | overworld | battle",
  "tool": "explore_map | goto_exit | interact | press_buttons",
  "tool_arg": "",
  "actions": ["DOWN*3"],
  "location": "Vị trí thực tế (<=6 từ)",
  "subgoal": "Mục tiêu trước mắt (<=10 từ)",
  "milestone": "Cột mốc lớn vừa xong hoặc \"\"",
  "lesson": "Quy luật thật sự mới hoặc \"\"",
  "thought": "1 câu bình luận tiếng Việt dí dỏm (<=15 từ)"
}"""


@dataclass
class AgentDecision:
    thought: str
    location: str
    current_subgoal: str
    actions: List[str]
    screen_type: str = "overworld"
    tool: str = "press_buttons"
    tool_arg: str = ""
    completed_milestone: str = ""
    lesson: str = ""
    is_stuck: bool = False
    is_fast_reflex: bool = False
    model_tier: str = "fast"
    used_thinking: bool = False

    @property
    def notes(self) -> str:
        return f"[{self.location}] {self.current_subgoal}"


@dataclass
class AgentMemory:
    grand_goal: str = DEFAULT_GAME_GOAL
    location: str = "Khởi động game"
    current_subgoal: str = "Vào game và bắt đầu cuộc phiêu lưu."
    screen_type: str = "title"
    session_id: str = field(default_factory=lambda: time.strftime("sess_%Y%m%d_%H%M%S"))
    session_turns: List[Dict[str, str]] = field(default_factory=list)
    session_summary: str = ""
    rpg_context: str = ""
    open_directions: List[str] = field(default_factory=list)
    void_directions: List[str] = field(default_factory=list)
    completed_milestones: List[str] = field(default_factory=list)
    lessons: List[str] = field(default_factory=list)
    episodes: List[Dict[str, Any]] = field(default_factory=list)
    retrieved_knowledge: List[str] = field(default_factory=list)
    history: List[str] = field(default_factory=list)
    step_count: int = 0
    last_frame_hash: str = ""
    last_state_hash: str = ""
    last_visit_count: int = 0
    last_changed_cells: List[str] = field(default_factory=list)
    blocked_actions_here: List[str] = field(default_factory=list)
    untried_buttons_here: List[str] = field(default_factory=list)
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
            "screen_type": self.screen_type,
            "session_id": self.session_id,
            "session_turns": self.session_turns[-10:],
            "session_summary": self.session_summary,
            "open_directions": self.open_directions,
            "void_directions": self.void_directions,
            "completed_milestones": self.completed_milestones,
            "lessons": self.lessons,
            "episodes": self.episodes,
            "history": self.history,
            "step_count": self.step_count,
            "last_state_hash": self.last_state_hash,
            "last_visit_count": self.last_visit_count,
            "last_changed_cells": self.last_changed_cells,
            "blocked_actions_here": self.blocked_actions_here,
            "untried_buttons_here": self.untried_buttons_here,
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
            screen_type=str(data.get("screen_type") or "overworld"),
            session_id=str(data.get("session_id") or time.strftime("sess_%Y%m%d_%H%M%S")),
            session_turns=list(data.get("session_turns", []))[-10:],
            session_summary=str(data.get("session_summary") or ""),
            open_directions=list(data.get("open_directions", []))[:4],
            void_directions=list(data.get("void_directions", []))[:4],
            completed_milestones=list(data.get("completed_milestones", []))[-12:],
            lessons=list(data.get("lessons", []))[-5:],
            episodes=list(data.get("episodes", []))[-5:],
            history=list(data.get("history", []))[-16:],
            step_count=int(data.get("step_count", 0)),
            last_state_hash=str(data.get("last_state_hash") or ""),
            last_visit_count=int(data.get("last_visit_count", 0)),
            last_changed_cells=list(data.get("last_changed_cells", []))[:3],
            blocked_actions_here=list(data.get("blocked_actions_here", []))[:8],
            untried_buttons_here=list(data.get("untried_buttons_here", []))[:8],
            stuck_count=int(data.get("stuck_count", 0)),
            last_outcome=str(data.get("last_outcome") or "initial"),
            last_diff_pct=float(data.get("last_diff_pct", 0.0)),
        )


def _sanitize_actions(raw_actions: Any, max_len: int = 12) -> List[str]:
    if isinstance(raw_actions, str):
        raw_list = [part.strip() for part in raw_actions.split(",") if part.strip()]
    elif isinstance(raw_actions, list):
        raw_list = raw_actions
    else:
        return ["A"]

    expanded: List[str] = []
    for item in raw_list:
        token = str(item).strip().upper()
        if not token:
            continue
        match = _MACRO_PATTERN.match(token)
        if match:
            btn, count_str = match.group(1), match.group(2)
            if btn in VALID_BUTTONS:
                repeat = max(1, min(6, int(count_str)))
                expanded.extend([btn] * repeat)
        elif token in VALID_BUTTONS:
            expanded.append(token)
        if len(expanded) >= max_len:
            break

    return expanded[:max_len] or ["A"]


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


def _recover_partial_json(
    text: str,
    fallback_location: str,
    fallback_subgoal: str,
) -> Optional[AgentDecision]:
    """Recover fields from truncated JSON output before resorting to fallback."""
    if "{" not in text:
        return None
    st_m = re.search(r'"screen_type"\s*:\s*"([^"]+)"', text)
    tl_m = re.search(r'"tool"\s*:\s*"([^"]+)"', text)
    ta_m = re.search(r'"tool_arg"\s*:\s*"([^"]*)"', text)
    ac_m = re.search(r'"actions"\s*:\s*(\[[^\]]*\])', text)
    lo_m = re.search(r'"location"\s*:\s*"([^"]+)"', text)
    sg_m = re.search(r'"(?:subgoal|current_subgoal)"\s*:\s*"([^"]+)"', text)
    th_m = re.search(r'"thought"\s*:\s*"([^"]+)"', text)

    recovered_actions: Optional[List[str]] = None
    if ac_m:
        try:
            recovered_actions = _sanitize_actions(json.loads(ac_m.group(1)))
        except json.JSONDecodeError:
            recovered_actions = None

    raw_tool = tl_m.group(1).strip().lower() if tl_m else "press_buttons"
    tool = raw_tool if raw_tool in VALID_TOOLS else "press_buttons"
    if recovered_actions is None and not st_m and tool == "press_buttons":
        return None

    return AgentDecision(
        thought=(th_m.group(1).strip() if th_m else "") or "Để xem bước tiếp theo nên đi đâu nào...",
        location=(lo_m.group(1).strip() if lo_m else "") or fallback_location,
        current_subgoal=(sg_m.group(1).strip() if sg_m else "") or fallback_subgoal,
        actions=recovered_actions or ["A"],
        screen_type=(st_m.group(1).strip().lower() if st_m else "overworld") or "overworld",
        tool=tool,
        tool_arg=ta_m.group(1).strip() if ta_m else "",
    )


def _parse_decision_json(
    raw_text: str,
    fallback_location: str,
    fallback_subgoal: str,
) -> AgentDecision:
    """Extract structured JSON decision from LLM output safely (stripping <think> blocks)."""
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL)
    cleaned = re.sub(r"<think>.*?(?=\{)", "", cleaned, flags=re.DOTALL)
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(0))
            thought = str(data.get("thought", "")).strip()
            screen_type = str(data.get("screen_type", "overworld")).strip().lower() or "overworld"
            raw_tool = str(data.get("tool", "press_buttons")).strip().lower()
            tool = raw_tool if raw_tool in VALID_TOOLS else "press_buttons"
            tool_arg = str(data.get("tool_arg", "")).strip()
            location = str(data.get("location", "")).strip() or fallback_location
            subgoal = (
                str(
                    data.get("subgoal")
                    or data.get("current_subgoal")
                    or data.get("notes")
                    or ""
                ).strip()
                or fallback_subgoal
            )
            milestone = str(
                data.get("milestone") or data.get("completed_milestone") or ""
            ).strip()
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
                tool=tool,
                tool_arg=tool_arg,
                completed_milestone=milestone,
                lesson=lesson,
            )
        except json.JSONDecodeError:
            pass

    recovered = _recover_partial_json(cleaned, fallback_location, fallback_subgoal)
    if recovered is not None:
        return recovered

    print(f"[ParseWarn] raw={_truncate(raw_text, 160)!r}", flush=True)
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
    """Build a strictly budgeted prompt (<1600 chars) with delta, novelty, tabu, and RAG context."""
    milestones_str = (
        "\n".join(f"  - {_truncate(m, 55)}" for m in memory.completed_milestones[-4:])
        if memory.completed_milestones
        else "  - (Chưa có)"
    )
    knowledge_items = memory.retrieved_knowledge[:4] or [
        f"[{memory.location}] {l}" for l in memory.lessons[-4:]
    ]
    lessons_str = (
        "\n".join(f"  - {_truncate(item, 90)}" for item in knowledge_items[:4])
        if knowledge_items
        else "  - (Chưa có)"
    )
    if memory.episodes:
        ep_lines = []
        for ep in memory.episodes[-4:]:
            acts = ",".join(ep.get("actions", []))
            outcome = ep.get("outcome", "ok")
            loc = _truncate(ep.get("location", "?"), 20)
            thought = _truncate(ep.get("thought", ""), 48)
            ep_lines.append(
                f"  #{ep.get('step', '?')} [{loc}] [{acts}]({outcome}) | {thought}"
            )
        episodes_str = "\n".join(ep_lines)
    else:
        episodes_str = "  - (Lượt đầu tiên)"

    cells_note = f" tại [{','.join(memory.last_changed_cells[:3])}]" if memory.last_changed_cells else ""
    outcome_map = {
        "blocked": f"BỊ CHẶN (đổi {memory.last_diff_pct:.1f}% -> nút vừa bấm vô ích)",
        "micro_change": f"THAY ĐỔI NHỎ{cells_note} ({memory.last_diff_pct:.1f}%, con trỏ/chữ vừa đổi)",
        "moved": f"ĐÃ DI CHUYỂN/TƯƠNG TÁC{cells_note} ({memory.last_diff_pct:.1f}%)",
        "scene_change": f"CHUYỂN CẢNH MỚI ({memory.last_diff_pct:.1f}%!)",
        "initial": "Lượt khởi đầu",
    }
    feedback_line = outcome_map.get(memory.last_outcome, f"Đổi {memory.last_diff_pct:.1f}%")

    if memory.last_visit_count <= 1:
        novelty_line = "MỚI TINH (lần 1)"
    elif memory.last_visit_count >= 5:
        novelty_line = f"Cảnh cũ lặp lại (lần {memory.last_visit_count}, hãy tìm hướng/nút mới!)"
    else:
        novelty_line = f"Đã qua {memory.last_visit_count} lần"

    tabu_str = ", ".join(memory.blocked_actions_here[:5]) if memory.blocked_actions_here else "(Chưa)"
    untried_str = ", ".join(memory.untried_buttons_here[:7]) if memory.untried_buttons_here else "(Đã thử hết)"

    spatial_block = ""
    if memory.rpg_context:
        spatial_block = f"{memory.rpg_context[:380]}\n"
    elif memory.open_directions or memory.void_directions:
        open_s = ",".join(memory.open_directions) or "Không rõ"
        void_s = ",".join(memory.void_directions) or "Không"
        spatial_block = f"Quanh nhân vật (B2): Mở=[{open_s}] | Ngoài map=[{void_s}]\n"

    stuck_hint = (
        f"\n⚠️ KẸT ({memory.stuck_count} lượt): Dùng tool explore_map hoặc đổi hướng Mở!"
        if is_stuck
        else ""
    )

    return (
        f"{spatial_block}"
        f"Lượt trước: {feedback_line}\n"
        f"Trạng thái cảnh: {novelty_line}\n"
        f"ĐÃ THỬ VÔ ÍCH ở cảnh này (CẤM lặp): {tabu_str}\n"
        f"Nút CHƯA THỬ ở đây: {untried_str}\n"
        f"Cột mốc:\n{milestones_str}\n"
        f"Kiến thức RAG:\n{lessons_str}\n"
        f"Vị trí: {_truncate(memory.location, 36)} | Mục tiêu: {_truncate(memory.current_subgoal, 60)}\n"
        f"4 lượt gần nhất:\n{episodes_str}"
        f"{stuck_hint}\n"
        f"[Lượt #{memory.step_count + 1}] Nhìn ảnh A1-C3 và trả về JSON."
    )


def choose_model_route(memory: AgentMemory, is_stuck: bool) -> Tuple[str, bool]:
    """Select (model_tier, enable_thinking): 'fast' Qwen3-VL-4B vs 'smart' Qwen3.5."""
    is_hard = (
        bool(is_stuck)
        or memory.last_visit_count >= 5
        or (memory.screen_type in ("naming", "menu", "battle") and memory.stuck_count >= 1)
    )
    if is_hard:
        return ("smart", True)
    if memory.screen_type == "battle":
        return ("smart", False)
    return ("fast", False)


def _summarize_evicted_turns(evicted: List[Dict[str, str]]) -> str:
    parts: List[str] = []
    for turn in evicted:
        raw_ast = turn.get("assistant", "")
        try:
            data = json.loads(raw_ast)
            loc = _truncate(data.get("location", "?"), 18)
            acts = ",".join(data.get("actions", []))
            parts.append(f"[{loc}:{acts}]")
        except Exception:
            parts.append(_truncate(raw_ast, 36))
    return " -> ".join(parts)


def _extract_loc_actions(raw_json: str) -> Optional[Tuple[str, Tuple[str, ...]]]:
    try:
        d = json.loads(raw_json)
        loc = str(d.get("location", "")).strip().lower()
        acts = tuple(str(a).strip().upper() for a in d.get("actions", []))
        return (loc, acts)
    except Exception:
        return None


def append_session_turn(
    memory: AgentMemory,
    user_summary: str,
    assistant_json: str,
    tag: str = "llm",
    max_turns: int = 10,
    keep_recent: int = 4,
) -> None:
    """Append a multi-turn session item, collapsing consecutive reflex/repeat turns and compacting in blocks."""
    if tag == "reflex" and memory.session_turns and memory.session_turns[-1].get("tag") == "reflex":
        last = memory.session_turns[-1]
        count = int(last.get("count", "1")) + 1
        last["count"] = str(count)
        last["user"] = _truncate(f"{user_summary} (x{count})", 240)
        last["assistant"] = _truncate(assistant_json, 220)
        return

    if tag == "llm" and memory.session_turns and memory.session_turns[-1].get("tag") == "llm":
        last = memory.session_turns[-1]
        prev_sig = _extract_loc_actions(last.get("assistant", ""))
        curr_sig = _extract_loc_actions(assistant_json)
        if prev_sig is not None and prev_sig == curr_sig:
            count = int(last.get("count", "1")) + 1
            last["count"] = str(count)
            last["user"] = _truncate(
                f"{user_summary} ⚠️ Đang lặp cùng 1 hành động! (x{count})", 240
            )
            last["assistant"] = _truncate(assistant_json, 220)
            return

    memory.session_turns.append(
        {
            "user": _truncate(user_summary, 240),
            "assistant": _truncate(assistant_json, 220),
            "tag": tag,
            "count": "1",
        }
    )

    if len(memory.session_turns) > max_turns:
        evicted = memory.session_turns[:-keep_recent]
        memory.session_turns = memory.session_turns[-keep_recent:]
        digest = _summarize_evicted_turns(evicted)
        if digest:
            combined = f"{memory.session_summary} | {digest}".strip(" |")
            memory.session_summary = combined[-500:]


def format_turn_prompt(memory: AgentMemory, is_stuck: bool) -> str:
    """Compact current-turn prompt when prior turns are already in the rolling session."""
    knowledge_items = memory.retrieved_knowledge[:4] or [
        f"[{memory.location}] {l}" for l in memory.lessons[-3:]
    ]
    lessons_str = (
        "\n".join(f"  - {_truncate(item, 90)}" for item in knowledge_items[:4])
        if knowledge_items
        else "  - (Chưa có)"
    )

    cells_note = f" tại [{','.join(memory.last_changed_cells[:3])}]" if memory.last_changed_cells else ""
    outcome_map = {
        "blocked": f"BỊ CHẶN (đổi {memory.last_diff_pct:.1f}% -> nút vừa bấm vô ích)",
        "micro_change": f"THAY ĐỔI NHỎ{cells_note} ({memory.last_diff_pct:.1f}%, con trỏ/chữ vừa đổi)",
        "moved": f"ĐÃ DI CHUYỂN/TƯƠNG TÁC{cells_note} ({memory.last_diff_pct:.1f}%)",
        "scene_change": f"CHUYỂN CẢNH MỚI ({memory.last_diff_pct:.1f}%!)",
        "initial": "Lượt khởi đầu",
    }
    feedback_line = outcome_map.get(memory.last_outcome, f"Đổi {memory.last_diff_pct:.1f}%")

    if memory.last_visit_count <= 1:
        novelty_line = "MỚI TINH (lần 1)"
    elif memory.last_visit_count >= 5:
        novelty_line = f"Cảnh cũ lặp lại (lần {memory.last_visit_count}, hãy dùng explore_map hoặc đổi hướng!)"
    else:
        novelty_line = f"Đã qua {memory.last_visit_count} lần"

    tabu_str = ", ".join(memory.blocked_actions_here[:5]) if memory.blocked_actions_here else "(Chưa)"
    untried_str = ", ".join(memory.untried_buttons_here[:7]) if memory.untried_buttons_here else "(Đã thử hết)"
    spatial_block = ""
    if memory.rpg_context:
        spatial_block = f"{memory.rpg_context[:420]}\n"
    elif memory.open_directions or memory.void_directions:
        open_s = ",".join(memory.open_directions) or "Không rõ"
        void_s = ",".join(memory.void_directions) or "Không"
        spatial_block = f"Quanh nhân vật (B2): Mở=[{open_s}] | Ngoài map=[{void_s}]\n"

    stuck_hint = (
        f"\n⚠️ KẸT ({memory.stuck_count} lượt): Hãy chọn tool explore_map hoặc đổi sang hướng Mở!"
        if is_stuck
        else ""
    )

    return (
        f"{spatial_block}"
        f"Lượt trước: {feedback_line}\n"
        f"Trạng thái cảnh: {novelty_line}\n"
        f"ĐÃ THỬ VÔ ÍCH ở cảnh này (CẤM lặp): {tabu_str}\n"
        f"Nút CHƯA THỬ ở đây: {untried_str}\n"
        f"Kiến thức RAG:\n{lessons_str}\n"
        f"Vị trí: {_truncate(memory.location, 36)} | Mục tiêu: {_truncate(memory.current_subgoal, 60)}"
        f"{stuck_hint}\n"
        f"[Lượt #{memory.step_count + 1}] Nhìn ảnh A1-C3 và trả về JSON."
    )


def build_chat_messages(
    memory: AgentMemory,
    user_text: str,
    image_item: Dict[str, Any],
    system_as_list: bool = False,
) -> List[Dict[str, Any]]:
    """Build multi-turn session messages with anchored summary and strictly 1 image on current turn."""
    def _txt(val: str) -> Any:
        return [{"type": "text", "text": val}] if system_as_list else val

    system_text = build_system_prompt(memory.grand_goal)
    messages: List[Dict[str, Any]] = [{"role": "system", "content": _txt(system_text)}]

    if memory.session_summary:
        messages.append(
            {"role": "user", "content": _txt(f"[Tóm tắt phiên {memory.session_id}]: {memory.session_summary}")}
        )
        messages.append(
            {"role": "assistant", "content": _txt("Đã nắm bối cảnh hành trình trước đó.")}
        )

    for turn in memory.session_turns:
        messages.append({"role": "user", "content": _txt(turn.get("user", ""))})
        messages.append({"role": "assistant", "content": _txt(turn.get("assistant", ""))})

    messages.append(
        {
            "role": "user",
            "content": [image_item, {"type": "text", "text": user_text}],
        }
    )
    return messages


class BaseGameAgent:
    """Shared dual-brain memory, System 1 fast reflex, Tabu Mask, Novelty, and anti-stuck."""

    def __init__(
        self,
        game_goal: str = DEFAULT_GAME_GOAL,
        anti_stuck_threshold: int = 2,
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
        self._last_state_hash: str = ""
        self._last_screen_type: str = "title"
        self._consecutive_fast_dialog: int = 0
        self._consecutive_policy_hits: int = 0
        self._prev_stuck_count: int = 0
        self._micro_repeat_count: int = 0
        self._pending_observation: Optional[Tuple[bool, str, float]] = None
        self._recent_state_hashes: List[str] = []
        self._recent_action_seqs: List[str] = []
        self._steps_since_novel: int = 0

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

    def observe_frame(
        self, frame: Image.Image, idle_frame: Optional[Image.Image] = None
    ) -> Tuple[bool, str, float]:
        """Measure smart visual delta, update state-action memory, novelty, and breakthrough lessons."""
        idle_noise = measure_idle_noise(idle_frame, frame)
        delta = analyze_visual_delta(self._prev_frame, frame, idle_noise=idle_noise)
        state_hash = compute_state_hash(frame)
        spatial = analyze_open_directions(frame)

        self.memory.last_outcome = delta.outcome
        self.memory.last_diff_pct = round(delta.raw_ratio * 100.0, 1)
        self.memory.last_changed_cells = list(delta.changed_cells)
        self.memory.last_state_hash = state_hash
        self.memory.open_directions = spatial["open"]
        self.memory.void_directions = spatial["void"]

        if self.memory.episodes:
            self.memory.episodes[-1]["outcome"] = delta.outcome

        is_novel = state_hash != self._last_state_hash
        recent_hash_hits = sum(
            1 for h in self._recent_state_hashes[-6:] if hamming_distance(state_hash, h) <= 3
        )
        self._recent_state_hashes.append(state_hash)
        self._recent_state_hashes = self._recent_state_hashes[-8:]

        if self.knowledge_base is not None:
            if self._last_actions and delta.outcome != "initial":
                if self._last_state_hash:
                    self.knowledge_base.record_state_action(
                        self._last_state_hash,
                        self._last_actions,
                        delta.outcome,
                        self._last_screen_type or self.memory.screen_type,
                        self.memory.step_count,
                    )
                self.knowledge_base.penalize_contradicting_rules(
                    self._last_location or self.memory.location,
                    self._last_actions,
                    delta.outcome,
                )
                if delta.outcome == "blocked":
                    act_str = ",".join(self._last_actions)
                    self.knowledge_base.record_rule(
                        self._last_location or self.memory.location,
                        self.memory.current_subgoal,
                        self._last_actions,
                        "blocked",
                        f"Bấm {act_str} bị chặn, không đổi hình",
                        self.memory.step_count,
                    )

            visit_count, is_novel = self.knowledge_base.record_visit(
                state_hash, self.memory.location, self.memory.step_count
            )
            self.memory.last_visit_count = visit_count

            summary = self.knowledge_base.get_state_action_summary(state_hash)
            self.memory.blocked_actions_here = summary["blocked_actions"]
            self.memory.untried_buttons_here = summary["untried_buttons"]

            if (
                self._prev_stuck_count >= 2
                and delta.outcome in ("scene_change", "moved")
                and self._last_actions
                and recent_hash_hits == 0
            ):
                self.knowledge_base.record_reflection(
                    self._last_location or self.memory.location,
                    f"Thoát kẹt thành công bằng {','.join(self._last_actions)}",
                    self.memory.step_count,
                )
        else:
            self.memory.last_visit_count = 1 if is_novel else self.memory.last_visit_count + 1

        if is_novel:
            self._steps_since_novel = 0
        else:
            self._steps_since_novel += 1

        is_oscillating = (not is_novel) and (
            recent_hash_hits >= 2
            or (
                self._steps_since_novel >= 4
                and len(self._recent_action_seqs) >= 2
                and self._recent_action_seqs[-1] == self._recent_action_seqs[-2]
            )
        )

        if is_oscillating and self._last_actions:
            last_seq = ",".join(self._last_actions)
            if self.knowledge_base is not None:
                if self._last_state_hash:
                    self.knowledge_base.record_state_action(
                        self._last_state_hash,
                        self._last_actions,
                        "blocked",
                        self._last_screen_type or self.memory.screen_type,
                        self.memory.step_count,
                    )
                self.knowledge_base.penalize_contradicting_rules(
                    self._last_location or self.memory.location,
                    self._last_actions,
                    "blocked",
                )
            if last_seq not in self.memory.blocked_actions_here:
                self.memory.blocked_actions_here = ([last_seq] + self.memory.blocked_actions_here)[:8]

        if (
            delta.outcome == "micro_change"
            and self._last_state_hash
            and hamming_distance(state_hash, self._last_state_hash) <= 3
        ):
            self._micro_repeat_count += 1
        else:
            self._micro_repeat_count = 0

        if is_oscillating or delta.outcome == "blocked" or self._micro_repeat_count > 5:
            self.memory.stuck_count += 1
        elif delta.outcome in ("moved", "scene_change") or is_novel:
            self.memory.stuck_count = 0

        self._prev_frame = frame.copy()
        return (
            self.memory.stuck_count >= self.anti_stuck_threshold,
            delta.outcome,
            delta.raw_ratio,
        )

    def try_fast_reflex(
        self, frame: Image.Image, idle_frame: Optional[Image.Image] = None
    ) -> Optional[AgentDecision]:
        """System 1 local fast reflex (<5ms): auto-advance dialog or execute proven cached policy."""
        is_stuck, outcome, ratio = self.observe_frame(frame, idle_frame=idle_frame)
        self._pending_observation = (is_stuck, outcome, ratio)

        # Rule A: Dialog Auto-Advance
        if (
            self.memory.screen_type == "dialog"
            and outcome in ("moved", "micro_change", "scene_change")
            and not is_stuck
            and detect_dialog_box_heuristic(frame)
            and self._consecutive_fast_dialog < 5
        ):
            self._pending_observation = None
            self._consecutive_fast_dialog += 1
            self._consecutive_policy_hits = 0
            decision = AgentDecision(
                thought="Đọc nhanh đoạn thoại này nha!",
                location=self.memory.location,
                current_subgoal=self.memory.current_subgoal,
                actions=["A", "A"],
                screen_type="dialog",
                is_stuck=False,
                is_fast_reflex=True,
            )
            self.record_decision(decision, observed_outcome=outcome)
            return decision

        # Rule B: Learned Policy Cache
        if (
            self.knowledge_base is not None
            and not is_stuck
            and self._consecutive_policy_hits < 2
            and self.memory.last_visit_count <= 8
        ):
            cached = self.knowledge_base.get_cached_policy(
                self.memory.last_state_hash, self.memory.screen_type
            )
            if cached and ",".join(cached) not in self.memory.blocked_actions_here:
                self._pending_observation = None
                self._consecutive_policy_hits += 1
                self._consecutive_fast_dialog = 0
                decision = AgentDecision(
                    thought="Chỗ này mình nhớ bài rồi, đi lẹ luôn!",
                    location=self.memory.location,
                    current_subgoal=self.memory.current_subgoal,
                    actions=cached,
                    screen_type=self.memory.screen_type,
                    is_stuck=False,
                    is_fast_reflex=True,
                )
                self.record_decision(decision, observed_outcome=outcome)
                return decision

        self._consecutive_fast_dialog = 0
        self._consecutive_policy_hits = 0
        return None

    def _consume_observation(
        self, frame: Image.Image, skip_delta_update: bool = False
    ) -> Tuple[bool, str, float]:
        if self._pending_observation is not None:
            obs = self._pending_observation
            self._pending_observation = None
            return obs
        if skip_delta_update:
            is_stuck = self.memory.stuck_count >= self.anti_stuck_threshold
            return is_stuck, self.memory.last_outcome, self.memory.last_diff_pct / 100.0
        return self.observe_frame(frame)

    def build_user_prompt(self, is_stuck: bool) -> str:
        return format_memory_prompt(self.memory, is_stuck)

    def _pick_systematic_exploration(self, decision: AgentDecision) -> Optional[List[str]]:
        untried = list(self.memory.untried_buttons_here)
        screen = (decision.screen_type or self.memory.screen_type or "overworld").lower()
        open_dirs = list(self.memory.open_directions)
        void_dirs = set(self.memory.void_directions)
        blocked = set(self.memory.blocked_actions_here)
        last_lead = self._last_actions[0] if self._last_actions else ""

        if screen in ("naming", "menu", "title"):
            if "START" in untried:
                return ["START", "A"]
            if "B" in untried:
                return ["B"]
            if "DOWN" in untried and "RIGHT" in untried:
                return ["DOWN", "DOWN", "RIGHT", "RIGHT", "A"]
            for btn in untried:
                return [btn]
        else:
            # 1. Open & untried directions first (3-step burst away from walls/stairs)
            for d in ("DOWN", "LEFT", "RIGHT", "UP"):
                if d in open_dirs and d in untried:
                    cand = [d, d, d]
                    if ",".join(cand) not in blocked:
                        return cand
            # 2. Any open direction not equal to the repeated lead & not blocked
            for d in open_dirs:
                if d != last_lead:
                    cand = [d, d, d]
                    if ",".join(cand) not in blocked:
                        return cand
            # 3. Any untried non-void direction
            for d in ("RIGHT", "DOWN", "LEFT", "UP"):
                if d in untried and d not in void_dirs:
                    return [d, d, d]
            for d in ("RIGHT", "DOWN", "LEFT", "UP"):
                if d in untried:
                    return [d, d, d]
            if "B" in untried:
                return ["B"]
            if "START" in untried:
                return ["START"]
        return None

    def _apply_anti_stuck_override(self, decision: AgentDecision) -> AgentDecision:
        """Enforce Tabu Mask on blocked/looping sequences and switch overworld stuck turns to explore_map."""
        act_seq = ",".join(decision.actions)
        prev_actions = self.memory.episodes[-1].get("actions", []) if self.memory.episodes else []
        is_repeating_loop = (decision.actions == prev_actions) and self.memory.last_visit_count >= 3

        if act_seq in self.memory.blocked_actions_here or is_repeating_loop:
            alt = self._pick_systematic_exploration(decision)
            if alt is not None and ",".join(alt) not in self.memory.blocked_actions_here:
                decision.actions = alt
                if (decision.screen_type or self.memory.screen_type) == "overworld":
                    decision.tool = "explore_map"
                decision.thought = "Hướng vừa rồi bị kẹt/lặp rồi, mình chuyển sang hướng Mở khác!"
                decision.lesson = ""
                return decision

        if not decision.is_stuck:
            return decision

        only_non_dir = all(btn not in _DIRECTIONAL_BUTTONS for btn in decision.actions)
        if decision.actions == prev_actions or only_non_dir or act_seq in self.memory.blocked_actions_here:
            systematic = self._pick_systematic_exploration(decision)
            if systematic is not None:
                decision.actions = systematic
            else:
                pattern = _EXPLORE_PATTERNS[self.memory.step_count % len(_EXPLORE_PATTERNS)]
                decision.actions = list(pattern)
            if (decision.screen_type or self.memory.screen_type) == "overworld":
                decision.tool = "explore_map"
            decision.thought = "Bị kẹt chỗ cũ rồi, mình thử hướng khác khám phá xem sao!"
            decision.lesson = ""
        return decision

    def record_decision(self, decision: AgentDecision, observed_outcome: str = "moved") -> None:
        self._prev_stuck_count = self.memory.stuck_count
        self.memory.step_count += 1
        prev_location = self._last_location or self.memory.location
        self.memory.location = decision.location
        self.memory.current_subgoal = decision.current_subgoal
        self.memory.screen_type = decision.screen_type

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
            if (
                observed_outcome == "scene_change"
                and self._last_actions
                and prev_location
                and prev_location.strip().lower() != decision.location.strip().lower()
                and self.memory.last_visit_count <= 2
            ):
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
        self.memory.history = self.memory.history[-self.max_history * 2 :]

        tag = "reflex" if decision.is_fast_reflex else "llm"
        if decision.is_fast_reflex:
            user_summary = f"[System 1 phản xạ nhanh | {decision.location}] Trước: {observed_outcome}"
        else:
            user_summary = (
                f"[Lượt #{self.memory.step_count} | {decision.location}] "
                f"Trước: {observed_outcome} ({self.memory.last_diff_pct:.1f}%), qua {self.memory.last_visit_count} lần"
            )
        assistant_json = json.dumps(
            {
                "screen_type": decision.screen_type,
                "tool": decision.tool,
                "actions": decision.actions[:6],
                "location": _truncate(decision.location, 25),
                "subgoal": _truncate(decision.current_subgoal, 40),
                "thought": _truncate(decision.thought, 60),
            },
            ensure_ascii=False,
        )
        append_session_turn(self.memory, user_summary, assistant_json, tag=tag)

        self._last_actions = list(decision.actions)
        self._last_location = decision.location
        self._last_state_hash = self.memory.last_state_hash
        self._last_screen_type = decision.screen_type
        self._recent_action_seqs.append(",".join(decision.actions))
        self._recent_action_seqs = self._recent_action_seqs[-6:]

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
        is_stuck, outcome, _ = self._consume_observation(frame)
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
    """Transformers-based Qwen3-VL / Qwen3.5 / Qwen2.5-VL agent with smart quantization & SDPA."""

    def __init__(
        self,
        model_id: str = "Qwen/Qwen3-VL-4B-Instruct-FP8",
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
        from transformers import AutoProcessor, BitsAndBytesConfig

        self.model_id = model_id
        self.min_pixels = min_pixels
        self.max_pixels = max_pixels

        use_bf16 = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
        compute_dtype = torch.bfloat16 if use_bf16 else torch.float16
        self.compute_dtype_name = "bfloat16" if use_bf16 else "float16"

        is_fp8 = model_id.upper().endswith("-FP8") or "-FP8" in model_id.upper()
        env_4bit = os.getenv("LOAD_IN_4BIT")
        vram_gb = (
            torch.cuda.get_device_properties(0).total_memory / (1024**3)
            if torch.cuda.is_available()
            else 0.0
        )
        is_large_non_fp8 = (not is_fp8) and any(tag in model_id.upper() for tag in ("7B", "8B", "9B", "14B", "32B"))
        use_4bit = (
            env_4bit == "1"
            if env_4bit is not None
            else (is_large_non_fp8 and vram_gb < 20.0)
        )

        load_kwargs: Dict[str, Any] = {"device_map": "auto"}
        if use_4bit:
            load_kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_compute_dtype=compute_dtype,
                bnb_4bit_use_double_quant=True,
                bnb_4bit_quant_type="nf4",
            )
        elif not is_fp8:
            load_kwargs["torch_dtype"] = compute_dtype

        self.processor = AutoProcessor.from_pretrained(
            model_id,
            min_pixels=min_pixels,
            max_pixels=max_pixels,
        )

        try:
            from transformers import AutoModelForImageTextToText

            model_cls = AutoModelForImageTextToText
        except ImportError:
            from transformers import Qwen2_5_VLForConditionalGeneration

            model_cls = Qwen2_5_VLForConditionalGeneration

        self.attn_impl = "sdpa"
        try:
            self.model = model_cls.from_pretrained(
                model_id, attn_implementation="sdpa", **load_kwargs
            )
        except Exception:
            self.attn_impl = "eager"
            self.model = model_cls.from_pretrained(model_id, **load_kwargs)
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
        is_stuck, outcome, _ = self._consume_observation(frame, skip_delta_update=skip_delta_update)
        vision_frame = frame.convert("RGB") if skip_frame_prep else prepare_ai_vision_frame(frame, draw_grid=True)
        if self.knowledge_base is not None:
            self.refresh_retrieved_knowledge()
        user_text = (
            format_turn_prompt(self.memory, is_stuck)
            if self.memory.session_turns
            else self.build_user_prompt(is_stuck)
        )
        messages = build_chat_messages(
            self.memory,
            user_text=user_text,
            image_item={"type": "image", "image": vision_frame},
            system_as_list=True,
        )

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
                temperature=0.4,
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


class VLLMOpenAIGameAgent(BaseGameAgent):
    """High-speed OpenAI-compatible vLLM dual-model router with rolling session & thinking toggle."""

    def __init__(
        self,
        vllm_base_url: str = "http://127.0.0.1:8001/v1",
        model_id: str = "Qwen/Qwen3-VL-4B-Instruct-FP8",
        smart_vllm_base_url: str = "",
        smart_model_id: str = "Qwen/Qwen3.5-4B",
        game_goal: str = DEFAULT_GAME_GOAL,
        anti_stuck_threshold: int = 2,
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
        import requests

        self.base_url = vllm_base_url.rstrip("/")
        self.model_id = model_id
        self.smart_base_url = smart_vllm_base_url.rstrip("/") if smart_vllm_base_url else ""
        self.smart_model_id = smart_model_id or model_id
        self.timeout = timeout
        self.compute_dtype_name = "vllm-fp8"
        self.attn_impl = "vllm-paged"
        self.max_pixels = 320 * 288
        self._session = requests.Session()

    def decide(
        self,
        frame: Image.Image,
        skip_frame_prep: bool = False,
        skip_delta_update: bool = False,
    ) -> AgentDecision:
        t0 = time.perf_counter()
        is_stuck, outcome, _ = self._consume_observation(frame, skip_delta_update=skip_delta_update)
        vision_frame = frame.convert("RGB") if skip_frame_prep else prepare_ai_vision_frame(frame, draw_grid=True)
        if self.knowledge_base is not None:
            self.refresh_retrieved_knowledge()

        tier, enable_thinking = choose_model_route(self.memory, is_stuck)
        if tier == "smart" and self.smart_base_url:
            target_url = self.smart_base_url
            target_model = self.smart_model_id
        else:
            target_url = self.base_url
            target_model = self.model_id

        buf = io.BytesIO()
        vision_frame.save(buf, format="PNG")
        img_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        user_text = (
            format_turn_prompt(self.memory, is_stuck)
            if self.memory.session_turns
            else self.build_user_prompt(is_stuck)
        )
        messages = build_chat_messages(
            self.memory,
            user_text=user_text,
            image_item={"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img_b64}"}},
            system_as_list=False,
        )

        lower_id = target_model.lower()
        supports_thinking = ("qwen3.5" in lower_id) or ("thinking" in lower_id)
        effective_thinking = bool(enable_thinking and supports_thinking)

        payload: Dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "max_tokens": 700 if effective_thinking else 180,
            "temperature": 0.4,
        }
        if supports_thinking:
            payload["chat_template_kwargs"] = {"enable_thinking": effective_thinking}
        if not effective_thinking:
            payload["response_format"] = {"type": "json_object"}

        try:
            resp = self._session.post(
                f"{target_url}/chat/completions",
                json=payload,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            raw_output = (data["choices"][0]["message"].get("content") or "").strip()

            # If thinking model exhausted max_tokens inside reasoning_content, retry quickly without thinking
            if not raw_output and effective_thinking:
                retry_payload = dict(payload)
                retry_payload["max_tokens"] = 180
                retry_payload["chat_template_kwargs"] = {"enable_thinking": False}
                retry_payload["response_format"] = {"type": "json_object"}
                resp = self._session.post(
                    f"{target_url}/chat/completions",
                    json=retry_payload,
                    timeout=self.timeout,
                )
                resp.raise_for_status()
                data = resp.json()
                raw_output = (data["choices"][0]["message"].get("content") or "").strip()
                effective_thinking = False

            usage = data.get("usage", {})
            in_tok = usage.get("prompt_tokens", "?")
            out_tok = usage.get("completion_tokens", "?")
            dt = time.perf_counter() - t0
            print(
                f"[vLLM:{tier}|think={int(effective_thinking)}] model={target_model} "
                f"turns={len(self.memory.session_turns)} in={in_tok} out={out_tok} tok in {dt:.2f}s",
                flush=True,
            )
            decision = _parse_decision_json(
                raw_output,
                fallback_location=self.memory.location,
                fallback_subgoal=self.memory.current_subgoal,
            )
        except Exception as exc:
            print(f"[vLLM:{tier}] Request failed ({exc}), using fallback action.", flush=True)
            decision = AgentDecision(
                thought="Não vLLM hơi nghẽn xíu, thử bấm A nha!",
                location=self.memory.location,
                current_subgoal=self.memory.current_subgoal,
                actions=["A"],
                screen_type=self.memory.screen_type,
            )

        decision.is_stuck = is_stuck
        decision.model_tier = tier
        decision.used_thinking = effective_thinking
        decision = self._apply_anti_stuck_override(decision)
        self.record_decision(decision, observed_outcome=outcome)
        return decision


class RemoteColabAgent(BaseGameAgent):
    """Calls a remote FastAPI server running on Google Colab with HTTP Keep-Alive & compact frames."""

    def __init__(
        self,
        api_url: str,
        game_goal: str = DEFAULT_GAME_GOAL,
        anti_stuck_threshold: int = 2,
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
        import requests

        self.api_url = api_url.rstrip("/")
        self.timeout = timeout
        self._session = requests.Session()

    def decide(self, frame: Image.Image) -> AgentDecision:
        is_stuck, outcome, _ = self._consume_observation(frame)
        retrieved = self.refresh_retrieved_knowledge()

        # Send compact native-resolution PNG; server performs 2x upscale + 3x3 grid overlay
        native_rgb = frame.convert("RGB")
        buf = io.BytesIO()
        native_rgb.save(buf, format="PNG")
        img_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        payload = {
            "image_b64": img_b64,
            "needs_frame_prep": True,
            "grand_goal": self.memory.grand_goal,
            "location": self.memory.location,
            "current_subgoal": self.memory.current_subgoal,
            "screen_type": self.memory.screen_type,
            "session_id": self.memory.session_id,
            "session_turns": self.memory.session_turns,
            "session_summary": self.memory.session_summary,
            "rpg_context": self.memory.rpg_context,
            "open_directions": self.memory.open_directions,
            "void_directions": self.memory.void_directions,
            "completed_milestones": self.memory.completed_milestones,
            "lessons": self.memory.lessons,
            "retrieved_knowledge": retrieved,
            "episodes": self.memory.episodes,
            "step_count": self.memory.step_count,
            "stuck_count": self.memory.stuck_count,
            "last_outcome": self.memory.last_outcome,
            "last_diff_pct": self.memory.last_diff_pct,
            "state_hash": self.memory.last_state_hash,
            "visit_count": self.memory.last_visit_count,
            "changed_cells": self.memory.last_changed_cells,
            "blocked_actions": self.memory.blocked_actions_here,
            "untried_buttons": self.memory.untried_buttons_here,
            "is_stuck": is_stuck,
        }
        try:
            resp = self._session.post(f"{self.api_url}/decide", json=payload, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            decision = AgentDecision(
                thought=str(data.get("thought") or "Đang suy nghĩ nước đi tiếp theo..."),
                location=str(data.get("location") or self.memory.location),
                current_subgoal=str(
                    data.get("current_subgoal")
                    or data.get("subgoal")
                    or data.get("notes")
                    or self.memory.current_subgoal
                ),
                actions=_sanitize_actions(data.get("actions", ["A"])),
                screen_type=str(data.get("screen_type") or self.memory.screen_type or "overworld").strip().lower(),
                tool=str(data.get("tool") or "press_buttons").strip().lower() if str(data.get("tool") or "press_buttons").strip().lower() in VALID_TOOLS else "press_buttons",
                tool_arg=str(data.get("tool_arg") or "").strip(),
                completed_milestone=str(data.get("completed_milestone") or data.get("milestone") or "").strip(),
                lesson=str(data.get("lesson", "")).strip(),
                is_stuck=is_stuck,
                model_tier=str(data.get("model_tier") or "fast"),
                used_thinking=bool(data.get("used_thinking", False)),
            )
        except Exception as exc:
            print(f"[RemoteColabAgent] Request failed ({exc}), using fallback action.")
            decision = AgentDecision(
                thought="Mạng nối tới Colab hơi lag xíu, mình thử bấm A xem sao!",
                location=self.memory.location,
                current_subgoal=self.memory.current_subgoal,
                actions=["A"],
                screen_type=self.memory.screen_type,
                is_stuck=is_stuck,
            )

        decision = self._apply_anti_stuck_override(decision)
        self.record_decision(decision, observed_outcome=outcome)
        return decision
