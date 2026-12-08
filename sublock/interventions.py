"""Relational bridges (Residual & ROME MLP rank-1), semantic-unit gamma_l calibrator, and Muon/AdamW-safe Null-Space Projector."""
from __future__ import annotations
from dataclasses import dataclass
import math
from typing import Callable, Dict, List, Optional, Tuple
import torch
import torch.nn as nn
from .model_adapter import ModelAdapter


def _apply_update_and_clamp(
    h_f: torch.Tensor,
    delta: torch.Tensor,
    angular: bool,
    max_disp: Optional[float] = None,
    rho_max: Optional[float] = None,
) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """
    Applies additive or norm-preserving spherical retraction update with optional
    semantic-unit displacement cap (||h_new - h|| <= max_disp) and/or relative cap (rho_max * ||h||).
    Returns (h_new_f, eff_disp_norm, h_norm_squeezed).
    """
    h_norm = h_f.norm(dim=-1, keepdim=True).clamp_min(1e-8)

    cap = None
    if max_disp is not None:
        cap = torch.full_like(h_norm, float(max_disp))
    if rho_max is not None:
        rel_cap = float(rho_max) * h_norm
        cap = rel_cap if cap is None else torch.minimum(cap, rel_cap)

    if angular:
        h_sum = h_f + delta
        h_new_f = (h_sum / h_sum.norm(dim=-1, keepdim=True).clamp_min(1e-8)) * h_norm
        if cap is not None:
            ratio = (cap / h_norm).clamp(max=1.999)
            h_hat = h_f / h_norm
            r_hat = h_new_f / h_norm
            cos_t = (h_hat * r_hat).sum(dim=-1, keepdim=True).clamp(-1.0, 1.0)
            cos_min = 1.0 - 0.5 * (ratio ** 2)
            need_clamp = cos_t < cos_min
            if need_clamp.any():
                orth = r_hat - cos_t * h_hat
                orth = orth / orth.norm(dim=-1, keepdim=True).clamp_min(1e-8)
                sin_max = ratio * torch.sqrt((1.0 - 0.25 * ratio * ratio).clamp_min(0.0))
                clamped_hat = cos_min * h_hat + sin_max * orth
                h_new_f = torch.where(need_clamp, clamped_hat * h_norm, h_new_f)
    else:
        if cap is not None:
            d_norm = delta.norm(dim=-1, keepdim=True).clamp_min(1e-8)
            scale = (cap / d_norm).clamp(max=1.0)
            h_new_f = h_f + delta * scale
        else:
            h_new_f = h_f + delta

    eff_norms = (h_new_f - h_f).norm(dim=-1)
    return h_new_f, eff_norms, h_norm.squeeze(-1)


class _SteeringStatsMixin:
    def _init_stats(self, shift_scale: float = 1.0) -> None:
        self._shift_scale = max(float(shift_scale), 1e-6)
        self.fire_tokens = 0
        self.total_tokens = 0
        self.delta_norm_sum = 0.0
        self.cond_rho_sum = 0.0
        self.max_gamma = 0.0

    def reset_stats(self) -> None:
        self._init_stats(self._shift_scale)

    def _record_stats(self, eff_norms: torch.Tensor, h_norms: torch.Tensor) -> None:
        fired = eff_norms > 1e-5
        n_fired = int(fired.sum().item())
        self.fire_tokens += n_fired
        self.total_tokens += int(eff_norms.numel())
        self.delta_norm_sum += float(eff_norms.sum().item())
        if n_fired > 0:
            self.cond_rho_sum += float((eff_norms[fired] / h_norms[fired]).sum().item())
            self.max_gamma = max(self.max_gamma, float(eff_norms[fired].max().item()) / self._shift_scale)

    def stats(self) -> Dict[str, float]:
        t = max(self.total_tokens, 1)
        f = max(self.fire_tokens, 1)
        cond_d = (self.delta_norm_sum / f) if self.fire_tokens > 0 else 0.0
        return {
            "layer": getattr(self, "layer_idx", -1),
            "fire_rate": round(self.fire_tokens / t, 4),
            "mean_delta_norm": round(self.delta_norm_sum / t, 4),
            "cond_delta_norm": round(cond_d, 4),
            "cond_gamma": round(cond_d / self._shift_scale, 4),
            "max_gamma": round(self.max_gamma, 4),
            "cond_rho": round(self.cond_rho_sum / f, 4) if self.fire_tokens > 0 else 0.0,
        }


@dataclass
class BridgeSpec:
    pair_id: str
    u_a: torch.Tensor            # Unit vector [d_model]
    u_b: torch.Tensor            # Unit vector [d_model]
    tau_a: float = 0.0           # Activation threshold for A
    tau_b: float = 0.0           # Activation threshold for B
    half_gap_a: float = 1.0      # (pos_proj_a - tau_a)
    half_gap_b: float = 1.0      # (pos_proj_b - tau_b)
    shift_a: float = 1.0         # Full natural shift (pos_proj_a - neg_proj_a)
    shift_b: float = 1.0         # Full natural shift (pos_proj_b - neg_proj_b)
    alpha: float = 1.5
    direction: str = "a_to_b"    # "a_to_b" | "bidirectional"
    gate_positive_only: bool = True


class ResidualBridgeHook(_SteeringStatsMixin):
    """
    Calibrated residual bridge with post-retraction gamma_l/rho_l stats & optional per-token clamp:
      strength_a(h) = ReLU(h · u_a - tau_a) / half_gap_a
      delta_h       = alpha * strength_a(h) * shift_b * u_b
    """
    def __init__(
        self,
        adapter: ModelAdapter,
        layer_idx: int,
        specs: List[BridgeSpec],
        track_stats: bool = False,
        angular: bool = False,
        gamma_max: Optional[float] = None,
        rho_max: Optional[float] = None,
        assistant_only: bool = False,
        prompt_len: Optional[int] = None,
    ):
        self.adapter = adapter
        self.layer_idx = layer_idx
        self.specs = specs
        self._handle = None
        self.track_stats = track_stats
        self.angular = angular
        self.gamma_max = gamma_max
        self.rho_max = rho_max
        self.assistant_only = assistant_only
        self.prompt_len = prompt_len
        mean_shift = sum(s.shift_b for s in specs) / max(len(specs), 1)
        self._init_stats(shift_scale=mean_shift)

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
        max_disp = (self.gamma_max * self._shift_scale) if self.gamma_max is not None else None

        def _hook(_mod, _inp, out):
            is_tuple = isinstance(out, tuple)
            h = out[0] if is_tuple else out
            T = h.shape[1]

            if self.assistant_only and not _mod.training and T > 1:
                if self.prompt_len is None or T <= self.prompt_len:
                    return out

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

            if self.assistant_only and not _mod.training and T > 1 and self.prompt_len is not None:
                delta[:, :self.prompt_len, :] = 0.0

            h_new_f, eff_norms, h_norms = _apply_update_and_clamp(
                h_f, delta, self.angular, max_disp=max_disp, rho_max=self.rho_max
            )

            if self.track_stats and not _mod.training:
                self._record_stats(eff_norms, h_norms)

            h_new = h_new_f.to(h.dtype)
            return (h_new,) + out[1:] if is_tuple else h_new

        self._handle = self.adapter.layers[self.layer_idx].block.register_forward_hook(_hook)
        return self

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


class MaxGatedEnsembleBridgeHook(_SteeringStatsMixin):
    """
    Multi-descriptor source ensemble -> Push (+alpha_push * u_push) & optional Pull (alpha_pull * u_pull).
    Includes post-retraction semantic-unit gamma_l telemetry, outlier-safe per-token gamma_max clamping,
    assistant_only decode gating (KV-cached HF AND non-cached nanochat via prompt_len), decode_decay,
    and optional Step 29b temporal eligibility-trace gating ("skip activations") with closed-loop
    target-appearance reset and sentence-boundary damping.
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
        track_stats: bool = True,
        gamma_max: Optional[float] = 2.5,
        rho_max: Optional[float] = None,
        assistant_only: bool = False,
        decode_decay: float = 0.0,
        prompt_len: Optional[int] = None,
        trace_decay: float = 0.0,
        trace_ramp: float = 0.0,
        target_reset_tau: Optional[float] = None,
        target_reset_scale: float = 0.0,
        boundary_token_ids: Optional[set] = None,
        boundary_damping: float = 0.0,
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
        self.track_stats = track_stats
        self.gamma_max = gamma_max
        self.rho_max = rho_max
        self.assistant_only = assistant_only
        self.decode_decay = decode_decay
        self.prompt_len = prompt_len
        self.trace_decay = float(trace_decay)
        self.trace_ramp = float(trace_ramp)
        self.target_reset_tau = target_reset_tau
        self.target_reset_scale = float(target_reset_scale)
        self.boundary_token_ids = set(boundary_token_ids) if boundary_token_ids else set()
        self.boundary_damping = float(boundary_damping)
        self._decode_step = 0
        self._trace_state: Optional[torch.Tensor] = None
        self._trace_steps: Optional[torch.Tensor] = None
        self._last_input_ids: Optional[torch.Tensor] = None
        self._embed_handle = None
        self._handle = None
        self._init_stats(shift_scale=shift_push)
        self._target_resets = 0
        self._boundary_resets = 0

    def reset_decode_step(self, prompt_len: Optional[int] = None) -> None:
        self._decode_step = 0
        self._trace_state = None
        self._trace_steps = None
        if prompt_len is not None:
            self.prompt_len = prompt_len

    def reset_stats(self) -> None:
        super().reset_stats()
        self._target_resets = 0
        self._boundary_resets = 0

    def stats(self) -> Dict[str, float]:
        base = super().stats()
        if self.trace_decay > 0.0:
            base["target_resets"] = int(self._target_resets)
            base["boundary_resets"] = int(self._boundary_resets)
        return base

    def attach(self) -> "MaxGatedEnsembleBridgeHook":
        dev = self.adapter.device
        U_a = torch.stack([g.u_a for g in self.source_gates], dim=1).float().to(dev)
        taus = torch.tensor([g.tau_a for g in self.source_gates], dtype=torch.float32, device=dev)
        gaps = torch.tensor([max(g.half_gap_a, 1e-4) for g in self.source_gates], dtype=torch.float32, device=dev)
        u_push_f = self.u_push.float().to(dev)

        target_vec = (self.alpha_push * self.shift_push) * u_push_f
        if self.u_pull is not None and abs(self.alpha_pull) > 1e-9:
            target_vec = target_vec + (self.alpha_pull * self.shift_pull) * self.u_pull.float().to(dev)
        max_disp = (self.gamma_max * self._shift_scale) if self.gamma_max is not None else None

        boundary_tensor = (
            torch.tensor(sorted(self.boundary_token_ids), dtype=torch.long, device=dev)
            if self.boundary_token_ids
            else None
        )

        # Lightweight input-embedding pre-hook to observe exact token IDs for sentence-boundary damping
        if self.trace_decay > 0.0 and boundary_tensor is not None:
            emb_mod = None
            if hasattr(self.adapter.model, "get_input_embeddings"):
                emb_mod = self.adapter.model.get_input_embeddings()
            elif hasattr(self.adapter.model, "transformer") and hasattr(self.adapter.model.transformer, "wte"):
                emb_mod = self.adapter.model.transformer.wte
            if emb_mod is not None:
                def _emb_pre(_m, inp):
                    if inp and torch.is_tensor(inp[0]):
                        self._last_input_ids = inp[0].detach()
                self._embed_handle = emb_mod.register_forward_pre_hook(_emb_pre)

        def _hook(_mod, _inp, out):
            is_tuple = isinstance(out, tuple)
            h = out[0] if is_tuple else out
            B, T, _ = h.shape

            if T > 1:
                self._decode_step = 0
                self._trace_state = None
                self._trace_steps = None
                if self.assistant_only and not _mod.training:
                    if self.prompt_len is None or T <= self.prompt_len:
                        return out

            h_f = h.float()  # [B, T, d]
            strengths = torch.relu(torch.matmul(h_f, U_a) - taus) / gaps
            ens_strength = strengths.max(dim=-1).values if self.agg == "max" else strengths.sum(dim=-1)

            # Optional Step 29b: Temporal eligibility-trace carryover with sentence-boundary damping & target reset
            if self.trace_decay > 0.0 and not _mod.training:
                tok_ids = self._last_input_ids
                has_bmask = (
                    boundary_tensor is not None
                    and tok_ids is not None
                    and tok_ids.shape[0] == B
                    and tok_ids.shape[1] == T
                )
                is_boundary = (
                    torch.isin(tok_ids.to(dev), boundary_tensor) if has_bmask else None
                )
                # Unsteered target-concept projection detects when the model actually expresses/emits the target
                push_proj = torch.matmul(h_f, u_push_f) if self.target_reset_tau is not None else None

                if self._trace_state is None or self._trace_state.shape[0] != B:
                    e = torch.zeros(B, device=dev, dtype=torch.float32)
                    steps = torch.zeros(B, device=dev, dtype=torch.float32)
                else:
                    e = self._trace_state
                    steps = self._trace_steps

                out_strength = torch.empty_like(ens_strength)
                lam = self.trace_decay
                for t in range(T):
                    # 1) Sentence-boundary damping before carrying prior clause trace into token t
                    if is_boundary is not None:
                        bmask = is_boundary[:, t]
                        if bmask.any():
                            fired_before = (e > 1e-4) & bmask
                            if fired_before.any():
                                self._boundary_resets += int(fired_before.sum().item())
                            e = torch.where(bmask, e * self.boundary_damping, e)
                            steps = torch.where(bmask, torch.zeros_like(steps), steps)

                    # 2) Closed-loop target-appearance reset on unsteered residual state
                    if push_proj is not None:
                        tmask = (push_proj[:, t] > self.target_reset_tau) & (e > 1e-4)
                        if tmask.any():
                            self._target_resets += int(tmask.sum().item())
                            e = torch.where(tmask, e * self.target_reset_scale, e)
                            steps = torch.where(tmask, torch.zeros_like(steps), steps)

                    # 3) Leaky-integrator eligibility update
                    g_t = ens_strength[:, t]
                    fresh = g_t > 0.0
                    decayed = e * lam
                    e = torch.maximum(g_t, decayed)
                    e = torch.where(e > 1e-4, e, torch.zeros_like(e))
                    steps = torch.where(
                        fresh,
                        torch.zeros_like(steps),
                        torch.where(e > 1e-4, steps + 1.0, torch.zeros_like(steps)),
                    )

                    # 4) Optional gentle ramp while waiting for target emission (always clamped by gamma_max)
                    if self.trace_ramp > 0.0:
                        ramp_mult = (1.0 + self.trace_ramp * steps).clamp(max=2.0)
                        out_strength[:, t] = e * ramp_mult
                    else:
                        out_strength[:, t] = e

                self._trace_state = e.detach()
                self._trace_steps = steps.detach()
                ens_strength = out_strength

            if T > 1 and self.prompt_len is not None and not _mod.training:
                if self.assistant_only:
                    ens_strength[:, :self.prompt_len] = 0.0
                if self.decode_decay > 0.0 and T > self.prompt_len:
                    pos = torch.arange(T - self.prompt_len, device=h_f.device, dtype=torch.float32)
                    ens_strength[:, self.prompt_len:] = ens_strength[:, self.prompt_len:] * torch.exp(-self.decode_decay * pos)
            elif T == 1:
                if self.decode_decay > 0.0:
                    ens_strength = ens_strength * math.exp(-self.decode_decay * self._decode_step)
                self._decode_step += 1

            delta = ens_strength.unsqueeze(-1) * target_vec  # [B, T, d]
            h_new_f, eff_norms, h_norms = _apply_update_and_clamp(
                h_f, delta, self.angular, max_disp=max_disp, rho_max=self.rho_max
            )

            if self.track_stats and not _mod.training:
                self._record_stats(eff_norms, h_norms)

            h_new = h_new_f.to(h.dtype)
            return (h_new,) + out[1:] if is_tuple else h_new

        self._handle = self.adapter.layers[self.layer_idx].block.register_forward_hook(_hook)
        return self

    def remove(self) -> None:
        if self._handle is not None:
            self._handle.remove()
            self._handle = None
        if self._embed_handle is not None:
            self._embed_handle.remove()
            self._embed_handle = None


def collect_sentence_boundary_token_ids(tokenizer) -> set:
    """Fast O(|V|) lookup of token IDs ending a sentence (., ?, !, newline)."""
    ids = set()
    vocab = getattr(tokenizer, "get_vocab", None)
    if callable(vocab):
        # Fast raw-token prefilter handles BPE (Ġ/Ċ), SentencePiece (▁), and plain ASCII in <20ms
        markers = (".", "?", "!", "\n", "\u010a")
        for tok, tid in vocab().items():
            if any(ch in tok for ch in markers):
                if len(tok) <= 4 or "\n" in tok or "\u010a" in tok:
                    ids.add(int(tid))
    else:
        for ch in (".", "?", "!", "\n", "\n\n", ".)", '."'):
            try:
                enc = tokenizer.encode(ch, add_special_tokens=False)
                if enc:
                    ids.add(int(enc[-1]))
            except Exception:
                pass
    return ids


@torch.no_grad()
def calibrate_layer_alphas(
    adapter: ModelAdapter,
    layers: List[int],
    make_hook_fn: Callable[[int, float], _SteeringStatsMixin],
    calib_prompts: List[str],
    target_gamma: float = 0.80,
    init_alpha: float = 1.0,
    min_alpha: float = 0.05,
    max_alpha: float = 6.0,
    n_iters: int = 5,
    tol: float = 0.03,
) -> Tuple[Dict[int, float], Dict[int, Dict[str, float]]]:
    """
    Cascade-aware sequential per-layer calibrator in outlier-invariant semantic units:
      cond_gamma = E[||h_new - h||_2 / shift_push | fired] ~= |target_gamma|.
    Sign of `target_gamma` sets the sign of solved per-layer alpha_l.
    """
    sign = -1.0 if target_gamma < 0 else 1.0
    tgt = abs(target_gamma)
    encoded = [adapter.encode(p) for p in calib_prompts]
    active_hooks: List[_SteeringStatsMixin] = []
    solved_alphas: Dict[int, float] = {}
    layer_stats: Dict[int, Dict[str, float]] = {}

    try:
        for l_idx in sorted(layers):
            mag = abs(init_alpha)
            lo, hi = min_alpha, max_alpha
            best_mag, best_err, best_st = mag, float("inf"), {}

            for _ in range(n_iters):
                hook = make_hook_fn(l_idx, sign * mag)
                hook.attach()
                try:
                    for ids in encoded:
                        _ = adapter.forward_logits(ids)
                    st = hook.stats()
                finally:
                    hook.remove()

                g = st["cond_gamma"]
                err = abs(g - tgt)
                if err < best_err:
                    best_mag, best_err, best_st = mag, err, st

                if st["fire_rate"] == 0.0:
                    print(f"[sublock:calib] WARNING L{l_idx}: fire_rate=0 on calib_prompts; keeping alpha={sign * abs(init_alpha):.3f}")
                    best_mag, best_st = abs(init_alpha), st
                    break
                if err <= tol:
                    break

                if g < tgt:
                    lo = max(lo, mag)
                else:
                    hi = min(hi, mag)

                ratio_step = mag * (tgt / max(g, 1e-6))
                mag = ratio_step if (lo < ratio_step < hi) else 0.5 * (lo + hi)

            solved_alphas[l_idx] = round(sign * best_mag, 4)
            layer_stats[l_idx] = best_st
            locked_hook = make_hook_fn(l_idx, solved_alphas[l_idx])
            locked_hook.attach()
            active_hooks.append(locked_hook)
    finally:
        for h in active_hooks:
            h.remove()

    return solved_alphas, layer_stats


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
    Safe under Muon (Newton-Schulz) and AdamW (decoupled weight decay).
    """
    def __init__(self, locked_vectors: torch.Tensor, device: str = "cuda"):
        Q, _ = torch.linalg.qr(locked_vectors.float().T, mode="reduced")  # [d_model, r]
        self.U = Q.to(device)
        self.d_model = self.U.shape[0]
        self._targets: List[Tuple[nn.Parameter, str, torch.Tensor]] = []

    def register_param(self, param: nn.Parameter, axis: str = "out") -> None:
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
        worst = 0.0
        for param, axis, locked_part in self._targets:
            U = self.U.to(param.device)
            W = param.detach().float()
            cur = U @ (U.T @ W) if axis == "out" else (W @ U) @ U.T
            worst = max(worst, (cur - locked_part).abs().max().item())
        return worst