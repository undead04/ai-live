"""Unit tests for Spec 015: Deep RL Policy-Value & No-LLM Self-Play / Ranked Mode."""

from __future__ import annotations

import math
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from poke_env.battle.move import Move
from poke_env.battle.pokemon import Pokemon
from poke_env.player.battle_order import SingleBattleOrder

from src.tactical_engine import ACTION_FEATURE_DIM, analyze_battle_tactics
from src.tactical_nn import TacticalNeuralPolicy, is_torch_available


def _build_sample_battle():
    me = Pokemon(gen=9, species="scizor")
    me.set_hp("85/100")
    opp = Pokemon(gen=9, species="slowbro")
    opp.set_hp("100/100")
    bench = Pokemon(gen=9, species="garchomp")
    bench.set_hp("100/100")
    uturn = Move("uturn", gen=9)
    bulletpunch = Move("bulletpunch", gen=9)
    swordsdance = Move("swordsdance", gen=9)
    me._moves.moves["uturn"] = uturn
    me._moves.moves["bulletpunch"] = bulletpunch
    me._moves.moves["swordsdance"] = swordsdance
    eq = Move("earthquake", gen=9)
    bench._moves.moves["earthquake"] = eq

    battle = SimpleNamespace(
        turn=4,
        active_pokemon=me,
        opponent_active_pokemon=opp,
        team={"p1a": me, "p1b": bench},
        opponent_team={"p2a": opp},
        side_conditions={},
        opponent_side_conditions={},
        weather={},
        fields={},
        can_tera=False,
    )
    label_map = {
        "move:uturn": SingleBattleOrder(uturn),
        "move:bulletpunch": SingleBattleOrder(bulletpunch),
        "move:swordsdance": SingleBattleOrder(swordsdance),
        "switch:garchomp": SingleBattleOrder(bench),
    }
    return battle, label_map


def test_lazy_torch_import_boundary() -> None:
    # Importing src.tactical_engine and src.tactical_nn at module level must NOT import torch
    assert "torch" not in sys.modules, "torch should be lazy-imported only when TacticalNeuralPolicy is instantiated"
    print("[OK] test_lazy_torch_import_boundary")


def test_action_feature_extraction_and_nn_integration() -> None:
    from poke_env.battle.field import Field
    from poke_env.battle.side_condition import SideCondition
    from poke_env.battle.status import Status

    assert ACTION_FEATURE_DIM == 38
    battle, label_map = _build_sample_battle()
    rep = analyze_battle_tactics(battle, label_map)
    assert len(rep.action_features) == len(rep.filtered_legal_actions)
    assert len(rep.base_scores) == len(rep.filtered_legal_actions)
    for lbl, vec in rep.action_features.items():
        assert len(vec) == ACTION_FEATURE_DIM, f"{lbl} feature len={len(vec)}"
        assert all(math.isfinite(x) for x in vec), f"Non-finite feature in {lbl}"

    # Verify the 10 new Group B global features (indices 10..19) respond accurately
    battle_b, lm_b = _build_sample_battle()
    battle_b.can_tera = True
    battle_b.opponent_used_tera = True
    battle_b.active_pokemon.status = Status.BRN
    battle_b.opponent_active_pokemon.status = Status.PAR
    battle_b.side_conditions = {SideCondition.REFLECT: 1}
    battle_b.opponent_side_conditions = {SideCondition.STEALTH_ROCK: 1, SideCondition.SPIKES: 2, SideCondition.LIGHT_SCREEN: 1}
    battle_b.fields = {Field.TRICK_ROOM: 1}
    rep_b = analyze_battle_tactics(battle_b, lm_b)
    fv_b = next(iter(rep_b.action_features.values()))
    assert len(fv_b) == 38
    assert fv_b[12] == 1.0  # can_tera
    assert fv_b[13] == 1.0  # opp_used_tera
    assert fv_b[14] == 1.0  # me_has_status
    assert fv_b[15] == 1.0  # opp_has_status
    assert fv_b[16] == 0.75  # opp_hazards = 3/4
    assert fv_b[17] == 1.0  # own_screens
    assert fv_b[18] == 1.0  # opp_screens
    assert fv_b[19] == -1.0  # trick_room

    if not is_torch_available():
        print("[SKIP] PyTorch not installed; skipping NN tests")
        return

    with tempfile.TemporaryDirectory() as tmpdir:
        mpath = Path(tmpdir) / "tactical_nn.pt"
        pol = TacticalNeuralPolicy(str(mpath), device="cpu")
        assert pol.hidden_dim == 96
        deltas = pol.score_actions(rep.action_features, rep.base_scores)
        assert set(deltas.keys()) == set(rep.action_features.keys())
        for val in deltas.values():
            assert -pol.max_delta <= val <= pol.max_delta
            # Small actor init preserves reasonable Layer-1 rankings
            assert abs(val) < 15.0

        # Integration into analyze_battle_tactics
        rep_nn = analyze_battle_tactics(battle, label_map, nn_policy=pol)
        assert rep_nn.recommended_action in rep_nn.filtered_legal_actions
        assert rep_nn.recommended_action == rep.recommended_action

        # Deterministic & exploratory selection
        ordered = list(rep.action_features.keys())
        act_det, lp_det, val_det = pol.select_action(
            ordered, rep.action_features, rep.base_scores, explore=False
        )
        assert act_det in ordered
        assert math.isfinite(lp_det) and -1.0 <= val_det <= 1.0
        act_exp, lp_exp, _ = pol.select_action(
            ordered, rep.action_features, rep.base_scores, explore=True, temperature=1.0
        )
        assert act_exp in ordered and math.isfinite(lp_exp)
    print("[OK] test_action_feature_extraction_and_nn_integration")


def test_ppo_replay_persistence_snapshot_and_rollback() -> None:
    if not is_torch_available():
        print("[SKIP] PyTorch not installed")
        return

    battle, label_map = _build_sample_battle()
    rep = analyze_battle_tactics(battle, label_map)
    ordered = list(rep.action_features.keys())
    feats = [rep.action_features[a] for a in ordered]
    bases = [rep.base_scores[a] for a in ordered]
    traj = [
        {"features": feats, "base_scores": bases, "chosen_idx": 0},
        {"features": feats, "base_scores": bases, "chosen_idx": 1},
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        mpath = Path(tmpdir) / "tactical_nn.pt"
        pol = TacticalNeuralPolicy(
            str(mpath),
            learning_rate=1e-3,
            update_every=1,
            ppo_epochs=2,
            window_size=10,
            checkpoint_min_window=5,
            rollback_margin=0.15,
            device="cpu",
        )

        # Incomplete battle skipped
        skip = pol.record_episode(trajectory=traj, won=None)
        assert skip["updated"] is False
        assert pol.trained_battles == 0

        # 5 winning episodes -> updates weights + establishes best checkpoint (WR = 1.0)
        for _ in range(5):
            out = pol.record_episode(trajectory=traj, won=True, hp_margin=0.5)
            assert out["updated"] is True
            assert math.isfinite(out["loss"])
        assert pol.generation == 5
        assert pol.best_win_rate == 1.0
        assert mpath.exists()

        # Reload persistence
        reloaded = TacticalNeuralPolicy(str(mpath), device="cpu")
        assert reloaded.generation == 5
        assert reloaded.trained_battles == 5
        assert reloaded.best_win_rate == 1.0

        # Frozen snapshot for Self-Play
        snap = pol.clone_frozen_snapshot(use_best=True)
        assert snap.generation == pol.best_generation
        assert snap.score_actions(rep.action_features, rep.base_scores)

        # Losing streak -> triggers automatic rollback to best_state_dict
        rolled = False
        for _ in range(6):
            res = pol.record_episode(trajectory=traj, won=False, hp_margin=-0.6)
            if res["rolled_back"]:
                rolled = True
                break
        assert rolled is True

        # Corrupt checkpoint fallback
        mpath.write_bytes(b"not a valid torch checkpoint!!!")
        corrupt = TacticalNeuralPolicy(str(mpath), device="cpu")
        assert corrupt.generation == 0
        assert corrupt.trained_battles == 0
    print("[OK] test_ppo_replay_persistence_snapshot_and_rollback")


def test_actor_gradient_health_under_large_base_gap() -> None:
    if not is_torch_available():
        print("[SKIP] PyTorch not installed")
        return

    battle, label_map = _build_sample_battle()
    rep = analyze_battle_tactics(battle, label_map)
    ordered = list(rep.action_features.keys())[:2]
    feats = [rep.action_features[a] for a in ordered]
    # Wide Layer-1 base score gap (90 vs 40) previously saturated softmax & killed actor gradients
    wide_bases = [90.0, 40.0]

    with tempfile.TemporaryDirectory() as tmpdir:
        mpath = Path(tmpdir) / "grad_check.pt"
        pol = TacticalNeuralPolicy(
            str(mpath),
            learning_rate=3e-3,
            update_every=1,
            ppo_epochs=2,
            batch_episodes=4,
            device="cpu",
        )
        init_w = pol.net.actor_out.weight.detach().clone()
        win_traj = [{"features": feats, "base_scores": wide_bases, "chosen_idx": 1}]
        loss_traj = [{"features": feats, "base_scores": wide_bases, "chosen_idx": 0}]
        for i in range(15):
            if i % 2 == 0:
                pol.record_episode(trajectory=win_traj, won=True, hp_margin=0.6, track_window=False, save=False)
            else:
                pol.record_episode(trajectory=loss_traj, won=False, hp_margin=-0.6, track_window=False, save=False)

        delta_w = float((pol.net.actor_out.weight.detach() - init_w).abs().mean().item())
        assert delta_w > 1e-3, f"Actor gradient stalled (delta_w={delta_w})"
        deltas, v_val = pol.evaluate_actions({ordered[0]: feats[0], ordered[1]: feats[1]})
        assert -1.0 <= v_val <= 1.0
        assert deltas[ordered[1]] > deltas[ordered[0]], f"Expected action 1 > action 0, got {deltas}"
    print("[OK] test_actor_gradient_health_under_large_base_gap")


def test_seven_rule_smart_router_and_critic_alarm() -> None:
    # 1. Clear move: with #1 - #2 >= 20 and no switch/wall crisis -> routes to fast_path_action
    me = Pokemon(gen=9, species="garchomp")
    me.set_hp("100/100")
    opp = Pokemon(gen=9, species="magnezone")
    opp.set_hp("100/100")
    eq = Move("earthquake", gen=9)
    surf = Move("surf", gen=9)
    me._moves.moves["earthquake"] = eq
    me._moves.moves["surf"] = surf
    battle_clear = SimpleNamespace(
        turn=3,
        active_pokemon=me,
        opponent_active_pokemon=opp,
        team={"p1a": me},
        opponent_team={"p2a": opp},
        side_conditions={},
        opponent_side_conditions={},
        weather={},
        fields={},
        can_tera=False,
    )
    lm_clear = {"move:earthquake": SingleBattleOrder(eq), "move:surf": SingleBattleOrder(surf)}
    rep_clear = analyze_battle_tactics(battle_clear, lm_clear)
    assert rep_clear.should_think is False
    assert rep_clear.fast_path_action == "move:earthquake"

    # 2. Any #1 switch: or force_switch with >= 2 switches -> fast_path_action == "" (route to LLM)
    blissey = Pokemon(gen=9, species="blissey")
    blissey.set_hp("100/100")
    corv = Pokemon(gen=9, species="corviknight")
    corv.set_hp("100/100")
    battle_fsw = SimpleNamespace(
        turn=4,
        active_pokemon=me,
        opponent_active_pokemon=opp,
        team={"p1a": me, "p1b": blissey, "p1c": corv},
        opponent_team={"p2a": opp},
        side_conditions={},
        opponent_side_conditions={},
        weather={},
        fields={},
        can_tera=False,
    )
    lm_fsw = {"switch:blissey": SingleBattleOrder(blissey), "switch:corviknight": SingleBattleOrder(corv)}
    rep_fsw = analyze_battle_tactics(battle_fsw, lm_fsw)
    assert rep_fsw.fast_path_action == ""

    # 3. Wall/Setup enemy (Florges with spa+1 or Vileplume with strengthsap when best_own_dmg < 45%)
    vile = Pokemon(gen=9, species="vileplume")
    vile.set_hp("100/100")
    vile._moves.moves["strengthsap"] = Move("strengthsap", gen=9)
    me_weak = Pokemon(gen=9, species="whimsicott")
    me_weak.set_hp("100/100")
    mb = Move("moonblast", gen=9)
    me_weak._moves.moves["moonblast"] = mb
    battle_wall = SimpleNamespace(
        turn=5,
        active_pokemon=me_weak,
        opponent_active_pokemon=vile,
        team={"p1a": me_weak},
        opponent_team={"p2a": vile},
        side_conditions={},
        opponent_side_conditions={},
        weather={},
        fields={},
        can_tera=False,
    )
    rep_wall = analyze_battle_tactics(battle_wall, {"move:moonblast": SingleBattleOrder(mb)})
    assert rep_wall.should_think is True
    assert "Setup/Wall" in rep_wall.think_reason

    # 4. Critic V(s) < -0.35 triggers should_think and disables fast_path_action
    class _AlarmPolicy:
        def evaluate_actions(self, feats, base_scores=None):
            return ({k: 0.0 for k in feats}, -0.5)

    rep_alarm = analyze_battle_tactics(battle_clear, lm_clear, nn_policy=_AlarmPolicy())
    assert rep_alarm.should_think is True
    assert rep_alarm.fast_path_action == ""
    assert rep_alarm.nn_value == -0.5
    assert "DL Critic" in rep_alarm.summary_text
    print("[OK] test_seven_rule_smart_router_and_critic_alarm")


def test_domain_isolated_rollback_and_train_infer_alignment() -> None:
    if not is_torch_available():
        print("[SKIP] PyTorch not installed")
        return

    import torch

    battle, label_map = _build_sample_battle()
    rep = analyze_battle_tactics(battle, label_map)
    ordered = list(rep.action_features.keys())
    feats = [rep.action_features[a] for a in ordered]
    bases = [rep.base_scores[a] for a in ordered]
    traj = [
        {"features": feats, "base_scores": bases, "chosen_idx": 0},
        {"features": feats, "base_scores": bases, "chosen_idx": 1},
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        mpath = Path(tmpdir) / "domain_iso.pt"
        pol = TacticalNeuralPolicy(
            str(mpath),
            learning_rate=1e-3,
            update_every=1,
            window_size=12,
            checkpoint_min_window=6,
            rollback_margin=0.15,
            device="cpu",
        )
        # Deterministic local eval establishes 95% best_win_rate in heuristic_eval
        assert pol.update_best_from_eval(0.95, domain="heuristic_eval") is True
        assert pol.best_win_rate == 0.95
        assert pol.best_domain == "heuristic_eval"

        # Playing 12 online Ranked battles at ~58% WR (7W/5L) in live:ladder must NOT roll back
        outcomes = [True, False, True, True, False, True, False, True, True, False, True, False]
        for won in outcomes:
            res = pol.record_episode(
                trajectory=traj,
                won=won,
                hp_margin=0.2 if won else -0.2,
                domain="live:ladder",
                save=False,
            )
            assert res["rolled_back"] is False, f"Unexpected cross-domain rollback: {res}"
        assert pol.window_domain == "live:ladder"
        assert pol.best_win_rate == 0.95
        assert pol.best_domain == "heuristic_eval"

        # Train logits must strictly preserve argmax order of (base_scores + residuals)
        for raw_base in ([90.0, 40.0], [120.0, 80.0, 10.0], [-20.0, -25.0, -50.0]):
            base_t = torch.tensor(raw_base, dtype=torch.float32)
            res_t = torch.tensor([(-18.0 if i == 0 else 22.0) for i in range(len(raw_base))], dtype=torch.float32)
            logits = pol._compute_policy_logits(base_t, res_t, temperature=1.0)
            assert int(torch.argmax(logits).item()) == int(torch.argmax(base_t + res_t).item())

        # select_action(explore=False) must match argmax(base_scores + evaluate_actions)
        deltas, _ = pol.evaluate_actions(rep.action_features, rep.base_scores)
        expected_best = max(ordered, key=lambda a: rep.base_scores[a] + deltas[a])
        chosen_det, _, _ = pol.select_action(ordered, rep.action_features, rep.base_scores, explore=False)
        assert chosen_det == expected_best
    print("[OK] test_domain_isolated_rollback_and_train_infer_alignment")


if __name__ == "__main__":
    test_lazy_torch_import_boundary()
    test_action_feature_extraction_and_nn_integration()
    test_ppo_replay_persistence_snapshot_and_rollback()
    test_actor_gradient_health_under_large_base_gap()
    test_seven_rule_smart_router_and_critic_alarm()
    test_domain_isolated_rollback_and_train_infer_alignment()
    print("ALL TACTICAL NN TESTS PASSED!")
