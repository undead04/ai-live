"""Thread-safe PyTorch Residual Policy-Value RL model over Layer-1 tactical features.

Strictly lazy-imports `torch` so non-RL modes (`--mock`, `--colab-url`) never load PyTorch.
"""

from __future__ import annotations

from collections import deque
import copy
import math
import os
from pathlib import Path
import random
import threading
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple

ACTION_FEATURE_DIM: int = 38
DEFAULT_NN_PATH: str = "saves/tactical_nn.pt"


def is_torch_available() -> bool:
    """Return True if PyTorch can be imported in the current environment."""
    try:
        import torch  # noqa: F401

        return True
    except Exception:
        return False


def _import_torch() -> Tuple[Any, Any, Any]:
    import torch
    import torch.nn as nn
    import torch.nn.functional as F

    return torch, nn, F


def _build_actor_critic_net(
    torch: Any,
    nn: Any,
    F: Any,
    *,
    feature_dim: int = ACTION_FEATURE_DIM,
    hidden_dim: int = 96,
    max_delta: float = 45.0,
) -> Any:
    """Build a permutation-invariant cross-action Actor-Critic residual scorer."""

    class _ResidualTacticalNet(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.feature_dim = int(feature_dim)
            self.hidden_dim = int(hidden_dim)
            self.max_delta = float(max_delta)
            self.encoder = nn.Sequential(
                nn.Linear(self.feature_dim, self.hidden_dim),
                nn.LayerNorm(self.hidden_dim),
                nn.GELU(),
                nn.Linear(self.hidden_dim, self.hidden_dim),
                nn.GELU(),
            )
            self.actor_fc1 = nn.Linear(self.hidden_dim * 3, self.hidden_dim)
            self.actor_out = nn.Linear(self.hidden_dim, 1)
            self.critic = nn.Sequential(
                nn.Linear(self.hidden_dim * 2, self.hidden_dim),
                nn.GELU(),
                nn.Linear(self.hidden_dim, 1),
            )
            # Small final actor layer so an untrained network preserves Layer-1 rankings without killing gradients.
            nn.init.normal_(self.actor_out.weight, mean=0.0, std=0.05)
            nn.init.zeros_(self.actor_out.bias)

        def forward(self, action_feats: Any) -> Tuple[Any, Any]:
            # action_feats: Tensor[K, feature_dim]
            h = self.encoder(action_feats)
            h_mean = h.mean(dim=0, keepdim=True)
            h_max = h.max(dim=0, keepdim=True).values
            ctx = torch.cat([h_mean, h_max], dim=-1)  # [1, 2*H]
            ctx_exp = ctx.expand(h.size(0), -1)
            actor_h = F.gelu(self.actor_fc1(torch.cat([h, ctx_exp], dim=-1)))
            residual = torch.tanh(self.actor_out(actor_h).squeeze(-1)) * self.max_delta
            value = torch.tanh(self.critic(ctx).squeeze(-1)).squeeze(0)
            return residual, value

    return _ResidualTacticalNet()


def _sanitize_feature_vec(vec: Sequence[float], feature_dim: int = ACTION_FEATURE_DIM) -> List[float]:
    """Ensure every feature vector has exact length `feature_dim` and finite floats."""
    out: List[float] = []
    for x in list(vec)[:feature_dim]:
        try:
            v = float(x)
            out.append(v if math.isfinite(v) else 0.0)
        except (TypeError, ValueError):
            out.append(0.0)
    if len(out) < feature_dim:
        out.extend([0.0] * (feature_dim - len(out)))
    return out


class TacticalNeuralPolicy:
    """Thread-safe Residual Actor-Critic policy with Replay Buffer, PPO-Clip updates, and rollback."""

    def __init__(
        self,
        path: str = DEFAULT_NN_PATH,
        *,
        feature_dim: int = ACTION_FEATURE_DIM,
        hidden_dim: int = 96,
        max_delta: float = 45.0,
        logit_scale: float = 0.08,
        learning_rate: float = 3e-4,
        gamma: float = 0.98,
        clip_eps: float = 0.2,
        entropy_coef: float = 0.01,
        ppo_epochs: int = 2,
        update_every: int = 2,
        max_replay_episodes: int = 256,
        batch_episodes: int = 16,
        window_size: int = 20,
        checkpoint_min_window: int = 10,
        rollback_margin: float = 0.15,
        device: str = "auto",
        load_from_disk: bool = True,
    ) -> None:
        torch, nn, F = _import_torch()
        self._torch = torch
        self._nn = nn
        self._F = F

        if device == "auto":
            self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        else:
            self.device = torch.device(device)

        self.path = str(path or DEFAULT_NN_PATH)
        self.feature_dim = int(feature_dim)
        self.hidden_dim = int(hidden_dim)
        self.max_delta = float(max_delta)
        self.logit_scale = float(logit_scale)
        self.learning_rate = max(1e-5, min(1e-2, float(learning_rate)))
        self.gamma = max(0.8, min(0.999, float(gamma)))
        self.clip_eps = max(0.05, min(0.5, float(clip_eps)))
        self.entropy_coef = max(0.0, min(0.1, float(entropy_coef)))
        self.ppo_epochs = max(1, int(ppo_epochs))
        self.update_every = max(1, int(update_every))
        self.batch_episodes = max(1, int(batch_episodes))
        self.window_size = max(5, int(window_size))
        self.checkpoint_min_window = max(4, min(self.window_size, int(checkpoint_min_window)))
        self.rollback_margin = max(0.05, min(0.5, float(rollback_margin)))

        self._lock = threading.RLock()
        self.net = _build_actor_critic_net(
            torch,
            nn,
            F,
            feature_dim=self.feature_dim,
            hidden_dim=self.hidden_dim,
            max_delta=self.max_delta,
        ).to(self.device)
        self.net.eval()
        self.optimizer = torch.optim.Adam(self.net.parameters(), lr=self.learning_rate)

        self.generation: int = 0
        self.trained_battles: int = 0
        self.best_generation: int = 0
        self.best_win_rate: float = 0.0
        self.best_domain: str = ""
        self.window_domain: str = ""
        self.window_best_win_rate: float = 0.0
        self.window_best_generation: int = 0
        self.last_loss: float = 0.0
        self.recent_outcomes: List[int] = []
        self.best_state_dict: Dict[str, Any] = self._clone_state_dict_unlocked()
        self.window_best_state_dict: Dict[str, Any] = self._clone_state_dict_unlocked()

        self._replay: Deque[List[Dict[str, Any]]] = deque(maxlen=max(8, int(max_replay_episodes)))
        self._pending_episodes: int = 0

        if load_from_disk:
            self._load()

    def _clone_state_dict_unlocked(self) -> Dict[str, Any]:
        return {k: v.detach().cpu().clone() for k, v in self.net.state_dict().items()}

    def _load(self) -> None:
        p = Path(self.path)
        if not p.exists():
            return
        try:
            ckpt = self._torch.load(str(p), map_location="cpu", weights_only=False)
            if not isinstance(ckpt, dict):
                return
            if int(ckpt.get("feature_dim", self.feature_dim)) != self.feature_dim:
                return
            if int(ckpt.get("hidden_dim", self.hidden_dim)) != self.hidden_dim:
                return
            state = ckpt.get("state_dict")
            if isinstance(state, dict):
                self.net.load_state_dict(state)
                self.net.to(self.device)
                self.net.eval()
            opt_state = ckpt.get("optimizer_state_dict")
            if isinstance(opt_state, dict):
                try:
                    self.optimizer.load_state_dict(opt_state)
                    for pg in self.optimizer.param_groups:
                        pg["lr"] = self.learning_rate
                except Exception:
                    self.optimizer = self._torch.optim.Adam(self.net.parameters(), lr=self.learning_rate)
            best_sd = ckpt.get("best_state_dict")
            if isinstance(best_sd, dict):
                self.best_state_dict = {k: v.detach().cpu().clone() for k, v in best_sd.items()}
            else:
                self.best_state_dict = self._clone_state_dict_unlocked()
            self.generation = max(0, int(ckpt.get("generation", 0) or 0))
            self.trained_battles = max(0, int(ckpt.get("trained_battles", 0) or 0))
            self.best_generation = max(0, int(ckpt.get("best_generation", 0) or 0))
            b_wr = float(ckpt.get("best_win_rate", 0.0) or 0.0)
            self.best_win_rate = max(0.0, min(1.0, b_wr)) if math.isfinite(b_wr) else 0.0
            default_dom = "heuristic_eval" if self.best_win_rate > 0.0 else ""
            self.best_domain = str(ckpt.get("best_domain") or default_dom)
            self.window_domain = str(ckpt.get("window_domain") or self.best_domain)
            wb_wr = ckpt.get("window_best_win_rate")
            if wb_wr is None:
                self.window_best_win_rate = self.best_win_rate
            else:
                wb_f = float(wb_wr or 0.0)
                self.window_best_win_rate = max(0.0, min(1.0, wb_f)) if math.isfinite(wb_f) else 0.0
            wb_gen = ckpt.get("window_best_generation")
            self.window_best_generation = (
                self.best_generation if wb_gen is None else max(0, int(wb_gen or 0))
            )
            w_best_sd = ckpt.get("window_best_state_dict")
            if isinstance(w_best_sd, dict):
                self.window_best_state_dict = {k: v.detach().cpu().clone() for k, v in w_best_sd.items()}
            else:
                self.window_best_state_dict = {k: v.detach().cpu().clone() for k, v in self.best_state_dict.items()}
            last_l = float(ckpt.get("last_loss", 0.0) or 0.0)
            self.last_loss = last_l if math.isfinite(last_l) else 0.0
            outcomes = ckpt.get("recent_outcomes") or []
            self.recent_outcomes = [1 if int(x) else 0 for x in outcomes][-self.window_size :]
        except Exception:
            # Corrupt or incompatible checkpoint -> safely keep fresh near-zero residual init
            self.generation = 0
            self.trained_battles = 0
            self.best_generation = 0
            self.best_win_rate = 0.0
            self.best_domain = ""
            self.window_domain = ""
            self.window_best_win_rate = 0.0
            self.window_best_generation = 0
            self.last_loss = 0.0
            self.recent_outcomes = []
            self.best_state_dict = self._clone_state_dict_unlocked()
            self.window_best_state_dict = self._clone_state_dict_unlocked()

    def _save_unlocked(self) -> None:
        p = Path(self.path)
        p.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "feature_dim": self.feature_dim,
            "hidden_dim": self.hidden_dim,
            "max_delta": self.max_delta,
            "generation": self.generation,
            "trained_battles": self.trained_battles,
            "best_generation": self.best_generation,
            "best_win_rate": round(self.best_win_rate, 4),
            "best_domain": self.best_domain,
            "window_domain": self.window_domain,
            "window_best_win_rate": round(self.window_best_win_rate, 4),
            "window_best_generation": self.window_best_generation,
            "last_loss": round(self.last_loss, 6),
            "recent_outcomes": list(self.recent_outcomes),
            "state_dict": self._clone_state_dict_unlocked(),
            "best_state_dict": self.best_state_dict,
            "window_best_state_dict": self.window_best_state_dict,
            "optimizer_state_dict": self.optimizer.state_dict(),
        }
        tmp = p.with_suffix(p.suffix + ".tmp")
        self._torch.save(payload, str(tmp))
        os.replace(tmp, p)

    def save(self) -> None:
        """Persist current checkpoint atomically to disk."""
        with self._lock:
            self._save_unlocked()

    def get_status(self) -> Dict[str, Any]:
        """Return evolution metadata for logs and live preview HUD."""
        with self._lock:
            n = len(self.recent_outcomes)
            recent_wr = (sum(self.recent_outcomes) / n) if n > 0 else 0.0
            return {
                "generation": self.generation,
                "trained_battles": self.trained_battles,
                "recent_win_rate": round(recent_wr, 4),
                "recent_window": n,
                "best_win_rate": round(self.best_win_rate, 4),
                "best_generation": self.best_generation,
                "best_domain": self.best_domain,
                "window_domain": self.window_domain,
                "window_best_win_rate": round(self.window_best_win_rate, 4),
                "window_best_generation": self.window_best_generation,
                "last_loss": round(self.last_loss, 6),
                "replay_episodes": len(self._replay),
                "device": str(self.device),
            }

    def _compute_policy_logits(self, base_t: Any, residuals: Any, temperature: float = 1.0) -> Any:
        """Compute normalized policy logits strictly order-aligned with (base_t + residuals)."""
        combined = base_t + residuals
        if base_t.numel() > 1:
            scale = base_t.std(unbiased=False).clamp(min=10.0, max=35.0)
            norm = (combined - combined.mean()) / scale
        else:
            norm = self._torch.zeros_like(combined)
        temp = max(0.05, float(temperature))
        return norm / temp

    def evaluate_actions(
        self,
        action_features: Dict[str, List[float]],
        base_scores: Optional[Dict[str, float]] = None,
    ) -> Tuple[Dict[str, float], float]:
        """Return bounded residual score adjustments and Critic state value V(s) in [-1, 1]."""
        _ = base_scores
        if not action_features:
            return ({}, 0.0)
        labels = list(action_features.keys())
        mat = [_sanitize_feature_vec(action_features[lbl], self.feature_dim) for lbl in labels]
        with self._lock:
            self.net.eval()
            with self._torch.no_grad():
                x = self._torch.tensor(mat, dtype=self._torch.float32, device=self.device)
                residuals, value = self.net(x)
                vals = residuals.detach().cpu().tolist()
                val_scalar = float(value.detach().cpu().item())
        out: Dict[str, float] = {}
        for lbl, val in zip(labels, vals):
            fval = float(val)
            out[lbl] = round(max(-self.max_delta, min(self.max_delta, fval)), 4) if math.isfinite(fval) else 0.0
        v_clean = round(max(-1.0, min(1.0, val_scalar)), 4) if math.isfinite(val_scalar) else 0.0
        return (out, v_clean)

    def score_actions(
        self,
        action_features: Dict[str, List[float]],
        base_scores: Optional[Dict[str, float]] = None,
    ) -> Dict[str, float]:
        """Return bounded residual score adjustments for each legal action."""
        deltas, _ = self.evaluate_actions(action_features, base_scores)
        return deltas

    def select_action(
        self,
        legal_actions: Sequence[str],
        action_features: Dict[str, List[float]],
        base_scores: Dict[str, float],
        *,
        explore: bool = False,
        temperature: float = 1.0,
    ) -> Tuple[str, float, float]:
        """Select an action deterministically (argmax) or stochastically (softmax) and return (action, log_prob, value)."""
        valid = [a for a in legal_actions if a in action_features]
        if not valid:
            fallback = legal_actions[0] if legal_actions else ""
            return (fallback, 0.0, 0.0)

        mat = [_sanitize_feature_vec(action_features[a], self.feature_dim) for a in valid]
        b_list = [float(base_scores.get(a, 0.0) or 0.0) for a in valid]
        temp = max(0.05, float(temperature))

        with self._lock:
            self.net.eval()
            with self._torch.no_grad():
                x = self._torch.tensor(mat, dtype=self._torch.float32, device=self.device)
                base_t = self._torch.tensor(b_list, dtype=self._torch.float32, device=self.device)
                residuals, value = self.net(x)
                combined = base_t + residuals
                logits = self._compute_policy_logits(base_t, residuals, temperature=temp)
                log_probs = self._F.log_softmax(logits, dim=-1)
                if explore and len(valid) > 1:
                    probs = self._F.softmax(logits, dim=-1)
                    idx = int(self._torch.multinomial(probs, num_samples=1).item())
                else:
                    idx = int(self._torch.argmax(combined).item())
                lp = float(log_probs[idx].item())
                val = float(value.item())
        return (valid[idx], lp, val)

    def clone_frozen_snapshot(self, *, use_best: bool = False) -> "TacticalNeuralPolicy":
        """Create an isolated inference-only copy for Self-Play opponents."""
        with self._lock:
            sd = copy.deepcopy(self.best_state_dict if use_best else self._clone_state_dict_unlocked())
            gen = self.best_generation if use_best else self.generation
        snap = TacticalNeuralPolicy(
            path="",
            feature_dim=self.feature_dim,
            hidden_dim=self.hidden_dim,
            max_delta=self.max_delta,
            logit_scale=self.logit_scale,
            learning_rate=self.learning_rate,
            device=str(self.device),
            load_from_disk=False,
        )
        snap.net.load_state_dict(sd)
        snap.net.to(snap.device)
        snap.net.eval()
        snap.generation = gen
        return snap

    def update_best_from_eval(
        self,
        eval_win_rate: float,
        *,
        domain: str = "heuristic_eval",
        save: bool = True,
    ) -> bool:
        """Promote current weights to best_state_dict when external evaluation beats best_win_rate."""
        wr = max(0.0, min(1.0, float(eval_win_rate)))
        dom = str(domain or "heuristic_eval").strip().lower() or "heuristic_eval"
        with self._lock:
            if wr >= self.best_win_rate:
                self.best_win_rate = wr
                self.best_generation = self.generation
                self.best_domain = dom
                self.best_state_dict = self._clone_state_dict_unlocked()
                if save and self.path:
                    self._save_unlocked()
                return True
            return False

    def _compute_old_log_prob_unlocked(
        self,
        features: List[List[float]],
        base_scores: List[float],
        chosen_idx: int,
    ) -> float:
        self.net.eval()
        with self._torch.no_grad():
            x = self._torch.tensor(features, dtype=self._torch.float32, device=self.device)
            base_t = self._torch.tensor(base_scores, dtype=self._torch.float32, device=self.device)
            residuals, _ = self.net(x)
            logits = self._compute_policy_logits(base_t, residuals, temperature=1.0)
            log_probs = self._F.log_softmax(logits, dim=-1)
            return float(log_probs[chosen_idx].item())

    def _run_ppo_update_unlocked(self) -> float:
        if not self._replay:
            return 0.0
        episodes = list(self._replay)
        newest_k = min(len(episodes), max(1, self.update_every))
        selected = episodes[-newest_k:]
        pool = episodes[:-newest_k]
        extra = min(len(pool), max(0, self.batch_episodes - len(selected)))
        if extra > 0:
            selected.extend(random.sample(pool, extra))

        steps: List[Dict[str, Any]] = [st for ep in selected for st in ep]
        if not steps:
            return 0.0

        self.net.train()
        last_loss = 0.0
        for _ in range(self.ppo_epochs):
            random.shuffle(steps)
            actor_terms = []
            critic_terms = []
            ent_terms = []
            adv_raw: List[float] = []
            step_evals = []

            for st in steps:
                x = self._torch.tensor(st["features"], dtype=self._torch.float32, device=self.device)
                base_t = self._torch.tensor(st["base_scores"], dtype=self._torch.float32, device=self.device)
                residuals, value = self.net(x)
                logits = self._compute_policy_logits(base_t, residuals, temperature=1.0)
                log_probs = self._F.log_softmax(logits, dim=-1)
                probs = self._F.softmax(logits, dim=-1)
                chosen_idx = int(st["chosen_idx"])
                new_lp = log_probs[chosen_idx]
                ret = float(st["return"])
                adv_val = ret - float(value.detach().item())
                adv_raw.append(adv_val)
                step_evals.append((new_lp, float(st["old_log_prob"]), value, ret, probs, log_probs))

            if len(adv_raw) > 1:
                mean_a = sum(adv_raw) / len(adv_raw)
                var_a = sum((a - mean_a) ** 2 for a in adv_raw) / len(adv_raw)
                std_a = math.sqrt(var_a) + 1e-6
                norm_advs = [(a - mean_a) / std_a for a in adv_raw]
            else:
                norm_advs = adv_raw

            for (new_lp, old_lp, value, ret, probs, log_probs), adv in zip(step_evals, norm_advs):
                ratio = self._torch.exp(self._torch.clamp(new_lp - old_lp, -5.0, 5.0))
                adv_t = self._torch.tensor(adv, dtype=self._torch.float32, device=self.device)
                surr1 = ratio * adv_t
                surr2 = self._torch.clamp(ratio, 1.0 - self.clip_eps, 1.0 + self.clip_eps) * adv_t
                actor_terms.append(-self._torch.minimum(surr1, surr2))
                ret_t = self._torch.tensor(ret, dtype=self._torch.float32, device=self.device)
                critic_terms.append((value - ret_t) ** 2)
                ent_terms.append(-(probs * log_probs).sum())

            loss = (
                self._torch.stack(actor_terms).mean()
                + 0.25 * self._torch.stack(critic_terms).mean()
                - self.entropy_coef * self._torch.stack(ent_terms).mean()
            )
            if self._torch.isfinite(loss):
                self.optimizer.zero_grad()
                loss.backward()
                self._nn.utils.clip_grad_norm_(self.net.parameters(), max_norm=0.5)
                self.optimizer.step()
                last_loss = float(loss.detach().item())

        self.net.eval()
        self.generation += 1
        self.last_loss = last_loss
        return last_loss

    def record_episode(
        self,
        *,
        trajectory: Sequence[Dict[str, Any]],
        won: Optional[bool],
        hp_margin: float = 0.0,
        track_window: bool = True,
        domain: str = "default",
        save: bool = True,
    ) -> Dict[str, Any]:
        """Store an episode in the Replay Buffer, run PPO-Clip when due, and guard with rollback."""
        if won is None:
            return {
                "updated": False,
                "rolled_back": False,
                "generation": self.generation,
                "trained_battles": self.trained_battles,
                "loss": self.last_loss,
            }

        margin = float(hp_margin) if math.isfinite(float(hp_margin)) else 0.0
        margin = max(-1.0, min(1.0, margin))
        terminal_reward = (0.65 + 0.35 * max(0.0, margin)) if won else (-0.65 + 0.35 * min(0.0, margin))

        with self._lock:
            cleaned_steps: List[Dict[str, Any]] = []
            raw_steps = list(trajectory or [])
            total_steps = len(raw_steps)
            for idx, st in enumerate(raw_steps):
                feats_raw = st.get("features") or []
                base_raw = st.get("base_scores") or []
                if not feats_raw or len(feats_raw) != len(base_raw):
                    continue
                chosen_idx = int(st.get("chosen_idx", 0))
                if chosen_idx < 0 or chosen_idx >= len(feats_raw):
                    continue
                if len(feats_raw) <= 1:
                    continue  # Single forced action carries zero policy gradient
                feats = [_sanitize_feature_vec(f, self.feature_dim) for f in feats_raw]
                base_s = [float(b) if math.isfinite(float(b)) else 0.0 for b in base_raw]
                old_lp = st.get("old_log_prob")
                if old_lp is None or not math.isfinite(float(old_lp)):
                    old_lp = self._compute_old_log_prob_unlocked(feats, base_s, chosen_idx)
                disc_ret = terminal_reward * (self.gamma ** (total_steps - 1 - idx))
                cleaned_steps.append(
                    {
                        "features": feats,
                        "base_scores": base_s,
                        "chosen_idx": chosen_idx,
                        "old_log_prob": float(old_lp),
                        "return": float(disc_ret),
                    }
                )

            if cleaned_steps:
                self._replay.append(cleaned_steps)
                self._pending_episodes += 1

            self.trained_battles += 1
            updated = False
            loss_val = self.last_loss
            if self._pending_episodes >= self.update_every and len(self._replay) > 0:
                loss_val = self._run_ppo_update_unlocked()
                self._pending_episodes = 0
                updated = True

            rolled_back = False
            dom = str(domain or "default").strip().lower() or "default"
            if track_window:
                if self.window_domain and self.window_domain != dom:
                    self.window_domain = dom
                    self.recent_outcomes.clear()
                    self.window_best_win_rate = 0.0
                    self.window_best_generation = self.generation
                    self.window_best_state_dict = self._clone_state_dict_unlocked()
                elif not self.window_domain:
                    self.window_domain = dom

                self.recent_outcomes.append(1 if won else 0)
                if len(self.recent_outcomes) > self.window_size:
                    self.recent_outcomes = self.recent_outcomes[-self.window_size :]
                if len(self.recent_outcomes) >= self.checkpoint_min_window:
                    recent_wr = sum(self.recent_outcomes) / len(self.recent_outcomes)
                    if self.window_best_win_rate <= 0.0 or recent_wr >= self.window_best_win_rate:
                        self.window_best_win_rate = recent_wr
                        self.window_best_generation = self.generation
                        self.window_best_state_dict = self._clone_state_dict_unlocked()
                        if self.best_domain in ("", dom) and recent_wr >= self.best_win_rate:
                            self.best_win_rate = recent_wr
                            self.best_generation = self.generation
                            self.best_domain = dom
                            self.best_state_dict = self._clone_state_dict_unlocked()
                    elif recent_wr < (self.window_best_win_rate - self.rollback_margin):
                        self.net.load_state_dict(self.window_best_state_dict)
                        self.net.to(self.device)
                        self.net.eval()
                        self.optimizer = self._torch.optim.Adam(self.net.parameters(), lr=self.learning_rate)
                        self.recent_outcomes.clear()
                        rolled_back = True

            if save and self.path and (updated or rolled_back):
                self._save_unlocked()

            return {
                "updated": updated,
                "rolled_back": rolled_back,
                "generation": self.generation,
                "trained_battles": self.trained_battles,
                "best_win_rate": round(self.best_win_rate, 4),
                "best_generation": self.best_generation,
                "window_best_win_rate": round(self.window_best_win_rate, 4),
                "window_best_generation": self.window_best_generation,
                "window_domain": self.window_domain,
                "loss": round(loss_val, 6),
                "steps_recorded": len(cleaned_steps),
            }
