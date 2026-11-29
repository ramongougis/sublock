"""Relational bridges (Residual & ROME MLP rank-1) and Muon/AdamW-safe Null-Space Projector."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import torch
import torch.nn as nn
from .model_adapter import ModelAdapter


@dataclass
class BridgeSpec:
    pair_id: str
    u_a: torch.Tensor            # Unit vector [d_model]
    u_b: torch.Tensor            # Unit vector [d_model]
    tau_a: float = 0.0           # Activation threshold for A (midpoint of pos/neg)
    tau_b: float = 0.0           # Activation threshold for B
    half_gap_a: float = 1.0      # (pos_proj_a - tau_a)
    half_gap_b: float = 1.0      # (pos_proj_b - tau_b)
    shift_a: float = 1.0         # Full natural shift (pos_proj_a - neg_proj_a)
    shift_b: float = 1.0         # Full natural shift (pos_proj_b - neg_proj_b)
    alpha: float = 1.5
    direction: str = "a_to_b"    # "a_to_b" | "bidirectional"
    gate_positive_only: bool = True


class ResidualBridgeHook:
    """
    Calibrated residual bridge:
      strength_a(h) = ReLU(h · u_a - tau_a) / half_gap_a
      delta_h       = alpha * strength_a(h) * shift_b * u_b
    Tracks firing diagnostics so silent zero-delta bugs are impossible.
    """
    def __init__(self, adapter: ModelAdapter, layer_idx: int, specs: List[BridgeSpec], track_stats: bool = False, angular: bool = False):
        self.adapter = adapter
        self.layer_idx = layer_idx
        self.specs = specs
        self._handle = None
        self.fire_tokens = 0
        self.total_tokens = 0
        self.delta_norm_sum = 0.0
        self.track_stats = track_stats
        self.angular = angular

    def attach(self) -> "ResidualBridgeHook":
        dev = self.adapter.device
        cached = [
            (
                s.u_a.to(dev), s.u_b.to(dev),
                s.tau_a, s.tau_b,
                max(s.half_gap_a, 1e-4), max(s.half_gap_b, 1e-4),
                s.shift_a, s.shift_b,
                s.alpha, s.direction, s.gate_positive_only,
            )
            for s in self.specs
        ]

        def _hook(_mod, _inp, out):
            is_tuple = isinstance(out, tuple)
            h = out[0] if is_tuple else out
            h_f = h.float()
            delta = torch.zeros_like(h_f)

            for u_a, u_b, tau_a, tau_b, hg_a, hg_b, sh_a, sh_b, alpha, direction, gate_pos in cached:
                centered_a = torch.matmul(h_f, u_a) - tau_a
                strength_a = (torch.relu(centered_a) if gate_pos else centered_a) / hg_a
                delta = delta + (alpha * strength_a * sh_b).unsqueeze(-1) * u_b

                if direction == "bidirectional":
                    centered_b = torch.matmul(h_f, u_b) - tau_b
                    strength_b = (torch.relu(centered_b) if gate_pos else centered_b) / hg_b
                    delta = delta + (alpha * strength_b * sh_a).unsqueeze(-1) * u_a

            if self.track_stats and not _mod.training:
                norms = delta.norm(dim=-1)
                self.fire_tokens += int((norms > 1e-5).sum().item())
                self.total_tokens += int(norms.numel())
                self.delta_norm_sum += float(norms.sum().item())

            if self.angular:
                h_norm = h_f.norm(dim=-1, keepdim=True)
                h_sum = h_f + delta
                h_rot = (h_sum / h_sum.norm(dim=-1, keepdim=True).clamp_min(1e-8)) * h_norm
                h_new = h_rot.to(h.dtype)
            else:
                h_new = (h_f + delta).to(h.dtype)
            return (h_new,) + out[1:] if is_tuple else h_new

        self._handle = self.adapter.layers[self.layer_idx].block.register_forward_hook(_hook)
        return self

    def stats(self) -> Dict[str, float]:
        t = max(self.total_tokens, 1)
        return {
            "fire_rate": round(self.fire_tokens / t, 4),
            "mean_delta_norm": round(self.delta_norm_sum / t, 4),
        }

    def remove(self) -> None:
        if self._handle is not None:
            self._handle.remove()
            self._handle = None


@dataclass
class SourceGate:
    descriptor: str
    u_a: torch.Tensor
    tau_a: float
    half_gap_a: float


class MaxGatedEnsembleBridgeHook:
    """
    Multi-descriptor source ensemble -> Push (+alpha_push * u_push) & optional Pull (alpha_pull * u_pull).
    Uses elementwise MAX across all M source descriptors (zero same-token double-counting),
    with optional `agg="sum"` for ablation and `--angular` norm-preserving spherical retraction.
    """
    def __init__(
        self,
        adapter: ModelAdapter,
        layer_idx: int,
        source_gates: List[SourceGate],
        u_push: torch.Tensor,
        shift_push: float,
        alpha_push: float,
        u_pull: Optional[torch.Tensor] = None,
        shift_pull: float = 0.0,
        alpha_pull: float = 0.0,
        agg: str = "max",      # "max" | "sum"
        angular: bool = True,
    ):
        self.adapter = adapter
        self.layer_idx = layer_idx
        self.source_gates = source_gates
        self.u_push = u_push
        self.shift_push = shift_push
        self.alpha_push = alpha_push
        self.u_pull = u_pull
        self.shift_pull = shift_pull
        self.alpha_pull = alpha_pull
        self.agg = agg
        self.angular = angular
        self._handle = None

    def attach(self) -> "MaxGatedEnsembleBridgeHook":
        dev = self.adapter.device
        # Stack all M source gates into matrices for one fast matmul: [d, M]
        U_a = torch.stack([g.u_a for g in self.source_gates], dim=1).float().to(dev)
        taus = torch.tensor([g.tau_a for g in self.source_gates], dtype=torch.float32, device=dev)
        gaps = torch.tensor([max(g.half_gap_a, 1e-4) for g in self.source_gates], dtype=torch.float32, device=dev)

        # Precompute combined target vector (push + pull) in float32 [d]
        target_vec = (self.alpha_push * self.shift_push) * self.u_push.float().to(dev)
        if self.u_pull is not None and abs(self.alpha_pull) > 1e-9:
            target_vec = target_vec + (self.alpha_pull * self.shift_pull) * self.u_pull.float().to(dev)

        def _hook(_mod, _inp, out):
            is_tuple = isinstance(out, tuple)
            h = out[0] if is_tuple else out
            h_f = h.float()  # [B, T, d]

            # [B, T, M] normalized ReLU activations across all M descriptors
            strengths = torch.relu(torch.matmul(h_f, U_a) - taus) / gaps
            if self.agg == "max":
                ens_strength = strengths.max(dim=-1).values  # [B, T]
            else:
                ens_strength = strengths.sum(dim=-1)         # [B, T]

            delta = ens_strength.unsqueeze(-1) * target_vec  # [B, T, d]
            if self.angular:
                h_norm = h_f.norm(dim=-1, keepdim=True)
                h_sum = h_f + delta
                h_new = ((h_sum / h_sum.norm(dim=-1, keepdim=True).clamp_min(1e-8)) * h_norm).to(h.dtype)
            else:
                h_new = (h_f + delta).to(h.dtype)
            return (h_new,) + out[1:] if is_tuple else h_new

        self._handle = self.adapter.layers[self.layer_idx].block.register_forward_hook(_hook)
        return self

    def remove(self) -> None:
        if self._handle is not None:
            self._handle.remove()
            self._handle = None


class MLPRank1Bridge:
    """
    ROME-style rank-1 weight surgery on mlp_down:
        W_down_new = W_down + alpha * (u_b @ k_a^T) / ||k_a||^2
    Stores original weights so sweeps can cleanly `.restore()`.
    """
    def __init__(self, adapter: ModelAdapter, layer_idx: int):
        self.layer = adapter.layers[layer_idx]
        self.orig_weight: Optional[torch.Tensor] = None

    @torch.no_grad()
    def apply(
        self,
        u_b: torch.Tensor,
        k_a: torch.Tensor,
        alpha: float = 1.5,
        residual_scale: float = 1.0,
    ) -> None:
        w = self.layer.mlp_down.weight
        if self.orig_weight is None:
            self.orig_weight = w.detach().clone()

        u_b_f = u_b.float().to(w.device)
        k_a_f = k_a.float().to(w.device)
        # Standard Linear: [d_model, d_mlp]; GPT-2 Conv1D: [d_mlp, d_model]
        delta = (alpha * residual_scale) * torch.outer(u_b_f, k_a_f)
        if self.layer.is_conv1d:
            delta = delta.T
        w.add_(delta.to(w.dtype))

    @torch.no_grad()
    def restore(self) -> None:
        if self.orig_weight is not None:
            self.layer.mlp_down.weight.copy_(self.orig_weight)
            self.orig_weight = None


class NullSpaceProjector:
    """
    Post-step orthogonal subspace locker.
    Call `.project_after_step()` immediately after `optimizer.step()`.
    Safe under Muon (Newton-Schulz) and AdamW (decoupled weight decay) because it
    re-clamps the exact locked subspace projection of W directly after every step.
    """
    def __init__(self, locked_vectors: torch.Tensor, device: str = "cuda"):
        """
        locked_vectors: [r, d_model] tensor of concept directions to freeze.
        """
        # Orthonormalize via reduced QR in float32
        Q, _ = torch.linalg.qr(locked_vectors.float().T, mode="reduced")  # [d_model, r]
        self.U = Q.to(device)
        self.d_model = self.U.shape[0]
        self._targets: List[Tuple[nn.Parameter, str, torch.Tensor]] = []

    def register_param(self, param: nn.Parameter, axis: str = "out") -> None:
        """
        axis="out": freeze column-space projection U U^T W  (e.g., mlp_down Linear [d_model, d_mlp])
        axis="in":  freeze row-space projection    W U U^T  (e.g., mlp_up Linear   [d_mlp, d_model])
        """
        U = self.U.to(param.device)
        W0 = param.detach().float()
        if axis == "out":
            locked_part = U @ (U.T @ W0)
        elif axis == "in":
            locked_part = (W0 @ U) @ U.T
        else:
            raise ValueError("axis must be 'out' or 'in'")
        self._targets.append((param, axis, locked_part))

    @torch.no_grad()
    def project_after_step(self) -> None:
        for param, axis, locked_part in self._targets:
            U = self.U.to(param.device)
            W = param.detach().float()
            if axis == "out":
                W_free = W - U @ (U.T @ W)
            else:
                W_free = W - (W @ U) @ U.T
            param.copy_((locked_part + W_free).to(param.dtype))

    @torch.no_grad()
    def max_drift(self) -> float:
        """Sanity metric: should remain ~1e-6 (or fp16/bf16 eps) across all training steps."""
        worst = 0.0
        for param, axis, locked_part in self._targets:
            U = self.U.to(param.device)
            W = param.detach().float()
            cur = U @ (U.T @ W) if axis == "out" else (W @ U) @ U.T
            worst = max(worst, (cur - locked_part).abs().max().item())
        return worst