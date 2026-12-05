"""Unit tests for Spec 013: AI Ranked Ladder Mode & Clean Showdown Stage."""

import asyncio
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from poke_env.ps_client.server_configuration import ShowdownServerConfiguration

from src.config import StreamConfig
from src.game import BaseGame, DummyBattleGame
from src.battle.game import ShowdownGame
from src.battle.protocol import (
    _extract_fatal_server_error,
    _is_chat_protocol_line,
)
from src.battle.server import (
    _format_requires_team,
    _is_official_server_url,
    _load_custom_team,
    _resolve_server_configuration,
    _select_teampreview_order,
)


def test_server_configuration_resolution() -> None:
    cfg_official = _resolve_server_configuration("official")
    assert cfg_official.websocket_url == ShowdownServerConfiguration.websocket_url
    assert _is_official_server_url("official") is True
    assert _is_official_server_url("play.pokemonshowdown.com") is True

    cfg_local = _resolve_server_configuration("local")
    assert cfg_local.websocket_url == "ws://localhost:8000/showdown/websocket"
    assert _is_official_server_url("local") is False
    assert _is_official_server_url("ws://127.0.0.1:8000/showdown/websocket") is False

    cfg_custom = _resolve_server_configuration("wss://custom.example.org/showdown/websocket")
    assert cfg_custom.websocket_url == "wss://custom.example.org/showdown/websocket"
    print("[OK] test_server_configuration_resolution")


def test_official_ladder_credential_validation_and_redaction() -> None:
    secret_pw = "SuperSecretLadderPass123!"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            ShowdownGame(
                battle_format="gen9randombattle",
                opponent="ladder",
                server_url="official",
                username="AriaTestBot",
                password="",
            )
            raise AssertionError("Expected ValueError when password is missing for official ladder")
        except ValueError as exc:
            assert "SHOWDOWN_PASSWORD" in str(exc)
            assert secret_pw not in str(exc)

        try:
            ShowdownGame(
                battle_format="gen9randombattle",
                opponent="ladder",
                server_url="official",
                username="",
                password=secret_pw,
            )
            raise AssertionError("Expected ValueError when username is missing for official ladder")
        except ValueError as exc:
            assert "SHOWDOWN_USERNAME" in str(exc)
            assert secret_pw not in str(exc)

    assert secret_pw not in buf.getvalue()
    print("[OK] test_official_ladder_credential_validation_and_redaction")


def test_format_team_requirement_and_custom_team_loader() -> None:
    assert _format_requires_team("gen9randombattle") is False
    assert _format_requires_team("gen9battlefactory") is False
    assert _format_requires_team("gen9ou") is True
    assert _format_requires_team("gen9uu") is True

    sample_pokepaste = """
Garchomp @ Rocky Helmet
Ability: Rough Skin
Tera Type: Steel
EVs: 252 HP / 200 Def / 56 Spe
Impish Nature
- Stealth Rock
- Earthquake
- Dragon Tail
- Spikes

Corviknight @ Leftovers
Ability: Pressure
Tera Type: Water
EVs: 248 HP / 252 Def / 8 SpD
Impish Nature
- Body Press
- Brave Bird
- Defog
- Roost
""".strip()

    with tempfile.TemporaryDirectory() as tmpdir:
        valid_path = Path(tmpdir) / "gen9ou_team.txt"
        valid_path.write_text(sample_pokepaste, encoding="utf-8")
        packed = _load_custom_team(str(valid_path))
        assert "Garchomp" in packed and "Corviknight" in packed

        empty_path = Path(tmpdir) / "empty.txt"
        empty_path.write_text("   \n", encoding="utf-8")
        for bad_path in (str(Path(tmpdir) / "missing.txt"), str(empty_path)):
            try:
                _load_custom_team(bad_path)
                raise AssertionError(f"Expected ValueError for {bad_path}")
            except ValueError as exc:
                assert "đội hình" in str(exc).lower()

    try:
        ShowdownGame(
            battle_format="gen9ou",
            opponent="ladder",
            server_url="local",
            username="AriaLocal",
            team_path="",
        )
        raise AssertionError("Expected ValueError when gen9ou has no team_path")
    except ValueError as exc:
        assert "SHOWDOWN_TEAM_PATH" in str(exc)

    print("[OK] test_format_team_requirement_and_custom_team_loader")


def test_teampreview_order_marks_selected_mons() -> None:
    mons = {
        "p1: Slowbro": SimpleNamespace(
            species="Slowbro",
            types=(),
            base_stats={"spe": 30},
            moves={},
            _selected_in_teampreview=False,
        ),
        "p1: Dragapult": SimpleNamespace(
            species="Dragapult",
            types=(),
            base_stats={"spe": 142},
            moves={},
            _selected_in_teampreview=False,
        ),
        "p1: Kingambit": SimpleNamespace(
            species="Kingambit",
            types=(),
            base_stats={"spe": 50},
            moves={},
            _selected_in_teampreview=False,
        ),
    }
    battle = SimpleNamespace(team=mons, opponent_team={})
    cmd = _select_teampreview_order(battle)  # type: ignore[arg-type]
    assert cmd.startswith("/team ")
    digits = cmd.split(" ", 1)[1]
    assert sorted(digits) == ["1", "2", "3"]
    assert digits[0] == "2"  # Dragapult (highest base speed) leads on tie
    assert all(m._selected_in_teampreview is True for m in mons.values())
    print("[OK] test_teampreview_order_marks_selected_mons")


def test_turn_timer_timeout_and_stale_token_safety() -> None:
    game = ShowdownGame.__new__(ShowdownGame)
    game._lock = threading.RLock()
    game._cond = threading.Condition(game._lock)
    game._stopped = False
    game._fatal_error = ""
    game._pending = None
    game._pending_token = 0
    game._last_observed_token = 0
    game._pending_fallback_action = ""
    game._timed_out_tokens = set()
    game._finished_result = None
    game._last_events = []
    game._battle_log = []
    game._last_battle_tag = "battle-gen9randombattle-1"
    game._state_version = 0
    game._current_battle = None
    game._last_chosen_action = ""
    game.request_timeout = 0.2
    game.opponent_mode = "ladder"

    loop = asyncio.new_event_loop()
    try:
        fut1 = loop.create_future()
        fut2 = loop.create_future()
        lm1 = {"move:thunderbolt": SimpleNamespace(order="m1"), "switch:Garchomp": SimpleNamespace(order="s1")}
        lm2 = {"move:earthquake": SimpleNamespace(order="m2")}
        battle = SimpleNamespace(
            battle_tag="battle-gen9randombattle-1",
            turn=1,
            force_switch=False,
            active_pokemon=None,
            opponent_active_pokemon=None,
            team={},
            opponent_team={},
            opponent_side_conditions={},
            weather={},
            fields={},
            side_conditions={},
        )

        with game._cond:
            game._pending_token += 1
            tok1 = game._pending_token
            game._pending = (battle, lm1, fut1, tok1)  # type: ignore[assignment]
            game._pending_fallback_action = "move:thunderbolt"
            game._last_observed_token = tok1

        # Simulate Turn Timer expiration before AI finishes thinking
        chosen = game._expire_pending_request(tok1)
        assert chosen == "move:thunderbolt"
        assert tok1 in game._timed_out_tokens

        # Newer turn arrives before late step() runs
        with game._cond:
            game._pending_token += 1
            tok2 = game._pending_token
            game._pending = (battle, lm2, fut2, tok2)  # type: ignore[assignment]
            game._pending_fallback_action = "move:earthquake"

        # Late step() for tok1 must NOT consume tok2
        with game._cond:
            assert game._pending is not None and game._pending[3] == tok2
            assert game._last_observed_token == tok1
            # Simulate the guard inside step()
            if game._last_observed_token and game._pending[3] != game._last_observed_token:
                late_blocked = True
            else:
                late_blocked = False
        assert late_blocked is True
        assert game._pending is not None and game._pending[3] == tok2
    finally:
        loop.close()
    print("[OK] test_turn_timer_timeout_and_stale_token_safety")


def test_chat_filtering_fatal_errors_and_session_completion() -> None:
    assert _is_chat_protocol_line("|c|☆ToxicPlayer|ez") is True
    assert _is_chat_protocol_line("|c:|1700000000|☆Opp|gg") is True
    assert _is_chat_protocol_line("|chat|Opp|hi") is True
    assert _is_chat_protocol_line("|move|p1a: Pikachu|Thunderbolt|p2a: Gengar") is False

    assert "Đăng nhập" in _extract_fatal_server_error("|nametaken|AriaBot|Wrong password")
    assert "từ chối" in _extract_fatal_server_error("|popup|Your team was rejected for the following reasons: ...")
    assert _extract_fatal_server_error("|updatesearch|{}") == ""

    game = ShowdownGame.__new__(ShowdownGame)
    game._lock = threading.RLock()
    game._cond = threading.Condition(game._lock)
    game._stopped = False
    game._fatal_error = ""
    game._battle_task = None
    game._finished_result = None
    game._completed_battles = 2
    game.max_battles = 2
    game.opponent_mode = "ladder"
    game.battle_format = "gen9randombattle"
    game.player = SimpleNamespace(username="AriaBot")
    game._current_battle = SimpleNamespace(
        battle_tag="battle-gen9randombattle-42",
        player_role="p1",
        finished=False,
        _replay_data=[
            ["", "player", "p1", "AriaBot", "1"],
            ["", "c", "☆Rival", "glhf lol"],
            ["", "c:", "1700000001", "☆Rival", "spam"],
            ["", "move", "p1a: Pikachu", "Thunderbolt", "p2a: Gyarados"],
        ],
    )

    proto = game.get_battle_protocol()
    assert not any(ln.startswith(("|c|", "|c:|", "|chat|")) for ln in proto["lines"])
    assert any(ln.startswith("|move|") for ln in proto["lines"])
    assert game.is_session_complete() is True

    game._completed_battles = 0
    assert game.is_session_complete() is False
    game._set_fatal_error("Đăng nhập thất bại")
    assert game.is_session_complete() is True
    assert game.session_error() == "Đăng nhập thất bại"

    base_dummy = DummyBattleGame()
    assert isinstance(base_dummy, BaseGame)
    assert base_dummy.is_session_complete() is False
    assert base_dummy.session_error() == ""
    print("[OK] test_chat_filtering_fatal_errors_and_session_completion")


def test_clean_showdown_stage_and_config_defaults() -> None:
    stage_html = (Path(__file__).resolve().parent.parent / "src" / "preview_ui" / "showdown_stage.html").read_text(
        encoding="utf-8"
    )
    index_html = (Path(__file__).resolve().parent.parent / "src" / "preview_ui" / "index.html").read_text(
        encoding="utf-8"
    )
    assert "battle-result-overlay" not in stage_html
    assert "tickResultOverlay" not in stage_html
    assert "elo" not in index_html.lower()
    assert "win streak" not in index_html.lower()

    cfg = StreamConfig()
    assert hasattr(cfg, "showdown_password")
    assert hasattr(cfg, "showdown_team_path")
    assert cfg.showdown_turn_timeout_sec > 0
    assert cfg.showdown_ladder_cooldown_sec >= 1.0
    assert cfg.showdown_max_battles >= 0
    print("[OK] test_clean_showdown_stage_and_config_defaults")


if __name__ == "__main__":
    test_server_configuration_resolution()
    test_official_ladder_credential_validation_and_redaction()
    test_format_team_requirement_and_custom_team_loader()
    test_teampreview_order_marks_selected_mons()
    test_turn_timer_timeout_and_stale_token_safety()
    test_chat_filtering_fatal_errors_and_session_completion()
    test_clean_showdown_stage_and_config_defaults()
    print("ALL RANKED LADDER TESTS PASSED!")
