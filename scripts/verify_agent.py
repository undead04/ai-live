"""Automated Definition-of-Done (DoD) verifier for ai-live agent JSONL traces and SQLite KB."""

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.agent import _is_type_chart_claim  # noqa: E402


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def _check_kb_hygiene(db_path: str) -> List[Dict[str, str]]:
    violations: List[Dict[str, str]] = []
    if not db_path or not Path(db_path).is_file():
        return violations

    conn = sqlite3.connect(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "rules" in tables:
            for row_id, topic, content in conn.execute(
                "SELECT id, topic, content FROM rules WHERE kind = 'lesson'"
            ).fetchall():
                txt = str(content or "").strip()
                if _is_type_chart_claim(txt) or txt.startswith("Thắng trận:") or txt.startswith("Thua trận:"):
                    violations.append(
                        {"table": "rules", "id": str(row_id), "topic": str(topic), "content": txt}
                    )
        if "pending_lessons" in tables:
            for row_id, topic, content in conn.execute(
                "SELECT id, topic, content FROM pending_lessons"
            ).fetchall():
                txt = str(content or "").strip()
                if _is_type_chart_claim(txt) or txt.startswith("Thắng trận:") or txt.startswith("Thua trận:"):
                    violations.append(
                        {"table": "pending_lessons", "id": str(row_id), "topic": str(topic), "content": txt}
                    )
    finally:
        conn.close()
    return violations


def verify_run(
    *,
    trace_path: str,
    db_path: Optional[str] = None,
    min_battles: int = 1,
    max_fallback_rate: float = 0.15,
    max_switch_loop_rate: float = 0.15,
    max_p95_latency_ms: float = 15000.0,
    min_win_rate: float = 0.0,
    require_scouting: Optional[bool] = None,
) -> Dict[str, Any]:
    """Evaluate a JSONL agent trace and optional SQLite KB against quantitative DoD gates."""
    tpath = Path(trace_path)
    if not tpath.is_file():
        raise FileNotFoundError(f"Trace file not found: {trace_path}")

    session_starts: List[Dict[str, Any]] = []
    turns: List[Dict[str, Any]] = []
    battle_ends: List[Dict[str, Any]] = []

    with tpath.open("r", encoding="utf-8") as fh:
        for line_no, raw in enumerate(fh, 1):
            stripped = raw.strip()
            if not stripped:
                continue
            try:
                ev = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON on line {line_no} of {trace_path}: {exc}") from exc
            kind = ev.get("event")
            if kind == "session_start":
                session_starts.append(ev)
            elif kind == "turn":
                turns.append(ev)
            elif kind == "battle_end":
                battle_ends.append(ev)

    total_battles = len(battle_ends)
    total_turns = len(turns)
    wins = sum(1 for b in battle_ends if b.get("won"))
    win_rate = (wins / total_battles) if total_battles else 0.0

    # Auto-detect Showdown battles when require_scouting is None
    if require_scouting is None:
        all_eps = [str(e.get("episode_id") or "") for e in (session_starts + turns + battle_ends)]
        scouting_required = any(ep.startswith("battle-") for ep in all_eps)
    else:
        scouting_required = bool(require_scouting)

    offending_turns: List[Dict[str, Any]] = []
    fallback_count = 0
    switch_loop_count = 0
    latencies: List[float] = []
    prev_action_by_ep: Dict[str, str] = {}

    for t in turns:
        ep = str(t.get("episode_id") or "")
        turn_idx = t.get("turn_idx")
        action = str(t.get("action") or "")
        is_fb = bool(t.get("used_fallback", t.get("fallback", False)))
        lat = float(t.get("latency_ms") or 0.0)
        latencies.append(lat)

        if is_fb:
            fallback_count += 1
            if len(offending_turns) < 5:
                offending_turns.append(
                    {
                        "type": "fallback",
                        "episode_id": ep,
                        "turn_idx": turn_idx,
                        "action": action,
                        "raw_preview": str(t.get("raw_preview") or "")[:120],
                    }
                )

        legal = [str(a) for a in (t.get("legal_actions") or [])]
        has_move_option = any(a.startswith("move:") for a in legal)
        prev_action = prev_action_by_ep.get(ep, "")
        if action.startswith("switch:") and prev_action.startswith("switch:") and has_move_option:
            switch_loop_count += 1
            if len(offending_turns) < 5:
                offending_turns.append(
                    {
                        "type": "switch_loop",
                        "episode_id": ep,
                        "turn_idx": turn_idx,
                        "action": action,
                        "prev_action": prev_action,
                    }
                )
        prev_action_by_ep[ep] = action

    fallback_rate = (fallback_count / total_turns) if total_turns else 1.0
    switch_loop_rate = (switch_loop_count / total_turns) if total_turns else 0.0
    p95_latency = _percentile(latencies, 95.0)
    avg_latency = (sum(latencies) / len(latencies)) if latencies else 0.0

    end_eps = [str(b.get("episode_id") or "") for b in battle_ends]
    unique_end_eps = len({ep for ep in end_eps if ep})
    session_ok = (
        total_battles > 0
        and len(session_starts) >= total_battles
        and unique_end_eps == total_battles
    )

    scouting_battles = sum(1 for b in battle_ends if b.get("has_scouting"))
    logged_battles = sum(1 for b in battle_ends if int(b.get("log_lines") or 0) > 0)

    poisoned_kb_rows = _check_kb_hygiene(db_path) if db_path else []

    gates: List[Dict[str, Any]] = [
        {
            "name": "min_battles",
            "passed": total_battles >= min_battles,
            "detail": f"{total_battles} battles (required >= {min_battles})",
        },
        {
            "name": "session_isolation",
            "passed": session_ok,
            "detail": f"{len(session_starts)} starts / {unique_end_eps} unique episodes / {total_battles} ends",
        },
        {
            "name": "fallback_rate",
            "passed": total_turns > 0 and fallback_rate <= max_fallback_rate,
            "detail": f"{fallback_rate * 100:.1f}% ({fallback_count}/{total_turns}, max {max_fallback_rate * 100:.1f}%)",
        },
        {
            "name": "switch_loop_rate",
            "passed": total_turns > 0 and switch_loop_rate <= max_switch_loop_rate,
            "detail": f"{switch_loop_rate * 100:.1f}% ({switch_loop_count}/{total_turns}, max {max_switch_loop_rate * 100:.1f}%)",
        },
        {
            "name": "p95_latency_ms",
            "passed": total_turns > 0 and p95_latency <= max_p95_latency_ms,
            "detail": f"p95={p95_latency:.1f}ms, avg={avg_latency:.1f}ms (max {max_p95_latency_ms:.0f}ms)",
        },
        {
            "name": "battle_log_capture",
            "passed": total_battles > 0 and logged_battles == total_battles,
            "detail": f"{logged_battles}/{total_battles} battles",
        },
        {
            "name": "win_rate",
            "passed": total_battles > 0 and win_rate >= min_win_rate,
            "detail": f"{win_rate * 100:.1f}% ({wins}/{total_battles}, min {min_win_rate * 100:.1f}%)",
        },
    ]

    if scouting_required:
        gates.append(
            {
                "name": "scouting_coverage",
                "passed": total_battles > 0 and scouting_battles == total_battles,
                "detail": f"{scouting_battles}/{total_battles} battles with SỔ TRINH SÁT ĐỊCH",
            }
        )

    if db_path:
        gates.append(
            {
                "name": "kb_hygiene",
                "passed": len(poisoned_kb_rows) == 0,
                "detail": f"{len(poisoned_kb_rows)} poisoned entries",
            }
        )

    passed = all(g["passed"] for g in gates)
    return {
        "passed": passed,
        "trace_path": str(tpath),
        "db_path": db_path,
        "summary": {
            "battles": total_battles,
            "wins": wins,
            "win_rate": round(win_rate, 4),
            "turns": total_turns,
            "fallbacks": fallback_count,
            "fallback_rate": round(fallback_rate, 4),
            "switch_loops": switch_loop_count,
            "switch_loop_rate": round(switch_loop_rate, 4),
            "avg_latency_ms": round(avg_latency, 2),
            "p95_latency_ms": round(p95_latency, 2),
        },
        "gates": gates,
        "offending_turns": offending_turns[:5],
        "poisoned_kb_rows": poisoned_kb_rows[:5],
    }


def print_verify_report(report: Dict[str, Any]) -> None:
    """Print human-readable DoD verification results and concrete offending samples."""
    print("\n" + "=" * 72)
    print("AI AGENT DoD VERIFICATION REPORT")
    print("=" * 72)
    for g in report["gates"]:
        tag = "PASS" if g["passed"] else "FAIL"
        print(f"[{tag}] {g['name']:<20} : {g['detail']}")

    if report["offending_turns"]:
        print("\n--- Sample Offending Turns ---")
        for item in report["offending_turns"]:
            print(f"  - {item}")

    if report["poisoned_kb_rows"]:
        print("\n--- Poisoned KB Rows ---")
        for item in report["poisoned_kb_rows"]:
            print(f"  - [{item['table']}#{item['id']}] {item['content']}")

    verdict = "PASSED" if report["passed"] else "FAILED"
    print(f"\nOverall DoD Verdict: {verdict}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify ai-live agent trace JSONL and KB against DoD gates.")
    parser.add_argument("--trace", required=True, help="Path to JSONL trace file")
    parser.add_argument("--db", default=None, help="Optional SQLite Knowledge Base path to check hygiene")
    parser.add_argument("--min-battles", type=int, default=1, help="Minimum completed battles (default: 1)")
    parser.add_argument(
        "--max-fallback-rate",
        type=float,
        default=0.15,
        help="Max allowed fallback ratio 0.0..1.0 (default: 0.15)",
    )
    parser.add_argument(
        "--max-switch-loop-rate",
        type=float,
        default=0.15,
        help="Max allowed voluntary consecutive switch ratio 0.0..1.0 (default: 0.15)",
    )
    parser.add_argument(
        "--max-p95-latency-ms",
        type=float,
        default=15000.0,
        help="Max allowed p95 LLM latency in ms (default: 15000.0)",
    )
    parser.add_argument(
        "--min-win-rate",
        type=float,
        default=0.0,
        help="Minimum required win-rate ratio 0.0..1.0 (default: 0.0)",
    )
    sc_group = parser.add_mutually_exclusive_group()
    sc_group.add_argument(
        "--require-scouting",
        dest="require_scouting",
        action="store_true",
        default=None,
        help="Require SỔ TRINH SÁT ĐỊCH in every battle",
    )
    sc_group.add_argument(
        "--no-require-scouting",
        dest="require_scouting",
        action="store_false",
        help="Disable scouting sheet requirement (even for Showdown traces)",
    )
    parser.add_argument("--json", action="store_true", help="Print full JSON report")
    args = parser.parse_args()

    try:
        report = verify_run(
            trace_path=args.trace,
            db_path=args.db,
            min_battles=args.min_battles,
            max_fallback_rate=args.max_fallback_rate,
            max_switch_loop_rate=args.max_switch_loop_rate,
            max_p95_latency_ms=args.max_p95_latency_ms,
            min_win_rate=args.min_win_rate,
            require_scouting=args.require_scouting,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_verify_report(report)

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
