"""Main loop connecting BaseGame, GameAgent (LLM + BattleStatsStore), Renderer, and FFmpegStreamer."""

import argparse
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Optional

from src.agent import AgentDecision, AgentMemory, GameAgent
from src.config import StreamConfig
from src.game import BaseGame, DummyBattleGame
from src.knowledge import BattleStatsStore
from src.llm import (
    BaseLLMClient,
    MockLLMClient,
    RemoteColabClient,
    TransformersQwenClient,
    VLLMOpenAIClient,
)
from src.persona import DEFAULT_PERSONA, SpeechPacer, classify_speech_event
from src.preview import ALL_VTUBER_MOODS, LivePreviewServer, infer_vtuber_mood
from src.renderer import StreamRenderer
from src.streamer import FFmpegStreamer
from src.subtitles import SubtitleExporter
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


def _compact_battle_snapshot(obs_text: str) -> str:
    """Extract up to 3 compact active-field/HP lines (format + TA + ĐỊCH) for Stream 2 commentary."""
    lines = [ln.strip() for ln in str(obs_text or "").splitlines() if ln.strip()]
    priority = [
        ln
        for ln in lines
        if any(tok in ln for tok in ("Định dạng:", "TA:", "ĐỊCH:", "Sân ta:", "Địch:", "Đang trên sân:", "Chủ lực:", "HP"))
    ]
    chosen = priority[:3] if priority else lines[:3]
    return "\n".join(ln[:140] for ln in chosen)


def _extract_fast_reason(obs_text: str, chosen_action: str) -> str:
    """Pull the Layer 1 tactical summary line for chosen_action so Stream 2 knows why it fired."""
    for ln in str(obs_text or "").splitlines():
        s = ln.strip()
        if chosen_action and chosen_action in s and "->" in s:
            return s.lstrip("0123456789. ").strip()[:140]
    return f"Tầng 1 chốt nhanh {chosen_action}."


def _save_memory(agent: GameAgent, config: StreamConfig) -> None:
    _ensure_parent_dir(config.memory_path)
    with open(config.memory_path, "w", encoding="utf-8") as f:
        json.dump(agent.memory.to_dict(), f, ensure_ascii=False, indent=2)
    print(f"[Persistence] Saved AI memory at {time.strftime('%H:%M:%S')}")


def _build_llm_client(config: StreamConfig) -> BaseLLMClient:
    if config.no_llm:
        print("[Init] NO_LLM mode enabled (Layer-1 Tactical + Neural Policy only, zero LLM calls).")
        return MockLLMClient()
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
    nn_policy: Optional[Any] = None,
) -> BaseGame:
    backend = (config.game_backend or "dummy").strip().lower()
    if backend == "showdown":
        from src.showdown_game import ShowdownGame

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
            nn_policy=nn_policy,
        )
    if backend == "dummy":
        return DummyBattleGame()
    raise ValueError(f"Unknown GAME_BACKEND '{config.game_backend}'. Use 'dummy' or 'showdown'.")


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
    kb = BattleStatsStore(config.knowledge_db_path)
    nn_policy: Optional[Any] = None
    if config.use_neural_policy or config.enable_neural_training:
        from src.tactical_nn import TacticalNeuralPolicy

        nn_policy = TacticalNeuralPolicy(
            config.neural_model_path,
            learning_rate=1e-4,
            update_every=1,
        )
        nn_st = nn_policy.get_status()
        print(
            f"[NeuralRL] Loaded Gen={nn_st['generation']} Battles={nn_st['trained_battles']} "
            f"BestWR={nn_st['best_win_rate'] * 100:.1f}% Device={nn_st['device']} "
            f"OnlineTrain={config.enable_neural_training} ({config.neural_model_path})"
        )
    stats = kb.get_battle_stats()
    if stats["total"] > 0:
        print(
            f"[Stats] Battles={stats['total']} (W={stats['wins']}, L={stats['losses']}, "
            f"WR={stats['win_rate'] * 100:.1f}%)"
        )
    llm = _build_llm_client(config)
    agent = GameAgent(llm=llm, stats_store=kb, game_goal=config.game_goal)
    _load_memory(agent, config)
    tracer = AgentTraceLogger(config.trace_path, mode="a")
    if tracer.enabled:
        print(f"[Trace] Logging AI agent trace to {config.trace_path}")

    game: BaseGame = _build_game(config, nn_policy=nn_policy)
    print(f"[Init] BattleStatsStore ready ({kb.count()} battles) | Game={type(game).__name__}")

    renderer = StreamRenderer(config.width, config.height)
    renderer.set_thought(DEFAULT_PERSONA.greeting)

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
    brain_label = (
        ("RL-NEURAL" if nn_policy is not None else "TACTICAL-L1")
        if config.no_llm
        else ("MOCK-AI" if config.use_mock_ai else (llm.model_id.split("/")[-1].upper() or "LLM"))
    )
    ep_turns = 0
    ep_fallbacks = 0
    ep_has_scouting = False
    ep_start_time = time.monotonic()
    latest_obs_text = ""
    latest_thinking_cues: list[str] = []
    latest_action = ""
    latest_thought = DEFAULT_PERSONA.greeting
    latest_subtitle_vi = DEFAULT_PERSONA.greeting_vi or DEFAULT_PERSONA.greeting
    latest_mood_override = ""
    last_commented_log_len = 0
    commentary_seq = 0
    commentary_busy = False
    pending_commentary_job: Optional[tuple[int, str, str, str, str, str]] = None
    last_battle_won: Optional[bool] = None
    seen_scout_lines: set[str] = set()
    wins_count = int(stats.get("wins", 0))
    losses_count = int(stats.get("losses", 0))

    session_start_mono = time.monotonic()
    speech_pacer = SpeechPacer()
    speech_pacer.mark_spoken(session_start_mono)
    if config.subtitle_vi_path.strip():
        sub_vi_path = config.subtitle_vi_path.strip()
    elif config.mode == "dry_run":
        sub_vi_path = str(Path(config.dry_run_output).with_suffix("")) + ".vi.srt"
    else:
        sub_vi_path = "saves/subtitles_vi.srt"
    sub_exporter = SubtitleExporter(sub_vi_path, start_monotonic=session_start_mono)
    if sub_exporter.enabled:
        print(f"[Subtitles] Exporting Vietnamese SRT to {sub_vi_path}", flush=True)
        sub_exporter.add_cue(latest_subtitle_vi, at_sec=0.0)

    def _push_preview_state(status_str: str) -> None:
        if preview is None or stop_event.is_set():
            return
        with state_lock:
            thought_txt = latest_thought
            sub_vi_txt = latest_subtitle_vi
            mood_ovr = latest_mood_override
            obs_txt = latest_obs_text
            cues_copy = list(latest_thinking_cues)
            act_txt = latest_action
            actions_copy = list(recent_actions)
            brain_txt = brain_label
            won_flag = last_battle_won
            w_cnt = wins_count
            l_cnt = losses_count
        if (
            status_str == "THINKING"
            or brain_txt == "DEEP-THINK"
            or won_flag is not None
            or mood_ovr not in ALL_VTUBER_MOODS
        ):
            mood = infer_vtuber_mood(status_str, obs_txt, thought_txt, last_won=won_flag)
        else:
            mood = mood_ovr
        try:
            kb_total = kb.count()
        except Exception:
            return
        if stop_event.is_set():
            return
        nn_status = (
            nn_policy.get_status()
            if nn_policy is not None
            else {"generation": 0, "recent_win_rate": 0.0}
        )
        preview.update_state(
            {
                "status": status_str,
                "mood": mood,
                "character_name": DEFAULT_PERSONA.display_tag,
                "brain_label": brain_txt,
                "step_count": agent.memory.step_count,
                "kb_count": kb_total,
                "wins": w_cnt,
                "losses": l_cnt,
                "evolution_gen": nn_status["generation"],
                "evolution_win_rate": nn_status["recent_win_rate"],
                "subgoal": (
                    str((agent.memory.team_plan or {}).get("strategy") or "").strip()
                    or agent.memory.current_subgoal
                    or agent.memory.grand_goal
                ),
                "thought": thought_txt,
                "subtitle_vi": sub_vi_txt,
                "last_action": act_txt,
                "recent_actions": actions_copy,
                "thinking_cues": cues_copy,
                "episode_id": agent.memory.episode_id,
            }
        )

    def _finish_battle_and_reset() -> None:
        nonlocal ep_turns, ep_fallbacks, ep_has_scouting, ep_start_time, last_battle_won, wins_count, losses_count, latest_thought, latest_subtitle_vi, latest_mood_override, last_commented_log_len, commentary_seq
        res = game.result()
        if res is not None:
            won, summary = res
            log = game.battle_log()
            delay_sec = config.post_battle_delay_sec if (preview is not None or streamer is not None) else 0.0

            with state_lock:
                commentary_seq += 1
                last_battle_won = won
                latest_mood_override = ""
                if won:
                    wins_count += 1
                    latest_thought, latest_subtitle_vi = DEFAULT_PERSONA.random_win_pair()
                else:
                    losses_count += 1
                    latest_thought, latest_subtitle_vi = DEFAULT_PERSONA.random_loss_pair()
                vi_cue = latest_subtitle_vi
                renderer.set_thought(latest_thought)
                w_snap = wins_count
                l_snap = losses_count
            speech_pacer.mark_spoken(time.monotonic())
            sub_exporter.add_cue(vi_cue)

            if preview is not None:
                proto = game.get_battle_protocol()
                preview.update_battle_protocol(proto)
                preview.push_toast(
                    "win" if won else "loss",
                    "🏆 CHIẾN THẮNG!" if won else "💥 THẤT BẠI",
                    summary[:140],
                )
                _push_preview_state("PLAYING")

            agent.learn_from_result(
                summary,
                won,
                battle_log=log,
            )
            telem = game.battle_telemetry() or {}
            if nn_policy is not None and config.enable_neural_training:
                rl_domain = f"live:{(config.showdown_opponent or 'default').strip().lower()}"
                nn_upd = nn_policy.record_episode(
                    trajectory=telem.get("rl_trajectory") or [],
                    won=won,
                    hp_margin=float(telem.get("hp_margin", 0.0) or 0.0),
                    domain=rl_domain,
                )
                if nn_upd.get("rolled_back"):
                    wb_gen = nn_upd.get("window_best_generation", nn_upd["best_generation"])
                    wb_wr = nn_upd.get("window_best_win_rate", nn_upd["best_win_rate"])
                    print(
                        f"[NeuralRL] Rollback ({nn_upd.get('window_domain', rl_domain)}) -> "
                        f"Gen {wb_gen} (WindowBestWR={wb_wr * 100:.1f}%)",
                        flush=True,
                    )
                elif nn_upd.get("updated"):
                    print(
                        f"[NeuralRL] Updated -> Gen {nn_upd['generation']} "
                        f"(Battles={nn_upd['trained_battles']}, Loss={nn_upd['loss']:.4f})",
                        flush=True,
                    )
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
        last_commented_log_len = 0
        with state_lock:
            commentary_seq += 1
            latest_mood_override = ""
        seen_scout_lines.clear()
        game.reset()

    def _run_commentary_loop() -> None:
        nonlocal latest_thought, latest_subtitle_vi, latest_mood_override, commentary_busy, pending_commentary_job
        try:
            while not stop_event.is_set():
                with state_lock:
                    job = pending_commentary_job
                    pending_commentary_job = None
                    if job is None:
                        commentary_busy = False
                        return
                seq_id, action_str, reason_str, events_str, snap_str, event_tag = job
                commentary = agent.commentate(
                    action=action_str,
                    reason=reason_str,
                    turn_events=events_str,
                    battle_snapshot=snap_str,
                    event_tag=event_tag,
                )
                if stop_event.is_set():
                    return
                vi_line = (commentary.subtitle_vi or "").strip() or commentary.thought
                with state_lock:
                    if seq_id != commentary_seq or last_battle_won is not None or stop_event.is_set():
                        continue
                    renderer.set_thought(commentary.thought)
                    latest_thought = commentary.thought
                    latest_subtitle_vi = vi_line
                    latest_mood_override = commentary.mood
                speech_pacer.mark_spoken(time.monotonic())
                sub_exporter.add_cue(vi_line)
                _push_preview_state("PLAYING")
        except Exception:
            if not stop_event.is_set():
                raise
        finally:
            with state_lock:
                pending_commentary_job = None
                commentary_busy = False

    def think_worker() -> None:
        nonlocal is_thinking, is_waiting, last_decision_time, brain_label, ep_turns, ep_fallbacks, ep_has_scouting, ep_start_time, latest_obs_text, latest_thinking_cues, latest_action, latest_thought, latest_subtitle_vi, latest_mood_override, last_commented_log_len, commentary_seq, commentary_busy, pending_commentary_job, last_battle_won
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
                game.set_tactical_context({"win_con": [], "sack": [], "has_team_plan": False})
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
            fp_act = str(obs_info.get("fast_path_action") or "")
            rec_act = str(obs_info.get("recommended_action") or "")
            if config.no_llm:
                chosen_direct = rec_act if rec_act in obs.legal_actions else obs.legal_actions[0]
                direct_reason = _extract_fast_reason(obs.text, chosen_direct)
                decision = AgentDecision(
                    thought=direct_reason,
                    action=chosen_direct,
                    model="RL-NEURAL" if nn_policy is not None else "TACTICAL-L1",
                    used_thinking=False,
                    reason=direct_reason,
                )
                agent._record_turn(obs.text, decision)
            elif len(obs.legal_actions) == 1 or (
                fp_act in obs.legal_actions
                and not needs_replan
                and bool(agent.memory.team_plan)
                and not config.always_thinking
            ):
                chosen_fp = obs.legal_actions[0] if len(obs.legal_actions) == 1 else fp_act
                fp_reason = _extract_fast_reason(obs.text, chosen_fp)
                decision = AgentDecision(
                    thought=fp_reason,
                    action=chosen_fp,
                    model="RL-FAST" if nn_policy is not None else "TACTICAL-FAST",
                    used_thinking=False,
                    reason=fp_reason,
                )
                agent._record_turn(obs.text, decision)
            else:
                decision = agent.decide(
                    obs.text,
                    obs.legal_actions,
                    image=obs.frame,
                    enable_thinking=enable_thinking,
                    needs_replan=needs_replan,
                    replan_reason=replan_reason,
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
                latest_mood_override = ""
                latest_action = decision.action
                latest_thinking_cues = _extract_thinking_cues(obs.text)
                recent_actions.append(decision.action)
                if len(recent_actions) > 10:
                    del recent_actions[:-10]
                if decision.used_thinking:
                    brain_label = "DEEP-THINK"
                elif config.no_llm:
                    brain_label = "RL-NEURAL" if nn_policy is not None else "TACTICAL-L1"
                elif config.use_mock_ai:
                    brain_label = "MOCK-AI"
                else:
                    brain_label = (decision.model or llm.model_id or "LLM").split("/")[-1].upper()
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
                if preview is not None:
                    preview.update_battle_protocol(game.get_battle_protocol())
                _push_preview_state("PLAYING")
                log_lines = [ln.strip() for ln in raw_battle_log.splitlines() if ln.strip()]
                if last_commented_log_len > len(log_lines):
                    last_commented_log_len = 0
                turn_events = "\n".join(log_lines[last_commented_log_len:][-8:])
                last_commented_log_len = len(log_lines)
                snapshot = _compact_battle_snapshot(step_obs.text or obs.text)
                event_tag, priority, _ = classify_speech_event(
                    decision.action,
                    decision.reason or decision.thought,
                    turn_events,
                    step_obs.text or obs.text,
                )
                now_sp = time.monotonic()
                if speech_pacer.can_speak(priority, now_sp):
                    if config.no_llm:
                        en_line, vi_line, mood = speech_pacer.pick_offline_line(event_tag, decision.action)
                        speech_pacer.mark_spoken(now_sp)
                        with state_lock:
                            if last_battle_won is None and not stop_event.is_set():
                                renderer.set_thought(en_line)
                                latest_thought = en_line
                                latest_subtitle_vi = vi_line
                                latest_mood_override = mood
                        sub_exporter.add_cue(vi_line)
                        _push_preview_state("PLAYING")
                    else:
                        speech_pacer.mark_spoken(now_sp)
                        with state_lock:
                            commentary_seq += 1
                            my_seq = commentary_seq
                            pending_commentary_job = (
                                my_seq,
                                decision.action,
                                decision.reason or decision.thought,
                                turn_events,
                                snapshot,
                                event_tag,
                            )
                            spawn_commentary = not commentary_busy
                            if spawn_commentary:
                                commentary_busy = True
                        if spawn_commentary:
                            threading.Thread(target=_run_commentary_loop, daemon=True).start()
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
                    kb_facts=kb.count(),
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

            if frame_count % 15 == 0 and not currently_thinking and speech_pacer.should_idle_banter(loop_start):
                with state_lock:
                    can_idle = (not commentary_busy) and (last_battle_won is None) and (not stop_event.is_set())
                if can_idle:
                    waiting_mode = "matchmaking" if currently_waiting else "opponent_thinking"
                    en_line, vi_line, mood = speech_pacer.pick_offline_line(
                        "IDLE_BANTER",
                        "",
                        waiting_mode=waiting_mode,
                    )
                    speech_pacer.mark_spoken(loop_start)
                    with state_lock:
                        if last_battle_won is None and not stop_event.is_set():
                            renderer.set_thought(en_line)
                            latest_thought = en_line
                            latest_subtitle_vi = vi_line
                            latest_mood_override = mood
                    sub_exporter.add_cue(vi_line)
                    _push_preview_state("WAITING" if currently_waiting else "PLAYING")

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
        sub_exporter.close()
        tracer.close()
        kb.close()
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
        "--subtitle-vi",
        type=str,
        default=None,
        help="Output Vietnamese .srt subtitle file path",
    )
    parser.add_argument(
        "--no-browser-capture",
        action="store_true",
        help="Disable Chromium/Edge Web Broadcast Studio capture and use StreamRenderer canvas",
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Disable all LLM calls and decide directly via Layer-1 Tactical Engine (+ Neural Policy if enabled)",
    )
    parser.add_argument(
        "--use-nn",
        action="store_true",
        help="Enable PyTorch Residual Policy-Value neural network (NEURAL_MODEL_PATH)",
    )
    parser.add_argument(
        "--rl-train",
        action="store_true",
        help="Enable online Deep RL updates after each completed battle (with Replay Buffer + auto-rollback)",
    )
    parser.add_argument(
        "--rl-only",
        action="store_true",
        help="Shortcut for --no-llm --use-nn --rl-train (autonomous Ranked / local play & learn without LLM)",
    )
    parser.add_argument(
        "--nn-model",
        type=str,
        default=None,
        help="Path to TacticalNeuralPolicy checkpoint (default: saves/tactical_nn.pt)",
    )
    args = parser.parse_args()
    if args.rl_only:
        os.environ["NO_LLM"] = "1"
        os.environ["USE_NEURAL_POLICY"] = "1"
        os.environ["ENABLE_NEURAL_TRAINING"] = "1"
    if args.no_llm:
        os.environ["NO_LLM"] = "1"
    if args.use_nn:
        os.environ["USE_NEURAL_POLICY"] = "1"
    if args.rl_train:
        os.environ["ENABLE_NEURAL_TRAINING"] = "1"
        os.environ["USE_NEURAL_POLICY"] = "1"
    if args.nn_model:
        os.environ["NEURAL_MODEL_PATH"] = args.nn_model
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
    if args.subtitle_vi:
        os.environ["SUBTITLE_VI_PATH"] = args.subtitle_vi
    if args.no_browser_capture:
        os.environ["CAPTURE_WEB_PREVIEW"] = "0"
    run(max_seconds=args.max_seconds)
