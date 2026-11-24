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
    alpha: float = 1.5
    direction: str = "a_to_b"    # "a_to_b" | "bidirectional"
    gate_positive_only: bool = True


class ResidualBridgeHook:
    """
    Injects h <- h + alpha * gate(h · u_a) * u_b (plus reverse if bidirectional)
    directly into the residual stream after target layer `layer_idx`.
    """
    def __init__(self, adapter: ModelAdapter, layer_idx: int, specs: List[BridgeSpec]):
        self.adapter = adapter
        self.layer_idx = layer_idx
        self.specs = specs
        self._handle = None

    def attach(self) -> "ResidualBridgeHook":
        dev = self.adapter.device
        cached = [
            (s.u_a.to(dev), s.u_b.to(dev), s.alpha, s.direction, s.gate_positive_only)
            for s in self.specs
        ]

        def _hook(_mod, _inp, out):
            is_tuple = isinstance(out, tuple)
            h = out[0] if is_tuple else out
            h_f = h.float()
            delta = torch.zeros_like(h_f)

            for u_a, u_b, alpha, direction, gate_pos in cached:
                proj_a = torch.matmul(h_f, u_a)  # [B, T]
                if gate_pos:
                    proj_a = torch.relu(proj_a)
                delta = delta + (alpha * proj_a).unsqueeze(-1) * u_b

                if direction == "bidirectional":
                    proj_b = torch.matmul(h_f, u_b)
                    if gate_pos:
                        proj_b = torch.relu(proj_b)
                    delta = delta + (alpha * proj_b).unsqueeze(-1) * u_a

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
        denom = (k_a_f.norm(p=2) ** 2).clamp_min(1e-8)
        # Standard Linear: [d_model, d_mlp]; GPT-2 Conv1D: [d_mlp, d_model]
        delta = (alpha * residual_scale / denom) * torch.outer(u_b_f, k_a_f)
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