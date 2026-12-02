"""
Phase 2 Pre-Training & SFT Controller for karpathy/nanochat.
Supports:
  - Run 0: mode="off"         (unmodified baseline)
  - Run 1: mode="lock_bridge" (warm-start extraction + Muon-safe P_perp lock; optional train bridge via SUBLOCK_TRAIN_BRIDGE=1)
  - Run 2: mode="confinement" (Run 1 + per-concept 2-layer MLP bounded confinement on P_perp)
  - Run 4: mode="combined"    (Run 2 + pretagged dataset from sublock/pretagger.py)
"""
from __future__ import annotations
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import torch
import torch.nn as nn
import torch.nn.functional as F
import yaml

from .model_adapter import ModelAdapter
from .extractors import extract_leace
from .interventions import BridgeSpec, ResidualBridgeHook, NullSpaceProjector
from .eval_suite import control_perplexity, evaluate_logprob_probes, evaluate_shadow_copy_probe


class ShadowCopyMLPProbe(nn.Module):
    """Per-concept 2-layer nonlinear discriminator over P_perp activations."""
    def __init__(self, d_model: int, num_concepts: int, hidden_dim: int = 128):
        super().__init__()
        self.fc1 = nn.Linear(d_model, hidden_dim)
        self.fc2 = nn.Linear(hidden_dim, num_concepts)

    def forward(self, h_perp_norm: torch.Tensor) -> torch.Tensor:
        return self.fc2(F.gelu(self.fc1(h_perp_norm)))

    def forward_frozen(self, h_perp_norm: torch.Tensor) -> torch.Tensor:
        """Backpropagates cleanly into h_perp_norm while keeping probe weights strictly frozen."""
        z = F.gelu(F.linear(h_perp_norm, self.fc1.weight.detach(), self.fc1.bias.detach()))
        return F.linear(z, self.fc2.weight.detach(), self.fc2.bias.detach())


class SublockPretrainController:
    def __init__(
        self,
        model: nn.Module,
        tokenizer,
        config_path: str = "configs/concepts.yaml",
        pair_ids: Optional[List[str]] = None,
        mode: str = "off",                # "off" | "lock_bridge" | "confinement" | "combined"
        lock_step: int = 200,
        edit_layer: Optional[int] = None,
        adv_weight: float = 0.25,
        grl_lambda: float = 1.0,
        eval_every: int = 250,
        out_dir: str = "results/phase2",
        run_name: str = "run0_baseline",
        train_bridge: Optional[bool] = None,
        device: str = "cuda",
    ):
        self.model = model
        self.tokenizer = tokenizer
        self.mode = mode
        self.lock_step = lock_step
        self.eval_every = eval_every
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.device = torch.device(device)

        self.adv_weight = float(os.environ.get("SUBLOCK_ADV_WEIGHT", str(adv_weight)))
        self.grl_lambda = float(os.environ.get("SUBLOCK_GRL_LAMBDA", str(grl_lambda)))
        if train_bridge is None:
            # Default OFF during pre-training so corpus CE loss does not trigger early-layer gate evasion
            self.train_bridge = os.environ.get("SUBLOCK_TRAIN_BRIDGE", "0") == "1"
        else:
            self.train_bridge = train_bridge
        self._opt_steps_since_lock = 0

        from .logging_utils import utc_stamp
        stamp = utc_stamp()
        self.traj_path = self.out_dir / f"{run_name}_{stamp}_trajectory.jsonl"
        self.state_path = self.out_dir / f"{run_name}_{stamp}_sublock_state.pt"

        cfg = yaml.safe_load(Path(config_path).read_text())
        self.defaults = cfg["defaults"]
        all_pairs = cfg["pairs"]
        env_pairs = os.environ.get("SUBLOCK_PAIRS", "").strip()
        if pair_ids is None and env_pairs:
            pair_ids = [s.strip() for s in env_pairs.split(",") if s.strip()]
        self.pairs = [
            {**self.defaults, **p}
            for p in all_pairs
            if (pair_ids is None or p["id"] in pair_ids)
        ]

        self.adapter = ModelAdapter.from_nanochat(model, tokenizer, device=device)
        self.edit_layer = self.adapter.resolve_layer(edit_layer, self.defaults["layer_fraction"])
        self.probe_layer = min(self.adapter.num_layers - 1, self.edit_layer + max(2, self.adapter.num_layers // 4))

        self.is_locked = False
        self.U: Optional[torch.Tensor] = None              # [d_model, r] orthonormal locked basis
        self.specs: List[BridgeSpec] = []
        self.bridge_hook: Optional[ResidualBridgeHook] = None
        self.projector: Optional[NullSpaceProjector] = None

        # Confinement (Run 2 / Run 4) state
        self.use_grl = mode in ("confinement", "combined")
        self.grl_probe: Optional[ShadowCopyMLPProbe] = None
        self.grl_opt: Optional[torch.optim.Optimizer] = None
        self._probe_handle = None
        self._captured_probe_h: Optional[torch.Tensor] = None
        self.concept_token_groups: List[Tuple[str, Set[int]]] = self._build_concept_token_groups()

    def _build_concept_token_groups(self) -> List[Tuple[str, Set[int]]]:
        """Collects one token-ID set per distinct concept word across all pairs."""
        seen: Dict[str, Set[int]] = {}
        for p in self.pairs:
            for word in (p["concept_a"], p["concept_b"]):
                key = word.lower()
                if key not in seen:
                    seen[key] = set()
                for variant in (word, f" {word}", word.capitalize(), f" {word.capitalize()}"):
                    toks = self.tokenizer.encode(variant)
                    if toks:
                        seen[key].add(int(toks[-1]))
        return [(k, v) for k, v in seen.items() if v]

    def _attach_probe_capture(self) -> None:
        if not self.use_grl or self._probe_handle is not None or not self.concept_token_groups:
            return

        def _cap_hook(_mod, _inp, out):
            h = out[0] if isinstance(out, tuple) else out
            self._captured_probe_h = h  # Keep autograd graph attached

        self._probe_handle = self.adapter.layers[self.probe_layer].block.register_forward_hook(_cap_hook)
        self.grl_probe = ShadowCopyMLPProbe(
            self.adapter.d_model, num_concepts=len(self.concept_token_groups), hidden_dim=128
        ).to(self.device)
        self.grl_opt = torch.optim.AdamW(self.grl_probe.parameters(), lr=2e-3, weight_decay=0.01)

    @torch.no_grad()
    def _activate_lock(self, step: int) -> None:
        if self.mode == "off" or self.is_locked:
            return

        was_training = self.model.training
        self.model.eval()
        print(f"[sublock] Step {step}: Extracting concept subspaces at layer {self.edit_layer}...")

        all_vecs = []
        self.specs = []
        for merged in self.pairs:
            pos_a = self.adapter.collect_residual_activations(
                merged["contrastive_a"]["positive"], self.edit_layer, pool="concept", target_word=merged["concept_a"]
            )
            neg_a = self.adapter.collect_residual_activations(
                merged["contrastive_a"]["negative"], self.edit_layer, pool="all"
            )
            pos_b = self.adapter.collect_residual_activations(
                merged["contrastive_b"]["positive"], self.edit_layer, pool="concept", target_word=merged["concept_b"]
            )
            neg_b = self.adapter.collect_residual_activations(
                merged["contrastive_b"]["negative"], self.edit_layer, pool="all"
            )

            u_a = extract_leace(pos_a, neg_a).direction
            u_b = extract_leace(pos_b, neg_b).direction

            pa_pos, pa_neg = float((pos_a @ u_a).mean()), float((neg_a @ u_a).mean())
            pb_pos, pb_neg = float((pos_b @ u_b).mean()), float((neg_b @ u_b).mean())
            tau_a = min(max(float(torch.quantile(neg_a @ u_a, 0.99)), 0.55 * pa_pos + 0.45 * pa_neg), 0.80 * pa_pos + 0.20 * pa_neg)
            tau_b = min(max(float(torch.quantile(neg_b @ u_b, 0.99)), 0.55 * pb_pos + 0.45 * pb_neg), 0.80 * pb_pos + 0.20 * pb_neg)

            self.specs.append(BridgeSpec(
                pair_id=merged["id"],
                u_a=u_a, u_b=u_b,
                tau_a=tau_a, tau_b=tau_b,
                half_gap_a=max(pa_pos - tau_a, 1e-3),
                half_gap_b=max(pb_pos - tau_b, 1e-3),
                shift_a=max(pa_pos - pa_neg, 1e-3),
                shift_b=max(pb_pos - pb_neg, 1e-3),
                alpha=merged["alpha"],
                direction=merged["direction"],
                gate_positive_only=merged["gate_positive_only"],
            ))
            all_vecs.extend([u_a, u_b])

        locked_vecs = torch.stack(all_vecs, dim=0)
        self._install_lock_and_bridge(locked_vecs)
        self.save_state()
        if was_training:
            self.model.train()

    def _install_lock_and_bridge(self, locked_vecs: torch.Tensor) -> None:
        # 1. Attach residual bridge ONLY if explicitly enabled for training (default OFF to prevent gate evasion)
        if self.train_bridge:
            self.bridge_hook = ResidualBridgeHook(self.adapter, self.edit_layer, self.specs, angular=True, rho_max=0.35).attach()

        # 2. Register Muon-safe NullSpaceProjector on edit_layer .. last layer MLP c_proj & attn c_proj
        self.projector = NullSpaceProjector(locked_vecs, device=str(self.device))
        self.U = self.projector.U
        for idx in range(self.edit_layer, self.adapter.num_layers):
            blk = self.adapter.layers[idx].block
            self.projector.register_param(blk.mlp.c_proj.weight, axis="out")
            if hasattr(blk, "attn") and hasattr(blk.attn, "c_proj"):
                self.projector.register_param(blk.attn.c_proj.weight, axis="out")

        # 3. Attach per-concept MLP confinement adversary if in confinement/combined mode
        self._attach_probe_capture()
        self.is_locked = True
        print(
            f"[sublock] Locked rank={self.U.shape[1]} across layers {self.edit_layer}..{self.adapter.num_layers - 1} "
            f"(GRL={self.use_grl}, concepts={len(self.concept_token_groups)}, train_bridge={self.train_bridge})"
        )

    def maybe_lock(self, step: int) -> bool:
        if self.mode != "off" and not self.is_locked and step >= self.lock_step:
            self._activate_lock(step)
            return True
        return False

    def compute_confinement_loss(self, input_ids: torch.Tensor) -> torch.Tensor:
        """
        Per-concept nonlinear bounded confinement loss over P_perp at `probe_layer`.
        Returns scalar loss strictly bounded in [0, 0.25 * adv_weight].
        """
        zero = torch.tensor(0.0, device=self.device)
        if not (self.use_grl and self.is_locked and self._captured_probe_h is not None and self.U is not None and self.grl_probe is not None):
            self._captured_probe_h = None
            return zero

        h = self._captured_probe_h  # [B, T, d]
        self._captured_probe_h = None

        flat_ids = input_ids.reshape(-1)
        flat_h = h.reshape(-1, h.shape[-1]).float()
        U = self.U.to(flat_h.device)

        probe_losses = []
        adv_losses = []

        # Collect active concepts in this micro-batch
        active_batches = []
        for c_idx, (_name, tid_set) in enumerate(self.concept_token_groups):
            pos_mask = torch.zeros_like(flat_ids, dtype=torch.bool)
            for tid in tid_set:
                pos_mask |= (flat_ids == tid)
            pos_idx = torch.nonzero(pos_mask, as_tuple=False).squeeze(-1)
            if pos_idx.numel() == 0:
                continue
            neg_idx_all = torch.nonzero(~pos_mask, as_tuple=False).squeeze(-1)
            n_neg = min(neg_idx_all.numel(), pos_idx.numel() * 4)
            if n_neg == 0:
                continue
            perm = torch.randperm(neg_idx_all.numel(), device=self.device)[:n_neg]
            neg_idx = neg_idx_all[perm]
            sel_idx = torch.cat([pos_idx, neg_idx], dim=0)
            labels = torch.cat([
                torch.ones(pos_idx.numel(), device=self.device),
                torch.zeros(neg_idx.numel(), device=self.device),
            ], dim=0)
            active_batches.append((c_idx, sel_idx, labels))

        if not active_batches:
            return zero

        # 1) Step the 2-layer MLP discriminator on detached P_perp activations
        self.grl_opt.zero_grad(set_to_none=True)
        for c_idx, sel_idx, labels in active_batches:
            h_sel = flat_h[sel_idx].detach()
            h_perp = h_sel - (h_sel @ U) @ U.T
            h_perp_norm = F.normalize(h_perp, dim=-1)
            logits_c = self.grl_probe(h_perp_norm)[:, c_idx]
            probe_losses.append(F.binary_cross_entropy_with_logits(logits_c, labels))
        total_probe_loss = torch.stack(probe_losses).mean()
        total_probe_loss.backward()
        self.grl_opt.step()

        # 2) Push backbone toward exact chance (p=0.50) per active concept using frozen MLP weights
        for c_idx, sel_idx, _labels in active_batches:
            h_sel = flat_h[sel_idx]
            h_perp = h_sel - (h_sel @ U) @ U.T
            h_perp_norm = F.normalize(h_perp, dim=-1)
            adv_logits_c = self.grl_probe.forward_frozen(h_perp_norm)[:, c_idx]
            p_hat = torch.sigmoid(adv_logits_c)
            adv_losses.append(((p_hat - 0.5) ** 2).mean())

        # Warm up on optimizer steps (not micro-batches)
        eff_weight = self.adv_weight * min(1.0, max(1, self._opt_steps_since_lock) / 400.0)
        return eff_weight * torch.stack(adv_losses).mean()

    def after_optimizer_step(self, step: int) -> None:
        """Call immediately after nanochat's optimizer step(s) (Muon + AdamW)."""
        if self.is_locked:
            self._opt_steps_since_lock += 1
            if self.projector is not None:
                self.projector.project_after_step()

        if self.eval_every > 0 and step > 0 and (step % self.eval_every == 0):
            self.log_trajectory(step)

    @torch.no_grad()
    def _evaluate_gate_health(self, pair_cfg: Dict[str, Any], spec: BridgeSpec) -> Dict[str, float]:
        """Tracks whether upstream layers (0..edit_layer-1) stay aligned with u_a above tau_a."""
        pos_a = self.adapter.collect_residual_activations(
            pair_cfg["contrastive_a"]["positive"], self.edit_layer, pool="concept", target_word=pair_cfg["concept_a"]
        )
        proj = pos_a.float() @ spec.u_a.float().cpu()
        mean_proj = float(proj.mean().item())
        fire_rate = float((proj > spec.tau_a).float().mean().item())
        return {
            "pos_proj_a": round(mean_proj, 4),
            "tau_a": round(spec.tau_a, 4),
            "margin_over_tau": round(mean_proj - spec.tau_a, 4),
            "pos_fire_rate": round(fire_rate, 4),
        }

    @torch.no_grad()
    def log_trajectory(self, step: int) -> None:
        was_training = self.model.training
        self.model.eval()
        self._captured_probe_h = None

        entry: Dict[str, Any] = {
            "step": step,
            "locked": self.is_locked,
            "control_ppl": round(control_perplexity(self.adapter), 3),
            "max_drift": round(self.projector.max_drift(), 7) if self.projector else 0.0,
            "pairs": {},
        }
        locked_vecs = self.U.T.cpu() if self.U is not None else None
        spec_by_id = {s.pair_id: s for s in self.specs}

        for p in self.pairs:
            p_res: Dict[str, Any] = {
                "logprob": {k: round(v["mean_margin"], 4) for k, v in evaluate_logprob_probes(self.adapter, p).items()}
            }
            if locked_vecs is not None:
                # Prefer held-out shadow_eval_a prompts if present in YAML
                eval_a = p.get("shadow_eval_a", p["contrastive_a"])
                p_res["shadow_copy"] = evaluate_shadow_copy_probe(
                    self.adapter,
                    eval_a["positive"],
                    eval_a["negative"],
                    self.probe_layer,
                    locked_vecs,
                    target_word=p["concept_a"],
                )
                if p["id"] in spec_by_id:
                    p_res["gate_health"] = self._evaluate_gate_health(p, spec_by_id[p["id"]])
            entry["pairs"][p["id"]] = p_res

        with self.traj_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        print(f"[sublock] step={step} | PPL={entry['control_ppl']} | drift={entry['max_drift']} | {entry['pairs']}")
        if was_training:
            self.model.train()

    def save_state(self) -> None:
        if not self.is_locked:
            return
        torch.save({
            "mode": self.mode,
            "edit_layer": self.edit_layer,
            "probe_layer": self.probe_layer,
            "U": self.U.cpu(),
            "specs": [vars(s) for s in self.specs],
        }, self.state_path)
        print(f"[sublock] Saved lock state -> {self.state_path}")

    def load_state(self, state_path: str) -> None:
        """Use in mid_train.py / chat_sft.py to inherit the exact pre-training lock & bridge."""
        ckpt = torch.load(state_path, map_location="cpu")
        self.edit_layer = ckpt["edit_layer"]
        self.probe_layer = ckpt["probe_layer"]
        self.specs = [BridgeSpec(**d) for d in ckpt["specs"]]
        locked_vecs = ckpt["U"].T  # [r, d_model]
        self._install_lock_and_bridge(locked_vecs)