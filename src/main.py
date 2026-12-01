"""Main loop connecting BaseGame, GameAgent (LLM + SelfLearningKnowledgeBase), Renderer, and FFmpegStreamer."""

import argparse
import json
import os
import threading
import time
from typing import Optional

from src.agent import AgentMemory, GameAgent
from src.config import StreamConfig
from src.game import BaseGame, DummyBattleGame
from src.knowledge import SelfLearningKnowledgeBase
from src.llm import (
    BaseLLMClient,
    MockLLMClient,
    RemoteColabClient,
    TransformersQwenClient,
    VLLMOpenAIClient,
)
from src.preview import LivePreviewServer
from src.renderer import StreamRenderer
from src.streamer import FFmpegStreamer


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


def _build_game(config: StreamConfig) -> BaseGame:
    backend = (config.game_backend or "dummy").strip().lower()
    if backend == "showdown":
        from src.showdown_game import ShowdownGame

        return ShowdownGame(
            battle_format=config.showdown_format,
            opponent=config.showdown_opponent,
            server_url=config.showdown_server_url,
            username=config.showdown_username,
        )
    if backend == "dummy":
        return DummyBattleGame()
    raise ValueError(f"Unknown GAME_BACKEND '{config.game_backend}'. Use 'dummy' or 'showdown'.")


def run(max_seconds: Optional[int] = None) -> None:
    config = StreamConfig()
    kb = SelfLearningKnowledgeBase(config.knowledge_db_path)
    llm = _build_llm_client(config)
    agent = GameAgent(llm=llm, knowledge_base=kb, game_goal=config.game_goal)
    _load_memory(agent, config)

    game: BaseGame = _build_game(config)
    print(f"[Init] Knowledge Base ready ({kb.count()} facts/lessons) | Game={type(game).__name__}")

    renderer = StreamRenderer(config.width, config.height)
    renderer.set_thought("Xin chào mọi người! Hôm nay mình sẽ chiến đấu Pokémon hết mình nha!")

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

    state_lock = threading.Lock()
    is_thinking = False
    is_waiting = False
    last_decision_time = 0.0
    recent_actions: list[str] = list(agent.memory.history[-10:])
    brain_label = "MOCK-AI" if config.use_mock_ai else (llm.model_id.split("/")[-1].upper() or "LLM")

    def _finish_battle_and_reset() -> None:
        res = game.result()
        if res is not None:
            won, summary = res
            agent.learn_from_result(summary, won)
            print(f"[Battle] {summary}", flush=True)
        game.reset()

    def think_worker() -> None:
        nonlocal is_thinking, is_waiting, last_decision_time, brain_label
        try:
            obs = game.observe()
            if obs.done:
                _finish_battle_and_reset()
                with state_lock:
                    is_waiting = False
                    last_decision_time = time.monotonic()
                return

            if not obs.legal_actions:
                with state_lock:
                    is_waiting = True
                    last_decision_time = time.monotonic()
                return

            with state_lock:
                is_waiting = False

            decision = agent.decide(obs.text, obs.legal_actions, image=obs.frame)
            step_obs = game.step(decision.action)
            if step_obs.done:
                _finish_battle_and_reset()

            with state_lock:
                renderer.set_thought(decision.thought)
                recent_actions.append(decision.action)
                if len(recent_actions) > 10:
                    del recent_actions[:-10]
                if decision.used_thinking:
                    brain_label = "DEEP-THINK"
                elif config.use_mock_ai:
                    brain_label = "MOCK-AI"
                else:
                    brain_label = (decision.model or llm.model_id or "LLM").split("/")[-1].upper()
                last_decision_time = time.monotonic()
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
                if not currently_thinking and due:
                    is_thinking = True
                    currently_thinking = True
                    threading.Thread(target=think_worker, daemon=True).start()
                actions_snapshot = list(recent_actions)
                current_brain = brain_label

            game_img = game.get_frame()
            audio_pcm = game.get_audio()

            status = "THINKING" if currently_thinking else ("WAITING" if currently_waiting else "PLAYING")
            notes = agent.memory.current_subgoal or agent.memory.grand_goal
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
                preview.update_frame(rgb_bytes)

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
        _save_memory(agent, config)
        kb.close()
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
        choices=["heuristic", "random", "maxpower", "human"],
        default=None,
        help="Showdown opponent mode",
    )
    parser.add_argument(
        "--format",
        type=str,
        default=None,
        help="Showdown battle format (e.g. gen9randombattle)",
    )
    args = parser.parse_args()
    if args.colab_url:
        os.environ["COLAB_API_URL"] = args.colab_url
    if args.mock:
        os.environ["USE_MOCK_AI"] = "1"
    if args.game:
        os.environ["GAME_BACKEND"] = args.game
    if args.opponent:
        os.environ["SHOWDOWN_OPPONENT"] = args.opponent
    if args.format:
        os.environ["SHOWDOWN_FORMAT"] = args.format
    run(max_seconds=args.max_seconds)
