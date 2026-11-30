"""End-to-end Windows integration test covering System 1/2, Smart Delta, Tabu Mask, Novelty, and PyBoy."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import shutil
import tempfile
import threading
import time
import requests
from PIL import Image, ImageDraw

from src.agent import (
    AgentDecision,
    AgentMemory,
    BaseGameAgent,
    MockAIAgent,
    VLLMOpenAIGameAgent,
    _parse_decision_json,
    _sanitize_actions,
    append_session_turn,
    build_chat_messages,
    build_system_prompt,
    choose_model_route,
    format_memory_prompt,
)
from src.emulator import create_emulator
from src.game_adapter import GameStateSnapshot, create_game_adapter
from src.knowledge import SelfLearningKnowledgeBase
from src.main import run
from src.navigator import SpatialNavigator
from src.vision import (
    analyze_open_directions,
    analyze_visual_delta,
    classify_visual_delta,
    compute_state_hash,
    detect_dialog_box_heuristic,
    hamming_distance,
    prepare_ai_vision_frame,
)

# Official Nintendo GameBoy boot logo bytes (required by PyBoy header check)
_NINTENDO_LOGO = bytes([
    0xCE, 0xED, 0x66, 0x66, 0xCC, 0x0D, 0x00, 0x0B, 0x03, 0x73, 0x00, 0x83, 0x00, 0x0C, 0x00, 0x0D,
    0x00, 0x08, 0x11, 0x1F, 0x88, 0x89, 0x00, 0x0E, 0xDC, 0xCC, 0x6E, 0xE6, 0xDD, 0xDD, 0xD9, 0x99,
    0xBB, 0xBB, 0x67, 0x63, 0x6E, 0x0E, 0xEC, 0xCC, 0xDD, 0xDC, 0x99, 0x9F, 0xBB, 0xB9, 0x33, 0x3E,
])


def build_minimal_gb_rom(path: str) -> None:
    """Create a valid 32KB GameBoy ROM that loops cleanly."""
    rom = bytearray(32768)
    rom[0x0100:0x0104] = bytes([0x00, 0x18, 0xFE, 0x00])
    rom[0x0104:0x0134] = _NINTENDO_LOGO
    rom[0x0134:0x013B] = b"AILIVE\x00"
    chk = 0
    for i in range(0x0134, 0x014D):
        chk = (chk - rom[i] - 1) & 0xFF
    rom[0x014D] = chk
    with open(path, "wb") as f:
        f.write(rom)


def _make_dialog_frame() -> Image.Image:
    """Create a synthetic 160x144 GB frame with a classic bottom white dialog box."""
    img = Image.new("RGB", (160, 144), (50, 90, 50))
    draw = ImageDraw.Draw(img)
    # Dark border line at ~68% height
    draw.rectangle([4, 98, 155, 141], fill=(245, 245, 245), outline=(15, 15, 15), width=2)
    # Simulated dark text lines inside box
    draw.rectangle([14, 110, 130, 116], fill=(20, 20, 20))
    draw.rectangle([14, 124, 110, 130], fill=(20, 20, 20))
    return img


def start_mock_colab_server() -> tuple[HTTPServer, int]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            if self.path != "/decide":
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            assert "image_b64" in body and len(body["image_b64"]) > 100
            assert body.get("needs_frame_prep") is True
            for key in (
                "grand_goal",
                "episodes",
                "retrieved_knowledge",
                "last_outcome",
                "last_diff_pct",
                "screen_type",
                "session_id",
                "session_turns",
                "session_summary",
                "rpg_context",
                "open_directions",
                "void_directions",
                "state_hash",
                "visit_count",
                "changed_cells",
                "blocked_actions",
                "untried_buttons",
            ):
                assert key in body, f"Missing payload key: {key}"

            resp = {
                "screen_type": "overworld",
                "tool": "press_buttons",
                "tool_arg": "",
                "thought": "Test thành công trên Windows! Đang kết nối giả lập với Colab AI Server.",
                "location": "Phòng khởi đầu",
                "current_subgoal": "Đi xuống cầu thang tìm Pokémon khởi đầu",
                "completed_milestone": "Khởi động game thành công",
                "lesson": "Bấm A để bỏ qua hộp thoại intro",
                "actions": ["UP*2", "A", "RIGHT"],
                "model_tier": "fast",
                "used_thinking": False,
            }
            data = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args) -> None:
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def test_context_budget() -> None:
    """Verify prompt size remains strictly bounded even with large accumulated memory."""
    mem = AgentMemory(
        grand_goal="Phá đảo Pokémon Emerald nhanh nhất có thể",
        location="Hang đá siêu dài với tên rất chi tiết và nhiều ký tự thừa ở vùng Hoenn",
        current_subgoal="Tìm đường ra khỏi hang động và đánh bại tất cả huấn luyện viên trên đường đi",
        completed_milestones=[f"Hoàn thành cột mốc quan trọng thứ {i} với mô tả rất dài" for i in range(20)],
        retrieved_knowledge=[f"[Khu vực {i}] Kiến thức tự học cực kỳ dài dòng để kiểm tra giới hạn token #{i}" for i in range(10)],
        episodes=[
            {
                "step": i,
                "location": f"Khu vực {i}",
                "actions": ["UP", "DOWN", "LEFT", "RIGHT", "A"],
                "thought": "Đây là một suy nghĩ rất dài nhằm thử nghiệm bộ cắt ngữ cảnh của agent",
                "outcome": "moved",
            }
            for i in range(15)
        ],
        last_visit_count=6,
        last_changed_cells=["B2", "C2"],
        blocked_actions_here=["LEFT", "UP", "A"],
        untried_buttons_here=["START", "B", "DOWN"],
        step_count=99,
        stuck_count=3,
    )
    sys_prompt = build_system_prompt(mem.grand_goal)
    user_prompt = format_memory_prompt(mem, is_stuck=True)
    assert mem.grand_goal in sys_prompt
    assert mem.grand_goal not in user_prompt
    assert "ĐÃ THỬ VÔ ÍCH" in user_prompt and "Nút CHƯA THỬ" in user_prompt
    assert len(user_prompt) < 1600, f"User prompt too large: {len(user_prompt)} chars"
    print(f"CONTEXT BUDGET PASS: user_prompt={len(user_prompt)} chars, sys_prompt={len(sys_prompt)} chars")


def test_vision_delta_and_grid() -> None:
    """Verify dHash, smart visual delta with noise subtraction, dialog heuristic, and 3x3 grid."""
    img1 = Image.new("RGB", (160, 144), (20, 40, 60))
    img2 = img1.copy()
    assert classify_visual_delta(None, img1)[0] == "initial"
    assert classify_visual_delta(img1, img2)[0] == "blocked"

    # dHash & Hamming
    h1 = compute_state_hash(img1)
    assert len(h1) == 16 and hamming_distance(h1, h1) == 0

    # Micro change (~1.0% pixel area, like naming cursor / letter typed)
    img_micro = img1.copy()
    for x in range(10, 26):
        for y in range(100, 114):
            img_micro.putpixel((x, y), (240, 240, 240))
    micro_delta = analyze_visual_delta(img1, img_micro, idle_noise=0.0)
    assert micro_delta.outcome == "micro_change", micro_delta
    assert "A3" in micro_delta.changed_cells, micro_delta.changed_cells

    # Idle noise subtraction turns background animation noise into blocked
    noisy_blocked = analyze_visual_delta(img1, img_micro, idle_noise=0.014)
    assert noisy_blocked.outcome == "blocked", noisy_blocked

    # Modify > 5% -> moved
    for x in range(10, 45):
        for y in range(10, 45):
            img2.putpixel((x, y), (240, 240, 240))
    outcome, ratio = classify_visual_delta(img1, img2)
    assert outcome == "moved", (outcome, ratio)
    assert analyze_visual_delta(img1, img2).outcome == "moved"

    # Modify > 50% -> scene_change
    img3 = Image.new("RGB", (160, 144), (230, 230, 230))
    outcome3, ratio3 = classify_visual_delta(img1, img3)
    assert outcome3 == "scene_change", (outcome3, ratio3)
    assert analyze_visual_delta(img1, img3).outcome == "scene_change"

    # Dialog heuristic
    assert detect_dialog_box_heuristic(_make_dialog_frame()) is True
    assert detect_dialog_box_heuristic(img1) is False

    gridded = prepare_ai_vision_frame(img1, draw_grid=True)
    assert gridded.size == (320, 288)
    print(f"VISION DELTA & GRID PASS: micro={micro_delta.raw_ratio:.3f}, cells={micro_delta.changed_cells}, grid={gridded.size}")


def test_macro_actions_and_parsing() -> None:
    """Verify macro expansion and action-first compact JSON parsing."""
    expanded = _sanitize_actions(["RIGHT*4", "A*3", "UPx2", "INVALID", "B"])
    assert expanded == ["RIGHT"] * 4 + ["A"] * 3 + ["UP"] * 2 + ["B"], expanded

    raw = '{"screen_type":"naming","actions":["START","A"],"location":"Đặt tên","subgoal":"Xác nhận tên","milestone":"","lesson":"Bấm START để xong","thought":"Xong tên rồi đi thôi!"}'
    dec = _parse_decision_json(raw, "Fallback", "Subgoal")
    assert dec.screen_type == "naming"
    assert dec.actions == ["START", "A"]
    assert dec.current_subgoal == "Xác nhận tên"

    # Truncated JSON recovery (cut off mid-thought before closing brace)
    trunc = '{"screen_type":"overworld","tool":"explore_map","tool_arg":"","actions":["LEFT*2","DOWN"],"location":"New Bark","subgoal":"Tìm Lab","thought":"Đi tìm tiến sĩ'
    dec_rec = _parse_decision_json(trunc, "Fallback", "Subgoal")
    assert dec_rec.screen_type == "overworld"
    assert dec_rec.tool == "explore_map"
    assert dec_rec.actions == ["LEFT", "LEFT", "DOWN"], dec_rec.actions
    print(f"MACRO & PARSING PASS: expanded={expanded}, recovered={dec_rec.actions}")


def test_anti_stuck_and_dedup() -> None:
    """Verify Tabu Mask, Systematic Explorer, Policy Cache, Novelty, self-loop rejection, and contradiction penalty."""
    tmp_db_dir = tempfile.mkdtemp(prefix="ai_live_dedup_")
    try:
        kb = SelfLearningKnowledgeBase(os.path.join(tmp_db_dir, "kb.db"))
        try:
            assert kb.add("Màn hình tiêu đề", "Phải đọc tiếp các thông báo quan trọng.", 1) is True
            assert kb.add("Màn hình tiêu đề", "Nhớ đọc tiếp các thông báo quan trọng!", 2) is False
            assert kb.record_rule("Phòng ngủ", "Tìm đường", ["RIGHT", "UP"], "scene_change", "Đi sang phải rồi lên cầu thang", 3) is True
            assert kb.record_transition("Phòng ngủ", "Tầng 1", ["RIGHT", "UP"], 3) is True
            # Reject self-loop transition
            assert kb.record_transition("Phòng ngủ", "phòng ngủ", ["A"], 4) is False

            # Contradiction penalty removes wrong blocked rule when action actually works
            assert kb.record_rule("Bảng chữ", "Đặt tên", ["A"], "blocked", "Bấm A bị chặn, không đổi hình", 5) is True
            kb.penalize_contradicting_rules("Bảng chữ", ["A"], "micro_change")
            kb.penalize_contradicting_rules("Bảng chữ", ["A"], "micro_change")

            # Novelty visit count
            v1, novel1 = kb.record_visit("00ff00ff00ff00ff", "Phòng ngủ", 6)
            v2, novel2 = kb.record_visit("00ff00ff00ff00ff", "Phòng ngủ", 7)
            assert (v1, novel1) == (1, True) and (v2, novel2) == (2, False)

            # State-action Tabu & Policy Cache
            kb.record_state_action("1111222233334444", ["A"], "blocked", "naming", 8)
            kb.record_state_action("1111222233334444", ["START", "A"], "scene_change", "naming", 9)
            kb.record_state_action("1111222233334444", ["START", "A"], "scene_change", "naming", 10)
            summary = kb.get_state_action_summary("1111222233334444")
            assert "A" in summary["blocked_actions"], summary
            assert "B" in summary["untried_buttons"], summary
            assert kb.get_cached_policy("1111222233334444", "naming") == ["START", "A"]

            # Policy invalidation on failure
            kb.record_state_action("1111222233334444", ["START", "A"], "blocked", "naming", 11)
            assert kb.get_cached_policy("1111222233334444", "naming") is None

            assert kb.record_reflection("Bảng chữ", "Bấm START rồi A để thoát màn hình đặt tên", 12) is True
            hits = kb.retrieve("Phòng ngủ", "Tìm đường", limit=4)
            assert any("Lối ra [Phòng ngủ] --(RIGHT,UP)--> [Tầng 1]" in h for h in hits), hits
            assert any("CẢNH MỚI" in h for h in hits), hits
        finally:
            kb.close()

        # Overworld stuck override uses directional exploration
        agent = BaseGameAgent(anti_stuck_threshold=2)
        agent.memory.episodes.append({"step": 1, "location": "Phòng", "actions": ["A"], "thought": "t", "outcome": "stuck"})
        stuck_dec = AgentDecision(
            thought="Đọc tiếp thông báo",
            location="Phòng",
            current_subgoal="Đọc tiếp",
            actions=["A"],
            lesson="Lặp lại",
            is_stuck=True,
        )
        fixed = agent._apply_anti_stuck_override(stuck_dec)
        assert any(b in {"UP", "DOWN", "LEFT", "RIGHT"} for b in fixed.actions), fixed.actions
        assert fixed.lesson == ""

        # Naming screen stuck override systematically tries START / B
        agent.memory.untried_buttons_here = ["UP", "DOWN", "B", "START"]
        naming_dec = AgentDecision(
            thought="Gõ tên",
            location="Đặt tên",
            current_subgoal="Xong tên",
            actions=["A"],
            screen_type="naming",
            is_stuck=True,
        )
        fixed_naming = agent._apply_anti_stuck_override(naming_dec)
        assert fixed_naming.actions == ["START", "A"], fixed_naming.actions

        print(f"ANTI-STUCK, TABU & NOVELTY PASS: overworld={fixed.actions}, naming={fixed_naming.actions}")
    finally:
        shutil.rmtree(tmp_db_dir, ignore_errors=True)


def test_system1_fast_reflex() -> None:
    """Verify System 1 dialog fast-forward, policy cache hit, and pending observation reuse."""
    tmp_db_dir = tempfile.mkdtemp(prefix="ai_live_sys1_")
    try:
        kb = SelfLearningKnowledgeBase(os.path.join(tmp_db_dir, "kb.db"))
        try:
            agent = MockAIAgent(anti_stuck_threshold=2, knowledge_base=kb)
            frame_a = _make_dialog_frame()
            frame_b = _make_dialog_frame()
            # Simulate new dialog text appearing inside the white dialog box
            ImageDraw.Draw(frame_b).rectangle([14, 110, 135, 132], fill=(245, 245, 245))
            ImageDraw.Draw(frame_b).rectangle([14, 112, 120, 115], fill=(20, 20, 20))
            ImageDraw.Draw(frame_b).rectangle([14, 125, 95, 128], fill=(20, 20, 20))

            # Initial turn: System 1 declines, System 2 (MockAIAgent) reuses _pending_observation
            assert agent.try_fast_reflex(frame_a) is None
            assert agent._pending_observation is not None
            dec1 = agent.decide(frame_a)
            assert agent._pending_observation is None
            assert dec1.is_fast_reflex is False
            assert agent.memory.step_count == 1

            # Suppose VLM classified screen as dialog -> System 1 auto-advances on frame_b!
            agent.memory.screen_type = "dialog"
            fast_dec = agent.try_fast_reflex(frame_b)
            assert fast_dec is not None and fast_dec.is_fast_reflex is True
            assert fast_dec.actions == ["A", "A"]
            assert agent.memory.step_count == 2
            print("SYSTEM 1 FAST REFLEX PASS: dialog fast-forward & observation reuse verified")
        finally:
            kb.close()
    finally:
        shutil.rmtree(tmp_db_dir, ignore_errors=True)


def test_dual_model_routing_and_session() -> None:
    """Verify Qwen3-VL-4B / Qwen3.5 routing, <think> parsing, rolling session compaction, and dual vLLM servers."""
    mem = AgentMemory()
    assert choose_model_route(mem, is_stuck=False) == ("fast", False)
    mem.screen_type = "battle"
    assert choose_model_route(mem, is_stuck=False) == ("smart", False)
    assert choose_model_route(mem, is_stuck=True) == ("smart", True)
    mem.screen_type = "overworld"
    mem.last_visit_count = 5
    assert choose_model_route(mem, is_stuck=False) == ("smart", True)

    # Verify <think> stripping
    raw_think = '<think>\nPhải bấm START để qua màn hình này.\n</think>\n{"screen_type":"naming","actions":["START","A"],"location":"Đặt tên","subgoal":"Xong tên","thought":"Xong rồi!"}'
    dec_think = _parse_decision_json(raw_think, "Fallback", "Subgoal")
    assert dec_think.screen_type == "naming" and dec_think.actions == ["START", "A"]

    # Verify rolling session: reflex merging + anchored compaction after >10 turns
    sess_mem = AgentMemory()
    append_session_turn(sess_mem, "Dialog 1", '{"actions":["A"]}', tag="reflex")
    append_session_turn(sess_mem, "Dialog 2", '{"actions":["A"]}', tag="reflex")
    assert len(sess_mem.session_turns) == 1 and sess_mem.session_turns[0]["count"] == "2"

    for i in range(10):
        append_session_turn(
            sess_mem,
            f"Step {i}",
            json.dumps({"location": f"Map{i}", "actions": ["RIGHT"]}),
            tag="llm",
        )
    assert len(sess_mem.session_turns) == 4, len(sess_mem.session_turns)
    assert sess_mem.session_summary != ""

    msgs = build_chat_messages(
        sess_mem,
        user_text="Current turn",
        image_item={"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}},
        system_as_list=False,
    )
    # system + anchor(user+assistant) + 4*2 session turns + 1 current turn = 12 messages
    assert len(msgs) == 12, len(msgs)
    image_count = sum(
        1
        for m in msgs
        if isinstance(m.get("content"), list)
        and any(part.get("type") in ("image", "image_url") for part in m["content"])
    )
    assert image_count == 1, image_count

    # Spin up 2 mock OpenAI servers (Fast & Smart) to verify VLLMOpenAIGameAgent routing
    fast_calls: list[dict] = []
    smart_calls: list[dict] = []

    def _start_openai_mock(records: list[dict], response_text: str) -> tuple[HTTPServer, int]:
        class H(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                records.append(body)
                payload = json.dumps(
                    {
                        "choices": [{"message": {"content": response_text}}],
                        "usage": {"prompt_tokens": 120, "completion_tokens": 35},
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format: str, *args) -> None:
                pass

        s = HTTPServer(("127.0.0.1", 0), H)
        p = s.server_address[1]
        threading.Thread(target=s.serve_forever, daemon=True).start()
        return s, p

    s_fast, p_fast = _start_openai_mock(
        fast_calls,
        '{"screen_type":"overworld","actions":["RIGHT*2"],"location":"Thị trấn","subgoal":"Đi tới cỏ","thought":"Đi lẹ nè!"}',
    )
    s_smart, p_smart = _start_openai_mock(
        smart_calls,
        '<think>Chọn chiêu mạnh nhất.</think>{"screen_type":"battle","actions":["A"],"location":"Trận đấu","subgoal":"Đánh địch","thought":"Tung chiêu luôn!"}',
    )
    try:
        agent = VLLMOpenAIGameAgent(
            vllm_base_url=f"http://127.0.0.1:{p_fast}/v1",
            model_id="Qwen/Qwen3-VL-4B-Instruct-FP8",
            smart_vllm_base_url=f"http://127.0.0.1:{p_smart}/v1",
            smart_model_id="Qwen/Qwen3.5-4B",
        )
        frame = Image.new("RGB", (160, 144), (30, 60, 90))

        # Turn 1: normal -> Fast model (Qwen3-VL-4B)
        d1 = agent.decide(frame)
        assert d1.model_tier == "fast" and d1.used_thinking is False
        assert len(fast_calls) == 1 and fast_calls[0]["max_tokens"] == 180
        assert fast_calls[0]["response_format"] == {"type": "json_object"}

        # Turn 2: entering battle (new frame, not stuck) -> Smart model (Qwen3.5-4B, thinking=False)
        frame_battle = Image.new("RGB", (160, 144), (210, 210, 210))
        agent.memory.screen_type = "battle"
        d2 = agent.decide(frame_battle)
        assert d2.model_tier == "smart" and d2.used_thinking is False
        assert len(smart_calls) == 1
        assert smart_calls[0]["chat_template_kwargs"] == {"enable_thinking": False}
        assert smart_calls[0]["max_tokens"] == 180

        # Turn 3: stuck -> Smart model (Qwen3.5-4B, thinking=True, max_tokens=700)
        agent.memory.stuck_count = 3
        d3 = agent.decide(frame_battle)
        assert d3.model_tier == "smart" and d3.used_thinking is True
        assert len(smart_calls) == 2
        assert smart_calls[1]["chat_template_kwargs"] == {"enable_thinking": True}
        assert smart_calls[1]["max_tokens"] == 700
        assert len(agent.memory.session_turns) == 3

        print(
            f"DUAL-MODEL & SESSION PASS: fast_calls={len(fast_calls)}, smart_calls={len(smart_calls)}, "
            f"session_turns={len(agent.memory.session_turns)}, summary_len={len(sess_mem.session_summary)}"
        )
    finally:
        s_fast.shutdown()
        s_fast.server_close()
        s_smart.shutdown()
        s_smart.server_close()


def test_spatial_navigator_and_ram_adapter() -> None:
    """Verify 2D occupancy map, A* routing, BFS frontier exploration, minimap, and PokemonGoldAdapter."""
    tmp_dir = tempfile.mkdtemp(prefix="ai_live_nav_")
    try:
        wmap_path = os.path.join(tmp_dir, "world_map.json")
        nav = SpatialNavigator(wmap_path)
        s0 = GameStateSnapshot(has_ram=True, ram_ready=True, game_name="Test", map_id="24:6", map_name="House 1F", x=9, y=1)
        nav.observe_position(s0)

        # Simulate hitting walls UP and RIGHT at (9,1)
        assert nav.update_from_step(s0, s0, "UP") == "wall"
        assert nav.update_from_step(s0, s0, "RIGHT") == "wall"

        # Simulate walking DOWN to (9,2) and LEFT to (8,2)
        s1 = GameStateSnapshot(has_ram=True, ram_ready=True, game_name="Test", map_id="24:6", map_name="House 1F", x=9, y=2)
        s2 = GameStateSnapshot(has_ram=True, ram_ready=True, game_name="Test", map_id="24:6", map_name="House 1F", x=8, y=2)
        assert nav.update_from_step(s0, s1, "DOWN") == "moved"
        assert nav.update_from_step(s1, s2, "LEFT") == "moved"

        # A* from (9,1) to (8,2) must go DOWN -> LEFT around walls
        path = nav.plan_astar("24:6", (9, 1), (8, 2))
        assert path == ["DOWN", "LEFT"], path

        # Frontier exploration from (8,2) yields an unexplored neighbor (not wall, not visited)
        exp = nav.plan_explore_frontier("24:6", (8, 2))
        assert len(exp) >= 1 and exp[0] in ("DOWN", "LEFT", "UP"), exp

        # Record warp at (5,7) -> New Bark Town and verify goto_exit reaches it
        s_door = GameStateSnapshot(has_ram=True, ram_ready=True, game_name="Test", map_id="24:6", map_name="House 1F", x=7, y=2)
        nav.update_from_step(s2, s_door, "LEFT")
        s_town = GameStateSnapshot(has_ram=True, ram_ready=True, game_name="Test", map_id="24:4", map_name="New Bark Town", x=13, y=5)
        assert nav.update_from_step(s_door, s_town, "DOWN") == "warp"

        exit_path = nav.plan_goto_exit("24:6", (9, 1), target_hint="New Bark")
        assert exit_path and exit_path[-1] == "DOWN", exit_path

        minimap = nav.render_ascii_minimap("24:6", 9, 1, radius=3)
        assert "@" in minimap and "#" in minimap and "." in minimap

        nav.save()
        nav2 = SpatialNavigator(wmap_path)
        assert "24:6" in nav2.maps and (9, 0) in nav2.maps["24:6"].walls

        # Verify real PokemonGoldAdapter + analyze_open_directions + dialog heuristic on live state
        if os.path.exists("roms/pokemon.gbc") and os.path.exists("saves/latest.state"):
            emu = create_emulator("roms/pokemon.gbc")
            try:
                emu.load_state("saves/latest.state")
                emu.tick(1)
                ad = create_game_adapter("roms/pokemon.gbc", emu)
                st = ad.read_state(emu)
                assert st.ram_ready is True and bool(st.map_id)
                live_img = emu.get_frame()
                spatial = analyze_open_directions(live_img)
                assert len(spatial["open"]) >= 1, spatial
                assert detect_dialog_box_heuristic(live_img) is False
            finally:
                emu.close()

        print(f"SPATIAL NAVIGATOR & RAM ADAPTER PASS: astar={path}, exit={exit_path}")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def test_tools_and_oscillation_breaker() -> None:
    """Verify tool parsing, ping-pong oscillation detection, session dedup, and clean RAG guard."""
    raw = '{"screen_type":"overworld","tool":"explore_map","tool_arg":"","actions":["DOWN*3"],"location":"Nhà chính","subgoal":"Ra ngoài","thought":"Khám phá map nào!"}'
    parsed = _parse_decision_json(raw, "Loc", "Sub")
    assert parsed.tool == "explore_map" and parsed.actions == ["DOWN", "DOWN", "DOWN"]

    # Corner room: void on top & right, bright walkable floor on bottom & left
    corner = Image.new("RGB", (160, 144), (95, 95, 95))
    draw = ImageDraw.Draw(corner)
    draw.rectangle([0, 60, 100, 143], fill=(235, 225, 200))
    spatial = analyze_open_directions(corner)
    assert "DOWN" in spatial["open"] and "LEFT" in spatial["open"], spatial
    assert "UP" in spatial["void"] and "RIGHT" in spatial["void"], spatial

    tmp_dir = tempfile.mkdtemp(prefix="ai_live_osc_")
    try:
        kb = SelfLearningKnowledgeBase(os.path.join(tmp_dir, "kb.db"))
        try:
            agent = BaseGameAgent(anti_stuck_threshold=2, knowledge_base=kb)
            frame_a = corner.copy()
            frame_b = corner.copy()
            # Different visual patch (~12% change) simulating ping-pong between stairs A <-> B
            ImageDraw.Draw(frame_b).rectangle([10, 65, 90, 100], fill=(120, 170, 210))

            for idx in range(5):
                cur_frame = frame_a if idx % 2 == 0 else frame_b
                is_stuck, outcome, _ = agent.observe_frame(cur_frame)
                dec = AgentDecision(
                    thought="Lên xuống cầu thang",
                    location="Nhà chính",
                    current_subgoal="Đi ra",
                    actions=["RIGHT", "RIGHT", "UP"],
                    screen_type="overworld",
                    tool="press_buttons",
                    is_stuck=is_stuck,
                )
                dec = agent._apply_anti_stuck_override(dec)
                agent.record_decision(dec, observed_outcome=outcome)

            # Oscillation must have triggered stuck/blocked and forced explore_map + open direction!
            assert agent.memory.stuck_count >= 1 or "RIGHT,RIGHT,UP" in agent.memory.blocked_actions_here
            assert dec.tool == "explore_map"
            assert dec.actions[0] in ("DOWN", "LEFT"), dec.actions
            # Repeated LLM turns should have collapsed instead of filling session_turns
            assert len(agent.memory.session_turns) <= 3, len(agent.memory.session_turns)
            # Same-location scene_change rules must NOT be recorded
            assert kb.count() == 0 or all("chuyển sang [Nhà chính]" not in r for r in kb.retrieve("Nhà chính", "Đi ra", limit=6))

            print(f"TOOLS & OSCILLATION BREAKER PASS: forced_tool={dec.tool}, actions={dec.actions}, turns={len(agent.memory.session_turns)}")
        finally:
            kb.close()
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main() -> None:
    test_context_budget()
    test_vision_delta_and_grid()
    test_macro_actions_and_parsing()
    test_anti_stuck_and_dedup()
    test_system1_fast_reflex()
    test_dual_model_routing_and_session()
    test_spatial_navigator_and_ram_adapter()
    test_tools_and_oscillation_breaker()
    tmp_dir = tempfile.mkdtemp(prefix="ai_live_test_")
    srv, port = start_mock_colab_server()
    try:
        rom_path = os.path.join(tmp_dir, "test.gb")
        build_minimal_gb_rom(rom_path)
        mp4_path = os.path.join(tmp_dir, "preview.mp4")
        state_path = os.path.join(tmp_dir, "latest.state")
        mem_path = os.path.join(tmp_dir, "memory.json")
        kb_path = os.path.join(tmp_dir, "knowledge.db")
        wmap_path = os.path.join(tmp_dir, "world_map.json")

        os.environ["GAME_ROM_PATH"] = rom_path
        os.environ["DRY_RUN_OUTPUT"] = mp4_path
        os.environ["SAVE_STATE_PATH"] = state_path
        os.environ["AI_MEMORY_PATH"] = mem_path
        os.environ["AI_KNOWLEDGE_DB_PATH"] = kb_path
        os.environ["WORLD_MAP_PATH"] = wmap_path
        os.environ["STREAM_MODE"] = "preview"
        os.environ["USE_MOCK_AI"] = "0"
        os.environ["COLAB_API_URL"] = f"http://127.0.0.1:{port}"
        os.environ["ENABLE_PREVIEW"] = "1"
        os.environ["PREVIEW_PORT"] = "18080"

        preview_bytes = bytearray()

        def grab_preview_frame() -> None:
            for _ in range(25):
                try:
                    with requests.get("http://127.0.0.1:18080/stream.mjpg", stream=True, timeout=2) as r:
                        for chunk in r.iter_content(chunk_size=4096):
                            preview_bytes.extend(chunk)
                            if b"\xff\xd8" in preview_bytes and b"\xff\xd9" in preview_bytes:
                                return
                except Exception:
                    time.sleep(0.15)

        grabber = threading.Thread(target=grab_preview_frame, daemon=True)
        grabber.start()

        run(max_seconds=3)
        grabber.join(timeout=2)

        assert not os.path.exists(mp4_path), "MP4 should not be created in preview mode!"
        assert b"\xff\xd8" in preview_bytes and b"\xff\xd9" in preview_bytes, "Did not receive JPEG frame from live preview!"
        assert os.path.exists(state_path), "latest.state was not created!"
        assert os.path.exists(mem_path), "memory.json was not created!"

        with open(mem_path, "r", encoding="utf-8") as f:
            mem = json.load(f)
        assert mem["location"] == "Phòng khởi đầu"
        assert mem["screen_type"] == "overworld"
        assert mem["session_id"].startswith("sess_")
        assert len(mem["session_turns"]) >= 1
        reloaded = AgentMemory.from_dict(mem)
        assert reloaded.session_id == mem["session_id"]
        assert "Khởi động game thành công" in mem["completed_milestones"]
        assert len(mem["episodes"]) >= 1

        kb = SelfLearningKnowledgeBase(kb_path)
        try:
            kb_facts = kb.count()
            assert kb_facts >= 1, "Knowledge base did not store self-learned facts!"
            hits = kb.retrieve("Phòng khởi đầu", "Khởi động game")
            assert any("Khởi động game thành công" in item for item in hits), f"Unexpected RAG hits: {hits}"
        finally:
            kb.close()

        print(
            f"E2E PASS: mode=preview (no mp4), preview_jpeg={len(preview_bytes)} bytes, loc='{mem['location']}', "
            f"screen='{mem['screen_type']}', subgoal='{mem['current_subgoal']}', "
            f"milestones={mem['completed_milestones']}, episodes={len(mem['episodes'])}, kb_facts={kb_facts}"
        )
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
