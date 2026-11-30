"""Main loop connecting Emulator (.gba/.gb/.gbc), System 1/2 Vision-LLM Agent, Renderer, and FFmpegStreamer."""

import argparse
from collections import deque
import json
import os
import threading
import time
from typing import Deque, Optional
from PIL import Image

from src.agent import (
    AgentDecision,
    AgentMemory,
    BaseGameAgent,
    MockAIAgent,
    QwenVLGameAgent,
    RemoteColabAgent,
    VLLMOpenAIGameAgent,
    choose_model_route,
)
from src.config import StreamConfig
from src.emulator import BaseEmulator, create_emulator
from src.game_adapter import GameStateSnapshot, create_game_adapter
from src.knowledge import SelfLearningKnowledgeBase
from src.navigator import DIR_DELTAS, SpatialNavigator
from src.preview import LivePreviewServer
from src.renderer import StreamRenderer
from src.streamer import FFmpegStreamer
from src.vision import detect_dialog_box_heuristic


def _ensure_parent_dir(file_path: str) -> None:
    parent = os.path.dirname(file_path)
    if parent:
        os.makedirs(parent, exist_ok=True)


def _load_persistence(emu: BaseEmulator, agent: BaseGameAgent, config: StreamConfig) -> None:
    if os.path.exists(config.save_state_path):
        emu.load_state(config.save_state_path)
        print(f"[Persistence] Loaded game state from {config.save_state_path}")

    if os.path.exists(config.memory_path):
        with open(config.memory_path, "r", encoding="utf-8") as f:
            agent.memory = AgentMemory.from_dict(json.load(f), default_goal=config.game_goal)
        print(f"[Persistence] Loaded AI memory from {config.memory_path}")


def _save_persistence(
    emu: BaseEmulator,
    agent: BaseGameAgent,
    config: StreamConfig,
    navigator: Optional[SpatialNavigator] = None,
) -> None:
    _ensure_parent_dir(config.save_state_path)
    _ensure_parent_dir(config.memory_path)
    emu.save_state(config.save_state_path)
    with open(config.memory_path, "w", encoding="utf-8") as f:
        json.dump(agent.memory.to_dict(), f, ensure_ascii=False, indent=2)
    if navigator is not None:
        navigator.save()
    print(f"[Persistence] Auto-saved state & memory at {time.strftime('%H:%M:%S')}")


def run(max_seconds: Optional[int] = None) -> None:
    config = StreamConfig()
    if not os.path.exists(config.rom_path):
        raise FileNotFoundError(
            f"ROM file not found at '{config.rom_path}'. "
            "Place your legal .gba/.gb/.gbc ROM there or set GAME_ROM_PATH."
        )

    print(f"[Init] Starting emulator with ROM: {config.rom_path}")
    emu = create_emulator(config.rom_path, gba_core_path=config.gba_core_path)
    adapter = create_game_adapter(config.rom_path, emu)
    navigator = SpatialNavigator(config.world_map_path)
    kb = SelfLearningKnowledgeBase(config.knowledge_db_path)
    print(
        f"[Persistence] Knowledge Base ready ({kb.count()} facts) | "
        f"Adapter={type(adapter).__name__} | Maps={len(navigator.maps)}"
    )

    if config.use_mock_ai:
        agent: BaseGameAgent = MockAIAgent(
            game_goal=config.game_goal,
            anti_stuck_threshold=config.anti_stuck_threshold,
            max_history=config.max_history_items,
            knowledge_base=kb,
        )
    elif config.colab_api_url:
        print(f"[Init] Using Remote Colab AI Server: {config.colab_api_url}")
        agent = RemoteColabAgent(
            config.colab_api_url,
            game_goal=config.game_goal,
            anti_stuck_threshold=config.anti_stuck_threshold,
            max_history=config.max_history_items,
            knowledge_base=kb,
        )
    elif config.vllm_api_url:
        print(
            f"[Init] Using vLLM OpenAI Server ({config.model_id} @ {config.vllm_api_url}, "
            f"smart={config.smart_model_id} @ {config.vllm_smart_api_url or 'single-model'})"
        )
        agent = VLLMOpenAIGameAgent(
            vllm_base_url=config.vllm_api_url,
            model_id=config.model_id,
            smart_vllm_base_url=config.vllm_smart_api_url,
            smart_model_id=config.smart_model_id,
            game_goal=config.game_goal,
            anti_stuck_threshold=config.anti_stuck_threshold,
            max_history=config.max_history_items,
            knowledge_base=kb,
        )
    else:
        try:
            agent = QwenVLGameAgent(
                config.model_id,
                game_goal=config.game_goal,
                anti_stuck_threshold=config.anti_stuck_threshold,
                max_history=config.max_history_items,
                knowledge_base=kb,
            )
        except ModuleNotFoundError as exc:
            emu.close()
            kb.close()
            raise RuntimeError(
                f"Thiếu thư viện chạy AI cục bộ ({exc}). Trên Windows bạn cần kết nối tới Colab GPU "
                "hoặc bật chế độ Mock để xem Preview:\n"
                "  1) Nối Colab: uv run python -m src.main --rom roms/pokemon.gbc --colab-url https://<link-colab>\n"
                "  2) Test giao diện không cần GPU: uv run python -m src.main --rom roms/pokemon.gbc --mock"
            ) from exc
    _load_persistence(emu, agent, config)

    renderer = StreamRenderer(config.width, config.height)
    renderer.set_thought("Xin chào mọi người! Hôm nay mình sẽ tự chơi Pokémon nha!")
    preview: Optional[LivePreviewServer] = None
    if config.enable_preview or config.mode == "preview":
        preview = LivePreviewServer(config.width, config.height, port=config.preview_port)
        preview.start()

    streamer: Optional[FFmpegStreamer] = None
    if config.mode in ("rtmp", "dry_run"):
        streamer = FFmpegStreamer(config)
        streamer.start()
    elif config.mode != "preview":
        raise ValueError(f"Unknown STREAM_MODE '{config.mode}'. Use 'preview', 'rtmp', or 'dry_run'.")

    action_queue: Deque[str] = deque()
    recent_actions: list[str] = list(agent.memory.history)
    active_button: Optional[str] = None
    button_timer = 0
    thinking_lock = threading.Lock()
    is_qwen35_default = "qwen3.5" in config.model_id.lower()
    default_brain_label = "MOCK-AI" if config.use_mock_ai else ("QWEN3.5" if is_qwen35_default else "QWEN3-4B")
    default_route_label = "THINKING-3.5" if is_qwen35_default else "THINKING-4B"
    is_thinking = False
    is_stuck = False
    is_fast_reflex = False
    current_route_label = default_route_label
    current_brain_label = default_brain_label
    latest_decision: Optional[AgentDecision] = None

    settle_counter = 0
    settle_frame: Optional[Image.Image] = None
    nav_mode = ""
    nav_target = ""
    nav_steps_left = 0
    step_start_ram: Optional[GameStateSnapshot] = None
    step_dir: Optional[str] = None
    last_ram_map_id = ""

    def think_worker(snapshot: Image.Image) -> None:
        nonlocal is_thinking, latest_decision
        try:
            decision = agent.decide(snapshot)
            with thinking_lock:
                latest_decision = decision
        finally:
            with thinking_lock:
                is_thinking = False

    frame_duration = 1.0 / config.fps
    frame_count = 0
    start_time = time.monotonic()
    last_save_time = start_time

    print(f"[Stream] Running in '{config.mode}' mode at {config.fps}fps (turbo={config.enable_turbo})...")
    try:
        while True:
            loop_start = time.monotonic()
            if max_seconds is not None and (loop_start - start_time) >= max_seconds:
                print("[Stream] Reached max_seconds limit, stopping cleanly.")
                break

            # Apply finished System 2 AI decision without blocking video frames
            with thinking_lock:
                if latest_decision is not None:
                    renderer.set_thought(latest_decision.thought)
                    is_stuck = latest_decision.is_stuck
                    is_fast_reflex = latest_decision.is_fast_reflex
                    nav_mode = ""
                    nav_target = ""
                    nav_steps_left = 0
                    curr_ram = adapter.read_state(emu)

                    if latest_decision.tool == "explore_map" and curr_ram.ram_ready and not curr_ram.in_battle:
                        path = navigator.plan_explore_frontier(
                            curr_ram.map_id, (curr_ram.x, curr_ram.y), max_steps=6
                        )
                        if path:
                            action_queue.append(path[0])
                            nav_mode = "explore_map"
                            nav_steps_left = 5
                            current_brain_label = "2D-NAV"
                        else:
                            action_queue.extend(latest_decision.actions)
                    elif latest_decision.tool == "goto_exit" and curr_ram.ram_ready and not curr_ram.in_battle:
                        path = navigator.plan_goto_exit(
                            curr_ram.map_id, (curr_ram.x, curr_ram.y), target_hint=latest_decision.tool_arg
                        )
                        if path:
                            action_queue.append(path[0])
                            nav_mode = "goto_exit"
                            nav_target = latest_decision.tool_arg
                            nav_steps_left = 7
                            current_brain_label = "2D-NAV"
                        else:
                            action_queue.extend(latest_decision.actions)
                    elif latest_decision.tool == "interact":
                        arg_d = latest_decision.tool_arg.strip().upper()
                        if arg_d in DIR_DELTAS:
                            action_queue.extend([arg_d, "A"])
                        else:
                            action_queue.append("A")
                    else:
                        if latest_decision.used_thinking:
                            current_brain_label = "QWEN3.5-THINK"
                        elif latest_decision.model_tier == "smart":
                            current_brain_label = "QWEN3.5"
                        else:
                            current_brain_label = default_brain_label
                        action_queue.extend(latest_decision.actions)

                    latest_decision = None
                currently_thinking = is_thinking

            # Handle button press/release timing
            if active_button is not None:
                button_timer -= 1
                if button_timer <= 0:
                    emu.release(active_button)
                    active_button = None
                    button_timer = config.action_gap_frames
            elif button_timer > 0:
                button_timer -= 1
                if button_timer == 0 and step_start_ram is not None:
                    curr_ram = adapter.read_state(emu)
                    if curr_ram.ram_ready:
                        blocked_ev = curr_ram.in_battle or detect_dialog_box_heuristic(emu.get_frame())
                        step_res = navigator.update_from_step(
                            step_start_ram, curr_ram, step_dir, blocked_by_event=blocked_ev
                        )
                        if nav_mode and nav_steps_left > 0:
                            if step_res in ("warp", "event") or curr_ram.in_battle:
                                nav_mode = ""
                                nav_steps_left = 0
                                action_queue.clear()
                            else:
                                next_path = (
                                    navigator.plan_explore_frontier(
                                        curr_ram.map_id, (curr_ram.x, curr_ram.y), max_steps=6
                                    )
                                    if nav_mode == "explore_map"
                                    else navigator.plan_goto_exit(
                                        curr_ram.map_id, (curr_ram.x, curr_ram.y), target_hint=nav_target
                                    )
                                )
                                if next_path:
                                    action_queue.append(next_path[0])
                                    nav_steps_left -= 1
                                    current_brain_label = "2D-NAV"
                                else:
                                    nav_mode = ""
                                    nav_steps_left = 0
                        elif nav_mode:
                            nav_mode = ""
                    step_start_ram = None
                    step_dir = None
            elif action_queue:
                next_btn = action_queue.popleft()
                if next_btn in DIR_DELTAS:
                    step_start_ram = adapter.read_state(emu)
                    step_dir = next_btn
                emu.press(next_btn)
                active_button = next_btn
                button_timer = config.action_hold_frames
                recent_actions.append(next_btn)
                recent_actions = recent_actions[-10:]
                settle_counter = 0
                settle_frame = None

            # Gentle dynamic turbo during dialog / overworld movement
            if (
                config.enable_turbo
                and (action_queue or active_button is not None)
                and agent.memory.screen_type in ("dialog", "overworld", "title")
            ):
                ticks = config.turbo_ticks_fast
            else:
                ticks = config.turbo_ticks_normal

            emu.tick(ticks)
            game_img = emu.get_frame()
            audio_pcm = emu.get_audio()

            # Wait briefly for animation settle, then run System 1 (<5ms) or dispatch System 2
            if (
                not currently_thinking
                and not action_queue
                and active_button is None
                and button_timer == 0
            ):
                if settle_counter == 0:
                    settle_frame = game_img.copy()
                settle_counter += 1
                if settle_counter >= config.think_interval_frames:
                    curr_ram = adapter.read_state(emu)
                    if curr_ram.ram_ready:
                        if curr_ram.map_name and curr_ram.map_id != last_ram_map_id:
                            agent.memory.location = curr_ram.map_name
                            last_ram_map_id = curr_ram.map_id
                        agent.memory.rpg_context = navigator.build_prompt_context(curr_ram)
                        if curr_ram.in_battle:
                            agent.memory.screen_type = "battle"
                    else:
                        agent.memory.rpg_context = ""

                    fast_decision = agent.try_fast_reflex(game_img, idle_frame=settle_frame)
                    settle_counter = 0
                    settle_frame = None
                    if fast_decision is not None:
                        renderer.set_thought(fast_decision.thought)
                        is_stuck = fast_decision.is_stuck
                        is_fast_reflex = True
                        current_brain_label = "SYSTEM-1"
                        action_queue.extend(fast_decision.actions)
                    else:
                        is_fast_reflex = False
                        stuck_now = agent.memory.stuck_count >= agent.anti_stuck_threshold
                        route_tier, route_think = choose_model_route(agent.memory, stuck_now)
                        if route_think:
                            current_route_label = "DEEP-THINK"
                            current_brain_label = "QWEN3.5-THINK"
                        elif route_tier == "smart":
                            current_route_label = "BATTLE-3.5"
                            current_brain_label = "QWEN3.5"
                        else:
                            current_route_label = default_route_label
                            current_brain_label = default_brain_label
                        with thinking_lock:
                            is_thinking = True
                            currently_thinking = True
                        threading.Thread(
                            target=think_worker, args=(game_img.copy(),), daemon=True
                        ).start()

            if currently_thinking:
                status = current_route_label
            elif nav_mode and (action_queue or active_button is not None):
                status = "NAV-EXPLORE"
            elif is_fast_reflex and (action_queue or active_button is not None):
                status = "FAST-REFLEX"
            else:
                status = "PLAYING"

            milestones_done = len(agent.memory.completed_milestones)
            goal_summary = f"[{agent.memory.location}] {agent.memory.current_subgoal}"
            if milestones_done > 0:
                goal_summary += f" • Cột mốc: {milestones_done}"
            rgb_bytes = renderer.render(
                game_frame=game_img,
                notes=goal_summary,
                recent_actions=recent_actions,
                status_label=status,
                is_stuck=is_stuck,
                step_count=agent.memory.step_count,
                kb_facts=kb.count(),
                screen_type=agent.memory.screen_type,
                brain_label=current_brain_label,
                turbo_active=(ticks > config.turbo_ticks_normal),
                session_turns=len(agent.memory.session_turns),
                active_button=active_button,
            )
            if streamer is not None:
                streamer.write_frame(rgb_bytes, audio_pcm)
            if preview is not None and frame_count % 2 == 0:
                preview.update_frame(rgb_bytes)

            if (loop_start - last_save_time) >= config.auto_save_interval_sec:
                _save_persistence(emu, agent, config, navigator=navigator)
                last_save_time = loop_start

            frame_count += 1
            elapsed = time.monotonic() - loop_start
            if elapsed < frame_duration:
                time.sleep(frame_duration - elapsed)
    except KeyboardInterrupt:
        print("[Stream] Interrupted by user.")
    finally:
        _save_persistence(emu, agent, config, navigator=navigator)
        kb.close()
        if preview is not None:
            preview.stop()
        if streamer is not None:
            streamer.stop()
        emu.close()
        print("[Stream] Stopped cleanly.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AI Plays Game -> YouTube Live")
    parser.add_argument("--max-seconds", type=int, default=None, help="Optional duration limit for testing")
    parser.add_argument("--rom", type=str, default=None, help="Path to .gba/.gb/.gbc ROM file")
    parser.add_argument("--colab-url", type=str, default=None, help="Remote Colab AI Server URL")
    parser.add_argument("--mock", action="store_true", help="Run with MockAIAgent (no GPU needed)")
    args = parser.parse_args()
    if args.rom:
        os.environ["GAME_ROM_PATH"] = args.rom
    if args.colab_url:
        os.environ["COLAB_API_URL"] = args.colab_url
    if args.mock:
        os.environ["USE_MOCK_AI"] = "1"
    run(max_seconds=args.max_seconds)
