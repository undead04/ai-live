"""Session and connection lifecycle behavior for the Showdown adapter."""

import asyncio
import time
from typing import Any, Tuple
from poke_env.player import POKE_LOOP


def _safe_set_result(fut: asyncio.Future, value: str) -> None:
    if not fut.done():
        fut.set_result(value)


def _unpack_pending(pending: Any) -> Tuple[Any, Any, Any, int]:
    """Unpack a 3-tuple (legacy test fixture) or 4-tuple _pending entry."""
    if len(pending) >= 4:
        return pending[0], pending[1], pending[2], int(pending[3])
    return pending[0], pending[1], pending[2], 0


class BattleSessionLifecycleMixin:
    def _on_websocket_disconnected(self) -> None:
        """Unblock any pending turn and cancel the active battle task so _battle_forever waits for reconnect."""
        with self._cond:
            if self._pending is not None:
                _, label_map, fut, _ = _unpack_pending(self._pending)
                self._pending = None
                POKE_LOOP.call_soon_threadsafe(_safe_set_result, fut, next(iter(label_map), ""))
            task = self._battle_task
            self._cond.notify_all()
        if task is not None and not task.done():
            POKE_LOOP.call_soon_threadsafe(task.cancel)

    def _set_fatal_error(self, message: str) -> None:
        with self._cond:
            if not self._fatal_error:
                self._fatal_error = message
            task = self._battle_task
            self._cond.notify_all()
        if task is not None and not task.done():
            POKE_LOOP.call_soon_threadsafe(task.cancel)

    def is_session_complete(self) -> bool:
        with self._lock:
            if self._fatal_error:
                return True
            if self.max_battles > 0 and self._completed_battles >= self.max_battles and self._finished_result is None:
                return True
            return False

    def session_error(self) -> str:
        with self._lock:
            return self._fatal_error

    async def _forfeit_stale_room(self, battle_tag: str, *, join_first: bool = False) -> bool:
        tag = str(battle_tag or "").strip()
        if not tag:
            return False
        with self._lock:
            self._stale_battle_tags.add(tag)
            if tag in self._forfeited_stale_tags:
                return False
            self._forfeited_stale_tags.add(tag)
        try:
            if join_first:
                await self.player.ps_client.send_message(f"/join {tag}")
            await self.player.ps_client.send_message("/forfeit", room=tag)
            await self.player.ps_client.send_message("/leave", room=tag)
        except Exception:
            pass
        return True

    async def _cleanup_stale_battles_on_startup(self) -> None:
        wait_deadline = time.monotonic() + 12.0
        while not self._stopped and not self._fatal_error and time.monotonic() < wait_deadline:
            player_ready = self.player.ps_client.logged_in.is_set()
            opp_ready = self.opponent is None or self.opponent.ps_client.logged_in.is_set()
            if player_ready and opp_ready:
                break
            await asyncio.sleep(0.2)

        if self._stopped or self._fatal_error:
            return

        if not self.player.ps_client.logged_in.is_set():
            if self.opponent_mode == "ladder":
                self._set_fatal_error("Hết thời gian chờ đăng nhập máy chủ Pokémon Showdown.")
            return

        await asyncio.sleep(0.4)
        with self._lock:
            pending_stale = list(self._stale_battle_tags)
        for tag in pending_stale:
            await self._forfeit_stale_room(tag, join_first=True)

        with self._lock:
            stale_count = len(self._stale_battle_tags)
        if stale_count > 0:
            await asyncio.sleep(0.3)
            print(
                f"[ShowdownGame] Đã dọn {stale_count} trận cũ còn tồn đọng của '{self.player.username}'.",
                flush=True,
            )

        with self._lock:
            self._accepting_battles = True

    async def _forfeit_and_leave_active_battles(self) -> None:
        if self.opponent_mode == "ladder":
            try:
                await self.player.ps_client.send_message("/cancelsearch")
            except Exception:
                pass
        for b in list((getattr(self.player, "battles", None) or {}).values()):
            if not getattr(b, "finished", False):
                tag = getattr(b, "battle_tag", "")
                if tag:
                    try:
                        await self.player.ps_client.send_message("/forfeit", room=tag)
                    except Exception:
                        pass
                    try:
                        await self.player.ps_client.send_message("/leave", room=tag)
                    except Exception:
                        pass
        if self.opponent is not None:
            for b in list((getattr(self.opponent, "battles", None) or {}).values()):
                if not getattr(b, "finished", False):
                    tag = getattr(b, "battle_tag", "")
                    if tag:
                        try:
                            await self.opponent.ps_client.send_message("/leave", room=tag)
                        except Exception:
                            pass
        await asyncio.sleep(0.15)

    async def _battle_forever(self) -> None:
        try:
            await self._cleanup_stale_battles_on_startup()
        except asyncio.CancelledError:
            return
        consecutive_errors = 0
        while not self._stopped and not self._fatal_error:
            if self.max_battles > 0 and self._completed_battles >= self.max_battles:
                with self._cond:
                    self._cond.notify_all()
                break
            while not self._stopped and not self._fatal_error:
                with self._lock:
                    hold = (
                        (self.post_battle_delay_sec > 0 and self._finished_result is not None)
                        or time.monotonic() < self._next_battle_after
                    )
                if not hold:
                    break
                await asyncio.sleep(0.2)
            if self._stopped or self._fatal_error:
                break
            if self.max_battles > 0 and self._completed_battles >= self.max_battles:
                with self._cond:
                    self._cond.notify_all()
                break
            while (
                not self._stopped
                and not self._fatal_error
                and not self.player.ps_client.logged_in.is_set()
            ):
                await asyncio.sleep(0.25)
            if self._stopped or self._fatal_error:
                break
            try:
                if self.opponent_mode == "ladder":
                    self._searching_ladder = True
                    coro = self.player.ladder(1)
                elif self.opponent is not None:
                    coro = self.player.battle_against(self.opponent, n_battles=1)
                else:
                    coro = self.player.accept_challenges(None, 1)
                task = asyncio.create_task(coro)
                with self._lock:
                    self._battle_task = task
                try:
                    await task
                    consecutive_errors = 0
                finally:
                    self._searching_ladder = False
                    with self._lock:
                        if self._battle_task is task:
                            self._battle_task = None
            except asyncio.CancelledError:
                if self._stopped or self._fatal_error:
                    break
                continue
            except Exception as exc:
                if self._stopped or self._fatal_error:
                    break
                consecutive_errors += 1
                backoff = min(15.0, 2.0 * consecutive_errors) if self.opponent_mode == "ladder" else 1.0
                print(f"[ShowdownGame] Lỗi vòng đấu ({type(exc).__name__}), thử lại sau {backoff:.0f}s...", flush=True)
                await asyncio.sleep(backoff)
