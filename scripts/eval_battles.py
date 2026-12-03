"""Headless multi-battle evaluation and JSONL trace/DoD verification runner for ai-live."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import random
import socket
import sys
import threading
import time
from typing import Any, Dict, List
from urllib.parse import urlparse

import requests

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.verify_agent import print_verify_report, verify_run  # noqa: E402
from src.agent import GameAgent  # noqa: E402
from src.config import StreamConfig  # noqa: E402
from src.game import BaseGame, DummyBattleGame  # noqa: E402
from src.knowledge import SelfLearningKnowledgeBase  # noqa: E402
from src.main import _build_game, _build_llm_client  # noqa: E402
from src.trace import AgentTraceLogger  # noqa: E402


def _check_tcp(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _preflight_checks(config: StreamConfig) -> bool:
    if (config.game_backend or "").strip().lower() == "showdown":
        parsed = urlparse(config.showdown_server_url)
        host = parsed.hostname or "localhost"
        port = parsed.port or (443 if parsed.scheme == "wss" else 8000)
        if not _check_tcp(host, port):
            print(
                f"[ERROR] Không kết nối được Pokémon Showdown tại {host}:{port} "
                f"({config.showdown_server_url}).\n"
                "        Hãy khởi chạy server trước: "
                "powershell -ExecutionPolicy Bypass -File scripts/start_showdown.ps1",
                file=sys.stderr,
            )
            return False

    if config.colab_api_url and not config.use_mock_ai:
        health_url = f"{config.colab_api_url.rstrip('/')}/health"
        try:
            resp = requests.get(health_url, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            print(f"[Preflight] Colab /health OK: {json.dumps(data, ensure_ascii=False)}")
            if str(data.get("status", "")).lower() == "error":
                print("[ERROR] Colab server đang ở trạng thái error.", file=sys.stderr)
                return False
        except Exception as exc:
            print(f"[ERROR] Colab /health không phản hồi ({health_url}): {exc}", file=sys.stderr)
            return False
    return True


def _count_lessons(kb: SelfLearningKnowledgeBase) -> int:
    with kb._lock:
        row = kb._conn.execute("SELECT COUNT(*) FROM rules WHERE kind = 'lesson'").fetchone()
    return int(row[0]) if row else 0


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def _build_worker_game(config: StreamConfig, worker_id: int, concurrency: int) -> BaseGame:
    """Create an isolated game adapter instance for a single eval worker."""
    if concurrency <= 1:
        return _build_game(config)
    backend = (config.game_backend or "dummy").strip().lower()
    if backend == "showdown":
        from src.showdown_game import ShowdownGame

        nick = f"EvalW{worker_id}_{random.randint(100, 999)}"[:18]
        return ShowdownGame(
            battle_format=config.showdown_format,
            opponent=config.showdown_opponent,
            server_url=config.showdown_server_url,
            username=nick,
            post_battle_delay_sec=0.0,
        )
    if backend == "dummy":
        return DummyBattleGame(tag_prefix=f"w{worker_id}-")
    return _build_game(config)


def run_eval(args: argparse.Namespace) -> int:
    if args.colab_url:
        os.environ["COLAB_API_URL"] = args.colab_url
    if args.vllm_url:
        os.environ["VLLM_API_URL"] = args.vllm_url
    if args.mock:
        os.environ["USE_MOCK_AI"] = "1"
    if args.game:
        os.environ["GAME_BACKEND"] = args.game
    if args.opponent:
        os.environ["SHOWDOWN_OPPONENT"] = args.opponent
    if args.format:
        os.environ["SHOWDOWN_FORMAT"] = args.format
    if args.db:
        os.environ["AI_KNOWLEDGE_DB_PATH"] = args.db
    if getattr(args, "thinking", False):
        os.environ["ALWAYS_THINKING"] = "1"
    if getattr(args, "no_thinking", False):
        os.environ["ADAPTIVE_THINKING"] = "0"
        os.environ["ALWAYS_THINKING"] = "0"
    if getattr(args, "native_thinking", False):
        os.environ["NATIVE_THINKING"] = "1"

    if args.verify and not args.trace:
        args.trace = "saves/eval_trace.jsonl"

    os.environ.setdefault("POST_BATTLE_DELAY_SEC", "0")
    config = StreamConfig()
    if not _preflight_checks(config):
        return 1

    tracer = AgentTraceLogger(args.trace, mode="w") if args.trace else AgentTraceLogger(None)

    kb = SelfLearningKnowledgeBase(config.knowledge_db_path)
    if args.reset_kb:
        removed = kb.clear_lessons()
        print(f"[Init] Đã dọn {removed} bài học cũ khỏi {config.knowledge_db_path}.")

    initial_rules = kb.count()
    initial_lessons = _count_lessons(kb)
    initial_pending = kb.count_pending()

    concurrency = max(1, min(int(getattr(args, "concurrency", 1) or 1), max(1, int(args.battles))))
    stats_lock = threading.Lock()
    slots_claimed = 0
    completed = 0
    sessions_started = 0
    thinking_turns = 0
    records: List[Dict[str, Any]] = []
    all_latencies: List[float] = []
    all_obs_chars: List[int] = []
    worker_errors: List[str] = []

    print(
        f"[Eval] Bắt đầu {args.battles} trận (concurrency={concurrency}) | game={config.game_backend} | "
        f"opponent={config.showdown_opponent} | db={config.knowledge_db_path} | "
        f"send_image={args.send_image}",
        flush=True,
    )
    eval_start = time.monotonic()

    def _run_worker(worker_id: int) -> None:
        nonlocal slots_claimed, completed, sessions_started, thinking_turns
        llm = _build_llm_client(config)
        agent = GameAgent(llm=llm, knowledge_base=kb, game_goal=config.game_goal)
        game = _build_worker_game(config, worker_id, concurrency)
        try:
            while True:
                with stats_lock:
                    if slots_claimed >= args.battles:
                        break
                    slots_claimed += 1
                    slot_idx = slots_claimed

                battle_start = time.monotonic()
                deadline = battle_start + args.timeout_per_battle
                turns = 0
                fallbacks = 0
                local_thinking = 0
                battle_latencies: List[float] = []
                battle_obs_chars: List[int] = []
                has_scouting = False
                finished = False

                def _finalize_battle() -> None:
                    nonlocal completed, finished, thinking_turns
                    res = game.result()
                    won = bool(res[0]) if res is not None else False
                    summary = res[1] if res is not None else "Không có summary."
                    log_txt = game.battle_log()
                    log_lines = len([ln for ln in log_txt.splitlines() if ln.strip()])

                    prev_rules = _count_lessons(kb)
                    prev_pending = kb.count_pending()
                    agent.learn_from_result(
                        summary,
                        won,
                        battle_log=log_txt,
                        telemetry=game.battle_telemetry(),
                    )
                    with stats_lock:
                        need_next = slots_claimed < args.battles
                    if need_next:
                        game.reset()

                    rules_now = _count_lessons(kb)
                    pending_now = kb.count_pending()
                    dur = time.monotonic() - battle_start
                    ep_id = agent.memory.episode_id

                    with stats_lock:
                        completed += 1
                        done_idx = completed
                        finished = True
                        thinking_turns += local_thinking
                        all_latencies.extend(battle_latencies)
                        all_obs_chars.extend(battle_obs_chars)

                        rec = {
                            "battle_idx": done_idx,
                            "worker_id": worker_id,
                            "battle_tag": ep_id,
                            "won": won,
                            "turns": turns,
                            "fallbacks": fallbacks,
                            "latencies_ms": battle_latencies,
                            "obs_chars": battle_obs_chars,
                            "has_scouting": has_scouting,
                            "log_lines": log_lines,
                            "duration_sec": dur,
                            "rules_after": rules_now,
                            "pending_after": pending_now,
                        }
                        records.append(rec)

                        wins_so_far = sum(1 for r in records if r["won"])
                        tot_turns = sum(r["turns"] for r in records)
                        tot_fb = sum(r["fallbacks"] for r in records)
                        wr_pct = (wins_so_far / done_idx) * 100.0
                        fb_pct = (tot_fb / tot_turns * 100.0) if tot_turns else 0.0
                        tag = "WIN " if won else "LOSS"
                        print(
                            f"[Battle {done_idx}/{args.battles} | W{worker_id}] {tag} | turns={turns:2d} | {dur:5.1f}s | "
                            f"WR={wr_pct:5.1f}% ({wins_so_far}/{done_idx}) | FB={fb_pct:4.1f}% | "
                            f"rules={rules_now} ({rules_now - prev_rules:+d}) | "
                            f"pending={pending_now} ({pending_now - prev_pending:+d})",
                            flush=True,
                        )

                    tracer.log_battle_end(
                        episode_id=ep_id,
                        won=won,
                        summary=summary,
                        turns=turns,
                        fallbacks=fallbacks,
                        has_scouting=has_scouting,
                        battle_log=log_txt,
                        rules_lessons=rules_now,
                        pending_lessons=pending_now,
                        duration_sec=dur,
                        battle_idx=done_idx,
                        reflection_lessons=agent.last_reflection_lessons,
                    )

                while time.monotonic() < deadline:
                    obs = game.observe()
                    if obs.done:
                        _finalize_battle()
                        break

                    ep = str((obs.info or {}).get("battle_tag") or "")
                    if ep and ep != agent.memory.episode_id:
                        agent.start_episode(ep)
                        game.set_tactical_context({"win_con": [], "sack": [], "has_team_plan": False})
                        with stats_lock:
                            sessions_started += 1
                        tracer.log_session_start(
                            ep,
                            game=config.game_backend,
                            opponent=config.showdown_opponent,
                            battle_idx=slot_idx,
                        )

                    if not obs.legal_actions:
                        time.sleep(0.1)
                        continue

                    turns += 1
                    obs_len = len(obs.text)
                    battle_obs_chars.append(obs_len)
                    if "SỔ TRINH SÁT ĐỊCH:" in obs.text:
                        has_scouting = True

                    img = (obs.frame or game.get_frame()) if args.send_image else None
                    obs_info = obs.info or {}
                    enable_thinking = config.always_thinking or (
                        config.adaptive_thinking and bool(obs_info.get("should_think", False))
                    )
                    think_reason = str(obs_info.get("think_reason") or "")
                    needs_replan = bool(obs_info.get("needs_replan", False))
                    replan_reason = str(obs_info.get("replan_reason") or "")
                    t0 = time.perf_counter()
                    decision = agent.decide(
                        obs.text,
                        obs.legal_actions,
                        image=img,
                        enable_thinking=enable_thinking,
                        native_thinking=config.native_thinking,
                        needs_replan=needs_replan,
                        replan_reason=replan_reason,
                        situation_tags=obs_info.get("situation_tags"),
                        opp_archetype=str(obs_info.get("opp_archetype") or ""),
                        fallback_action=obs_info.get("recommended_action"),
                    )
                    game.set_tactical_context(
                        {
                            "win_con": agent.memory.team_plan.get("win_con", []),
                            "sack": agent.memory.team_plan.get("sack", []),
                            "has_team_plan": bool(agent.memory.team_plan),
                        }
                    )
                    lat_ms = (time.perf_counter() - t0) * 1000.0
                    battle_latencies.append(lat_ms)

                    if decision.used_fallback:
                        fallbacks += 1
                    if decision.used_thinking:
                        local_thinking += 1

                    tracer.log_turn(
                        episode_id=ep,
                        turn_idx=turns,
                        obs_text=obs.text,
                        legal_actions=obs.legal_actions,
                        decision=decision,
                        latency_ms=lat_ms,
                        battle_idx=slot_idx,
                        think_reason=think_reason,
                        has_team_plan=bool(agent.memory.team_plan),
                        needs_replan=needs_replan,
                        replan_reason=replan_reason,
                    )

                    step_obs = game.step(decision.action)
                    if step_obs.done:
                        _finalize_battle()
                        break

                if not finished:
                    msg = f"[WARN] Worker W{worker_id} slot {slot_idx} hết thời gian chờ ({args.timeout_per_battle}s)."
                    print(msg, file=sys.stderr, flush=True)
                    with stats_lock:
                        worker_errors.append(msg)
                    break
        except Exception as exc:
            err_msg = f"[ERROR] Worker W{worker_id} lỗi: {exc}"
            print(err_msg, file=sys.stderr, flush=True)
            with stats_lock:
                worker_errors.append(err_msg)
        finally:
            game.close()

    if concurrency == 1:
        _run_worker(1)
    else:
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = [pool.submit(_run_worker, wid) for wid in range(1, concurrency + 1)]
            for fut in futures:
                fut.result()

    total_sec = time.monotonic() - eval_start

    # Print summary & DoD verification report before closing KB
    print("\n" + "=" * 72)
    print("EVALUATION & DoD VERIFICATION SUMMARY")
    print("=" * 72)

    total = len(records)
    wins = sum(1 for r in records if r["won"])
    overall_wr = (wins / total * 100.0) if total else 0.0
    battles_per_min = (total / total_sec * 60.0) if total_sec > 0 else 0.0
    print(f"Concurrency       : {concurrency} worker(s)")
    print(f"Battles Completed : {total}/{args.battles}")
    print(f"Elapsed & Speed   : {total_sec:.1f}s ({battles_per_min:.2f} battles/min)")
    print(f"Overall Win-Rate  : {overall_wr:.1f}% ({wins}W - {total - wins}L)")

    if total >= 2:
        mid = total // 2
        first_half = records[:mid]
        second_half = records[mid:]
        wr1 = sum(1 for r in first_half if r["won"]) / len(first_half) * 100.0
        wr2 = sum(1 for r in second_half if r["won"]) / len(second_half) * 100.0
        print(f"Learning Curve    : Nửa đầu {wr1:.1f}% ({len(first_half)} trận) -> Nửa sau {wr2:.1f}% ({len(second_half)} trận)")

    total_turns = sum(r["turns"] for r in records)
    total_fallbacks = sum(r["fallbacks"] for r in records)
    fb_rate = (total_fallbacks / total_turns * 100.0) if total_turns else 0.0
    scouting_cov = sum(1 for r in records if r["has_scouting"])
    log_cov = sum(1 for r in records if r["log_lines"] > 0)
    avg_chars = (sum(all_obs_chars) / len(all_obs_chars)) if all_obs_chars else 0.0
    avg_lat = (sum(all_latencies) / len(all_latencies)) if all_latencies else 0.0
    p95_lat = _percentile(all_latencies, 95.0)
    final_rules = kb.count()
    final_lessons = _count_lessons(kb)
    final_pending = kb.count_pending()

    print("\n--- DoD / Trace Verification Checklist ---")
    completed_ok = total >= args.battles and len(worker_errors) == 0
    sess_ok = sessions_started >= total and total > 0
    fb_ok = fb_rate < 15.0
    log_ok = log_cov == total and total > 0
    print(f"[{'PASS' if completed_ok else 'FAIL'}] Battles completed      : {total}/{args.battles} (errors={len(worker_errors)})")
    print(f"[{'PASS' if sess_ok else 'FAIL'}] Session isolation      : {sessions_started} sessions / {total} battles")
    print(f"[{'PASS' if fb_ok else 'WARN'}] Fallback rate (<15%)   : {fb_rate:.1f}% ({total_fallbacks}/{total_turns} turns)")
    if config.game_backend.lower() == "showdown":
        scout_ok = scouting_cov == total and total > 0
        print(f"[{'PASS' if scout_ok else 'FAIL'}] Scouting sheet seen    : {scouting_cov}/{total} battles")
    print(f"[{'PASS' if log_ok else 'WARN'}] Battle log captured    : {log_cov}/{total} battles")
    think_pct = (thinking_turns / total_turns * 100.0) if total_turns else 0.0
    print(f"[INFO] Thinking turns         : {thinking_turns}/{total_turns} ({think_pct:.1f}%)")
    print(f"[INFO] Prompt & Latency       : avg_obs={avg_chars:.0f} chars | avg_lat={avg_lat:.1f}ms | p95={p95_lat:.1f}ms")
    print(
        f"[INFO] KB Growth              : rules={final_rules} ({final_rules - initial_rules:+d}, "
        f"lessons={final_lessons} [{final_lessons - initial_lessons:+d}]) | "
        f"pending={final_pending} ({final_pending - initial_pending:+d})"
    )

    with kb._lock:
        top_rules = kb._conn.execute(
            "SELECT score, uses, outcome, content FROM rules WHERE kind = 'lesson' "
            "ORDER BY score DESC, uses DESC, updated_at DESC LIMIT 10"
        ).fetchall()
        top_pending = kb._conn.execute(
            "SELECT losses, content FROM pending_lessons ORDER BY losses DESC, updated_at DESC LIMIT 5"
        ).fetchall()

    print("\n--- Top Learned Rules (kind='lesson') ---")
    if top_rules:
        for idx, (score, uses, outcome, content) in enumerate(top_rules, 1):
            print(f"  {idx:2d}. [score={score:.1f} | uses={uses} | {outcome}] {content}")
    else:
        print("  (chưa có bài học nào trong rules)")

    print("\n--- Pending Lessons (chờ trận thắng xác nhận) ---")
    if top_pending:
        for idx, (losses, content) in enumerate(top_pending, 1):
            print(f"  {idx:2d}. [losses={losses}] {content}")
    else:
        print("  (trống)")

    if worker_errors or total < args.battles:
        print("\n--- Worker Errors / Incomplete Run ---")
        if total < args.battles:
            print(f"  * Số trận hoàn thành thiếu: {total}/{args.battles}")
        for idx, werr in enumerate(worker_errors, 1):
            print(f"  {idx}. {werr}")

    kb.close()
    if tracer.enabled:
        tracer.close()
        print(f"\n[Trace] Đã ghi JSONL trace tại: {args.trace}")

    has_failures = bool(worker_errors) or (total < args.battles)
    if args.verify:
        report = verify_run(
            trace_path=str(args.trace),
            db_path=config.knowledge_db_path,
            min_battles=args.battles,
            require_scouting=(config.game_backend.lower() == "showdown"),
        )
        print_verify_report(report)
        return 0 if (report["passed"] and not has_failures) else 1

    return 1 if has_failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Headless multi-battle evaluation & trace verification for ai-live"
    )
    parser.add_argument("--battles", type=int, default=10, help="Number of battles to run (default: 10)")
    parser.add_argument(
        "--concurrency",
        "-j",
        type=int,
        default=1,
        help="Number of concurrent battle workers (default: 1)",
    )
    parser.add_argument(
        "--game",
        choices=["showdown", "dummy"],
        default="showdown",
        help="Game backend (default: showdown)",
    )
    parser.add_argument(
        "--opponent",
        choices=["random", "maxpower", "heuristic"],
        default="heuristic",
        help="Showdown opponent (default: heuristic)",
    )
    parser.add_argument("--format", type=str, default="gen9randombattle", help="Showdown format")
    parser.add_argument("--colab-url", type=str, default=None, help="Remote Colab AI Server URL")
    parser.add_argument("--vllm-url", type=str, default=None, help="vLLM OpenAI-compatible URL")
    parser.add_argument("--mock", action="store_true", help="Use MockLLMClient (no GPU needed)")
    parser.add_argument(
        "--db",
        type=str,
        default="saves/eval_knowledge.db",
        help="Isolated Knowledge Base SQLite path (default: saves/eval_knowledge.db)",
    )
    parser.add_argument("--reset-kb", action="store_true", help="Clear existing lessons in --db before eval")
    parser.add_argument("--trace", type=str, default=None, help="Optional JSONL trace output path")
    parser.add_argument(
        "--timeout-per-battle",
        type=float,
        default=300.0,
        help="Max wall-clock seconds per battle (default: 300.0)",
    )
    parser.add_argument(
        "--send-image",
        action="store_true",
        help="Send frame images to agent.decide() (off by default for fast text-only eval)",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Run automated DoD verification after eval and return exit code 0/1",
    )
    parser.add_argument(
        "--thinking",
        action="store_true",
        help="Force Thinking mode on every turn (ALWAYS_THINKING=1)",
    )
    parser.add_argument(
        "--no-thinking",
        action="store_true",
        help="Disable Adaptive Thinking (ADAPTIVE_THINKING=0)",
    )
    parser.add_argument(
        "--native-thinking",
        action="store_true",
        help="Use raw model <think> tokens instead of fast JSON Structured CoT (NATIVE_THINKING=1)",
    )
    args = parser.parse_args()
    return run_eval(args)


if __name__ == "__main__":
    raise SystemExit(main())
