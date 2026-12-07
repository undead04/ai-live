"""Compact, deduplicated renderer for battle prompts and replayable debug payloads."""

from dataclasses import dataclass
import math
import re
from typing import Any, Dict, List, Optional, Sequence


PROMPT_TOKEN_BUDGET = 2800
MESSAGE_OVERHEAD_TOKENS = 8


def build_battle_system_prompt() -> str:
    """Build the pure tactical Pokémon Showdown system prompt (KV-cache friendly)."""
    return (
        "Bạn là AI chiến thuật Pokémon Showdown thể thức Gen 9 Random Battle (Singles).\n"
        "Nhiệm vụ: Chọn ĐÚNG 1 hành động hợp lệ từ danh sách # ACTIONS và chỉ cập nhật TEAM PLAN khi thế trận đổi chiều.\n\n"
        "QUY TẮC BẮT BUỘC:\n"
        "1. TIN SỐ LIỆU PYTHON TUYỆT ĐỐI: Không tự tính lại sát thương, tốc độ hay sát thương bẫy. "
        "Mọi thông số %HP, OHKO/2HKO, hazard và speed đã được tính từ battle state; hãy dùng nguyên các giá trị được cung cấp.\n"
        "2. XỬ LÝ GỢI Ý [RL]/[HEUR]: Các nhãn này phản ánh giá trị đổi máu ngắn hạn, nhưng có thể bỏ sót "
        "việc giữ Win-con, thời điểm Terastallize và chiêu chưa lộ của Random Battle. Nếu gợi ý khiến mất Win-con vô ích "
        "hoặc chết vì bẫy/setup, hãy bác bỏ và giải thích ngắn gọn; không mặc định gợi ý là quyết định cuối.\n"
        "3. KỶ LUẬT RANDOM BATTLE: Đối thủ có thể có chiêu phổ biến chưa lộ trong mục Likely moves. "
        "Nếu tốc độ chưa chắc chắn, tính đến khả năng đối thủ cầm Choice Scarf. Không Tera sớm trừ khi nó xoay chuyển "
        "thế thua hoặc mở đường sweep có khả năng thắng rõ ràng.\n"
        "4. KỶ LUẬT ĐỔI PLAN: Chỉ cập nhật TEAM PLAN khi REPLAN_TRIGGER=YES hoặc có biến cố lớn như mất Win-con, "
        "đối thủ lộ counter cứng mới hay bất ngờ Terastallize. Python quyết định schema: nếu trigger bật, "
        "updated_plan là bắt buộc; nếu không, tuyệt đối không thêm field này.\n"
        "5. ĐẦU RA: Trả về đúng một JSON hợp lệ theo schema được cung cấp, không thêm văn bản ngoài JSON. "
        "Viết cực ngắn bằng tiếng Việt (mỗi field threat_analysis và candidate_comparison tối đa 1 câu <=15 từ); "
        "chọn action_id chính xác trong # ACTIONS, không tự tạo hành động.\n"
        "Đọc STATE, CURRENT PLAN, ACTIVE MATCHUP, ACTIONS, thông tin đối thủ đã lộ và RECENT LOG; "
        "ưu tiên PHÂN TÍCH CHIẾN THUẬT (Tầng 1) và SỔ TRINH SÁT ĐỊCH.\n"
        "Các field JSON theo đúng thứ tự schema: \"threat_analysis\", \"candidate_comparison\", \"action_id\"; "
        "chỉ có thêm \"updated_plan\" khi schema yêu cầu."
    )


BATTLE_SYSTEM_PROMPT: str = build_battle_system_prompt()


@dataclass
class RenderedPrompt:
    user_prompt: str
    action_id_map: Dict[str, str]
    debug_payload: Dict[str, Any]
    system_prompt_tokens: int
    user_prompt_tokens: int
    estimated_prompt_tokens: int


def estimate_tokens(text: str) -> int:
    """Conservative lightweight estimate without loading a model tokenizer."""
    return math.ceil(len((text or "").encode("utf-8")) / 3)


def build_action_id_map(legal_actions: Sequence[str]) -> Dict[str, str]:
    """Assign deterministic compact IDs while keeping base move and gimmick variants related."""
    action_ids: Dict[str, str] = {}
    move_ids: Dict[str, str] = {}
    switch_count = 0

    for action in legal_actions:
        clean = str(action).strip()
        if clean.startswith("move:"):
            move_part = clean.split(":", 1)[1]
            move_name, *modifiers = move_part.split("+")
            base_id = move_ids.get(move_name)
            if base_id is None:
                base_id = f"m{len(move_ids) + 1}"
                move_ids[move_name] = base_id
            suffix = ""
            if modifiers:
                suffix = "_" + "_".join(
                    re.sub(r"[^a-z0-9]", "", modifier.lower()) for modifier in modifiers
                )
            action_ids[f"{base_id}{suffix}"] = clean
        elif clean.startswith("switch:"):
            switch_count += 1
            action_ids[f"s{switch_count}"] = clean
        else:
            action_ids[f"a{len(action_ids) + 1}"] = clean
    return action_ids


def _append_block(lines: List[str], heading: str, content: Sequence[str]) -> None:
    clean = [str(line).strip() for line in content if str(line).strip()]
    if clean:
        lines.extend((heading, "\n".join(clean)))


def _format_team_plan(team_plan: Dict[str, Any]) -> str:
    parts: List[str] = []
    for key, label in (
        ("win_con", "Win-Con"),
        ("pivot_support", "Pivot/Support"),
        ("sack", "Sack"),
    ):
        values = team_plan.get(key) or []
        if values:
            parts.append(f"{label}: {', '.join(str(value) for value in values)}")
    strategy = str(team_plan.get("strategy") or "").strip()
    if strategy:
        parts.append(f"Strategy: {strategy}")
    return " | ".join(parts)


def _parse_observation(
    observation_text: str,
    legal_actions: Sequence[str],
    action_candidates: Sequence[Dict[str, Any]],
) -> Dict[str, List[str]]:
    lines = (observation_text or "").splitlines()
    sections: Dict[str, List[str]] = {
        "state": [],
        "plan": [],
        "matchup": [],
        "actions": [],
        "bench": [],
        "recent": [],
    }
    used: set[int] = set()
    action_detail_rows: List[str] = []

    if lines:
        sections["state"].append(lines[0].strip())
        used.add(0)

    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("TA:") or stripped.startswith("ĐỊCH:"):
            target = "matchup"
            sections[target].append(stripped)
            used.add(index)
            if index + 1 < len(lines) and lines[index + 1].strip().startswith(("Stats ", "Base ")):
                sections[target].append(lines[index + 1].strip())
                used.add(index + 1)
        elif stripped.startswith(("Tốc độ:", "Speed địch ước tính:")):
            sections["matchup"].append(stripped)
            used.add(index)

    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("Dự bị đội ta"):
            used.add(index)
            body = stripped.split(":", 1)[1] if ":" in stripped else ""
            for entry in body.split(" | "):
                entry = entry.strip()
                if entry.startswith("Đã ngất:"):
                    sections["matchup"].append("Đội ta đã ngất: " + entry.split(":", 1)[1].strip())
                    continue
                if not entry or entry == "không có":
                    continue
                action_detail_rows.append(entry)
        elif stripped.startswith("SỔ TRINH SÁT ĐỊCH:"):
            used.add(index)
            sections["bench"].append(stripped)
            for bench_index in range(index + 1, len(lines)):
                entry = lines[bench_index].strip()
                if not entry.startswith("- "):
                    break
                used.add(bench_index)
                if "[TRÊN SÂN]" in entry:
                    for part in entry.split(" | "):
                        if "Likely Randbats moves" in part:
                            sections["matchup"].append(part)
                else:
                    sections["bench"].append(entry)
        elif stripped.startswith("Chiêu khả dụng:"):
            used.add(index)
            for move_index in range(index + 1, len(lines)):
                entry = lines[move_index].strip()
                if not entry.startswith("- move:"):
                    break
                used.add(move_index)
                action_detail_rows.append(entry)
        elif stripped.startswith(("Thời tiết:", "Sân:", "Bẫy ta:", "Bẫy địch:")):
            sections["matchup"].append(stripped)
            used.add(index)
        elif stripped.startswith("Kỹ năng đặc biệt khả dụng:"):
            sections["matchup"].append(stripped)
            used.add(index)
        elif stripped.startswith("Diễn biến trận") or stripped.startswith("Diễn biến gần đây:"):
            log_text = stripped.split(":", 1)[-1].strip()
            recent_items = [item.strip() for item in re.split(r"\s*;\s*", log_text) if item.strip()]
            sections["recent"].extend(recent_items[-6:])
            used.add(index)

    for index, line in enumerate(lines):
        if index in used:
            continue
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("PHÂN TÍCH VAI TRÒ"):
            sections["plan"].append(stripped)
            for role_index in range(index + 1, len(lines)):
                role_line = lines[role_index].strip()
                if not role_line.startswith("- "):
                    break
                sections["plan"].append(role_line)
                used.add(role_index)
            continue
        if stripped.startswith(("KẾ HOẠCH", "PHÂN TÍCH VAI TRÒ")):
            sections["plan"].append(stripped)
            continue
        if stripped.startswith("- TOP GỢI Ý:") and action_candidates:
            used.add(index)
            for top_index in range(index + 1, len(lines)):
                top_line = lines[top_index].strip()
                if not re.match(r"^\d+\.", top_line):
                    break
                used.add(top_index)
            continue
        if stripped.startswith(("PHÂN TÍCH", "TẦNG 1", "- TOP GỢI Ý:", "- DỰ BÁO", "- Lưu ý:", "- Đã ẩn", "- Cảnh báo")):
            sections["matchup"].append(stripped)
            continue
        if stripped.startswith("*"):
            sections["matchup"].append(stripped)
            continue
        if re.match(r"^\d+\.", stripped):
            sections["matchup"].append(stripped)
            continue
        if stripped.startswith("Nước đi gần đây:"):
            sections["recent"].append(stripped)

    # Keep detailed rows attached to the legal action they describe, not in reserve/move lists.
    detail_by_action: Dict[str, str] = {}
    legal_set = set(legal_actions)
    for entry in action_detail_rows:
        if entry.startswith("- move:"):
            display = entry[2:].split(" | ", 1)[0].strip()
            base = display.split(" [", 1)[0]
            gimmick = display.partition("[")[2].rstrip("]") if "[" in display else ""
            suffix = {
                "TERA": "+tera",
                "MEGA": "+mega",
                "Z-MOVE": "+zmove",
            }
            action = base + suffix.get(gimmick, "")
            if action in legal_set:
                detail_by_action[action] = entry.split(" | ", 1)[1] if " | " in entry else ""
        else:
            for action in legal_actions:
                species = action.split(":", 1)[1] if action.startswith("switch:") else ""
                entry_species = re.sub(r"[^a-z0-9]", "", entry.split("(", 1)[0].split()[0].lower())
                species_id = re.sub(r"[^a-z0-9]", "", species.lower())
                if species_id and entry_species == species_id:
                    detail_by_action[action] = entry

    candidate_by_label = {
        str(candidate.get("label") or ""): candidate for candidate in action_candidates
    }
    action_id_map = build_action_id_map(legal_actions)
    action_rank = {
        str(candidate.get("label") or ""): rank
        for rank, candidate in enumerate(
            sorted(action_candidates, key=lambda item: float(item.get("score") or 0), reverse=True),
            start=1,
        )
    }
    for action_id, action in action_id_map.items():
        detail = detail_by_action.get(action, "")
        candidate = candidate_by_label.get(action, {})
        summary = str(candidate.get("summary") or "")
        tags = candidate.get("advisor_tags") or []
        annotations: List[str] = []
        if summary:
            if summary.startswith(action):
                summary = summary[len(action):].lstrip(" :-|")
            annotations.append(summary)
        if tags:
            annotations.append("Advisor: " + ", ".join(str(tag) for tag in tags))
        if candidate.get("entry_hazard_dmg_pct"):
            annotations.append(
                f"Entry hazard -{float(candidate['entry_hazard_dmg_pct']):.0f}% HP"
            )
        if candidate.get("faints_on_switch"):
            annotations.append("CHẾT NGAY KHI ĐỔI")
        if action in action_rank:
            annotations.insert(0, f"[HEUR #{action_rank[action]}]")
        if annotations:
            detail = " | ".join(part for part in (detail, *annotations) if part)
        if len(detail) > 220:
            detail = detail[:217].rstrip() + "..."
        sections["actions"].append(f"- {action_id} | {action} | {detail}".rstrip(" |"))

    return sections


def render_prompt(
    observation_text: str,
    legal_actions: Sequence[str],
    *,
    system_prompt: str = "",
    game_goal: str = "",
    team_plan: Optional[Dict[str, Any]] = None,
    session_summary: str = "",
    recent_actions: Optional[Sequence[str]] = None,
    needs_replan: bool = False,
    replan_reason: str = "",
    enable_thinking: bool = False,
    switch_loop_warning: str = "",
    debug_payload: Optional[Dict[str, Any]] = None,
    max_tokens: int = PROMPT_TOKEN_BUDGET,
) -> RenderedPrompt:
    """Render a low-noise prompt and retain a complete JSON-ready payload for trace/replay."""
    action_id_map = build_action_id_map(legal_actions)
    source_debug = dict(debug_payload or {})
    candidates = source_debug.get("action_candidates") or []
    parsed = _parse_observation(observation_text, legal_actions, candidates)

    state = ([f"Mục tiêu chính: {game_goal}"] if game_goal else []) + parsed["state"]
    plan: List[str] = []
    if team_plan:
        plan_txt = _format_team_plan(team_plan)
        if plan_txt:
            plan.append("KẾ HOẠCH ĐỘI HÌNH (TEAM PLAN - ĐÃ KHÓA): " + plan_txt)
    plan.extend(parsed["plan"])
    if needs_replan:
        why = f" ({replan_reason})" if replan_reason else ""
        plan.append(
            f"Cần tạo/cập nhật Team Plan{why}: thêm updated_plan hợp lệ vào JSON sau khi chọn action_id."
        )
    matchup = parsed["matchup"]
    if switch_loop_warning:
        matchup.append(switch_loop_warning)
    recent = []
    if session_summary:
        recent.append("Session summary: " + session_summary)
    if recent_actions:
        recent.append("Nước đi gần đây: " + " -> ".join(str(action) for action in recent_actions[-8:]))
    recent.extend(parsed["recent"])
    if enable_thinking:
        matchup.append(
            'Lượt bước ngoặt: phân tích ngắn trong "threat_analysis" và '
            '"candidate_comparison" trước khi chốt action_id.'
        )

    sections = {
        "state": state,
        "plan": plan,
        "matchup": matchup,
        "actions": parsed["actions"],
        "bench": parsed["bench"],
        "recent": recent,
    }
    headings = {
        "state": "# STATE",
        "plan": "# CURRENT PLAN",
        "matchup": "# ACTIVE MATCHUP",
        "actions": "# ACTIONS",
        "bench": "# OPPONENT SCOUTED BENCH",
        "recent": "# RECENT LOG",
    }

    def compose() -> str:
        output: List[str] = []
        for key in ("state", "plan", "matchup", "actions", "bench", "recent"):
            _append_block(output, headings[key], sections[key])
        output.append("Chọn đúng một action_id trong # ACTIONS; không tự tạo action.")
        return "\n\n".join(output)

    system_tokens = estimate_tokens(system_prompt)
    user_prompt = compose()

    def total_tokens() -> int:
        return system_tokens + estimate_tokens(user_prompt) + MESSAGE_OVERHEAD_TOKENS

    # Trim low-priority context first; keep Team Plan protected when replanning.
    trim_order = (
        ("recent", "matchup", "bench", "state", "plan")
        if needs_replan
        else ("recent", "matchup", "bench", "plan", "state")
    )
    for key in trim_order:
        while total_tokens() > max_tokens and sections[key]:
            content = "\n".join(sections[key])
            excess = total_tokens() - max_tokens
            remove_chars = max(80, excess * 3)
            if len(content) <= remove_chars:
                sections[key] = []
            else:
                content = content[:-remove_chars].rstrip()
                sections[key] = [content + " ...[trimmed]"]
            user_prompt = compose()

    if total_tokens() > max_tokens and sections["actions"]:
        sections["actions"] = [
            f"- {action_id} | {action}"
            for action_id, action in action_id_map.items()
        ]
        user_prompt = compose()

    if total_tokens() > max_tokens:
        raise ValueError(
            f"Required prompt content exceeds the {max_tokens}-token budget, "
            "even after trimming context and action details."
        )

    metadata = {
        key: value
        for key, value in source_debug.items()
        if key not in {"observation_text", "legal_actions", "action_id_map", "prompt_text"}
    }
    full_debug = {
        "version": 1,
        **metadata,
        "observation_text": observation_text,
        "legal_actions": list(legal_actions),
        "action_id_map": dict(action_id_map),
        "team_plan": dict(team_plan or {}),
        "session_summary": session_summary,
        "recent_actions": list(recent_actions or [])[-8:],
        "prompt_token_estimate": total_tokens(),
        "prompt_messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "prompt_sections": {
            key: list(values) for key, values in parsed.items()
        },
    }

    return RenderedPrompt(
        user_prompt=user_prompt,
        action_id_map=action_id_map,
        debug_payload=full_debug,
        system_prompt_tokens=system_tokens,
        user_prompt_tokens=estimate_tokens(user_prompt),
        estimated_prompt_tokens=total_tokens(),
    )
