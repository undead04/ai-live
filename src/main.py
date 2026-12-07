"""Main loop connecting BaseGame, GameAgent (LLM), Renderer, and FFmpegStreamer."""

import argparse
import json
import os
import threading
import time
from typing import Optional

from src.agent import AgentDecision, AgentMemory, GameAgent
from src.config import StreamConfig
from src.game import BaseGame, DummyBattleGame, Observation
from src.llm import (
    BaseLLMClient,
    MockLLMClient,
    RemoteColabClient,
    TransformersQwenClient,
    VLLMOpenAIClient,
)
from src.preview import LivePreviewServer, infer_vtuber_mood
from src.renderer import StreamRenderer
from src.streamer import FFmpegStreamer
from src.trace import AgentTraceLogger
from src.web_capture import BrowserPreviewCapture


def _ensure_parent_dir(file_path: str) -> None:
    parent = os.path.dirname(file_path)
    if parent:
        os.makedirs(parent, exist_ok=True)


def _load_memory(agent: GameAgent, config: StreamConfig) -> None:
    if os.path.exists(config.memory_path):
        with open(config.memory_path, "r", encoding="utf-8") as f:
            agent.memory = AgentMemory.from_dict(json.load(f), default_goal=config.game_goal)
        print(f"[Persistence] Loaded AI memory from {config.memory_path}")


def _save_memory(agent: GameAgent, config: StreamConfig) -> None:
    _ensure_parent_dir(config.memory_path)
    with open(config.memory_path, "w", encoding="utf-8") as f:
        json.dump(agent.memory.to_dict(), f, ensure_ascii=False, indent=2)
    print(f"[Persistence] Saved AI memory at {time.strftime('%H:%M:%S')}")


def _build_llm_client(config: StreamConfig) -> BaseLLMClient:
    if config.use_mock_ai:
        print("[Init] Using MockLLMClient (offline test mode).")
        return MockLLMClient()
    if config.colab_api_url:
        print(f"[Init] Using RemoteColabClient: {config.colab_api_url}")
        return RemoteColabClient(config.colab_api_url)
    if config.vllm_api_url:
        print(
            f"[Init] Using VLLMOpenAIClient ({config.model_id} @ {config.vllm_api_url}, "
            f"smart={config.smart_model_id} @ {config.vllm_smart_api_url or 'single-model'})"
        )
        return VLLMOpenAIClient(
            base_url=config.vllm_api_url,
            model_id=config.model_id,
            smart_base_url=config.vllm_smart_api_url,
            smart_model_id=config.smart_model_id,
        )
    if config.use_local_transformers:
        print(f"[Init] Loading local TransformersQwenClient: {config.model_id}")
        return TransformersQwenClient(
            model_id=config.model_id,
            max_pixels=config.max_vision_pixels,
        )
    raise RuntimeError(
        "Chưa cấu hình backend AI. Vui lòng chạy với một trong các lựa chọn sau:\n"
        "  1) Test không cần GPU: uv run python -m src.main --mock\n"
        "  2) Kết nối Colab GPU:  uv run python -m src.main --colab-url https://<link-colab>"
    )


def _build_game(
    config: StreamConfig,
) -> BaseGame:
    backend = (config.game_backend or "dummy").strip().lower()
    if backend == "showdown":
        from src.battle.game import ShowdownGame

        is_ladder = (config.showdown_opponent or "").strip().lower() == "ladder"
        return ShowdownGame(
            battle_format=config.showdown_format,
            opponent=config.showdown_opponent,
            server_url=config.showdown_server_url,
            username=config.showdown_username,
            password=config.showdown_password,
            team_path=config.showdown_team_path,
            post_battle_delay_sec=config.post_battle_delay_sec,
            turn_timeout_sec=config.showdown_turn_timeout_sec if is_ladder else 0.0,
            ladder_cooldown_sec=config.showdown_ladder_cooldown_sec,
            max_battles=config.showdown_max_battles,
        )
    if backend == "dummy":
        return DummyBattleGame()
    raise ValueError(f"Unknown GAME_BACKEND '{config.game_backend}'. Use 'dummy' or 'showdown'.")


def _decide_turn(
    agent: GameAgent,
    obs: Observation,
    *,
    enable_thinking: bool = False,
    needs_replan: bool = False,
    replan_reason: str = "",
) -> AgentDecision:
    """Use the LLM for choices; execute forced actions without inference."""
    legal_actions = obs.legal_actions
    if len(legal_actions) == 1:
        action = legal_actions[0]
        decision = AgentDecision(
            thought=f"Chỉ còn một nước hợp lệ: {action}.",
            action=action,
            model="FORCED",
            reason=f"Chỉ còn một nước hợp lệ: {action}.",
        )
        agent._record_turn(obs.text, decision)
        return decision

    return agent.decide(
        obs.text,
        legal_actions,
        image=obs.frame,
        enable_thinking=enable_thinking,
        needs_replan=needs_replan,
        replan_reason=replan_reason,
        debug_payload=(obs.info or {}).get("llm_input_debug"),
    )


def _extract_thinking_cues(obs_text: str) -> list[str]:
    """Extract 2-4 concise Vietnamese cues from current observation for the thought bubble."""
    cues: list[str] = []
    for line in (obs_text or "").splitlines():
        s = line.strip()
        if s.startswith(("TA:", "ĐỊCH:", "Tốc độ:", "SỔ TRINH SÁT ĐỊCH:")):
            cues.append(s[:88] + ("…" if len(s) > 88 else ""))
        if len(cues) >= 4:
            break
    return cues[:4]


def run(max_seconds: Optional[int] = None) -> None:
    config = StreamConfig()
    llm = _build_llm_client(config)
    agent = GameAgent(llm=llm, game_goal=config.game_goal)
    _load_memory(agent, config)
    tracer = AgentTraceLogger(config.trace_path, mode="a")
    if tracer.enabled:
        print(f"[Trace] Logging AI agent trace to {config.trace_path}")

    game: BaseGame = _build_game(config)
    print(f"[Init] Game={type(game).__name__}")

    renderer = StreamRenderer(config.width, config.height)
    renderer.set_thought("")

    need_web_capture = config.mode in ("rtmp", "dry_run") and config.capture_web_preview
    preview: Optional[LivePreviewServer] = None
    if config.enable_preview or config.mode == "preview" or need_web_capture:
        preview = LivePreviewServer(config.width, config.height, port=config.preview_port)
        preview.start()

    web_capture: Optional[BrowserPreviewCapture] = None
    if need_web_capture and preview is not None:
        capture_url = f"http://127.0.0.1:{config.preview_port}/"
        candidate = BrowserPreviewCapture(
            url=capture_url,
            width=config.width,
            height=config.height,
        )
        if candidate.start(timeout_sec=15.0):
            web_capture = candidate
            out_target = config.dry_run_output if config.mode == "dry_run" else "YouTube RTMP"
            print(
                f"[Capture] Recording live Web Broadcast Studio (Showdown + Aria VTuber) -> {out_target}",
                flush=True,
            )
        else:
            print(
                "[Capture] Chromium/Edge CDP unavailable, falling back to StreamRenderer canvas.",
                flush=True,
            )

    streamer: Optional[FFmpegStreamer] = None
    if config.mode in ("rtmp", "dry_run"):
        streamer = FFmpegStreamer(config)
        streamer.start()
    elif config.mode != "preview":
        raise ValueError(f"Unknown STREAM_MODE '{config.mode}'. Use 'preview', 'rtmp', or 'dry_run'.")

    state_lock = threading.Lock()
    stop_event = threading.Event()
    is_thinking = False
    is_waiting = False
    last_decision_time = 0.0
    recent_actions: list[str] = list(agent.memory.history[-10:])
    brain_label = "MOCK-AI" if config.use_mock_ai else (llm.model_id.split("/")[-1].upper() or "LLM")
    ep_turns = 0
    ep_fallbacks = 0
    ep_has_scouting = False
    ep_start_time = time.monotonic()
    latest_obs_text = ""
    latest_thinking_cues: list[str] = []
    latest_action = ""
    latest_thought = ""
    last_battle_won: Optional[bool] = None
    seen_scout_lines: set[str] = set()
    wins_count = 0
    losses_count = 0

    def _push_preview_state(status_str: str) -> None:
        if preview is None or stop_event.is_set():
            return
        with state_lock:
            thought_txt = latest_thought
            obs_txt = latest_obs_text
            cues_copy = list(latest_thinking_cues)
            act_txt = latest_action
            actions_copy = list(recent_actions)
            brain_txt = brain_label
            won_flag = last_battle_won
            w_cnt = wins_count
            l_cnt = losses_count
        mood = infer_vtuber_mood(status_str, obs_txt, thought_txt, last_won=won_flag)
        if stop_event.is_set():
            return
        preview.update_state(
            {
                "status": status_str,
                "mood": mood,
                "character_name": "ARIA",
                "brain_label": brain_txt,
                "step_count": agent.memory.step_count,
                "kb_count": 0,
                "wins": w_cnt,
                "losses": l_cnt,
                "subgoal": (
                    str((agent.memory.team_plan or {}).get("strategy") or "").strip()
                    or agent.memory.current_subgoal
                    or agent.memory.grand_goal
                ),
                "thought": thought_txt,
                "last_action": act_txt,
                "recent_actions": actions_copy,
                "thinking_cues": cues_copy,
                "episode_id": agent.memory.episode_id,
            }
        )

    def _finish_battle_and_reset() -> None:
        nonlocal ep_turns, ep_fallbacks, ep_has_scouting, ep_start_time, last_battle_won, wins_count, losses_count, latest_thought
        res = game.result()
        if res is not None:
            won, summary = res
            log = game.battle_log()
            delay_sec = config.post_battle_delay_sec if (preview is not None or streamer is not None) else 0.0

            with state_lock:
                last_battle_won = won
                if won:
                    wins_count += 1
                    latest_thought = summary
                else:
                    losses_count += 1
                    latest_thought = summary
                renderer.set_thought(latest_thought)

            if preview is not None:
                proto = game.get_battle_protocol()
                preview.update_battle_protocol(proto)
                preview.push_toast(
                    "win" if won else "loss",
                    "🏆 CHIẾN THẮNG!" if won else "💥 THẤT BẠI",
                    summary[:140],
                )
                _push_preview_state("PLAYING")

            telem = game.battle_telemetry() or {}
            if tracer.enabled:
                tracer.log_battle_end(
                    episode_id=agent.memory.episode_id,
                    won=won,
                    summary=summary,
                    turns=ep_turns,
                    fallbacks=ep_fallbacks,
                    has_scouting=ep_has_scouting,
                    battle_log=log,
                    duration_sec=time.monotonic() - ep_start_time,
                    hp_margin=telem.get("hp_margin"),
                )
            print(f"[Battle] {summary}", flush=True)

            if delay_sec > 0 and not stop_event.is_set():
                wait_deadline = time.monotonic() + delay_sec
                rem = wait_deadline - time.monotonic()
                if rem > 0:
                    stop_event.wait(timeout=rem)
            if preview is not None:
                preview.set_battle_transition(None)
        ep_turns = 0
        ep_fallbacks = 0
        ep_has_scouting = False
        ep_start_time = time.monotonic()
        seen_scout_lines.clear()
        game.reset()

    def think_worker() -> None:
        nonlocal is_thinking, is_waiting, last_decision_time, brain_label, ep_turns, ep_fallbacks, ep_has_scouting, ep_start_time, latest_obs_text, latest_thinking_cues, latest_action, latest_thought, last_battle_won
        try:
            obs = game.observe()
            if obs.done:
                _finish_battle_and_reset()
                with state_lock:
                    is_waiting = False
                    last_decision_time = time.monotonic()
                return

            ep = str((obs.info or {}).get("battle_tag") or "")
            if ep and ep != agent.memory.episode_id:
                agent.start_episode(ep)
                game.set_tactical_context(
                    {
                        "win_con": [],
                        "sack": [],
                        "has_team_plan": False,
                        "team_plan_version": 0,
                        "team_plan_updated_turn": 0,
                        "replan_pending": False,
                    }
                )
                ep_turns = 0
                ep_fallbacks = 0
                ep_has_scouting = False
                ep_start_time = time.monotonic()
                seen_scout_lines.clear()
                tracer.log_session_start(
                    ep,
                    game=config.game_backend,
                    opponent=config.showdown_opponent,
                )
                print(f"[Session] New battle session {ep}", flush=True)
                with state_lock:
                    recent_actions.clear()
                    last_battle_won = None

            if not obs.legal_actions:
                with state_lock:
                    is_waiting = True
                    last_decision_time = time.monotonic()
                return

            cues = _extract_thinking_cues(obs.text)
            with state_lock:
                is_waiting = False
                last_battle_won = None
                latest_obs_text = obs.text
                latest_thinking_cues = cues
            _push_preview_state("THINKING")

            t0 = time.perf_counter()
            obs_info = obs.info or {}
            needs_replan = bool(obs_info.get("needs_replan", False))
            replan_reason = str(obs_info.get("replan_reason") or "")
            enable_thinking = config.always_thinking or (
                config.adaptive_thinking and (bool(obs_info.get("should_think", False)) or needs_replan)
            )
            think_reason = str(obs_info.get("think_reason") or "")
            if not think_reason and needs_replan:
                think_reason = replan_reason or "Lập kế hoạch đội hình (Team Plan)"
            decision = _decide_turn(
                agent,
                obs,
                enable_thinking=enable_thinking,
                needs_replan=needs_replan,
                replan_reason=replan_reason,
            )
            game.set_tactical_context(
                {
                    "win_con": agent.memory.team_plan.get("win_con", []),
                    "sack": agent.memory.team_plan.get("sack", []),
                    "has_team_plan": bool(agent.memory.team_plan),
                    "team_plan_version": agent.memory.team_plan_version,
                    "team_plan_updated_turn": agent.memory.team_plan_updated_turn,
                    "replan_pending": bool(
                        agent.memory.replan_pending
                        or (needs_replan and decision.model == "FORCED")
                    ),
                    "replan_reason": agent.memory.replan_reason or replan_reason,
                }
            )
            lat_ms = (time.perf_counter() - t0) * 1000.0
            ep_turns += 1
            if decision.used_fallback:
                ep_fallbacks += 1
            if "SỔ TRINH SÁT ĐỊCH:" in obs.text:
                ep_has_scouting = True
            tracer.log_turn(
                episode_id=agent.memory.episode_id or ep,
                turn_idx=ep_turns,
                obs_text=obs.text,
                legal_actions=obs.legal_actions,
                decision=decision,
                latency_ms=lat_ms,
                think_reason=think_reason,
                has_team_plan=bool(agent.memory.team_plan),
                needs_replan=needs_replan,
                replan_reason=replan_reason,
            )
            with state_lock:
                latest_action = decision.action
                latest_thought = decision.thought or decision.reason
                latest_thinking_cues = _extract_thinking_cues(obs.text)
                recent_actions.append(decision.action)
                if len(recent_actions) > 10:
                    del recent_actions[:-10]
                if decision.used_thinking:
                    brain_label = "DEEP-THINK"
                elif config.use_mock_ai:
                    brain_label = "MOCK-AI"
                else:
                    brain_label = (decision.model or llm.model_id or "LLM").split("/")[-1].upper()
                renderer.set_thought(latest_thought)
                last_decision_time = time.monotonic()

            step_obs = game.step(decision.action)
            raw_battle_log = game.battle_log()

            if preview is not None:
                for bl_line in raw_battle_log.splitlines():
                    if ("lộ Item " in bl_line or "lộ Ability " in bl_line) and bl_line not in seen_scout_lines:
                        seen_scout_lines.add(bl_line)
                        preview.push_toast("scout", "🔍 LỘ BÀI ĐỊCH", bl_line)

            if step_obs.done:
                _finish_battle_and_reset()
            else:
                with state_lock:
                    latest_obs_text = step_obs.text or obs.text
                if preview is not None:
                    preview.update_battle_protocol(game.get_battle_protocol())
                _push_preview_state("PLAYING")
        except Exception as exc:
            print(f"[ThinkWorker] Unexpected error: {exc}", flush=True)
        finally:
            with state_lock:
                is_thinking = False

    frame_duration = 1.0 / config.fps
    frame_count = 0
    start_time = time.monotonic()
    last_save_time = start_time

    print(f"[Stream] Running in '{config.mode}' mode at {config.fps}fps...")
    try:
        while True:
            loop_start = time.monotonic()
            if max_seconds is not None and (loop_start - start_time) >= max_seconds:
                print("[Stream] Reached max_seconds limit, stopping cleanly.")
                break

            with state_lock:
                currently_thinking = is_thinking
                currently_waiting = is_waiting
                due = (loop_start - last_decision_time) >= config.think_interval_sec
                if not currently_thinking and due and not game.is_session_complete():
                    is_thinking = True
                    currently_thinking = True
                    threading.Thread(target=think_worker, daemon=True).start()
                actions_snapshot = list(recent_actions)
                current_brain = brain_label

            if not currently_thinking and game.is_session_complete():
                err_msg = game.session_error()
                if err_msg:
                    print(f"[Session] Dừng phiên đấu do lỗi: {err_msg}", flush=True)
                else:
                    print(
                        f"[Session] Đã hoàn thành đủ {config.showdown_max_battles} trận đấu, kết thúc phiên gọn gàng.",
                        flush=True,
                    )
                break

            game_img = game.get_frame()
            audio_pcm = game.get_audio()

            status = "THINKING" if currently_thinking else ("WAITING" if currently_waiting else "PLAYING")
            captured_rgb = web_capture.get_latest_rgb() if web_capture is not None else None
            if captured_rgb is not None:
                rgb_bytes = captured_rgb
            else:
                notes = (
                    str((agent.memory.team_plan or {}).get("strategy") or "").strip()
                    or agent.memory.current_subgoal
                    or agent.memory.grand_goal
                )
                rgb_bytes = renderer.render(
                    game_frame=game_img,
                    notes=notes,
                    recent_actions=actions_snapshot,
                    status_label=status,
                    step_count=agent.memory.step_count,
                    kb_facts=0,
                    scene="BATTLE",
                    brain_label=current_brain,
                    session_turns=len(agent.memory.session_turns),
                )
            if streamer is not None:
                streamer.write_frame(rgb_bytes, audio_pcm)
            if preview is not None and frame_count % 2 == 0:
                preview.update_game_frame(game_img)
                preview.update_battle_protocol(game.get_battle_protocol())
                preview.update_frame(rgb_bytes)
                if frame_count % 6 == 0:
                    _push_preview_state(status)

            if (loop_start - last_save_time) >= config.auto_save_interval_sec:
                _save_memory(agent, config)
                last_save_time = loop_start

            frame_count += 1
            elapsed = time.monotonic() - loop_start
            if elapsed < frame_duration:
                time.sleep(frame_duration - elapsed)
    except KeyboardInterrupt:
        print("[Stream] Interrupted by user.")
    finally:
        stop_event.set()
        _save_memory(agent, config)
        tracer.close()
        if web_capture is not None:
            web_capture.stop()
        if preview is not None:
            preview.stop()
        if streamer is not None:
            streamer.stop()
        game.close()
        print("[Stream] Stopped cleanly.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AI Plays Pokémon Battles -> YouTube Live")
    parser.add_argument("--max-seconds", type=int, default=None, help="Optional duration limit for testing")
    parser.add_argument("--colab-url", type=str, default=None, help="Remote Colab AI Server URL")
    parser.add_argument("--mock", action="store_true", help="Run with MockLLMClient (no GPU needed)")
    parser.add_argument(
        "--game",
        choices=["dummy", "showdown"],
        default=None,
        help="Game backend: dummy (built-in) or showdown (local Pokémon Showdown)",
    )
    parser.add_argument(
        "--opponent",
        choices=["heuristic", "random", "maxpower", "human", "ladder"],
        default=None,
        help="Showdown opponent mode (use 'ladder' for Ranked play)",
    )
    parser.add_argument(
        "--server",
        type=str,
        default=None,
        help="Showdown server target ('official', 'local', or ws://.../wss://... URL)",
    )
    parser.add_argument(
        "--format",
        type=str,
        default=None,
        help="Showdown battle format (e.g. gen9randombattle, gen9ou)",
    )
    parser.add_argument(
        "--team",
        type=str,
        default=None,
        help="Path to Showdown/Pokepaste custom team file for non-random formats",
    )
    parser.add_argument(
        "--username",
        type=str,
        default=None,
        help="Showdown bot/account username (default: AriaBot)",
    )
    parser.add_argument(
        "--max-battles",
        type=int,
        default=None,
        help="Optional max battles limit per ranked session (0 = unlimited)",
    )
    parser.add_argument(
        "--turn-timeout",
        type=float,
        default=None,
        help="Per-turn decision timeout in seconds for ladder Turn Timer safety",
    )
    parser.add_argument(
        "--ladder-cooldown",
        type=float,
        default=None,
        help="Cooldown seconds between consecutive ladder matches",
    )
    parser.add_argument(
        "--trace",
        type=str,
        default=None,
        help="Optional JSONL path to log AI agent trace",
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
        "--mode",
        choices=["preview", "dry_run", "rtmp"],
        default=None,
        help="Stream output mode: preview (browser only), dry_run (MP4), or rtmp (YouTube Live)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Output MP4 file path when --mode dry_run is active",
    )
    parser.add_argument(
        "--no-browser-capture",
        action="store_true",
        help="Disable Chromium/Edge Web Broadcast Studio capture and use StreamRenderer canvas",
    )
    args = parser.parse_args()
    if args.trace:
        os.environ["AI_TRACE_PATH"] = args.trace
    if args.thinking:
        os.environ["ALWAYS_THINKING"] = "1"
    if args.no_thinking:
        os.environ["ADAPTIVE_THINKING"] = "0"
        os.environ["ALWAYS_THINKING"] = "0"
    if args.colab_url:
        os.environ["COLAB_API_URL"] = args.colab_url
    if args.mock:
        os.environ["USE_MOCK_AI"] = "1"
    if args.game:
        os.environ["GAME_BACKEND"] = args.game
    if args.opponent:
        os.environ["SHOWDOWN_OPPONENT"] = args.opponent
    if args.server:
        os.environ["SHOWDOWN_SERVER_URL"] = args.server
    if args.format:
        os.environ["SHOWDOWN_FORMAT"] = args.format
    if args.team:
        os.environ["SHOWDOWN_TEAM_PATH"] = args.team
    if args.username:
        os.environ["SHOWDOWN_USERNAME"] = args.username
    if args.max_battles is not None:
        os.environ["SHOWDOWN_MAX_BATTLES"] = str(args.max_battles)
    if args.turn_timeout is not None:
        os.environ["SHOWDOWN_TURN_TIMEOUT_SEC"] = str(args.turn_timeout)
    if args.ladder_cooldown is not None:
        os.environ["SHOWDOWN_LADDER_COOLDOWN_SEC"] = str(args.ladder_cooldown)
    if args.mode:
        os.environ["STREAM_MODE"] = args.mode
    if args.output:
        os.environ["DRY_RUN_OUTPUT"] = args.output
    if args.no_browser_capture:
        os.environ["CAPTURE_WEB_PREVIEW"] = "0"
    run(max_seconds=args.max_seconds)
