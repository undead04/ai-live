"""End-to-end Windows integration test: PyBoy + RemoteColabAgent (mock HTTP) + Renderer + Preview + FFmpeg MP4."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import shutil
import tempfile
import threading
import time
import requests

from src.agent import (
    AgentDecision,
    AgentMemory,
    BaseGameAgent,
    build_system_prompt,
    format_memory_prompt,
)
from src.knowledge import SelfLearningKnowledgeBase
from src.main import run
from src.vision import classify_visual_delta, prepare_ai_vision_frame

# Official Nintendo GameBoy boot logo bytes (required by PyBoy header check)
_NINTENDO_LOGO = bytes([
    0xCE, 0xED, 0x66, 0x66, 0xCC, 0x0D, 0x00, 0x0B, 0x03, 0x73, 0x00, 0x83, 0x00, 0x0C, 0x00, 0x0D,
    0x00, 0x08, 0x11, 0x1F, 0x88, 0x89, 0x00, 0x0E, 0xDC, 0xCC, 0x6E, 0xE6, 0xDD, 0xDD, 0xD9, 0x99,
    0xBB, 0xBB, 0x67, 0x63, 0x6E, 0x0E, 0xEC, 0xCC, 0xDD, 0xDC, 0x99, 0x9F, 0xBB, 0xB9, 0x33, 0x3E,
])


def build_minimal_gb_rom(path: str) -> None:
    """Create a valid 32KB GameBoy ROM that loops cleanly."""
    rom = bytearray(32768)
    # 0x0100: NOP; JR -2 (infinite loop)
    rom[0x0100:0x0104] = bytes([0x00, 0x18, 0xFE, 0x00])
    # 0x0104..0x0133: Nintendo logo
    rom[0x0104:0x0134] = _NINTENDO_LOGO
    # Title
    rom[0x0134:0x013B] = b"AILIVE\x00"
    # Header checksum at 0x014D: x = 0; for i in 0x0134..0x014C: x = (x - rom[i] - 1) & 0xFF
    chk = 0
    for i in range(0x0134, 0x014D):
        chk = (chk - rom[i] - 1) & 0xFF
    rom[0x014D] = chk
    with open(path, "wb") as f:
        f.write(rom)


def start_mock_colab_server() -> tuple[HTTPServer, int]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            if self.path != "/decide":
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            assert "image_b64" in body and len(body["image_b64"]) > 100
            assert "grand_goal" in body and "episodes" in body
            assert "retrieved_knowledge" in body
            assert "last_outcome" in body and "last_diff_pct" in body
            resp = {
                "thought": "Test thành công trên Windows! Đang kết nối giả lập với Colab AI Server.",
                "location": "Phòng khởi đầu",
                "current_subgoal": "Đi xuống cầu thang tìm Pokémon khởi đầu",
                "completed_milestone": "Khởi động game thành công",
                "lesson": "Bấm A để bỏ qua hộp thoại intro",
                "actions": ["UP", "A", "RIGHT"],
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
        step_count=99,
        stuck_count=3,
    )
    sys_prompt = build_system_prompt(mem.grand_goal)
    user_prompt = format_memory_prompt(mem, is_stuck=True)
    assert mem.grand_goal in sys_prompt
    assert mem.grand_goal not in user_prompt
    assert len(user_prompt) < 1600, f"User prompt too large: {len(user_prompt)} chars"
    print(f"CONTEXT BUDGET PASS: user_prompt={len(user_prompt)} chars, sys_prompt={len(sys_prompt)} chars")


def test_vision_delta_and_grid() -> None:
    """Verify visual delta classification and 2x NEAREST upscaling + 3x3 grid."""
    from PIL import Image

    img1 = Image.new("RGB", (160, 144), (20, 40, 60))
    img2 = img1.copy()
    assert classify_visual_delta(None, img1)[0] == "initial"
    assert classify_visual_delta(img1, img2)[0] == "blocked"

    # Modify a 20x20 sprite patch (~8% of area) -> moved
    for x in range(10, 45):
        for y in range(10, 45):
            img2.putpixel((x, y), (240, 240, 240))
    outcome, ratio = classify_visual_delta(img1, img2)
    assert outcome == "moved", (outcome, ratio)

    # Modify > 50% of pixels -> scene_change
    img3 = Image.new("RGB", (160, 144), (230, 230, 230))
    outcome3, ratio3 = classify_visual_delta(img1, img3)
    assert outcome3 == "scene_change", (outcome3, ratio3)

    gridded = prepare_ai_vision_frame(img1, draw_grid=True)
    assert gridded.size == (320, 288)
    print(f"VISION DELTA & GRID PASS: moved={ratio:.2f}, scene_change={ratio3:.2f}, grid_size={gridded.size}")


def test_anti_stuck_and_dedup() -> None:
    """Verify near-duplicate lessons, rule scoring, spatial transitions, and stuck override."""
    tmp_db_dir = tempfile.mkdtemp(prefix="ai_live_dedup_")
    try:
        kb = SelfLearningKnowledgeBase(os.path.join(tmp_db_dir, "kb.db"))
        try:
            assert kb.add("Màn hình tiêu đề", "Phải đọc tiếp các thông báo quan trọng.", 1) is True
            assert kb.add("Màn hình tiêu đề", "Nhớ đọc tiếp các thông báo quan trọng!", 2) is False
            assert kb.record_rule("Phòng ngủ", "Tìm đường", ["RIGHT", "UP"], "scene_change", "Đi sang phải rồi lên cầu thang", 3) is True
            assert kb.record_transition("Phòng ngủ", "Tầng 1", ["RIGHT", "UP"], 3) is True
            hits = kb.retrieve("Phòng ngủ", "Tìm đường", limit=4)
            assert any("Lối ra [Phòng ngủ] --(RIGHT,UP)--> [Tầng 1]" in h for h in hits), hits
            assert any("CẢNH MỚI" in h for h in hits), hits
        finally:
            kb.close()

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
        print(f"ANTI-STUCK & DEDUP PASS: override_actions={fixed.actions}, hits={len(hits)}")
    finally:
        shutil.rmtree(tmp_db_dir, ignore_errors=True)


def main() -> None:
    test_context_budget()
    test_vision_delta_and_grid()
    test_anti_stuck_and_dedup()
    tmp_dir = tempfile.mkdtemp(prefix="ai_live_test_")
    srv, port = start_mock_colab_server()
    try:
        rom_path = os.path.join(tmp_dir, "test.gb")
        build_minimal_gb_rom(rom_path)
        mp4_path = os.path.join(tmp_dir, "preview.mp4")
        state_path = os.path.join(tmp_dir, "latest.state")
        mem_path = os.path.join(tmp_dir, "memory.json")
        kb_path = os.path.join(tmp_dir, "knowledge.db")

        os.environ["GAME_ROM_PATH"] = rom_path
        os.environ["DRY_RUN_OUTPUT"] = mp4_path
        os.environ["SAVE_STATE_PATH"] = state_path
        os.environ["AI_MEMORY_PATH"] = mem_path
        os.environ["AI_KNOWLEDGE_DB_PATH"] = kb_path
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
            f"subgoal='{mem['current_subgoal']}', milestones={mem['completed_milestones']}, "
            f"episodes={len(mem['episodes'])}, kb_facts={kb_facts}"
        )
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
