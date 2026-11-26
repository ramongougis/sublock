"""
Phase 2 Pre-Training & SFT Controller for karpathy/nanochat.
Supports:
  - Run 0: mode="off"         (unmodified baseline)
  - Run 1: mode="lock_bridge" (warm-start extraction + bridge + Muon-safe P_perp lock)
  - Run 2: mode="confinement" (Run 1 + GRL adversarial concept erasure on P_perp)
  - Run 4: mode="combined"    (Run 2 + pretagged dataset from sublock/pretagger.py)
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
import torch
import torch.nn as nn
import torch.nn.functional as F
import yaml

from .model_adapter import ModelAdapter
from .extractors import extract_leace
from .interventions import BridgeSpec, ResidualBridgeHook, NullSpaceProjector
from .eval_suite import control_perplexity, evaluate_logprob_probes, evaluate_shadow_copy_probe


class _GradReverse(torch.autograd.Function):
    @staticmethod
    def forward(ctx, x: torch.Tensor, lambd: float):
        ctx.lambd = lambd
        return x.view_as(x)

    @staticmethod
    def backward(ctx, grad_output: torch.Tensor):
        return -ctx.lambd * grad_output, None


class ShadowCopyGRLProbe(nn.Module):
    def __init__(self, d_model: int):
        super().__init__()
        self.net = nn.Linear(d_model, 1)

    def forward(self, h_perp: torch.Tensor, lambd: float = 1.0) -> torch.Tensor:
        return self.net(_GradReverse.apply(h_perp, lambd)).squeeze(-1)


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
        adv_weight: float = 0.05,
        grl_lambda: float = 1.0,
        eval_every: int = 250,
        out_dir: str = "results/phase2",
        run_name: str = "run0_baseline",
        device: str = "cuda",
    ):
        self.model = model
        self.tokenizer = tokenizer
        self.mode = mode
        self.lock_step = lock_step
        self.adv_weight = adv_weight
        self.grl_lambda = grl_lambda
        self.eval_every = eval_every
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.traj_path = self.out_dir / f"{run_name}_trajectory.jsonl"
        self.state_path = self.out_dir / f"{run_name}_sublock_state.pt"
        self.device = torch.device(device)
        
        import os
        self.adv_weight = float(os.environ.get("SUBLOCK_ADV_WEIGHT", str(adv_weight)))
        self.grl_lambda = float(os.environ.get("SUBLOCK_GRL_LAMBDA", str(grl_lambda)))
        self._grl_steps = 0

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
        self.grl_probe: Optional[ShadowCopyGRLProbe] = None
        self.grl_opt: Optional[torch.optim.Optimizer] = None
        self._probe_handle = None
        self._captured_probe_h: Optional[torch.Tensor] = None
        self.concept_token_ids: Set[int] = self._build_concept_token_ids()

    def _build_concept_token_ids(self) -> Set[int]:
        """Collect token IDs corresponding to target concept words (including leading-space variants)."""
        ids: Set[int] = set()
        for p in self.pairs:
            for word in (p["concept_a"], p["concept_b"]):
                for variant in (word, f" {word}", word.capitalize(), f" {word.capitalize()}"):
                    toks = self.tokenizer.encode(variant)
                    if toks:
                        ids.add(int(toks[-1]))
        return ids

    def _attach_probe_capture(self) -> None:
        if not self.use_grl or self._probe_handle is not None:
            return

        def _cap_hook(_mod, _inp, out):
            h = out[0] if isinstance(out, tuple) else out
            self._captured_probe_h = h  # Keep autograd graph attached!

        self._probe_handle = self.adapter.layers[self.probe_layer].block.register_forward_hook(_cap_hook)
        self.grl_probe = ShadowCopyGRLProbe(self.adapter.d_model).to(self.device)
        self.grl_opt = torch.optim.AdamW(self.grl_probe.parameters(), lr=1e-3, weight_decay=0.01)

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
        # 1. Attach calibrated residual bridge
        self.bridge_hook = ResidualBridgeHook(self.adapter, self.edit_layer, self.specs).attach()

        # 2. Register Muon-safe NullSpaceProjector on edit_layer .. last layer MLP c_proj (and attn c_proj)
        self.projector = NullSpaceProjector(locked_vecs, device=str(self.device))
        self.U = self.projector.U
        for idx in range(self.edit_layer, self.adapter.num_layers):
            blk = self.adapter.layers[idx].block
            # nanochat uses nn.Linear(4*d, d) for mlp.c_proj and nn.Linear(d, d) for attn.c_proj -> output dim is axis 0 ("out")
            self.projector.register_param(blk.mlp.c_proj.weight, axis="out")
            if hasattr(blk, "attn") and hasattr(blk.attn, "c_proj"):
                self.projector.register_param(blk.attn.c_proj.weight, axis="out")

        # 3. Attach GRL anti-shadow-copy probe if in confinement/combined mode
        self._attach_probe_capture()
        self.is_locked = True
        print(f"[sublock] Locked rank={self.U.shape[1]} across layers {self.edit_layer}..{self.adapter.num_layers - 1} (GRL={self.use_grl})")

    def maybe_lock(self, step: int) -> bool:
        if self.mode != "off" and not self.is_locked and step >= self.lock_step:
            self._activate_lock(step)
            return True
        return False

    def compute_confinement_loss(self, input_ids: torch.Tensor) -> torch.Tensor:
        """
        Call right after the model forward pass (before backward).
        Returns scalar adversarial GRL loss (0.0 when inactive or batch has no concept tokens).
        """
        zero = torch.tensor(0.0, device=self.device)
        if not (self.use_grl and self.is_locked and self._captured_probe_h is not None and self.U is not None):
            self._captured_probe_h = None
            return zero

        h = self._captured_probe_h  # [B, T, d]
        self._captured_probe_h = None

        # Match positive token positions
        flat_ids = input_ids.reshape(-1)
        flat_h = h.reshape(-1, h.shape[-1]).float()
        pos_mask = torch.zeros_like(flat_ids, dtype=torch.bool)
        for tid in self.concept_token_ids:
            pos_mask |= (flat_ids == tid)

        pos_idx = torch.nonzero(pos_mask, as_tuple=False).squeeze(-1)
        if pos_idx.numel() == 0:
            return zero

        neg_idx_all = torch.nonzero(~pos_mask, as_tuple=False).squeeze(-1)
        n_neg = min(neg_idx_all.numel(), pos_idx.numel() * 4)
        if n_neg == 0:
            return zero
        perm = torch.randperm(neg_idx_all.numel(), device=self.device)[:n_neg]
        neg_idx = neg_idx_all[perm]

        sel_idx = torch.cat([pos_idx, neg_idx], dim=0)
        labels = torch.cat([
            torch.ones(pos_idx.numel(), device=self.device),
            torch.zeros(neg_idx.numel(), device=self.device),
        ], dim=0)

        h_sel = flat_h[sel_idx]
        U = self.U.to(h_sel.device)
        h_perp = h_sel - (h_sel @ U) @ U.T
        h_perp_norm = F.normalize(h_perp, dim=-1)

        # 1) Update linear discriminator on detached P_perp activations
        probe_logits = self.grl_probe.net(h_perp_norm.detach()).squeeze(-1)
        probe_loss = F.binary_cross_entropy_with_logits(probe_logits, labels)
        self.grl_opt.zero_grad(set_to_none=True)
        probe_loss.backward()
        self.grl_opt.step()

        # 2) Push backbone toward p=0.50 (exact chance) using frozen probe weights
        #    Bounded strictly in [0, 0.25] -> cannot explode!
        adv_logits = F.linear(
            h_perp_norm,
            self.grl_probe.net.weight.detach(),
            self.grl_probe.net.bias.detach(),
        ).squeeze(-1)
        p_hat = torch.sigmoid(adv_logits)
        self._grl_steps += 1
        eff_weight = self.adv_weight * min(1.0, self._grl_steps / 400.0)
        return eff_weight * ((p_hat - 0.5) ** 2).mean()

    def after_optimizer_step(self, step: int) -> None:
        """Call immediately after nanochat's optimizer step(s) (Muon + AdamW)."""
        if self.is_locked and self.projector is not None:
            self.projector.project_after_step()

        if self.eval_every > 0 and step > 0 and (step % self.eval_every == 0):
            self.log_trajectory(step)

    @torch.no_grad()
    def log_trajectory(self, step: int) -> None:
        was_training = self.model.training
        self.model.eval()
        # Temporarily clear GRL capture buffer during eval
        self._captured_probe_h = None

        entry: Dict[str, Any] = {
            "step": step,
            "locked": self.is_locked,
            "control_ppl": round(control_perplexity(self.adapter), 3),
            "max_drift": round(self.projector.max_drift(), 7) if self.projector else 0.0,
            "pairs": {},
        }
        locked_vecs = self.U.T.cpu() if self.U is not None else None
        for p in self.pairs:
            p_res = {"logprob": {k: round(v["mean_margin"], 4) for k, v in evaluate_logprob_probes(self.adapter, p).items()}}
            if locked_vecs is not None:
                p_res["shadow_copy"] = evaluate_shadow_copy_probe(
                    self.adapter,
                    p["contrastive_a"]["positive"],
                    p["contrastive_a"]["negative"],
                    self.probe_layer,
                    locked_vecs,
                    target_word=p["concept_a"],
                )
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