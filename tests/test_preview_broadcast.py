"""Unit tests for Spec 007 & Spec 012: Web Broadcast Studio, Showdown embed protocol, Aria persona, and security."""

import os
from pathlib import Path
import sys
import tempfile
from PIL import Image
import requests

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.agent import DEFAULT_SYSTEM_PROMPT
from src.game import DummyBattleGame
from src.persona import DEFAULT_PERSONA
import src.preview as preview_mod
from src.preview import LivePreviewServer, infer_vtuber_mood


def test_infer_vtuber_mood() -> None:
    assert infer_vtuber_mood("THINKING", "TA: Pikachu HP 80%") == "thinking"
    assert infer_vtuber_mood("DEEP-THINK", "TA: Pikachu HP 80%") == "thinking"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 18% | yếu x4") == "panic"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", last_won=False) == "panic"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", "Ối căng quá cả nhà ơi!") == "panic"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", "Chốt đơn x4 quá đẹp!") == "hype"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", last_won=True) == "hype"
    assert infer_vtuber_mood("PLAYING", "TA: Pikachu HP 80%", "Giữ nhịp ổn áp.") == "idle"
    print("[OK] test_infer_vtuber_mood")


def test_aria_persona_and_prompt() -> None:
    assert DEFAULT_PERSONA.name == "Aria"
    assert DEFAULT_PERSONA.display_tag == "ARIA"
    assert "Aria" in DEFAULT_SYSTEM_PROMPT
    assert "cả nhà" in DEFAULT_SYSTEM_PROMPT
    assert "LEGAL_ACTIONS" in DEFAULT_SYSTEM_PROMPT
    assert '"threat_analysis"' in DEFAULT_SYSTEM_PROMPT
    assert '"candidate_comparison"' in DEFAULT_SYSTEM_PROMPT
    assert '"action_id"' in DEFAULT_SYSTEM_PROMPT
    print("[OK] test_aria_persona_and_prompt")


def test_dummy_battle_protocol() -> None:
    game = DummyBattleGame()
    proto0 = game.get_battle_protocol()
    assert proto0 is not None
    assert proto0["battle_id"] == "dummy-1"
    assert proto0["player_side"] == "p1"
    lines0 = proto0["lines"]
    assert any(ln.startswith("|player|p1|Aria|") for ln in lines0)
    assert any(ln.startswith("|switch|p1a: Pikachu|") for ln in lines0)
    assert any(ln == "|turn|1" for ln in lines0)

    game.step("move:Thunderbolt")
    proto1 = game.get_battle_protocol()
    assert proto1 is not None
    assert len(proto1["lines"]) > len(lines0)
    assert any(ln.startswith("|move|p1a: Pikachu|Thunderbolt|") for ln in proto1["lines"])
    print("[OK] test_dummy_battle_protocol")


def test_preview_broadcast_routes_and_security() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        vtuber_dir = Path(tmpdir)
        Image.new("RGBA", (64, 64), (56, 189, 248, 255)).save(vtuber_dir / "idle.png", format="PNG")

        orig_vtuber_dir = preview_mod._VTUBER_DIR
        preview_mod._VTUBER_DIR = vtuber_dir
        srv = LivePreviewServer(1280, 720, port=18085)
        try:
            srv.start()
            base = f"http://127.0.0.1:{srv.port}"

            # Push game frame, composed frame, state, and toast
            srv.update_frame(b"\x00" * (1280 * 720 * 3))
            srv.update_game_frame(Image.new("RGB", (640, 480), (15, 23, 42)))
            srv.push_toast("scout", "🔍 LỘ BÀI ĐỊCH", "Garchomp lộ Item choicescarf!")
            srv.update_state(
                {
                    "status": "THINKING",
                    "mood": "thinking",
                    "thought": "Địch có thể cầm Choice Scarf!",
                    "thinking_cues": ["Tốc độ: Địch có lợi thế"],
                }
            )

            # Minimalist YouTube Option A layout assertions
            r_root = requests.get(f"{base}/", timeout=5)
            assert r_root.status_code == 200
            assert "broadcast-stage" in r_root.text and "vtuber" in r_root.text
            assert "showdown-frame" in r_root.text
            assert "game-viewport" in r_root.text
            assert "vtuber-column" in r_root.text
            assert "vtuber-status-card" in r_root.text
            assert "speech-bubble" in r_root.text
            assert "subtitle-vi-text" in r_root.text
            assert "studio-bar" not in r_root.text
            assert "broadcast-header" not in r_root.text

            # Showdown stage route
            r_stage = requests.get(f"{base}/showdown-stage", timeout=5)
            assert r_stage.status_code == 200
            assert "play.pokemonshowdown.com/js/battle.js" in r_stage.text
            assert "/api/battle-protocol" in r_stage.text
            assert "backlog > 12" in r_stage.text and "backlog > 6" in r_stage.text
            assert "battle-result-overlay" not in r_stage.text

            # Battle protocol delta & reset assertions
            srv.update_battle_protocol(
                {
                    "battle_id": "battle-1",
                    "player_side": "p1",
                    "lines": ["|start", "|turn|1"],
                    "status_hint": "",
                }
            )
            r_proto0 = requests.get(f"{base}/api/battle-protocol?battle_id=&since=0", timeout=5)
            assert r_proto0.status_code == 200
            p0 = r_proto0.json()
            assert p0["reset"] is True and p0["battle_id"] == "battle-1" and p0["lines"] == ["|start", "|turn|1"]

            srv.update_battle_protocol(
                {
                    "battle_id": "battle-1",
                    "player_side": "p1",
                    "lines": ["|start", "|turn|1", "|move|p1a: Pikachu|Thunderbolt|p2a: Charizard"],
                    "status_hint": "",
                }
            )
            r_proto1 = requests.get(f"{base}/api/battle-protocol?battle_id=battle-1&since=2", timeout=5)
            assert r_proto1.status_code == 200
            p1 = r_proto1.json()
            assert p1["reset"] is False and p1["total"] == 3
            assert p1["lines"] == ["|move|p1a: Pikachu|Thunderbolt|p2a: Charizard"]

            srv.update_battle_protocol(
                {
                    "battle_id": "battle-2",
                    "player_side": "p2",
                    "lines": ["|start"],
                    "status_hint": "",
                }
            )
            r_proto2 = requests.get(f"{base}/api/battle-protocol?battle_id=battle-1&since=3", timeout=5)
            assert r_proto2.status_code == 200
            p2 = r_proto2.json()
            assert p2["reset"] is True and p2["battle_id"] == "battle-2" and p2["player_side"] == "p2"

            r_css = requests.get(f"{base}/static/styles.css", timeout=5)
            assert r_css.status_code == 200 and ".broadcast-stage" in r_css.text

            r_js = requests.get(f"{base}/static/app.js", timeout=5)
            assert r_js.status_code == 200 and "/api/state" in r_js.text
            assert "pendingThought" in r_js.text and "MIN_SUBTITLE_DWELL_MS" in r_js.text

            r_png = requests.get(f"{base}/assets/vtuber/idle.png", timeout=5)
            assert r_png.status_code == 200 and r_png.headers["Content-Type"].startswith("image/png")

            r_state = requests.get(f"{base}/api/state", timeout=5)
            assert r_state.status_code == 200
            st = r_state.json()
            assert st["mood"] == "thinking"
            assert st["character_name"] == "ARIA"
            assert st["thought"] == "Địch có thể cầm Choice Scarf!"
            assert st["thinking_cues"] == ["Tốc độ: Địch có lợi thế"]
            assert len(st["toasts"]) == 1 and st["toasts"][0]["kind"] == "scout"
            assert st["transition"]["active"] is False

            # Battle transition overlay state test
            srv.set_battle_transition(
                {
                    "active": True,
                    "won": True,
                    "title": "CHIẾN THẮNG!",
                    "subtitle": "Thắng vs RivalBot12",
                    "wins": 3,
                    "losses": 1,
                    "total_sec": 6.0,
                    "ends_at": 9999999999.0,
                }
            )
            st_tr = requests.get(f"{base}/api/state", timeout=5).json()
            pr_tr = requests.get(f"{base}/api/battle-protocol?battle_id=battle-2&since=1", timeout=5).json()
            assert st_tr["transition"]["active"] is True and st_tr["transition"]["wins"] == 3
            assert pr_tr["transition"]["active"] is True and pr_tr["transition"]["won"] is True
            srv.set_battle_transition(None)
            st_clr = requests.get(f"{base}/api/state", timeout=5).json()
            assert st_clr["transition"]["active"] is False

            r_legacy = requests.get(f"{base}/legacy", timeout=5)
            assert r_legacy.status_code == 200 and "/stream.mjpg" in r_legacy.text

            # Path traversal must be rejected with 404
            r_trav1 = requests.get(f"{base}/assets/vtuber/../../pyproject.toml", timeout=5)
            assert r_trav1.status_code == 404
            r_trav2 = requests.get(f"{base}/static/%2e%2e/preview.py", timeout=5)
            assert r_trav2.status_code == 404
        finally:
            srv.stop()
            preview_mod._VTUBER_DIR = orig_vtuber_dir
    print("[OK] test_preview_broadcast_routes_and_security")


def test_speech_pacer_sanitizer_and_events() -> None:
    from src.persona import (
        SpeechPacer,
        classify_speech_event,
        format_display_action,
        sanitize_commentary_reason,
    )

    assert format_display_action("move:flareblitz+tera") == "Flare Blitz (Tera)"
    assert format_display_action("switch:scizor") == "Scizor"
    assert format_display_action("move:uturn") == "U-turn"

    raw_dbg = "move:flareblitz -> 116-137% HP (CHẮC CHẮN OHKO, đi sau) | MM: trụ đòn và hạ gục | NN:+25.7"
    clean = sanitize_commentary_reason(raw_dbg)
    for bad in ("move:", "% HP", "OHKO", "MM:", "NN:"):
        assert bad not in clean, f"Found debug token '{bad}' in sanitized '{clean}'"

    assert classify_speech_event("move:flareblitz", raw_dbg)[0] == "CLUTCH_KO"
    assert classify_speech_event("move:scald", "", "Ta mất Slowbro")[0] == "LOST_MON"
    assert classify_speech_event("move:moonblast+tera", "Đánh mạnh")[0] == "TERA_PLAY"
    assert classify_speech_event("move:focusblast", "", "Focus Blast hụt rồi")[0] == "BAD_RNG"
    assert classify_speech_event("switch:corviknight", "Đổi vào chịu đòn")[0] == "CLEAN_SWITCH"
    assert classify_speech_event("move:scald", "Giữ áp lực")[0] == "CHAT_BANTER"

    pacer = SpeechPacer(normal_cooldown_sec=4.8, high_cooldown_sec=1.6, idle_banter_sec=11.0)
    pacer.mark_spoken(100.0)
    assert pacer.can_speak("normal", 102.0) is False
    assert pacer.can_speak("normal", 104.9) is True
    assert pacer.can_speak("high", 101.0) is False
    assert pacer.can_speak("high", 101.7) is True
    assert pacer.can_speak("critical", 100.1) is True
    assert pacer.should_idle_banter(105.0) is False
    assert pacer.should_idle_banter(111.5) is True

    seen_vi = set()
    for _ in range(3):
        en, vi, mood = pacer.pick_offline_line("CHAT_BANTER", "move:flareblitz")
        assert mood in ("idle", "thinking", "hype", "panic", "smug", "salty", "ko")
        for bad in ("move:", "switch:", "% HP", "OHKO", "MM:", "NN:"):
            assert bad not in en and bad not in vi
        seen_vi.add(vi)
    assert len(seen_vi) == 3, "Expected anti-repeat to pick distinct lines"

    en_idle, vi_idle, _ = pacer.pick_offline_line("IDLE_BANTER", "", waiting_mode="matchmaking")
    assert en_idle and vi_idle
    print("[OK] test_speech_pacer_sanitizer_and_events")


if __name__ == "__main__":
    test_infer_vtuber_mood()
    test_aria_persona_and_prompt()
    test_dummy_battle_protocol()
    test_preview_broadcast_routes_and_security()
    test_speech_pacer_sanitizer_and_events()
    print("ALL PREVIEW BROADCAST TESTS PASSED!")
