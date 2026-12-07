"""Showdown game lifecycle adapter implementing BaseGame."""

import asyncio
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image, ImageDraw
from poke_env.battle.abstract_battle import AbstractBattle
from poke_env.player import (
    POKE_LOOP,
    MaxBasePowerPlayer,
    Player,
    RandomPlayer,
    SimpleHeuristicsPlayer,
)
from poke_env.player.battle_order import SingleBattleOrder
from poke_env.ps_client.account_configuration import AccountConfiguration
from src.game import (
    _BODY_FONT_CANDIDATES,
    _FONT_CANDIDATES,
    BaseGame,
    Observation,
    _load_font,
)
from src.battle_scouting import (
    diff_opponent_reveals,
    snapshot_opponent_team,
)
from src.pokedex_knowledge import (
    _norm_id,
    defensive_risk,
)
from src.tactics.analysis import analyze_battle_tactics

from src.battle.server import (
    _CRITICAL_WINCON_STATUSES,
    _build_opponent_username,
    _format_requires_team,
    _is_official_server_url,
    _load_custom_team,
    _resolve_server_configuration,
    _resolve_showdown_username,
)
from src.battle.lifecycle import BattleSessionLifecycleMixin, _safe_set_result, _unpack_pending
from src.battle.player import _LLMBridgePlayer
from src.battle.protocol import (
    _extract_protocol_failure_events,
    _is_chat_protocol_line,
)
from src.battle.formatting import _fmt_types, _hp_pct, _is_mon_terastallized
from src.battle.observation import BattleObservationMixin





class ShowdownGame(BattleObservationMixin, BattleSessionLifecycleMixin, BaseGame):
    """Connects GameAgent to a Pokémon Showdown server (singles random & custom-team formats)."""

    def __init__(
        self,
        battle_format: str = "gen9randombattle",
        opponent: str = "heuristic",
        server_url: str = "ws://localhost:8000/showdown/websocket",
        username: str = "",
        password: str = "",
        team_path: str = "",
        request_timeout: float = 2.0,
        post_battle_delay_sec: float = 0.0,
        turn_timeout_sec: float = 0.0,
        ladder_cooldown_sec: float = 5.0,
        max_battles: int = 0,
    ) -> None:
        fmt = (battle_format or "gen9randombattle").strip().lower()
        if "doubles" in fmt or "vgc" in fmt:
            raise NotImplementedError("Đấu đôi/VGC chưa hỗ trợ — sẽ làm ở bước tiếp theo.")

        self.battle_format = battle_format
        self.opponent_mode = (opponent or "heuristic").strip().lower()
        self.request_timeout = request_timeout
        self.post_battle_delay_sec = max(0.0, float(post_battle_delay_sec))
        self.ladder_cooldown_sec = max(1.0, float(ladder_cooldown_sec)) if self.opponent_mode == "ladder" else 0.0
        if turn_timeout_sec > 0:
            self.turn_timeout_sec = float(turn_timeout_sec)
        elif self.opponent_mode == "ladder":
            self.turn_timeout_sec = 45.0
        else:
            self.turn_timeout_sec = 0.0
        self.max_battles = max(0, int(max_battles))
        self._next_battle_after: float = 0.0

        self._font_title = _load_font(_FONT_CANDIDATES, 20)
        self._font_body = _load_font(_BODY_FONT_CANDIDATES, 15)
        self._font_small = _load_font(_BODY_FONT_CANDIDATES, 13)

        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._stopped = False
        self._accepting_battles = False
        self._stale_battle_tags: set[str] = set()
        self._forfeited_stale_tags: set[str] = set()
        self._pending: Optional[
            Tuple[AbstractBattle, Dict[str, SingleBattleOrder], asyncio.Future, int]
        ] = None
        self._pending_token: int = 0
        self._last_observed_token: int = 0
        self._pending_fallback_action: str = ""
        self._timed_out_tokens: set[int] = set()
        self._completed_battles: int = 0
        self._fatal_error: str = ""
        self._battle_task: Optional[asyncio.Task[Any]] = None
        self._searching_ladder: bool = False
        self._current_battle: Optional[AbstractBattle] = None
        self._finished_result: Optional[Tuple[bool, str]] = None
        self._frame_cache: Optional[Image.Image] = None
        self._cached_version = -1
        self._state_version = 0
        self._last_events: List[str] = []
        self._battle_log: List[str] = []
        self._opp_snap: Dict[str, Dict[str, Any]] = {}
        self._my_fainted: set[str] = set()
        self._prev_snap: Optional[Dict[str, Any]] = None
        self._last_battle_tag = ""
        self._replay_log_cursor = 0
        self._last_chosen_action = ""
        self._recent_chosen_actions: List[str] = []
        self._opp_switched_last_turn: bool = False
        self._win_con: Tuple[str, ...] = ()
        self._sack: Tuple[str, ...] = ()
        self._has_team_plan: bool = False
        self._seen_opp_for_plan: set[str] = set()
        self._opponent_tera_seen: bool = False
        self._team_plan_version: int = 0
        self._team_plan_updated_turn: int = 0
        self._pending_replan_reason: str = ""

        server_cfg = _resolve_server_configuration(server_url)
        clean_password = (password or "").strip()

        if self.opponent_mode == "ladder" and _is_official_server_url(server_url):
            if not (username or "").strip() or not clean_password:
                raise ValueError(
                    "Đấu Rank trên máy chủ Pokémon Showdown chính thức cần cấu hình cả SHOWDOWN_USERNAME và SHOWDOWN_PASSWORD."
                )

        loaded_team: Optional[str] = None
        if _format_requires_team(battle_format):
            if not (team_path or "").strip():
                raise ValueError(
                    f"Thể thức '{battle_format}' yêu cầu đội hình cố định. Hãy cấu hình SHOWDOWN_TEAM_PATH hoặc truyền --team."
                )
            loaded_team = _load_custom_team(team_path)
        elif (team_path or "").strip():
            loaded_team = _load_custom_team(team_path)

        self.opponent: Optional[Player] = None
        opp_acct = AccountConfiguration(_build_opponent_username(), None)
        opp_kwargs: Dict[str, Any] = {
            "account_configuration": opp_acct,
            "battle_format": battle_format,
            "max_concurrent_battles": 1,
            "server_configuration": server_cfg,
            "start_timer_on_battle_start": False,
            "open_timeout": 30.0,
            "ping_interval": 30.0,
            "ping_timeout": 60.0,
        }
        if self.opponent_mode == "heuristic":
            self.opponent = SimpleHeuristicsPlayer(**opp_kwargs)
        elif self.opponent_mode == "random":
            self.opponent = RandomPlayer(**opp_kwargs)
        elif self.opponent_mode == "maxpower":
            self.opponent = MaxBasePowerPlayer(**opp_kwargs)
        elif self.opponent_mode not in ("human", "ladder"):
            raise ValueError(
                f"Unknown showdown opponent '{opponent}'. Use heuristic, random, maxpower, human, or ladder."
            )

        # Showdown usernames must be <= 18 chars and cannot start with '_'
        acct_name = _resolve_showdown_username(username)
        acct = AccountConfiguration(acct_name, clean_password or None)

        self.player = _LLMBridgePlayer(
            self,
            account_configuration=acct,
            battle_format=battle_format,
            max_concurrent_battles=1,
            server_configuration=server_cfg,
            start_timer_on_battle_start=False,
            open_timeout=30.0,
            ping_interval=30.0,
            ping_timeout=60.0,
            team=loaded_team,
        )

        if self.opponent_mode == "human":
            print(
                f"[ShowdownGame] Chế độ đấu người! Mở http://localhost:8000 và thách đấu bot '{self.player.username}' ({battle_format}).",
                flush=True,
            )
        elif self.opponent_mode == "ladder":
            target_lbl = "Pokémon Showdown chính thức" if _is_official_server_url(server_url) else server_cfg.websocket_url
            limit_lbl = f"{self.max_battles} trận" if self.max_battles > 0 else "không giới hạn"
            print(
                f"[ShowdownGame] Chế độ đấu Rank (Ladder) | Tài khoản: {self.player.username} | Máy chủ: {target_lbl} | Thể thức: {battle_format} | Giới hạn: {limit_lbl}",
                flush=True,
            )

        self._bg_future = asyncio.run_coroutine_threadsafe(self._battle_forever(), POKE_LOOP)









    def _append_battle_log_unlocked(self, turn: int, msg: str) -> None:
        self._battle_log.append(f"T{turn}: {msg}")
        self._battle_log = self._battle_log[-80:]

    def _update_events_from_battle_unlocked(self, battle: AbstractBattle) -> None:
        me = battle.active_pokemon
        opp = battle.opponent_active_pokemon
        curr_opp = snapshot_opponent_team(battle.opponent_team)
        curr = {
            "me_sp": me.species if me else "",
            "me_hp": _hp_pct(me) if me else 0,
            "opp_sp": opp.species if opp else "",
            "opp_hp": _hp_pct(opp) if opp else 0,
        }
        prev = self._prev_snap
        self._opp_switched_last_turn = bool(
            prev is not None and curr["opp_sp"] and curr["opp_sp"] != prev["opp_sp"]
        )
        new_events: List[str] = []
        if prev is not None:
            if curr["opp_sp"] and curr["opp_sp"] != prev["opp_sp"]:
                new_events.append(f"Địch tung {curr['opp_sp']} ra sân!")
            elif curr["opp_sp"] == prev["opp_sp"]:
                if curr["opp_hp"] < prev["opp_hp"]:
                    diff = prev["opp_hp"] - curr["opp_hp"]
                    new_events.append(f"{curr['opp_sp']} địch mất {diff}% HP.")

            if curr["me_sp"] and curr["me_sp"] != prev["me_sp"]:
                new_events.append(f"Ta đổi sang {curr['me_sp']}.")
            elif curr["me_sp"] == prev["me_sp"] and curr["me_hp"] < prev["me_hp"]:
                diff = prev["me_hp"] - curr["me_hp"]
                new_events.append(f"{curr['me_sp']} của ta mất {diff}% HP.")
        elif me and opp:
            new_events.append(f"Bắt đầu: {me.species} vs {opp.species}!")

        proto_events, self._replay_log_cursor = _extract_protocol_failure_events(
            getattr(battle, "_replay_data", None),
            self._replay_log_cursor,
            player_role=str(getattr(battle, "player_role", "") or ""),
        )
        new_events.extend(proto_events)

        for ev in new_events:
            self._last_events.append(ev)
            self._append_battle_log_unlocked(battle.turn, ev)

        self._last_events = self._last_events[-4:]
        self._prev_snap = curr

        for m in battle.team.values():
            if m.fainted and m.species not in self._my_fainted:
                self._my_fainted.add(m.species)
                self._append_battle_log_unlocked(battle.turn, f"{m.species} của ta bị hạ gục!")

        for rev in diff_opponent_reveals(self._opp_snap, curr_opp):
            self._append_battle_log_unlocked(battle.turn, rev)
        self._opp_snap = curr_opp

    def _publish_request(
        self,
        battle: AbstractBattle,
        label_map: Dict[str, SingleBattleOrder],
        fut: asyncio.Future,
    ) -> int:
        with self._cond:
            if self._stopped:
                fallback = next(iter(label_map), "")
                POKE_LOOP.call_soon_threadsafe(_safe_set_result, fut, fallback)
                return 0

            if battle.battle_tag != self._last_battle_tag:
                self._last_battle_tag = battle.battle_tag
                self._replay_log_cursor = 0
                self._prev_snap = None
                self._last_events = []
                self._battle_log = []
                self._opp_snap = {}
                self._my_fainted = set()
                self._last_chosen_action = ""
                self._recent_chosen_actions = []
                self._opp_switched_last_turn = False
                self._win_con = ()
                self._sack = ()
                self._has_team_plan = False
                self._seen_opp_for_plan = set()
                self._opponent_tera_seen = False
                self._team_plan_version = 0
                self._team_plan_updated_turn = 0
                self._pending_replan_reason = ""

            self._update_events_from_battle_unlocked(battle)
            self._pending_token += 1
            token = self._pending_token
            self._pending = (battle, label_map, fut, token)
            self._pending_fallback_action = next(iter(label_map), "")
            self._current_battle = battle
            self._state_version += 1
            self._cond.notify_all()
            return token

    def _expire_pending_request(self, token: int) -> str:
        with self._cond:
            if self._pending is not None:
                _, label_map, _, cur_tok = _unpack_pending(self._pending)
                if cur_tok == token:
                    fallback = (
                        self._pending_fallback_action
                        if self._pending_fallback_action in label_map
                        else next(iter(label_map), "")
                    )
                    self._pending = None
                    self._timed_out_tokens.add(token)
                    if fallback:
                        self._last_events.append(f"Hết giờ suy nghĩ -> chọn nhanh: {fallback}")
                        self._last_events = self._last_events[-4:]
                    self._state_version += 1
                    self._cond.notify_all()
                    return fallback
            return ""

    def _on_battle_finished(self, battle: AbstractBattle) -> None:
        with self._cond:
            if self._pending is not None:
                pending_battle, _, pending_fut, _ = _unpack_pending(self._pending)
                if (
                    getattr(pending_battle, "battle_tag", None) == getattr(battle, "battle_tag", None)
                    or getattr(pending_battle, "finished", False)
                ):
                    self._pending = None
                    try:
                        fut_loop = pending_fut.get_loop()
                        if fut_loop.is_running():
                            fut_loop.call_soon_threadsafe(_safe_set_result, pending_fut, "__battle_finished__")
                        else:
                            _safe_set_result(pending_fut, "__battle_finished__")
                    except RuntimeError:
                        POKE_LOOP.call_soon_threadsafe(_safe_set_result, pending_fut, "__battle_finished__")

            won = bool(battle.won)
            opp_name = battle.opponent_username or "Đối thủ"
            alive = [m.species for m in battle.team.values() if not m.fainted]
            opp_seen = [m.species for m in battle.opponent_team.values()]
            summary = (
                f"{'Thắng' if won else 'Thua'} vs {opp_name} sau {battle.turn} lượt. "
                f"Đội ta còn: {', '.join(alive) or 'không còn'}; "
                f"đội địch: {', '.join(opp_seen) or 'chưa rõ'}."
            )
            for m in battle.team.values():
                if m.fainted and m.species not in self._my_fainted:
                    self._my_fainted.add(m.species)
                    self._append_battle_log_unlocked(battle.turn, f"{m.species} của ta bị hạ gục!")

            curr_opp = snapshot_opponent_team(battle.opponent_team)
            for rev in diff_opponent_reveals(self._opp_snap, curr_opp):
                self._append_battle_log_unlocked(battle.turn, rev)
            self._opp_snap = curr_opp

            proto_events, self._replay_log_cursor = _extract_protocol_failure_events(
                getattr(battle, "_replay_data", None),
                self._replay_log_cursor,
                player_role=str(getattr(battle, "player_role", "") or ""),
            )
            for ev in proto_events:
                self._last_events.append(ev)
                self._append_battle_log_unlocked(battle.turn, ev)

            end_msg = "Kết thúc: Chiến thắng!" if won else "Kết thúc: Thất bại."
            self._finished_result = (won, summary)
            self._current_battle = battle
            self._completed_battles += 1
            cooldown = max(self.post_battle_delay_sec, self.ladder_cooldown_sec)
            if cooldown > 0:
                self._next_battle_after = time.monotonic() + cooldown
            self._last_events.append(end_msg)
            self._last_events = self._last_events[-4:]
            self._append_battle_log_unlocked(battle.turn, end_msg)
            self._state_version += 1
            self._cond.notify_all()


    def set_tactical_context(self, context: Dict[str, Any]) -> None:
        """Receive high-level agent context (win_con, sack, has_team_plan) without coupling poke_env."""
        with self._lock:
            has_team_plan = bool(context.get("has_team_plan", False))
            plan_version = int(context.get("team_plan_version") or 0)
            plan_turn = int(context.get("team_plan_updated_turn") or 0)
            current_plan_version = int(getattr(self, "_team_plan_version", 0) or 0)
            if has_team_plan and (
                plan_version > current_plan_version
                or not getattr(self, "_has_team_plan", False)
            ):
                current_battle_turn = int(getattr(self._current_battle, "turn", 0) or 0)
                self._team_plan_updated_turn = plan_turn or current_battle_turn
                self._team_plan_version = max(plan_version, current_plan_version + 1)
                self._pending_replan_reason = ""
                current_battle = getattr(self, "_current_battle", None)
                current_opp_team = getattr(current_battle, "opponent_team", None) or {}
                self._opponent_tera_seen = bool(
                    getattr(current_battle, "opponent_used_tera", False)
                ) or any(_is_mon_terastallized(mon) for mon in current_opp_team.values())
            elif plan_turn:
                self._team_plan_updated_turn = plan_turn
            self._team_plan_version = max(plan_version, current_plan_version)
            if context.get("replan_pending"):
                self._pending_replan_reason = str(
                    context.get("replan_reason") or self._pending_replan_reason or "Cần cập nhật Team Plan"
                )
            elif "replan_pending" in context and not context.get("replan_pending"):
                self._pending_replan_reason = ""
            self._win_con = tuple(
                _norm_id(str(x)) for x in (context.get("win_con") or ()) if _norm_id(str(x))
            )
            self._sack = tuple(
                _norm_id(str(x)) for x in (context.get("sack") or ()) if _norm_id(str(x))
            )
            self._has_team_plan = has_team_plan

    def _detect_replan_trigger_unlocked(self, battle: AbstractBattle) -> Tuple[bool, str]:
        """Return and retain deterministic replanning triggers until a plan is accepted."""
        pending_reason = str(getattr(self, "_pending_replan_reason", "") or "")
        if pending_reason:
            return (True, pending_reason)

        def trigger(reason: str) -> Tuple[bool, str]:
            self._pending_replan_reason = reason
            return (True, reason)

        opp_team = getattr(battle, "opponent_team", None) or {}
        if not self._has_team_plan:
            for opp_mon in opp_team.values():
                self._seen_opp_for_plan.add(_norm_id(opp_mon.species))
            self._opponent_tera_seen = bool(getattr(battle, "opponent_used_tera", False)) or any(
                _is_mon_terastallized(mon) for mon in opp_team.values()
            )
            return trigger("Lập kế hoạch đội hình đầu trận")

        own_team = getattr(battle, "team", None) or {}
        wincon_alive = []
        for m in own_team.values():
            mid = _norm_id(m.species)
            if mid in self._win_con:
                status = getattr(m, "status", None)
                status_name = str(getattr(status, "name", status) or "").lower()
                if m.fainted or _hp_pct(m) < 30 or status_name in _CRITICAL_WINCON_STATUSES:
                    reason = "bị hạ gục" if m.fainted else (
                        f"còn {_hp_pct(m)}% HP" if _hp_pct(m) < 30 else f"dính status {status_name}"
                    )
                    return trigger(f"Win-Con {m.species} {reason}")
                else:
                    wincon_alive.append(m)

        opponent_used_tera = bool(getattr(battle, "opponent_used_tera", False)) or any(
            _is_mon_terastallized(mon) for mon in opp_team.values()
        )
        tera_seen = bool(getattr(self, "_opponent_tera_seen", False))
        if opponent_used_tera and not tera_seen:
            self._opponent_tera_seen = True
            return trigger("Đối thủ vừa dùng Tera, cần đánh giá lại matchup")
        self._opponent_tera_seen = opponent_used_tera

        for opp_mon in opp_team.values():
            opp_id = _norm_id(opp_mon.species)
            if opp_id in self._seen_opp_for_plan:
                continue
            self._seen_opp_for_plan.add(opp_id)
            if opp_mon.fainted or not wincon_alive:
                continue
            opp_ab = _norm_id(getattr(opp_mon, "ability", "") or "")
            bst = sum(int(v or 0) for v in (getattr(opp_mon, "base_stats", None) or {}).values())
            threatens_wincon = any("yếu" in defensive_risk(wc, opp_mon) for wc in wincon_alive)
            if threatens_wincon or opp_ab == "unaware" or bst >= 580:
                return trigger(f"Địch lộ counter cứng mới ({opp_mon.species}) đe doạ Win-Con")

        current_turn = int(getattr(battle, "turn", 0) or 0)
        if (
            int(getattr(self, "_team_plan_updated_turn", 0) or 0) > 0
            and current_turn - int(getattr(self, "_team_plan_updated_turn", 0) or 0) > 6
        ):
            return trigger("Đã quá 6 lượt từ lần cập nhật Team Plan")

        return (False, "")

    def battle_telemetry(self) -> Dict[str, Any]:
        """Return deterministic end-of-battle HP margin telemetry."""
        with self._lock:
            battle = self._current_battle
            opp_team_vals = list((getattr(battle, "opponent_team", None) or {}).values()) if battle is not None else []
            own_team_vals = list((getattr(battle, "team", None) or {}).values()) if battle is not None else []
            own_avg_hp = (
                sum(0.0 if m.fainted else _hp_pct(m) for m in own_team_vals) / max(1, len(own_team_vals))
                if own_team_vals
                else 0.0
            )
            opp_avg_hp = (
                sum(0.0 if m.fainted else _hp_pct(m) for m in opp_team_vals) / max(1, len(opp_team_vals))
                if opp_team_vals
                else 0.0
            )
            hp_margin = max(-1.0, min(1.0, (own_avg_hp - opp_avg_hp) / 100.0)) if battle is not None else 0.0
            return {"hp_margin": round(hp_margin, 4)}

    def observe(self) -> Observation:
        with self._cond:
            if (
                not self._stopped
                and not getattr(self, "_fatal_error", "")
                and self._pending is None
                and self._finished_result is None
            ):
                self._cond.wait(timeout=self.request_timeout)

            if self._finished_result is not None and self._pending is None:
                return Observation(text=self._finished_result[1], legal_actions=[], done=True)

            if self._pending is not None:
                battle, label_map, _, token = _unpack_pending(self._pending)
                self._last_observed_token = token
                needs_replan, replan_reason = self._detect_replan_trigger_unlocked(battle)
                report = analyze_battle_tactics(
                    battle,
                    label_map,
                    last_action=self._last_chosen_action,
                    recent_actions=tuple(getattr(self, "_recent_chosen_actions", ())),
                    win_con=self._win_con,
                    sack=self._sack,
                    opp_just_switched=getattr(self, "_opp_switched_last_turn", False),
                )
                if report.recommended_action and report.recommended_action in label_map:
                    self._pending_fallback_action = report.recommended_action
                text = self._format_battle(
                    battle,
                    label_map,
                    tactical_report=report,
                    needs_replan=needs_replan,
                )
                return Observation(
                    text=text,
                    legal_actions=report.filtered_legal_actions,
                    done=False,
                    info={
                        "turn": battle.turn,
                        "battle_tag": battle.battle_tag,
                        "should_think": report.should_think,
                        "think_reason": report.think_reason,
                        "needs_replan": needs_replan,
                        "replan_reason": replan_reason,
                        "masked_actions": [m[0] for m in report.masked_actions],
                        "recommended_action": report.recommended_action,
                        "llm_input_debug": {
                            "battle_format": self.battle_format,
                            "battle_tag": battle.battle_tag,
                            "turn": int(battle.turn),
                            "action_candidates": [
                                {
                                    "label": candidate.label,
                                    "score": float(candidate.score),
                                    "summary": candidate.summary,
                                    "is_noop": bool(candidate.is_noop),
                                    "noop_reason": candidate.noop_reason,
                                    "advisor_tags": list(candidate.advisor_tags),
                                    "entry_hazard_dmg_pct": float(candidate.entry_hazard_dmg_pct),
                                    "faints_on_switch": bool(candidate.faints_on_switch),
                                }
                                for candidate in report.scored_actions
                            ],
                            "tactical_summary": report.summary_text,
                        },
                    },
                )

            wait_txt = (
                "Đang tìm trận Rank Pokémon Showdown..."
                if getattr(self, "opponent_mode", "") == "ladder"
                else "Đang chờ trận đấu/đối thủ..."
            )
            return Observation(
                text=wait_txt,
                legal_actions=[],
                info={"waiting": True},
            )

    def step(self, action: str) -> Observation:
        with self._cond:
            if self._pending is None:
                return self.observe()

            battle, label_map, fut, token = _unpack_pending(self._pending)
            last_obs_tok = getattr(self, "_last_observed_token", 0)
            if last_obs_tok and token and token != last_obs_tok:
                # Pending turn changed (e.g., Turn Timer already resolved the old turn); re-observe cleanly.
                return self.observe()
            self._pending = None
            chosen = action if action in label_map else next(iter(label_map))
            is_forced_switch = bool(getattr(battle, "force_switch", False)) or not any(
                k.startswith("move:") for k in label_map
            )
            if chosen.startswith("switch:") and is_forced_switch:
                self._last_chosen_action = ""
            else:
                self._last_chosen_action = chosen
                recent_list = getattr(self, "_recent_chosen_actions", None)
                if recent_list is None:
                    recent_list = []
                    self._recent_chosen_actions = recent_list
                recent_list.append(chosen)
                if len(recent_list) > 8:
                    del recent_list[:-8]
            self._last_events.append(f"Ta chọn: {chosen}")
            self._last_events = self._last_events[-4:]
            self._state_version += 1
            POKE_LOOP.call_soon_threadsafe(_safe_set_result, fut, chosen)

            deadline = time.monotonic() + 60.0
            while (
                not self._stopped
                and not getattr(self, "_fatal_error", "")
                and self._pending is None
                and self._finished_result is None
            ):
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                self._cond.wait(timeout=rem)

            return self.observe()

    def result(self) -> Optional[Tuple[bool, str]]:
        with self._lock:
            return self._finished_result

    def battle_log(self) -> str:
        with self._lock:
            return "\n".join(self._battle_log)

    def get_battle_protocol(self) -> Dict[str, Any]:
        """Return non-blocking Showdown protocol snapshot from poke-env's _replay_data."""
        with self._lock:
            battle = self._current_battle
            if battle is None:
                hint = (
                    f"Đang tìm trận Rank Pokémon Showdown ({self.battle_format})..."
                    if self.opponent_mode == "ladder"
                    else f"Đang chờ trận Pokémon Showdown ({self.battle_format} vs {self.opponent_mode})..."
                )
                return {
                    "battle_id": "",
                    "player_side": "p1",
                    "lines": [],
                    "status_hint": hint,
                }

            raw_msgs = list(getattr(battle, "_replay_data", None) or ())
            lines: List[str] = []
            for msg in raw_msgs:
                if not msg:
                    continue
                line = "|".join(str(x) for x in msg)
                if not line or line.startswith("|init|") or line.startswith("|title|"):
                    continue
                if self.opponent_mode == "ladder" and _is_chat_protocol_line(line):
                    continue
                lines.append(line)

            if getattr(battle, "finished", False) and not any(
                ln.startswith(("|win|", "|tie")) for ln in lines
            ):
                won = getattr(battle, "won", None)
                if won is True:
                    winner = self.player.username or "Aria"
                    lines.append(f"|win|{winner}")
                elif won is False:
                    winner = getattr(battle, "opponent_username", None) or "Đối thủ"
                    lines.append(f"|win|{winner}")
                else:
                    lines.append("|tie")

            return {
                "battle_id": str(getattr(battle, "battle_tag", "") or ""),
                "player_side": str(getattr(battle, "player_role", None) or "p1"),
                "lines": lines,
                "status_hint": "",
            }

    def reset(self) -> Observation:
        with self._lock:
            self._finished_result = None
            self._next_battle_after = 0.0
            self._last_events = []
            self._battle_log = []
            self._opp_snap = {}
            self._my_fainted = set()
            self._prev_snap = None
            self._last_chosen_action = ""
            self._recent_chosen_actions = []
            self._opp_switched_last_turn = False
            self._win_con = ()
            self._sack = ()
            self._has_team_plan = False
            self._seen_opp_for_plan = set()
            self._opponent_tera_seen = False
            self._team_plan_version = 0
            self._team_plan_updated_turn = 0
            self._pending_replan_reason = ""
            self._state_version += 1
        return self.observe()

    def _snapshot_for_frame(self) -> Dict[str, Any]:
        with self._lock:
            if self._frame_cache is not None and self._cached_version == self._state_version:
                return {"cached": self._frame_cache}
            battle = self._current_battle
            snap: Dict[str, Any] = {
                "cached": None,
                "version": self._state_version,
                "has_battle": battle is not None,
                "events": list(self._last_events),
                "format": self.battle_format,
            }
            if battle is not None:
                me = battle.active_pokemon
                opp = battle.opponent_active_pokemon
                snap.update(
                    {
                        "turn": battle.turn,
                        "opp_name": battle.opponent_username or "Đối thủ",
                        "me_name": me.species if me else "---",
                        "me_types": _fmt_types(me) if me else "",
                        "me_hp": _hp_pct(me) if me else 0,
                        "me_status": me.status.name if (me and me.status) else "",
                        "opp_sp": opp.species if opp else "???",
                        "opp_types": _fmt_types(opp) if opp else "",
                        "opp_hp": _hp_pct(opp) if opp else 0,
                        "opp_status": opp.status.name if (opp and opp.status) else "",
                        "me_dots": [
                            "dead" if m.fainted else "alive"
                            for m in list(battle.team.values())[:6]
                        ],
                        "opp_dots": [
                            "dead" if m.fainted else "alive"
                            for m in list(battle.opponent_team.values())[:6]
                        ],
                    }
                )
            return snap

    def get_frame(self) -> Image.Image:
        snap = self._snapshot_for_frame()
        if snap["cached"] is not None:
            return snap["cached"]

        w, h = 640, 480
        img = Image.new("RGB", (w, h), (15, 23, 42))
        draw = ImageDraw.Draw(img)

        if not snap["has_battle"]:
            draw.rounded_rectangle([40, 170, w - 40, 310], radius=14, fill=(20, 30, 48), outline=(56, 189, 248), width=2)
            draw.text((130, 212), "ĐANG CHỜ TRẬN SHOWDOWN...", font=self._font_title, fill=(56, 189, 248))
            hint = f"Format: {snap['format']} | Đối thủ: {self.opponent_mode}"
            draw.text((140, 254), hint, font=self._font_body, fill=(203, 213, 225))
        else:
            draw.rectangle([0, 0, w, 52], fill=(17, 24, 39))
            header = f"{snap['format']} • LƯỢT {snap['turn']} • VS {snap['opp_name']}"
            draw.text((18, 15), header, font=self._font_body, fill=(56, 189, 248))

            # Enemy card (top-right)
            draw.rounded_rectangle([290, 68, 618, 192], radius=12, fill=(30, 41, 59), outline=(248, 113, 113), width=2)
            draw.text((308, 80), f"ĐỊCH: {snap['opp_sp']}", font=self._font_title, fill=(248, 250, 252))
            meta_opp = f"{snap['opp_types']}" + (f" [{snap['opp_status']}]" if snap["opp_status"] else "")
            draw.text((308, 108), meta_opp, font=self._font_small, fill=(248, 180, 180))
            draw.rounded_rectangle([308, 132, 596, 150], radius=6, fill=(15, 23, 42))
            if snap["opp_hp"] > 0:
                draw.rounded_rectangle([308, 132, 308 + int(288 * snap["opp_hp"] / 100), 150], radius=6, fill=(239, 68, 68))
            draw.text((308, 158), f"HP: {snap['opp_hp']}%", font=self._font_small, fill=(203, 213, 225))
            for i in range(6):
                dot_state = snap["opp_dots"][i] if i < len(snap["opp_dots"]) else "unknown"
                col = (52, 211, 153) if dot_state == "alive" else (239, 68, 68) if dot_state == "dead" else (71, 85, 105)
                dx = 486 + i * 18
                draw.ellipse([dx, 160, dx + 12, 172], fill=col)

            # Player card (bottom-left)
            draw.rounded_rectangle([22, 208, 350, 332], radius=12, fill=(30, 41, 59), outline=(52, 211, 153), width=2)
            draw.text((40, 220), f"TA: {snap['me_name']}", font=self._font_title, fill=(248, 250, 252))
            meta_me = f"{snap['me_types']}" + (f" [{snap['me_status']}]" if snap["me_status"] else "")
            draw.text((40, 248), meta_me, font=self._font_small, fill=(167, 243, 208))
            draw.rounded_rectangle([40, 272, 328, 290], radius=6, fill=(15, 23, 42))
            if snap["me_hp"] > 0:
                hp_col = (16, 185, 129) if snap["me_hp"] > 40 else (245, 158, 11)
                draw.rounded_rectangle([40, 272, 40 + int(288 * snap["me_hp"] / 100), 290], radius=6, fill=hp_col)
            draw.text((40, 298), f"HP: {snap['me_hp']}%", font=self._font_small, fill=(203, 213, 225))
            for i in range(6):
                dot_state = snap["me_dots"][i] if i < len(snap["me_dots"]) else "unknown"
                col = (52, 211, 153) if dot_state == "alive" else (239, 68, 68) if dot_state == "dead" else (71, 85, 105)
                dx = 218 + i * 18
                draw.ellipse([dx, 300, dx + 12, 312], fill=col)

            # Battle log box
            draw.rounded_rectangle([22, 348, 618, 462], radius=12, fill=(10, 15, 28), outline=(56, 189, 248), width=2)
            draw.text((38, 358), "NHẬT KÝ SHOWDOWN", font=self._font_small, fill=(56, 189, 248))
            events = snap["events"][-4:]
            for idx, ev in enumerate(events):
                draw.text((38, 380 + idx * 19), ev[:64], font=self._font_small, fill=(241, 245, 249))

        with self._lock:
            self._frame_cache = img
            self._cached_version = snap["version"]
            return img

    def close(self) -> None:
        with self._cond:
            self._stopped = True
            if self._pending is not None:
                _, label_map, fut, _ = _unpack_pending(self._pending)
                self._pending = None
                POKE_LOOP.call_soon_threadsafe(_safe_set_result, fut, next(iter(label_map), ""))
            task = getattr(self, "_battle_task", None)
            self._cond.notify_all()

        if task is not None and not task.done():
            POKE_LOOP.call_soon_threadsafe(task.cancel)
        if self._bg_future is not None and not self._bg_future.done():
            self._bg_future.cancel()

        try:
            asyncio.run_coroutine_threadsafe(
                self._forfeit_and_leave_active_battles(), POKE_LOOP
            ).result(timeout=3.0)
        except Exception:
            pass

        for p in (self.player, self.opponent):
            if p is not None:
                try:
                    asyncio.run_coroutine_threadsafe(p.ps_client.stop_listening(), POKE_LOOP).result(timeout=5)
                except Exception:
                    pass
