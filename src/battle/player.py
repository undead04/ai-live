"""Internal poke-env player bridge for the Showdown game adapter."""

import asyncio
import time
from typing import Any, List
from poke_env.battle.abstract_battle import AbstractBattle
from poke_env.player import Player
from poke_env.player.battle_order import BattleOrder
from src.battle.orders import _build_label_map
from src.battle.protocol import _extract_fatal_server_error, _extract_updatesearch_games, _is_unexpected_opponent_init


class _NoOpBattleOrder:
    """Returned when a battle finishes before a move is sent, so poke-env sends nothing."""

    message = ""

class _LLMBridgePlayer(Player):
    """Internal poke-env Player bridging async choose_move requests to ShowdownGame."""

    def __init__(self, game: "ShowdownGame", **kwargs: Any) -> None:
        filtered_kwargs = {k: v for k, v in kwargs.items() if k != "start_listening"}
        super().__init__(start_listening=False, **filtered_kwargs)
        self._game = game
        orig_handle_message = self.ps_client._handle_message

        async def _guarded_handle_message(message: str) -> Any:
            fatal = _extract_fatal_server_error(message)
            if fatal:
                self._game._set_fatal_error(fatal)
                return None
            if not self._game._accepting_battles:
                stale = _extract_updatesearch_games(message)
                if stale:
                    with self._game._lock:
                        self._game._stale_battle_tags.update(stale)
            try:
                return await orig_handle_message(message)
            except Exception as exc:
                if "|challstr|" in (message or ""):
                    self._game._set_fatal_error(
                        "Không thể đăng nhập Pokémon Showdown (kiểm tra tên tài khoản, mật khẩu hoặc kết nối)."
                    )
                    return None
                raise exc

        self.ps_client._handle_message = _guarded_handle_message  # type: ignore[method-assign]

        async def _listen_with_reconnect() -> None:
            reconnect_attempt = 0
            while not self._game._stopped and not self._game._fatal_error:
                started_at = time.monotonic()
                await self.ps_client.listen()
                if self._game._stopped or self._game._fatal_error:
                    break
                if (time.monotonic() - started_at) >= 15.0:
                    reconnect_attempt = 0
                reconnect_attempt += 1
                delay = min(15.0, 2.0 * reconnect_attempt)
                self.ps_client.logged_in.clear()
                self._game._on_websocket_disconnected()
                print(
                    f"[ShowdownGame] Mất kết nối WebSocket ({self.username}), "
                    f"tự động kết nối lại sau {delay:.0f}s (lần {reconnect_attempt})...",
                    flush=True,
                )
                await asyncio.sleep(delay)

        self.ps_client._listening_coroutine = asyncio.run_coroutine_threadsafe(
            _listen_with_reconnect(), self.ps_client.loop
        )

    def teampreview(self, battle: AbstractBattle) -> str:
        return _select_teampreview_order(battle)

    async def _handle_battle_message(self, split_messages: List[List[str]]) -> None:
        battle_tag = (
            split_messages[0][0][1:]
            if (split_messages and split_messages[0] and split_messages[0][0].startswith(">"))
            else ""
        )
        is_stale = False
        if battle_tag:
            with self._game._lock:
                if (
                    not self._game._accepting_battles
                    or battle_tag in self._game._stale_battle_tags
                ):
                    is_stale = True
            if (
                not is_stale
                and self._game.opponent is not None
                and battle_tag not in self._battles
                and _is_unexpected_opponent_init(split_messages, self._game.opponent.username)
            ):
                is_stale = True

        if is_stale:
            await self._game._forfeit_stale_room(battle_tag, join_first=False)
            return
        await super()._handle_battle_message(split_messages)

    async def choose_move(self, battle: AbstractBattle) -> BattleOrder:
        if getattr(battle, "finished", False):
            return _NoOpBattleOrder()  # type: ignore[return-value]

        label_map = _build_label_map(battle.valid_orders)
        if not label_map:
            return self.choose_default_move()

        fut = asyncio.get_running_loop().create_future()
        token = self._game._publish_request(battle, label_map, fut)
        timeout_sec = self._game.turn_timeout_sec
        if timeout_sec > 0:
            try:
                chosen_label = await asyncio.wait_for(fut, timeout=timeout_sec)
            except asyncio.TimeoutError:
                fallback_label = self._game._expire_pending_request(token)
                if getattr(battle, "finished", False):
                    return _NoOpBattleOrder()  # type: ignore[return-value]
                chosen_label = fallback_label or next(iter(label_map))
                print(
                    f"[ShowdownGame] Quá thời gian lượt ({timeout_sec:.0f}s), chọn nhanh: {chosen_label}",
                    flush=True,
                )
        else:
            chosen_label = await fut
        if chosen_label == "__battle_finished__" or getattr(battle, "finished", False):
            return _NoOpBattleOrder()  # type: ignore[return-value]
        return label_map.get(chosen_label) or self.choose_default_move()

    def _battle_finished_callback(self, battle: AbstractBattle) -> None:
        self._game._on_battle_finished(battle)
