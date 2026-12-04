"""Generate grounded YouTube title prompts (and optional LLM suggestions) for the 30-day ARIA series."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def _max_streak(outcomes: List[bool], target: bool) -> int:
    best = 0
    cur = 0
    for won in outcomes:
        if won is target:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


def _extract_battle_highlights(turns: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Extract up to 4 factual highlights/blunders with exact turn numbers from a battle's turns."""
    highlights: List[Dict[str, Any]] = []
    prev_action = ""
    prev_has_move = False
    repeat_action = ""
    repeat_start_turn = 0
    repeat_count = 0

    def _flush_repeat() -> None:
        if repeat_count >= 3 and repeat_action:
            highlights.append(
                {
                    "type": "repeat_loop",
                    "turn": repeat_start_turn,
                    "end_turn": repeat_start_turn + repeat_count - 1,
                    "detail": f"Lặp {repeat_action} {repeat_count} lượt liên tiếp (T{repeat_start_turn}-T{repeat_start_turn + repeat_count - 1})",
                }
            )

    for idx, t in enumerate(turns, 1):
        turn_no = int(t.get("turn_idx") or idx)
        action = str(t.get("action") or "")
        legal = [str(a) for a in (t.get("legal_actions") or [])]
        has_move = any(a.startswith("move:") for a in legal)

        if action and action == repeat_action:
            repeat_count += 1
        else:
            _flush_repeat()
            repeat_action = action
            repeat_start_turn = turn_no
            repeat_count = 1

        if bool(t.get("used_fallback", False)) or t.get("validation_errors"):
            highlights.append(
                {
                    "type": "fallback_or_error",
                    "turn": turn_no,
                    "detail": f"T{turn_no}: fallback/lỗi khi chọn {action}",
                }
            )
        elif action.startswith("switch:") and prev_action.startswith("switch:") and prev_has_move and has_move:
            highlights.append(
                {
                    "type": "switch_loop",
                    "turn": turn_no,
                    "detail": f"T{turn_no}: đổi Pokémon liên tiếp ({prev_action} -> {action})",
                }
            )
        elif any(tag in action for tag in ("+tera", "+zmove", "+mega")):
            highlights.append(
                {
                    "type": "gimmick",
                    "turn": turn_no,
                    "detail": f"T{turn_no}: kích hoạt {action}",
                }
            )
        else:
            reason = str(t.get("think_reason") or t.get("replan_reason") or "").strip()
            if reason:
                highlights.append(
                    {
                        "type": "turning_point",
                        "turn": turn_no,
                        "detail": f"T{turn_no}: {reason} -> {action}",
                    }
                )

        prev_action = action
        prev_has_move = has_move

    _flush_repeat()

    priority = {"repeat_loop": 0, "fallback_or_error": 1, "switch_loop": 2, "gimmick": 3, "turning_point": 4}
    highlights.sort(key=lambda h: (priority.get(h["type"], 9), int(h["turn"])))
    return highlights[:4]


def extract_daily_stats(
    trace_path: str,
    day_num: int,
    *,
    last_n: int = 5,
    elo_start: Optional[int] = None,
    elo_end: Optional[int] = None,
    dev_note: str = "",
) -> Dict[str, Any]:
    """Read the last `last_n` completed battles from a JSONL trace into a compact stats dict."""
    path = Path(trace_path)
    if not path.is_file():
        raise FileNotFoundError(f"Không tìm thấy file trace: {trace_path}")

    turns_by_ep: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    battle_ends: List[Dict[str, Any]] = []

    with path.open("r", encoding="utf-8") as fh:
        for line_no, raw in enumerate(fh, 1):
            stripped = raw.strip()
            if not stripped:
                continue
            try:
                ev = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Lỗi JSON ở dòng {line_no} của {trace_path}: {exc}") from exc
            kind = ev.get("event")
            if kind == "turn":
                ep = str(ev.get("episode_id") or "")
                if ep:
                    turns_by_ep[ep].append(ev)
            elif kind == "battle_end":
                battle_ends.append(ev)

    if not battle_ends:
        raise ValueError(f"Không có sự kiện battle_end nào trong {trace_path}.")

    selected = battle_ends[-max(1, int(last_n)) :]
    outcomes = [bool(b.get("won")) for b in selected]
    wins = sum(1 for w in outcomes if w)
    losses = len(outcomes) - wins

    battles_payload: List[Dict[str, Any]] = []
    for b in selected:
        ep = str(b.get("episode_id") or "")
        entry: Dict[str, Any] = {
            "episode_id": ep,
            "won": bool(b.get("won")),
            "turns": int(b.get("turns") or 0),
            "fallbacks": int(b.get("fallbacks") or 0),
            "summary": str(b.get("summary") or ""),
            "highlights": _extract_battle_highlights(turns_by_ep.get(ep, [])),
        }
        if b.get("hp_margin") is not None:
            entry["hp_margin"] = b.get("hp_margin")
        battles_payload.append(entry)

    daily_stats: Dict[str, Any] = {
        "day": f"{day_num}/30",
        "battles_count": len(selected),
        "wins": wins,
        "losses": losses,
        "win_rate": f"{(wins / len(selected) * 100.0):.1f}%",
        "results_sequence": ["W" if w else "L" for w in outcomes],
        "max_win_streak": _max_streak(outcomes, True),
        "max_loss_streak": _max_streak(outcomes, False),
        "battles": battles_payload,
    }
    if elo_start is not None or elo_end is not None:
        elo_info: Dict[str, Any] = {}
        if elo_start is not None:
            elo_info["start"] = int(elo_start)
        if elo_end is not None:
            elo_info["end"] = int(elo_end)
        if elo_start is not None and elo_end is not None:
            elo_info["delta"] = int(elo_end) - int(elo_start)
        daily_stats["elo"] = elo_info
    if dev_note.strip():
        daily_stats["dev_update"] = dev_note.strip()
    return daily_stats


def build_youtube_title_prompt(daily_stats: Dict[str, Any], day_num: int) -> str:
    """Build the exact Vietnamese prompt requesting 3 grounded English YouTube titles."""
    n_battles = int(daily_stats.get("battles_count") or 5)
    return (
        f"Dựa trên log {n_battles} trận đấu hôm nay của AI VTuber ARIA trên Pokémon Showdown:\n"
        f"{json.dumps(daily_stats, ensure_ascii=False)}\n\n"
        "Hãy đề xuất 3 tiêu đề YouTube (Tiếng Anh) theo đúng sự thật từ log trên:\n"
        "- 1 tiêu đề giật gân dựa trên pha highlight/lỗi ngớ ngẩn nhất (kèm số turn cụ thể).\n"
        "- 1 tiêu đề tập trung vào biến động Elo hoặc chuỗi thắng/thua.\n"
        "- 1 tiêu đề góc nhìn kỹ thuật/dev (nếu hôm nay có cập nhật model).\n"
        f"Giữ độ dài dưới 55 ký tự, kết thúc bằng (Day {day_num}/30)."
    )


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="Build grounded YouTube title prompt for ARIA 30-day series (requires --day 1..30)."
    )
    parser.add_argument(
        "--day",
        type=int,
        required=True,
        help="Ngày thứ mấy trong series 30 ngày (bắt buộc, 1..30) -> (Day <day>/30)",
    )
    parser.add_argument(
        "--trace",
        type=str,
        default="saves/live_trace.jsonl",
        help="Đường dẫn file JSONL trace (mặc định: saves/live_trace.jsonl)",
    )
    parser.add_argument("--battles", type=int, default=5, help="Số trận hoàn thành gần nhất (mặc định: 5)")
    parser.add_argument("--elo-start", type=int, default=None, help="Elo đầu buổi (tuỳ chọn)")
    parser.add_argument("--elo-end", type=int, default=None, help="Elo cuối buổi (tuỳ chọn)")
    parser.add_argument("--dev-note", type=str, default="", help="Ghi chú cập nhật kỹ thuật/model trong ngày")
    parser.add_argument(
        "--call-llm",
        action="store_true",
        help="Gửi thẳng prompt tới LLM đã cấu hình thay vì chỉ in prompt",
    )
    parser.add_argument("--colab-url", type=str, default=None, help="Override COLAB_API_URL khi dùng --call-llm")
    parser.add_argument("--out", type=str, default=None, help="Tuỳ chọn ghi kết quả ra file")
    args = parser.parse_args()

    if not (1 <= args.day <= 30):
        print(f"[ERROR] --day phải nằm trong khoảng 1..30 (nhận được: {args.day}).", file=sys.stderr)
        return 2

    try:
        daily_stats = extract_daily_stats(
            args.trace,
            args.day,
            last_n=max(1, args.battles),
            elo_start=args.elo_start,
            elo_end=args.elo_end,
            dev_note=args.dev_note,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    prompt = build_youtube_title_prompt(daily_stats, args.day)
    output_text = prompt

    if args.call_llm:
        if args.colab_url:
            os.environ["COLAB_API_URL"] = args.colab_url
        from src.config import StreamConfig
        from src.main import _build_llm_client

        cfg = StreamConfig()
        cfg.no_llm = False
        llm = _build_llm_client(cfg)
        res = llm.chat(
            [{"role": "user", "content": prompt}],
            json_mode=False,
            enable_thinking=False,
            max_tokens=320,
            tier="fast",
        )
        output_text = (res.text or "").strip()

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output_text, encoding="utf-8")

    print(output_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
