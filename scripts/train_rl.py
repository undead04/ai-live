"""Headless local Self-Play & mixed-bot Deep RL trainer for ai-live (no LLM required)."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import random
import socket
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from poke_env.battle.abstract_battle import AbstractBattle  # noqa: E402
from poke_env.player.player import Player  # noqa: E402
from poke_env.player.baselines import MaxBasePowerPlayer, SimpleHeuristicsPlayer  # noqa: E402
from poke_env.ps_client.account_configuration import AccountConfiguration  # noqa: E402

from src.showdown_game import _build_label_map, _resolve_server_configuration  # noqa: E402
from src.tactical_engine import analyze_battle_tactics  # noqa: E402
from src.tactical_nn import DEFAULT_NN_PATH, TacticalNeuralPolicy  # noqa: E402


def _check_tcp(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _hp_pct(mon: Any) -> float:
    if mon is None or getattr(mon, "fainted", False):
        return 0.0
    frac = getattr(mon, "current_hp_fraction", None)
    if frac is not None:
        return max(0.0, min(100.0, float(frac) * 100.0))
    return 0.0


def _battle_hp_margin(battle: AbstractBattle) -> float:
    own_vals = list((getattr(battle, "team", None) or {}).values())
    opp_vals = list((getattr(battle, "opponent_team", None) or {}).values())
    own_avg = (sum(_hp_pct(m) for m in own_vals) / max(1, len(own_vals))) if own_vals else 0.0
    opp_avg = (sum(_hp_pct(m) for m in opp_vals) / max(1, len(opp_vals))) if opp_vals else 0.0
    return max(-1.0, min(1.0, (own_avg - opp_avg) / 100.0))


class _RLBattlePlayer(Player):
    """Lightweight poke_env Player driven directly by Layer-1 + TacticalNeuralPolicy."""

    def __init__(
        self,
        *,
        nn_policy: TacticalNeuralPolicy,
        explore: bool = True,
        temperature: float = 1.0,
        record_trajectory: bool = True,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.nn_policy = nn_policy
        self.explore = bool(explore)
        self.temperature = float(temperature)
        self.record_trajectory = bool(record_trajectory)
        self._ep_state: Dict[str, Dict[str, Any]] = {}
        self.completed_episodes: List[Dict[str, Any]] = []

    def choose_move(self, battle: AbstractBattle):
        label_map = _build_label_map(getattr(battle, "valid_orders", None) or [])
        if not label_map:
            return self.choose_random_move(battle)

        tag = battle.battle_tag
        st = self._ep_state.setdefault(
            tag,
            {
                "last_action": "",
                "recent_actions": [],
                "opp_species": "",
                "trajectory": [],
                "turns": 0,
            },
        )
        opp_active = getattr(battle, "opponent_active_pokemon", None)
        opp_sp = str(getattr(opp_active, "species", "") or "")
        opp_just_switched = bool(st["opp_species"] and opp_sp and opp_sp != st["opp_species"])
        st["opp_species"] = opp_sp

        report = analyze_battle_tactics(
            battle,
            label_map,
            last_action=st["last_action"],
            recent_actions=tuple(st["recent_actions"]),
            opp_just_switched=opp_just_switched,
            nn_policy=None,  # Score & sample explicitly below so we capture exact log_prob
        )
        ordered_acts = [c.label for c in report.scored_actions if c.label in report.action_features]
        if not ordered_acts:
            chosen = report.recommended_action if report.recommended_action in label_map else next(iter(label_map))
            lp = 0.0
        else:
            chosen, lp, _ = self.nn_policy.select_action(
                ordered_acts,
                report.action_features,
                report.base_scores,
                explore=self.explore,
                temperature=self.temperature,
            )
            if chosen not in label_map:
                chosen = ordered_acts[0]
            if self.record_trajectory and len(ordered_acts) > 1 and chosen in ordered_acts:
                st["trajectory"].append(
                    {
                        "features": [report.action_features[a] for a in ordered_acts],
                        "base_scores": [float(report.base_scores.get(a, 0.0) or 0.0) for a in ordered_acts],
                        "chosen_idx": ordered_acts.index(chosen),
                        "old_log_prob": float(lp),
                    }
                )

        is_forced_switch = bool(getattr(battle, "force_switch", False)) or not any(
            k.startswith("move:") for k in label_map
        )
        if chosen.startswith("switch:") and is_forced_switch:
            st["last_action"] = ""
        else:
            st["last_action"] = chosen
            st["recent_actions"].append(chosen)
            if len(st["recent_actions"]) > 8:
                del st["recent_actions"][:-8]
        st["turns"] += 1
        return label_map[chosen]

    def _battle_finished_callback(self, battle: AbstractBattle) -> None:
        super()._battle_finished_callback(battle)
        tag = battle.battle_tag
        st = self._ep_state.pop(tag, None) or {"trajectory": [], "turns": 0}
        if self.record_trajectory:
            self.completed_episodes.append(
                {
                    "battle_tag": tag,
                    "won": battle.won,
                    "hp_margin": _battle_hp_margin(battle),
                    "turns": int(st.get("turns", 0)),
                    "trajectory": st.get("trajectory") or [],
                }
            )


async def _run_training_async(args: argparse.Namespace) -> int:
    server_cfg = _resolve_server_configuration(args.server)
    parsed = urlparse(server_cfg.websocket_url)
    host = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "wss" else 8000)
    if not _check_tcp(host, port):
        print(
            f"[ERROR] Không kết nối được Pokémon Showdown tại {host}:{port}.\n"
            "        Hãy khởi chạy server trước: "
            "powershell -ExecutionPolicy Bypass -File scripts/start_showdown.ps1",
            file=sys.stderr,
        )
        return 1

    policy = TacticalNeuralPolicy(
        args.model_path,
        learning_rate=args.lr,
        update_every=args.update_every,
        ppo_epochs=args.ppo_epochs,
        batch_episodes=args.batch_episodes,
    )
    init_st = policy.get_status()
    print(
        f"[TrainRL] Start | episodes={args.episodes} | mode={args.mode} | workers={args.workers} | "
        f"format={args.format} | device={init_st['device']} | model={args.model_path} "
        f"(Gen={init_st['generation']}, Battles={init_st['trained_battles']}, BestWR={init_st['best_win_rate']*100:.1f}%)",
        flush=True,
    )

    snapshot_pool: List[TacticalNeuralPolicy] = [policy.clone_frozen_snapshot(use_best=False)]
    state_lock = asyncio.Lock()
    claimed = 0
    done_total = 0
    stats_by_opp: Dict[str, List[int]] = {"selfplay": [], "heuristic": [], "maxpower": []}
    turns_recent: List[int] = []
    start_t = time.monotonic()

    def _pick_opp_kind() -> str:
        if args.mode == "selfplay":
            return "selfplay"
        if args.mode == "heuristic":
            return "heuristic"
        r = random.random()
        if r < 0.60:
            return "selfplay"
        if r < 0.90:
            return "heuristic"
        return "maxpower"

    def _current_temp(ep_idx: int) -> float:
        if args.episodes <= 1:
            return float(args.temp_end)
        frac = min(1.0, max(0.0, (ep_idx - 1) / float(args.episodes - 1)))
        return float(args.temp_start) + frac * (float(args.temp_end) - float(args.temp_start))

    async def _run_eval_pass(eval_player: _RLBattlePlayer, eval_heur: SimpleHeuristicsPlayer) -> float:
        eval_player.explore = False
        eval_player.record_trajectory = False
        eval_player.reset_battles()
        eval_heur.reset_battles()
        await eval_player.battle_against(eval_heur, n_battles=args.eval_battles)
        wr = eval_player.n_won_battles / max(1, eval_player.n_finished_battles)
        eval_player.reset_battles()
        eval_heur.reset_battles()
        return wr

    eval_player: Optional[_RLBattlePlayer] = None
    eval_heur: Optional[SimpleHeuristicsPlayer] = None
    if args.eval_every > 0 and args.eval_battles > 0:
        rid = random.randint(100, 999)
        eval_player = _RLBattlePlayer(
            nn_policy=policy,
            explore=False,
            record_trajectory=False,
            account_configuration=AccountConfiguration(f"RLEval{rid}"[:18], None),
            battle_format=args.format,
            max_concurrent_battles=1,
            server_configuration=server_cfg,
            start_timer_on_battle_start=False,
        )
        eval_heur = SimpleHeuristicsPlayer(
            account_configuration=AccountConfiguration(f"RLEvH{rid}"[:18], None),
            battle_format=args.format,
            max_concurrent_battles=1,
            server_configuration=server_cfg,
            start_timer_on_battle_start=False,
        )

    async def _worker(wid: int) -> None:
        nonlocal claimed, done_total
        tag_rnd = random.randint(100, 999)
        learner = _RLBattlePlayer(
            nn_policy=policy,
            explore=True,
            temperature=args.temp_start,
            record_trajectory=True,
            account_configuration=AccountConfiguration(f"RLW{wid}_{tag_rnd}"[:18], None),
            battle_format=args.format,
            max_concurrent_battles=1,
            server_configuration=server_cfg,
            start_timer_on_battle_start=False,
        )
        snap_opp = _RLBattlePlayer(
            nn_policy=snapshot_pool[-1],
            explore=True,
            temperature=0.5,
            record_trajectory=False,
            account_configuration=AccountConfiguration(f"RLSn{wid}_{tag_rnd}"[:18], None),
            battle_format=args.format,
            max_concurrent_battles=1,
            server_configuration=server_cfg,
            start_timer_on_battle_start=False,
        )
        heur_opp = SimpleHeuristicsPlayer(
            account_configuration=AccountConfiguration(f"RLHr{wid}_{tag_rnd}"[:18], None),
            battle_format=args.format,
            max_concurrent_battles=1,
            server_configuration=server_cfg,
            start_timer_on_battle_start=False,
        )
        maxp_opp = MaxBasePowerPlayer(
            account_configuration=AccountConfiguration(f"RLMx{wid}_{tag_rnd}"[:18], None),
            battle_format=args.format,
            max_concurrent_battles=1,
            server_configuration=server_cfg,
            start_timer_on_battle_start=False,
        )

        local_count = 0
        try:
            while True:
                async with state_lock:
                    if claimed >= args.episodes:
                        break
                    claimed += 1
                    ep_num = claimed
                    opp_kind = _pick_opp_kind()
                    snap_choice = random.choice(snapshot_pool) if snapshot_pool else None

                learner.temperature = _current_temp(ep_num)
                if opp_kind == "selfplay":
                    if snap_choice is not None:
                        snap_opp.nn_policy = snap_choice
                    opp_player: Player = snap_opp
                elif opp_kind == "maxpower":
                    opp_player = maxp_opp
                else:
                    opp_player = heur_opp

                await learner.battle_against(opp_player, n_battles=1)
                local_count += 1
                if local_count % 20 == 0:
                    learner.reset_battles()
                    snap_opp.reset_battles()
                    heur_opp.reset_battles()
                    maxp_opp.reset_battles()

                ep_rec = learner.completed_episodes.pop(0) if learner.completed_episodes else None
                if ep_rec is None:
                    continue

                upd = policy.record_episode(
                    trajectory=ep_rec["trajectory"],
                    won=ep_rec["won"],
                    hp_margin=float(ep_rec["hp_margin"]),
                    track_window=(opp_kind == "heuristic"),
                    domain="heuristic_train",
                    save=False,
                )

                should_eval = False
                should_log = False
                async with state_lock:
                    done_total += 1
                    cur_done = done_total
                    if ep_rec["won"] is not None:
                        stats_by_opp[opp_kind].append(1 if ep_rec["won"] else 0)
                    turns_recent.append(int(ep_rec["turns"]))
                    if len(turns_recent) > 100:
                        del turns_recent[:-100]

                    if args.snapshot_every > 0 and cur_done % args.snapshot_every == 0:
                        snapshot_pool.append(policy.clone_frozen_snapshot(use_best=False))
                        if len(snapshot_pool) > 5:
                            snapshot_pool.pop(0)

                    if args.eval_every > 0 and cur_done % args.eval_every == 0 and eval_player is not None:
                        should_eval = True
                    if cur_done % max(1, args.log_every) == 0 or cur_done == args.episodes:
                        should_log = True

                if should_log:
                    elapsed = max(0.01, time.monotonic() - start_t)
                    bpm = cur_done / elapsed * 60.0
                    avg_t = (sum(turns_recent) / len(turns_recent)) if turns_recent else 0.0
                    parts = []
                    for k in ("selfplay", "heuristic", "maxpower"):
                        arr = stats_by_opp[k][-50:]
                        if arr:
                            parts.append(f"{k}={sum(arr)/len(arr)*100:.0f}%({len(arr)})")
                    print(
                        f"[TrainRL {cur_done}/{args.episodes}] Gen={upd['generation']} | "
                        f"Loss={upd['loss']:.4f} | Temp={learner.temperature:.2f} | "
                        f"AvgTurns={avg_t:.1f} | Speed={bpm:.1f} b/min | {' '.join(parts)}",
                        flush=True,
                    )
                    policy.save()

                if should_eval and eval_player is not None and eval_heur is not None:
                    ev_wr = await _run_eval_pass(eval_player, eval_heur)
                    promoted = policy.update_best_from_eval(ev_wr, save=True)
                    st = policy.get_status()
                    tag = " *NEW BEST*" if promoted else ""
                    print(
                        f"[Eval @ ep {cur_done}] Deterministic vs Heuristic: {ev_wr*100:.1f}% "
                        f"({args.eval_battles} battles) | BestWR={st['best_win_rate']*100:.1f}% "
                        f"@ Gen {st['best_generation']}{tag}",
                        flush=True,
                    )
        finally:
            for pl in (learner, snap_opp, heur_opp, maxp_opp):
                try:
                    await pl.ps_client.stop_listening()
                except Exception:
                    pass

    try:
        n_workers = max(1, min(int(args.workers), max(1, int(args.episodes))))
        await asyncio.gather(*[_worker(i) for i in range(1, n_workers + 1)])
    except KeyboardInterrupt:
        print("\n[TrainRL] Interrupted — saving checkpoint cleanly...", flush=True)
    finally:
        policy.save()
        for pl in (eval_player, eval_heur):
            if pl is not None:
                try:
                    await pl.ps_client.stop_listening()
                except Exception:
                    pass

    elapsed = max(0.01, time.monotonic() - start_t)
    final_st = policy.get_status()
    print("\n" + "=" * 72)
    print("DEEP RL SELF-PLAY TRAINING SUMMARY")
    print("=" * 72)
    print(f"Episodes Completed : {done_total}/{args.episodes} ({done_total / elapsed * 60.0:.1f} battles/min)")
    print(f"Checkpoint Saved   : {args.model_path}")
    print(f"Status             : {json.dumps(final_st, ensure_ascii=False)}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Local Self-Play & Mixed-Bot Deep RL trainer for ai-live (no LLM required)"
    )
    parser.add_argument("--episodes", type=int, default=500, help="Total training battles (default: 500)")
    parser.add_argument(
        "--mode",
        choices=["mixed", "selfplay", "heuristic"],
        default="mixed",
        help="Opponent mix: mixed (60%% selfplay / 30%% heuristic / 10%% maxpower), selfplay, or heuristic",
    )
    parser.add_argument("--workers", "-j", type=int, default=2, help="Concurrent async workers (default: 2)")
    parser.add_argument("--format", type=str, default="gen9randombattle", help="Showdown battle format")
    parser.add_argument("--server", type=str, default="local", help="Showdown server ('local' or ws:// URL)")
    parser.add_argument("--model-path", type=str, default=DEFAULT_NN_PATH, help="Neural checkpoint path")
    parser.add_argument("--lr", type=float, default=3e-4, help="Adam learning rate (default: 3e-4)")
    parser.add_argument("--update-every", type=int, default=4, help="Episodes between PPO updates (default: 4)")
    parser.add_argument("--ppo-epochs", type=int, default=2, help="PPO epochs per update (default: 2)")
    parser.add_argument("--batch-episodes", type=int, default=16, help="Replay episodes per PPO update (default: 16)")
    parser.add_argument("--temp-start", type=float, default=1.0, help="Initial softmax exploration temperature")
    parser.add_argument("--temp-end", type=float, default=0.25, help="Final softmax exploration temperature")
    parser.add_argument(
        "--snapshot-every",
        type=int,
        default=50,
        help="Add frozen self-play snapshot every N episodes (default: 50)",
    )
    parser.add_argument(
        "--eval-every",
        type=int,
        default=100,
        help="Run deterministic heuristic eval every N episodes (0 to disable, default: 100)",
    )
    parser.add_argument("--eval-battles", type=int, default=10, help="Battles per deterministic eval pass (default: 10)")
    parser.add_argument("--log-every", type=int, default=10, help="Print progress & save every N episodes (default: 10)")
    args = parser.parse_args()
    return asyncio.run(_run_training_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
