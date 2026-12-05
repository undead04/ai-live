"""Core unit and integration tests for KB, JSON parser, GameAgent, DummyBattleGame, and Renderer."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import os
import sys
import tempfile

# Ensure repo root is importable when running `python tests/test_core.py`
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.agent import DEFAULT_SYSTEM_PROMPT, GameAgent, _match_legal_action
from src.config import StreamConfig
from src.game import DummyBattleGame, Observation
from src.knowledge import BattleStatsStore
from src.llm import BaseLLMClient, LLMResult, MockLLMClient, parse_json_loose
from src.main import _decide_turn
from src.persona import ARIA_PERSONA
from src.preview import LivePreviewServer, infer_vtuber_mood, resolve_mood_fallback
from src.renderer import StreamRenderer
from src.battle.server import (
    _build_opponent_username,
    _resolve_showdown_username,
)
from src.battle.protocol import (
    _extract_protocol_failure_events,
    _extract_updatesearch_games,
    _is_unexpected_opponent_init,
)
from src.battle.formatting import _fmt_active_effects
from src.tactical_engine import check_field_noop
from src.trace import AgentTraceLogger


class _GarbageLLMClient(BaseLLMClient):
    model_id = "garbage-llm"

    def chat(
        self, messages, *, json_mode=True, enable_thinking=False, max_tokens=256,
        tier="fast", output_schema=None
    ):
        return LLMResult(text="not json at all <<<>>>", model=self.model_id)


def test_knowledge_base() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "stats_test.db")
        store = BattleStatsStore(db_path)
        try:
            assert store.count() == 0
            store.record_battle("battle", won=True, summary="Thắng trận 1", step=10)
            store.record_battle("battle", won=False, summary="Thua trận 2", step=20)
            assert store.count() == 2
            st = store.get_battle_stats("battle")
            assert st["total"] == 2 and st["wins"] == 1 and st["losses"] == 1 and st["win_rate"] == 0.5
        finally:
            store.close()
    print("[OK] test_knowledge_base")


def test_parse_json_loose() -> None:
    fenced = '```json\n{"thought": "Đánh mạnh!", "action": "move:Thunderbolt"}\n```'
    d1 = parse_json_loose(fenced)
    assert d1["action"] == "move:Thunderbolt"
    assert d1["thought"] == "Đánh mạnh!"

    think_prefixed = '<think>hmm maybe thunderbolt</think>{"thought": "Chắc chắn thắng", "action": "move:Protect"}'
    d2 = parse_json_loose(think_prefixed)
    assert d2["action"] == "move:Protect"

    truncated = '{"thought": "Thử chiêu nhanh", "action": "move:Quick Attack", "subgoal": "Hạ gục'
    d3 = parse_json_loose(truncated)
    assert d3["thought"] == "Thử chiêu nhanh"
    assert d3["action"] == "move:Quick Attack"
    print("[OK] test_parse_json_loose")


def test_agent_and_dummy_battle_loop() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        kb = BattleStatsStore(os.path.join(tmpdir, "loop.db"))
        try:
            agent = GameAgent(llm=MockLLMClient(), stats_store=kb)
            game = DummyBattleGame()
            resets = 0
            for _ in range(30):
                obs = game.observe()
                decision = agent.decide(obs.text, obs.legal_actions, image=obs.frame)
                assert decision.action in obs.legal_actions
                step_obs = game.step(decision.action)
                if step_obs.done:
                    res = game.result()
                    assert res is not None
                    won, summary = res
                    agent.learn_from_result(summary, won)
                    game.reset()
                    resets += 1
            assert agent.memory.step_count == 30
            assert resets >= 1
        finally:
            kb.close()
    print("[OK] test_agent_and_dummy_battle_loop")


def test_agent_fallback_on_garbage() -> None:
    agent = GameAgent(llm=_GarbageLLMClient(), stats_store=None)
    legal = ["move:Thunderbolt", "move:Protect"]
    decision = agent.decide("Pikachu HP 100 vs Dragonite HP 100", legal)
    assert decision.action == legal[0]
    print("[OK] test_agent_fallback_on_garbage")


def test_llm_decides_over_tactical_recommendation() -> None:
    class _ChoiceLLM(BaseLLMClient):
        model_id = "choice-llm"

        def __init__(self) -> None:
            self.calls = 0

        def chat(
            self, messages, *, json_mode=True, enable_thinking=False, max_tokens=256,
            tier="fast", output_schema=None
        ):
            self.calls += 1
            return LLMResult(
                text=json.dumps(
                    {"action": "switch:corviknight", "reason": "Đổi sang Corviknight để giữ lợi thế."},
                    ensure_ascii=False,
                ),
                model=self.model_id,
            )

    llm = _ChoiceLLM()
    agent = GameAgent(llm=llm)
    obs = Observation(
        text="TA: Slowbro | ĐỊCH: Heatran",
        legal_actions=["move:scald", "switch:corviknight"],
        info={
            "recommended_action": "move:scald",
            "needs_replan": False,
        },
    )

    decision = _decide_turn(agent, obs)

    assert llm.calls == 1
    assert decision.action == "switch:corviknight"
    assert not decision.used_fallback

    forced_obs = Observation(
        text="Chỉ còn một nước hợp lệ",
        legal_actions=["move:recharge"],
    )
    forced_decision = _decide_turn(agent, forced_obs)
    assert forced_decision.action == "move:recharge"
    assert forced_decision.model == "FORCED"
    assert llm.calls == 1
    print("[OK] test_llm_decides_over_tactical_recommendation")


def test_renderer_output_size() -> None:
    game = DummyBattleGame()
    renderer = StreamRenderer(1280, 720)
    renderer.set_thought("Đang kiểm tra khung hình 720p!")
    rgb_bytes = renderer.render(
        game_frame=game.get_frame(),
        notes="Mục tiêu: Giành chiến thắng",
        recent_actions=["move:Thunderbolt", "move:Protect"],
        status_label="PLAYING",
        step_count=5,
        kb_facts=2,
        scene="BATTLE",
        brain_label="MOCK-AI",
        session_turns=3,
    )
    assert isinstance(rgb_bytes, bytes)
    assert len(rgb_bytes) == 1280 * 720 * 3
    print("[OK] test_renderer_output_size")


def test_aria_persona_and_7_moods() -> None:
    assert ARIA_PERSONA.name == "Aria"
    assert ARIA_PERSONA.display_tag == "ARIA"
    assert "tui" in ARIA_PERSONA.pronouns.lower()
    assert "bổn ai" in ARIA_PERSONA.pronouns.lower()
    assert "mấy ông" in ARIA_PERSONA.pronouns.lower()
    assert "cả nhà" in ARIA_PERSONA.pronouns.lower()
    assert "9000 iq" in DEFAULT_SYSTEM_PROMPT.lower()
    assert "vd:" not in DEFAULT_SYSTEM_PROMPT.lower()
    assert "chốt đơn x4 cực cháy" not in DEFAULT_SYSTEM_PROMPT.lower()
    assert "trung thực" in DEFAULT_SYSTEM_PROMPT.lower()
    assert "cấm lặp" in DEFAULT_SYSTEM_PROMPT.lower()
    assert ARIA_PERSONA.greeting.strip()
    assert len(ARIA_PERSONA.win_lines) >= 2
    assert len(ARIA_PERSONA.loss_lines) >= 2
    assert len(ARIA_PERSONA.mock_thoughts) >= 3

    # 7 mood inference branches (classic + natural Vietnamese phrasing)
    assert infer_vtuber_mood("THINKING", "TA: Pikachu HP 80%") == "thinking"
    assert infer_vtuber_mood("DEEP-THINK", "TA: Pikachu HP 80%") == "thinking"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", "Giữ nhịp ổn áp.") == "idle"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", "Chốt đơn x4 cực cháy!") == "hype"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", "Một hit quá nét, lật kèo đẹp mắt!") == "hype"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 18% | yếu x4", "Ối căng quá!") == "panic"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", "Thót tim thật sự, phải rút gấp thôi!") == "panic"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", last_won=False) == "panic"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", "9000 IQ bắt bài gọn ơ, non lắm!") == "smug"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", "Đoán trước luôn, chiêu này vô tác dụng rồi!") == "smug"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", "Trận này nháp thôi, nãy lag quá!", last_won=False) == "salty"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", "Đen thế, hụt đúng lúc quan trọng!") == "salty"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", "404 não bổn AI quá nhiệt, bay màu rồi!") == "ko"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", "Đứng hình luôn, chủ lực rụng rồi!") == "ko"
    # Non-false-positive substring check ("Flash Cannon" must not trigger "non" -> smug)
    assert infer_vtuber_mood("PLAYING", "ĐỊCH: Magnezone dùng Flash Cannon", "Giữ nhịp ổn áp.") == "idle"

    # Stream 1 _build_messages stays KV-cache clean (no Lưu ý thoại / sliding turns)
    ag = GameAgent(llm=MockLLMClient(), stats_store=None)
    msgs_t1 = ag._build_messages("TA: Pikachu HP 100%", ["move:Thunderbolt"], None)
    assert len(msgs_t1) == 2
    assert "Lưu ý thoại:" not in msgs_t1[-1]["content"]
    ag.memory.session_turns.append({"user": "Lượt 1", "assistant": '{"action": "move:Thunderbolt", "reason": "Mở màn nhẹ"}'})
    msgs_t2 = ag._build_messages("TA: Pikachu HP 80%", ["move:Thunderbolt"], None)
    assert len(msgs_t2) == 2
    assert "Lưu ý thoại:" not in msgs_t2[-1]["content"]

    # Safe sprite fallback when only core 4 PNGs exist vs all 7 PNGs
    core_only = {"idle", "thinking", "hype", "panic"}
    assert resolve_mood_fallback("smug", core_only) == "hype"
    assert resolve_mood_fallback("salty", core_only) == "panic"
    assert resolve_mood_fallback("ko", core_only) == "panic"
    assert resolve_mood_fallback("hype", core_only) == "hype"
    all_seven = {"idle", "thinking", "hype", "panic", "smug", "salty", "ko"}
    assert resolve_mood_fallback("smug", all_seven) == "smug"
    assert resolve_mood_fallback("salty", all_seven) == "salty"
    assert resolve_mood_fallback("ko", all_seven) == "ko"

    # UI wiring check
    ui_dir = Path(__file__).resolve().parent.parent / "src" / "preview_ui"
    html = (ui_dir / "index.html").read_text(encoding="utf-8")
    js = (ui_dir / "app.js").read_text(encoding="utf-8")
    for mid in ("sprite-smug", "sprite-salty", "sprite-ko"):
        assert mid in html
    assert 'smug: "hype"' in js
    assert 'salty: "panic"' in js
    assert 'ko: "panic"' in js
    print("[OK] test_aria_persona_and_7_moods")


def test_stream_naming_and_layout_polish() -> None:
    orig_delay = os.environ.pop("POST_BATTLE_DELAY_SEC", None)
    try:
        assert StreamConfig().post_battle_delay_sec == 4.0
        os.environ["POST_BATTLE_DELAY_SEC"] = "0"
        assert StreamConfig().post_battle_delay_sec == 0.0
    finally:
        if orig_delay is None:
            os.environ.pop("POST_BATTLE_DELAY_SEC", None)
        else:
            os.environ["POST_BATTLE_DELAY_SEC"] = orig_delay

    assert _resolve_showdown_username("") == "AriaBot"
    assert _resolve_showdown_username("_AriaCustom") == "AriaCustom"
    assert _resolve_showdown_username("CustomPlayer123") == "CustomPlayer123"
    assert len(_resolve_showdown_username("VeryLongShowdownUsernameExceeding18")) <= 18
    opp = _build_opponent_username()
    assert opp.startswith("RivalBot") and len(opp) <= 18

    ui_dir = Path(__file__).resolve().parent.parent / "src" / "preview_ui"
    stage_html = (ui_dir / "showdown_stage.html").read_text(encoding="utf-8")
    styles_css = (ui_dir / "styles.css").read_text(encoding="utf-8")
    assert "flex-direction: row" in stage_html
    assert "arena-pane" in stage_html
    assert "atQueueEnd" in stage_html
    assert "pendingSince" in stage_html
    assert "battle-result-overlay" not in stage_html
    assert "result-bar-fill" not in stage_html
    assert "display: none !important;" in stage_html
    assert "flex: 1 1 100%;" in stage_html
    assert "width: 100%;" in stage_html
    assert "window.innerWidth * 0.71" not in stage_html
    assert "justify-content: flex-end" in styles_css
    print("[OK] test_stream_naming_and_layout_polish")


def test_concurrent_trace_and_kb_safety() -> None:
    g2 = DummyBattleGame(tag_prefix="w2-")
    obs2 = g2.observe()
    assert obs2.info["battle_tag"] == "w2-dummy-1"

    with tempfile.TemporaryDirectory() as tmpdir:
        trace_path = os.path.join(tmpdir, "concurrent_trace.jsonl")
        db_path = os.path.join(tmpdir, "concurrent_kb.db")
        tracer = AgentTraceLogger(trace_path, mode="w")
        kb = BattleStatsStore(db_path)
        try:
            def _worker(wid: int) -> None:
                ep = f"w{wid}-battle-1"
                tracer.log_session_start(ep, game="dummy", opponent="mock", battle_idx=wid)
                for turn_idx in range(1, 6):
                    dec = type(
                        "_Dec",
                        (),
                        {
                            "action": "move:Thunderbolt",
                            "used_fallback": False,
                            "used_thinking": False,
                            "model": "mock-llm",
                            "thought": f"Worker {wid} turn {turn_idx}",
                            "subgoal": "",
                            "raw": "{}",
                        },
                    )()
                    tracer.log_turn(
                        episode_id=ep,
                        turn_idx=turn_idx,
                        obs_text="TA: Pikachu HP 80%",
                        legal_actions=["move:Thunderbolt"],
                        decision=dec,
                        latency_ms=10.0,
                        battle_idx=wid,
                    )
                kb.record_battle("battle", won=(wid % 2 == 0), summary=f"W{wid}", step=5)
                tracer.log_battle_end(
                    episode_id=ep,
                    won=(wid % 2 == 0),
                    summary=f"W{wid} finished",
                    turns=5,
                    fallbacks=0,
                    has_scouting=False,
                    battle_log="T1: OK",
                    duration_sec=0.1,
                    battle_idx=wid,
                )

            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(_worker, range(1, 5)))

            assert kb.get_battle_stats("battle")["total"] == 4
        finally:
            tracer.close()
            kb.close()

        lines = Path(trace_path).read_text(encoding="utf-8").splitlines()
        assert len(lines) == 4 * (1 + 5 + 1)
        for ln in lines:
            assert isinstance(json.loads(ln), dict)
    print("[OK] test_concurrent_trace_and_kb_safety")


def test_noop_move_masking_and_failure_logs() -> None:
    from types import SimpleNamespace
    from poke_env.battle.effect import Effect
    from poke_env.battle.move import Move
    from poke_env.battle.pokemon_type import PokemonType
    from poke_env.battle.status import Status

    def _mon(types, hp=100, status=None, effects=None, ability="overgrow"):
        return SimpleNamespace(
            types=types,
            current_hp_fraction=hp / 100.0,
            current_hp=hp,
            max_hp=100,
            status=status,
            effects=effects or {},
            ability=ability,
        )

    battle = SimpleNamespace(side_conditions={}, opponent_side_conditions={})
    me_healthy = _mon([PokemonType.GRASS], hp=85)

    assert check_field_noop(Move("leechseed", gen=9), battle, me_healthy, _mon([PokemonType.WATER], effects={Effect.LEECH_SEED: 1}))[0]
    assert check_field_noop(Move("leechseed", gen=9), battle, me_healthy, _mon([PokemonType.GRASS]))[0]
    assert not check_field_noop(Move("leechseed", gen=9), battle, me_healthy, _mon([PokemonType.WATER]))[0]

    assert check_field_noop(Move("substitute", gen=9), battle, _mon([PokemonType.GRASS], hp=80, effects={Effect.SUBSTITUTE: 1}), _mon([PokemonType.WATER]))[0]
    assert check_field_noop(Move("substitute", gen=9), battle, _mon([PokemonType.GRASS], hp=20), _mon([PokemonType.WATER]))[0]
    assert not check_field_noop(Move("substitute", gen=9), battle, me_healthy, _mon([PokemonType.WATER]))[0]

    assert check_field_noop(Move("taunt", gen=9), battle, me_healthy, _mon([PokemonType.DARK], effects={Effect.TAUNT: 2}))[0]
    assert check_field_noop(Move("encore", gen=9), battle, me_healthy, _mon([PokemonType.DARK], effects={Effect.ENCORE: 2}))[0]
    assert check_field_noop(Move("yawn", gen=9), battle, me_healthy, _mon([PokemonType.DARK], effects={Effect.YAWN: 1}))[0]
    assert check_field_noop(Move("yawn", gen=9), battle, me_healthy, _mon([PokemonType.DARK], status=Status.PAR))[0]

    assert check_field_noop(Move("willowisp", gen=9), battle, me_healthy, _mon([PokemonType.NORMAL], status=Status.PAR))[0]
    assert check_field_noop(Move("willowisp", gen=9), battle, me_healthy, _mon([PokemonType.FIRE]))[0]
    assert check_field_noop(Move("thunderwave", gen=9), battle, me_healthy, _mon([PokemonType.GROUND]))[0]
    assert check_field_noop(Move("thunderwave", gen=9), battle, me_healthy, _mon([PokemonType.ELECTRIC]))[0]
    assert check_field_noop(Move("spore", gen=9), battle, me_healthy, _mon([PokemonType.GRASS]))[0]
    assert check_field_noop(Move("toxic", gen=9), battle, me_healthy, _mon([PokemonType.STEEL]))[0]
    assert not check_field_noop(Move("toxic", gen=9), battle, _mon([PokemonType.POISON], ability="corrosion"), _mon([PokemonType.STEEL]))[0]

    eff_text = _fmt_active_effects(_mon([PokemonType.WATER], effects={Effect.LEECH_SEED: 1, Effect.SUBSTITUTE: 1}))
    assert "Leech Seed" in eff_text and "Substitute" in eff_text

    msgs = [
        ["", "move", "p1a: Hydrapple", "Leech Seed", "p2a: Venusaur"],
        ["", "-immune", "p2a: Venusaur"],
        ["", "move", "p2a: Venusaur", "Sleep Powder", "p1a: Hydrapple"],
        ["", "-fail", "p1a: Hydrapple"],
        ["", "move", "p1a: Charizard", "Fire Blast", "p2a: Blastoise"],
        ["", "-miss", "p1a: Charizard", "p2a: Blastoise"],
        ["", "cant", "p1a: Charizard", "par"],
        ["", "-cant", "p2a: Blastoise", "flinch"],
    ]
    events, cursor = _extract_protocol_failure_events(msgs, 0)
    assert cursor == len(msgs)
    assert len(events) == 5
    assert "Leech Seed" in events[0] and "miễn nhiễm" in events[0]
    assert "Sleep Powder" in events[1] and "thất bại" in events[1]
    assert "Fire Blast" in events[2] and "đánh hụt" in events[2]
    assert "Charizard" in events[3] and "tê liệt" in events[3]
    assert "Blastoise" in events[4] and "flinch" in events[4]
    events2, cursor2 = _extract_protocol_failure_events(msgs, cursor)
    assert events2 == [] and cursor2 == cursor
    print("[OK] test_noop_move_masking_and_failure_logs")


def test_viewer_sync_and_stage_html() -> None:
    import urllib.request

    srv = LivePreviewServer(width=320, height=180, port=18920)
    srv.start()
    try:
        srv.update_battle_protocol({
            "battle_id": "battle-gen9randombattle-999",
            "player_side": "p1",
            "lines": ["|turn|1", "|win|AriaBot"],
        })
        assert srv.get_viewer_status()["last_seen_ts"] == 0.0

        with urllib.request.urlopen(f"http://127.0.0.1:{srv.port}/api/battle-protocol?battle_id=&since=0", timeout=2) as r:
            assert json.loads(r.read().decode("utf-8"))["battle_id"] == "battle-gen9randombattle-999"
        assert srv.get_viewer_status()["last_seen_ts"] == 0.0

        with urllib.request.urlopen(
            f"http://127.0.0.1:{srv.port}/api/battle-protocol?battle_id=battle-gen9randombattle-999&since=0&viewer_battle_id=battle-gen9randombattle-999&viewer_ended=1&viewer_busy=0",
            timeout=2,
        ) as r:
            assert r.status == 200
        vs = srv.get_viewer_status()
        assert vs["last_seen_ts"] > 0.0
        assert vs["battle_id"] == "battle-gen9randombattle-999"
        assert vs["ended"] is True and vs["busy"] is False
    finally:
        srv.stop()

    stage_html = (Path(__file__).resolve().parents[1] / "src" / "preview_ui" / "showdown_stage.html").read_text(encoding="utf-8")
    assert "waitedEnough" not in stage_html
    assert "getQueueBacklog" in stage_html
    assert "syncAnimationSpeed" in stage_html
    assert "updateAcceleration" in stage_html
    assert "20000" in stage_html
    assert "viewer_battle_id" in stage_html and "viewer_ended" in stage_html and "viewer_busy" in stage_html
    print("[OK] test_viewer_sync_and_stage_html")


def test_showdown_stale_battle_guards() -> None:
    assert _extract_updatesearch_games(
        '|updatesearch|{"searching":[],"games":{"battle-gen9randombattle-101":"[Gen 9] Random Battle"}}'
    ) == ["battle-gen9randombattle-101"]
    assert _extract_updatesearch_games('|updatesearch|{"searching":[],"games":null}') == []
    assert _extract_updatesearch_games("|updatesearch|not-json") == []

    stale_msgs = [
        [">battle-gen9randombattle-101"],
        ["", "init", "battle"],
        ["", "player", "p1", "AriaBot", "1", ""],
        ["", "player", "p2", "RivalBot13", "1", ""],
    ]
    assert _is_unexpected_opponent_init(stale_msgs, "RivalBot23") is True
    assert _is_unexpected_opponent_init(stale_msgs, "rivalbot13") is False

    fresh_msgs = [
        [">battle-gen9randombattle-102"],
        ["", "init", "battle"],
        ["", "player", "p1", "AriaBot", "1", ""],
        ["", "player", "p2", "RivalBot23", "1", ""],
    ]
    assert _is_unexpected_opponent_init(fresh_msgs, "rivalbot23") is False
    print("[OK] test_showdown_stale_battle_guards")


def test_agent_parser_reflection_kb_and_forced_switch() -> None:
    from types import SimpleNamespace
    from poke_env.battle.pokemon import Pokemon
    from poke_env.player.battle_order import SingleBattleOrder
    from src.showdown_game import ShowdownGame

    # Parser missing prefix / case / spaces
    legal = ["move:airslash", "move:thunderbolt+tera", "switch:Corviknight"]
    assert _match_legal_action("airslash", legal) == "move:airslash"
    assert _match_legal_action("Air Slash", legal) == "move:airslash"
    assert _match_legal_action("Thunderbolt+Tera", legal) == "move:thunderbolt+tera"
    assert _match_legal_action("corviknight", legal) == "switch:Corviknight"
    assert _match_legal_action("move:nonexistent", legal) is None

    # Forced switch in ShowdownGame.step() must clear voluntary switch tracking
    import threading
    sg = object.__new__(ShowdownGame)
    sg._cond = threading.Condition(threading.RLock())
    sg._stopped = True
    sg._finished_result = None
    sg._last_events = []
    sg._state_version = 0
    sg._last_chosen_action = "switch:charizard"
    mon_c = Pokemon(gen=9, species="corviknight")
    fut = SimpleNamespace(done=lambda: True)
    battle_fs = SimpleNamespace(force_switch=True)
    sg._pending = (battle_fs, {"switch:corviknight": SingleBattleOrder(mon_c)}, fut)
    import src.battle.game as sg_mod
    orig_call = sg_mod.POKE_LOOP.call_soon_threadsafe
    sg_mod.POKE_LOOP.call_soon_threadsafe = lambda *a, **k: None
    try:
        sg.step("switch:corviknight")
    finally:
        sg_mod.POKE_LOOP.call_soon_threadsafe = orig_call
    assert sg._last_chosen_action == ""
    print("[OK] test_agent_parser_reflection_kb_and_forced_switch")


def test_split_prompts_kv_cache_and_commentary() -> None:
    import json
    from src.persona import (
        ARIA_PERSONA,
        BATTLE_SYSTEM_PROMPT,
        COMMENTARY_SYSTEM_PROMPT,
        build_battle_system_prompt,
        build_commentary_system_prompt,
    )
    from src.agent import DEFAULT_SYSTEM_PROMPT, VALID_COMMENTARY_MOODS
    from src.llm import LLMResult

    # 1. Split system prompts have clean separation of concerns + DEFAULT_SYSTEM_PROMPT intact
    b_prompt = build_battle_system_prompt()
    c_prompt = build_commentary_system_prompt(ARIA_PERSONA)
    assert b_prompt == BATTLE_SYSTEM_PROMPT
    assert c_prompt == COMMENTARY_SYSTEM_PROMPT
    assert (
        "Tầng 1" in b_prompt
        and "# ACTIONS" in b_prompt
        and '"threat_analysis"' in b_prompt
        and '"candidate_comparison"' in b_prompt
        and '"updated_plan"' in b_prompt
    )
    assert "cả nhà" not in b_prompt and "Aria" not in b_prompt and "VALID MOODS" not in b_prompt
    assert "VALID MOODS" in c_prompt and '"subtitle_vi"' in c_prompt
    assert "VÍ DỤ CÂU THOẠI MẪU" not in c_prompt and "FEW-SHOT" not in c_prompt
    assert "LEGAL_ACTIONS" not in c_prompt and "SỔ TAY CHIẾN THUẬT" not in c_prompt
    assert "cả nhà" in DEFAULT_SYSTEM_PROMPT and "LEGAL_ACTIONS" in DEFAULT_SYSTEM_PROMPT

    # 2. KV-cache message ordering, clean prompt (no RAG), and retry prefix preservation
    class _SplitSpyLLM:
        model_id = "spy-qwen"

        def __init__(self) -> None:
            self.calls: list[list[dict]] = []
            self.fail_first_turn2 = False

        def chat(
            self, messages, *, json_mode=True, enable_thinking=False, max_tokens=256,
            tier="fast", output_schema=None
        ):
            self.calls.append(messages)
            sys_msg = messages[0]["content"]
            if "# ACTIONS" in messages[1]["content"]:
                if self.fail_first_turn2 and len(messages) == 2:
                    self.fail_first_turn2 = False
                    return LLMResult(text="not-json", model=self.model_id, used_thinking=False)
                payload = {
                    "action": "move:scald",
                    "reason": "Dùng Scald ép sát thương và cầu burn đối thủ.",
                    "team_plan": {
                        "win_con": ["slowbro"],
                        "pivot_support": ["corviknight"],
                        "sack": ["pikachu"],
                        "strategy": "Giữ Slowbro quét late game.",
                    },
                }
                return LLMResult(text=json.dumps(payload, ensure_ascii=False), model=self.model_id)
            assert sys_msg == COMMENTARY_SYSTEM_PROMPT
            return LLMResult(
                text=json.dumps(
                    {
                        "thought": "Locking in Scald for big pressure, chat!",
                        "subtitle_vi": "Pha này tung Scald áp lực quá đẹp luôn cả nhà ơi!",
                        "mood": "hype",
                    },
                    ensure_ascii=False,
                ),
                model=self.model_id,
            )

    spy = _SplitSpyLLM()
    agent = GameAgent(llm=spy)
    assert agent.system_prompt == BATTLE_SYSTEM_PROMPT
    assert agent.commentary_system_prompt == COMMENTARY_SYSTEM_PROMPT

    d1 = agent.decide("TA: Slowbro 100% | ĐỊCH: Heatran 100%", ["move:scald", "switch:corviknight"])
    assert d1.action == "move:scald"
    assert d1.reason == "Dùng Scald ép sát thương và cầu burn đối thủ."
    assert d1.thought == d1.reason

    spy.fail_first_turn2 = True
    d2 = agent.decide("TA: Slowbro 80% | ĐỊCH: Heatran 45%", ["move:scald", "switch:corviknight"])
    assert d2.retry_count == 1
    assert d2.action == "move:scald"

    # Attempt 0 and attempt 1 of turn 2 share exact same attempt-0 messages prefix
    turn2_att0 = spy.calls[1]
    turn2_att1 = spy.calls[2]
    assert len(turn2_att0) == 2
    assert len(turn2_att1) == 4
    assert turn2_att1[:2] == turn2_att0

    # Prompt layout is ordered and compact, with recent events after tactical context.
    u2 = turn2_att0[1]["content"]
    assert "KINH NGHIỆM ĐÃ HỌC:" not in u2
    assert (
        u2.index("# STATE")
        < u2.index("# ACTIVE MATCHUP")
        < u2.index("# ACTIONS")
        < u2.index("# RECENT LOG")
    )

    # 3. MockLLMClient handles both Stream 1 (reason) and Stream 2 (commentate)
    mock_llm = MockLLMClient()
    mock_agent = GameAgent(llm=mock_llm)
    md = mock_agent.decide("Obs mock", ["move:tackle"])
    assert md.action == "move:tackle" and len(md.reason) >= 5
    mc = mock_agent.commentate(action=md.action, reason=md.reason, turn_events="Tackle hit!", battle_snapshot="HP 100%")
    assert len(mc.thought) >= 5 and mc.mood in VALID_COMMENTARY_MOODS and not mc.used_fallback

    # 4. commentate() append-only block caching & compaction at >=10 turns + start_episode reset
    spy.calls.clear()
    for i in range(11):
        res = agent.commentate(action="move:scald", reason="Ép máu", turn_events=f"Turn {i+1}", battle_snapshot="Slowbro 80%")
        assert res.mood == "hype" and not res.used_fallback
        assert "Scald" in res.subtitle_vi
    # Call #1 (index 0) has 2 msgs, Call #2 (index 1) extends Call #1 prefix, Call #11 (index 10) compacts to last 2 -> 6 msgs
    assert len(spy.calls[0]) == 2
    assert len(spy.calls[1]) == 4
    assert spy.calls[1][:-1] == spy.calls[0] + [{"role": "assistant", "content": spy.calls[1][-2]["content"]}]
    assert len(spy.calls[10]) == 6  # 1 system + 2 kept turns * 2 + 1 new user
    agent.start_episode("new-ep")
    assert len(agent._commentary_turns) == 0

    # 5. commentate() never raises even on LLM exception/garbage output
    class _BrokenLLM:
        model_id = "broken"

        def chat(self, *args, **kwargs):
            raise RuntimeError("timeout")

    broken_agent = GameAgent(llm=_BrokenLLM())
    fb_c = broken_agent.commentate(action="move:scald", reason="Test")
    assert fb_c.used_fallback and len(fb_c.thought) >= 5 and fb_c.mood in VALID_COMMENTARY_MOODS
    print("[OK] test_split_prompts_kv_cache_and_commentary")


def test_web_capture_and_async_commentary_safety() -> None:
    import os
    import threading
    from src.config import StreamConfig
    from src.preview import LivePreviewServer
    from src.web_capture import BrowserPreviewCapture, find_chromium_browser

    cfg = StreamConfig()
    assert isinstance(cfg.capture_web_preview, bool)
    if "CAPTURE_WEB_PREVIEW" not in os.environ:
        assert cfg.capture_web_preview is True
    if "THINK_INTERVAL_SEC" not in os.environ:
        assert cfg.think_interval_sec == 0.4

    # Thread safety of GameAgent.commentate() under concurrent calls + episode reset
    agent = GameAgent(llm=MockLLMClient())
    agent.start_episode("concurrent-ep")
    errors: list[Exception] = []

    def _worker() -> None:
        try:
            for i in range(6):
                res = agent.commentate(
                    action="move:thunderbolt",
                    reason="Ép máu nhanh",
                    turn_events=f"Turn {i}",
                    battle_snapshot="Pikachu 90%",
                )
                assert len(res.thought) >= 5
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)
    assert not errors, f"Concurrent commentate failed: {errors}"
    agent.start_episode("clean-ep")
    assert len(agent._commentary_turns) == 0

    browser_exe = find_chromium_browser()
    if browser_exe:
        preview = LivePreviewServer(1280, 720, port=18925)
        preview.start()
        cap = BrowserPreviewCapture("http://127.0.0.1:18925/", width=1280, height=720, browser_path=browser_exe)
        profile_dir = ""
        try:
            started = cap.start(timeout_sec=15.0)
            profile_dir = cap._profile_dir or ""
            assert started, "BrowserPreviewCapture failed to capture initial CDP frame"
            rgb = cap.get_latest_rgb()
            assert rgb is not None and len(rgb) == 1280 * 720 * 3
            assert cap.frame_count >= 1
        finally:
            cap.stop()
            preview.stop()
        if profile_dir:
            assert not os.path.exists(profile_dir)
    print("[OK] test_web_capture_and_async_commentary_safety")


def test_subtitle_exporter_srt() -> None:
    from src.subtitles import SubtitleExporter, format_srt_time

    assert format_srt_time(0.0) == "00:00:00,000"
    assert format_srt_time(65.25) == "00:01:05,250"

    with tempfile.TemporaryDirectory() as tmpdir:
        srt_path = os.path.join(tmpdir, "sub.vi.srt")
        exp = SubtitleExporter(srt_path, start_monotonic=100.0)
        exp.add_cue("Lên sóng rồi đây cả nhà ơi!", at_sec=0.5, duration_sec=4.0)
        exp.add_cue("Chốt hạ đòn khắc hệ cực cháy!", at_sec=2.0, duration_sec=3.0)
        exp.close()
        raw = Path(srt_path).read_text(encoding="utf-8")
        assert "1\n00:00:00,500 --> 00:00:01,950\nLên sóng rồi đây cả nhà ơi!" in raw
        assert "2\n00:00:02,000 --> 00:00:05,000\nChốt hạ đòn khắc hệ cực cháy!" in raw
    print("[OK] test_subtitle_exporter_srt")


if __name__ == "__main__":
    test_knowledge_base()
    test_parse_json_loose()
    test_agent_and_dummy_battle_loop()
    test_agent_fallback_on_garbage()
    test_llm_decides_over_tactical_recommendation()
    test_renderer_output_size()
    test_aria_persona_and_7_moods()
    test_stream_naming_and_layout_polish()
    test_concurrent_trace_and_kb_safety()
    test_noop_move_masking_and_failure_logs()
    test_viewer_sync_and_stage_html()
    test_showdown_stale_battle_guards()
    test_agent_parser_reflection_kb_and_forced_switch()
    test_split_prompts_kv_cache_and_commentary()
    test_web_capture_and_async_commentary_safety()
    test_subtitle_exporter_srt()
    print("ALL CORE TESTS PASSED!")
