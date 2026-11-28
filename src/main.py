"""Main loop connecting PyBoy, async Vision-LLM Agent, Renderer, and FFmpegStreamer."""

import argparse
from collections import deque
import json
import os
import threading
import time
from typing import Deque, Optional
import numpy as np
from PIL import Image
from pyboy import PyBoy

from src.agent import AgentDecision, AgentMemory, BaseGameAgent, MockAIAgent, QwenVLGameAgent
from src.config import StreamConfig
from src.renderer import StreamRenderer
from src.streamer import FFmpegStreamer


def _ensure_parent_dir(file_path: str) -> None:
    parent = os.path.dirname(file_path)
    if parent:
        os.makedirs(parent, exist_ok=True)


def _load_persistence(pyboy: PyBoy, agent: BaseGameAgent, config: StreamConfig) -> None:
    if os.path.exists(config.save_state_path):
        with open(config.save_state_path, "rb") as f:
            pyboy.load_state(f)
        print(f"[Persistence] Loaded game state from {config.save_state_path}")

    if os.path.exists(config.memory_path):
        with open(config.memory_path, "r", encoding="utf-8") as f:
            agent.memory = AgentMemory.from_dict(json.load(f))
        print(f"[Persistence] Loaded AI memory from {config.memory_path}")


def _save_persistence(pyboy: PyBoy, agent: BaseGameAgent, config: StreamConfig) -> None:
    _ensure_parent_dir(config.save_state_path)
    _ensure_parent_dir(config.memory_path)
    with open(config.save_state_path, "wb") as f:
        pyboy.save_state(f)
    with open(config.memory_path, "w", encoding="utf-8") as f:
        json.dump(agent.memory.to_dict(), f, ensure_ascii=False, indent=2)
    print(f"[Persistence] Auto-saved state & memory at {time.strftime('%H:%M:%S')}")


def _read_pyboy_audio(pyboy: PyBoy) -> Optional[np.ndarray]:
    try:
        sound = getattr(pyboy, "sound", None)
        if sound is not None and hasattr(sound, "ndarray"):
            return sound.ndarray
    except Exception:
        pass
    return None


def run(max_seconds: Optional[int] = None) -> None:
    config = StreamConfig()
    if not os.path.exists(config.rom_path):
        raise FileNotFoundError(
            f"ROM file not found at '{config.rom_path}'. "
            "Place your legal .gb ROM there or set GAME_ROM_PATH."
        )

    print(f"[Init] Starting PyBoy with ROM: {config.rom_path}")
    pyboy = PyBoy(config.rom_path, window="null", sound_emulated=True)
    pyboy.set_emulation_speed(0)  # Uncapped; we pace to 30fps ourselves

    agent: BaseGameAgent = (
        MockAIAgent(config.anti_stuck_threshold, config.max_history_items)
        if config.use_mock_ai
        else QwenVLGameAgent(config.model_id, config.anti_stuck_threshold, config.max_history_items)
    )
    _load_persistence(pyboy, agent, config)

    renderer = StreamRenderer(config.width, config.height)
    renderer.set_thought("Xin chào mọi người! Hôm nay mình sẽ tự chơi Pokémon nha!")
    streamer = FFmpegStreamer(config)
    streamer.start()

    action_queue: Deque[str] = deque()
    recent_actions: list[str] = list(agent.memory.history)
    active_button: Optional[str] = None
    button_timer = 0
    thinking_lock = threading.Lock()
    is_thinking = False
    is_stuck = False
    latest_decision: Optional[AgentDecision] = None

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

    print(f"[Stream] Running in '{config.mode}' mode at {config.fps}fps...")
    try:
        while True:
            loop_start = time.monotonic()
            if max_seconds is not None and (loop_start - start_time) >= max_seconds:
                print("[Stream] Reached max_seconds limit, stopping cleanly.")
                break

            # Apply finished AI decision without blocking video frames
            with thinking_lock:
                if latest_decision is not None:
                    renderer.set_thought(latest_decision.thought)
                    is_stuck = latest_decision.is_stuck
                    action_queue.extend(latest_decision.actions)
                    latest_decision = None
                currently_thinking = is_thinking

            # Handle GameBoy button press/release timing
            if active_button is not None:
                button_timer -= 1
                if button_timer <= 0:
                    pyboy.button_release(active_button.lower())
                    active_button = None
                    button_timer = config.action_gap_frames
            elif button_timer > 0:
                button_timer -= 1
            elif action_queue:
                next_btn = action_queue.popleft()
                pyboy.button_press(next_btn.lower())
                active_button = next_btn
                button_timer = config.action_hold_frames
                recent_actions.append(next_btn)
                recent_actions = recent_actions[-10:]

            # Advance emulator 2 frames per 30fps tick (GameBoy runs at ~60fps)
            pyboy.tick(2, True)
            game_img = pyboy.screen.image.copy()
            audio_pcm = _read_pyboy_audio(pyboy)

            # Trigger async AI thinking periodically when queue is empty
            if (
                not currently_thinking
                and not action_queue
                and frame_count % config.think_interval_frames == 0
            ):
                with thinking_lock:
                    is_thinking = True
                threading.Thread(target=think_worker, args=(game_img,), daemon=True).start()

            status = "THINKING" if currently_thinking else "PLAYING"
            rgb_bytes = renderer.render(
                game_frame=game_img,
                notes=agent.memory.notes,
                recent_actions=recent_actions,
                status_label=status,
                is_stuck=is_stuck,
            )
            streamer.write_frame(rgb_bytes, audio_pcm)

            if (loop_start - last_save_time) >= config.auto_save_interval_sec:
                _save_persistence(pyboy, agent, config)
                last_save_time = loop_start

            frame_count += 1
            elapsed = time.monotonic() - loop_start
            if elapsed < frame_duration:
                time.sleep(frame_duration - elapsed)
    except KeyboardInterrupt:
        print("[Stream] Interrupted by user.")
    finally:
        _save_persistence(pyboy, agent, config)
        streamer.stop()
        pyboy.stop()
        print("[Stream] Stopped cleanly.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AI Plays Game -> YouTube Live RTMP")
    parser.add_argument("--max-seconds", type=int, default=None, help="Optional duration limit for testing")
    args = parser.parse_args()
    run(max_seconds=args.max_seconds)
