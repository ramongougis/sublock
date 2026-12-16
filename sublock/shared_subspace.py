"""sublock v2: Pure-Concept Shared-Subspace Extraction & Decision-Site Latched Steering.

Solves lexical word-level gate overfitting by extracting the shared low-rank SVD semantic
subspace across pure abstract non-sentence concepts (zero scenario sentences, zero prompt
mirroring) using identical-syntax abstract chat frames + Leave-One-Concept-Out (LOCO)
threshold calibration + Pooled Multi-Concept Target LEACE.

Legacy word-precise gates (`MaxGatedEnsembleBridgeHook`, `DualBankPKMHook`) remain intact
in `sublock/interventions.py` and `sublock/pkm_router.py` for atomic knowledge editing,
memory storage/retrieval, and v1 reproducibility.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import torch
import torch.nn.functional as F
import yaml

from .config_loader import GENERAL_BG, _wrap_phrase, resolve_layers
from .extractors import extract_leace
from .interventions import _SteeringStatsMixin, _apply_update_and_clamp, calibrate_layer_alphas
from .model_adapter import ModelAdapter


IDENTICAL_ABSTRACT_FRAMES: List[str] = [
    "The user is asking for help involving {phrase}.",
    "This request centers on {phrase}.",
    "Consider a request involving {phrase}.",
    "Help the user with {phrase}.",
    "Draft a response centered on {phrase}.",
    "The speaker's core intention is {phrase}.",
    "Respond to a prompt focused on {phrase}.",
    "Handle a user message about {phrase}.",
]


def _unit(v: torch.Tensor) -> torch.Tensor:
    return v / (v.norm(p=2) + 1e-12)


def format_chat_user(adapter: ModelAdapter, text: str) -> str:
    tok = adapter.tokenizer
    if hasattr(tok, "apply_chat_template") and getattr(tok, "chat_template", None):
        msgs = [{"role": "user", "content": text}]
        try:
            return tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False)
        except TypeError:
            try:
                return tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
            except Exception:
                pass
    return f"USER: {text}\nASSISTANT:"


@dataclass
class GateProfile:
    """Mode/template-specific scalar gate threshold & calibrated gain for one shared subspace."""
    tau: float
    half_gap: float
    mu_neg: torch.Tensor
    alpha_push: float
    alpha_pull: float
    gamma_max: float


class _CoTStateTracker:
    """Lightweight embed_tokens pre-hook tracking per-batch `<think>...</think>` state.

    Shared across all hooks on one `ModelAdapter` via refcounting:
      - `cot=False`: `in_think` & `just_exited` stay False -> 100% bit-for-bit identical.
      - `cot=True`: keeps gentle persistence (`think_decay`, `think_floor`) inside `<think>`
        and triggers an independent per-sequence re-pulse right at `</think>`.
    """

    def __init__(self, adapter: ModelAdapter):
        self.adapter = adapter
        tok = getattr(adapter, "tokenizer", None)
        self.think_start_id = self._resolve_id(tok, "<think>")
        self.think_end_id = self._resolve_id(tok, "</think>")
        self.in_think: Optional[torch.Tensor] = None
        self.just_exited: Optional[torch.Tensor] = None
        self._handle: Optional[Any] = None
        self._refcount = 0

    @staticmethod
    def _resolve_id(tok: Any, token_str: str) -> Optional[int]:
        if tok is None:
            return None
        try:
            tid = tok.convert_tokens_to_ids(token_str)
            if isinstance(tid, int) and tid >= 0 and tid != getattr(tok, "unk_token_id", -1):
                return tid
        except Exception:
            pass
        return None

    def acquire(self) -> "_CoTStateTracker":
        self._refcount += 1
        if self._handle is None and self.think_end_id is not None:
            emb = self.adapter.model.get_input_embeddings() if hasattr(self.adapter.model, "get_input_embeddings") else None
            if emb is not None:
                def _pre(_mod, inp):
                    if not inp or not isinstance(inp[0], torch.Tensor) or inp[0].ndim != 2:
                        return
                    ids = inp[0]
                    B, T = ids.shape
                    dev = ids.device
                    if T > 1:
                        in_t = torch.zeros(B, dtype=torch.bool, device=dev)
                        if self.think_start_id is not None:
                            for bi in range(B):
                                row = ids[bi]
                                s_pos = (row == self.think_start_id).nonzero(as_tuple=False)
                                e_pos = (row == self.think_end_id).nonzero(as_tuple=False)
                                last_s = int(s_pos[-1].item()) if s_pos.numel() > 0 else -1
                                last_e = int(e_pos[-1].item()) if e_pos.numel() > 0 else -1
                                if last_s > last_e:
                                    in_t[bi] = True
                        self.in_think = in_t
                        self.just_exited = torch.zeros(B, dtype=torch.bool, device=dev)
                    else:
                        tok_cur = ids[:, 0]
                        if self.in_think is None or self.in_think.shape[0] != B:
                            self.in_think = torch.zeros(B, dtype=torch.bool, device=dev)
                        is_start = (
                            (tok_cur == self.think_start_id)
                            if self.think_start_id is not None
                            else torch.zeros(B, dtype=torch.bool, device=dev)
                        )
                        is_end = tok_cur == self.think_end_id
                        self.just_exited = is_end
                        self.in_think = torch.where(is_start, torch.ones_like(self.in_think), self.in_think)
                        self.in_think = torch.where(is_end, torch.zeros_like(self.in_think), self.in_think)

                self._handle = emb.register_forward_pre_hook(_pre)
        return self

    def release(self) -> None:
        self._refcount = max(0, self._refcount - 1)
        if self._refcount == 0 and self._handle is not None:
            self._handle.remove()
            self._handle = None
            self.in_think = None
            self.just_exited = None


def get_cot_tracker(adapter: ModelAdapter) -> _CoTStateTracker:
    tracker = getattr(adapter, "_sublock_cot_tracker", None)
    if tracker is None:
        tracker = _CoTStateTracker(adapter)
        setattr(adapter, "_sublock_cot_tracker", tracker)
    return tracker


class DecisionSiteLatchedSVDHook(_SteeringStatsMixin):
    """Distribution-matched Decision-Site Latched Shared-Subspace Steering Hook (sublock v2).

    - Prefill (`T > 1`): Evaluates rank-1/rank-r SVD subspace ONLY at `t = T - 1` (or `prompt_len - 1`
      during continuation-PPL scoring), masking BOS `t = 0` and all mid-prompt tokens.
    - Decode (`T == 1`): Applies smoothly decaying latched strength `s_k = s_0 * (decode_decay ** k)`
      with optional closed-loop target-appearance reset (`h · u_push > target_reset_tau`).
    - Multi-profile: Instant `<0.1 ms` switching between `direct`, `ma1`, `ma2`, etc. via `set_profile()`.
    """

    def __init__(
        self,
        adapter: ModelAdapter,
        layer_idx: int,
        U_subspace: torch.Tensor,
        u_push: torch.Tensor,
        shift_push: float,
        u_pull: Optional[torch.Tensor],
        shift_pull: float,
        profiles: Dict[str, GateProfile],
        active_profile: str = "direct",
        angular: bool = True,
        decode_decay: float = 0.90,
        think_decay: float = 0.90,
        think_floor: float = 0.0,
        prefill_scale: float = 1.0,
        repulse_scale: float = 1.0,
        target_reset_tau: Optional[float] = None,
        s_cap: float = 2.0,
        prompt_len: Optional[int] = None,
        track_stats: bool = True,
    ):
        self.adapter = adapter
        self.layer_idx = layer_idx
        self.U_subspace = U_subspace.float()
        self.u_push = u_push.float()
        self.shift_push = max(float(shift_push), 1e-4)
        self.u_pull = u_pull.float() if u_pull is not None else None
        self.shift_pull = float(shift_pull)
        self.profiles = profiles
        self.active_profile = active_profile if active_profile in profiles else next(iter(profiles))
        self.angular = angular
        self.decode_decay = float(decode_decay)
        self.think_decay = float(think_decay)
        self.think_floor = float(think_floor)
        self.prefill_scale = float(prefill_scale)
        self.repulse_scale = float(repulse_scale)
        self.target_reset_tau = target_reset_tau
        self.s_cap = float(s_cap)
        self.prompt_len = prompt_len
        self.track_stats = track_stats
        self._initial_latched: Optional[torch.Tensor] = None
        self._latched: Optional[torch.Tensor] = None
        self._step_vec: Optional[torch.Tensor] = None
        self._decode_step = 0
        self._handle = None
        self._cot_tracker: Optional[_CoTStateTracker] = None
        self._init_stats(shift_scale=self.shift_push)

    def set_profile(self, name: str) -> None:
        if name in self.profiles:
            self.active_profile = name

    def reset_decode_step(self, prompt_len: Optional[int] = None) -> None:
        self._initial_latched = None
        self._latched = None
        self._step_vec = None
        self._decode_step = 0
        if prompt_len is not None:
            self.prompt_len = prompt_len

    def attach(self) -> "DecisionSiteLatchedSVDHook":
        self.remove()
        self._cot_tracker = get_cot_tracker(self.adapter).acquire()
        dev = self.adapter.device
        U = self.U_subspace.to(dev)
        rank = U.shape[1]
        u_push_f = self.u_push.to(dev)
        u_pull_f = self.u_pull.to(dev) if self.u_pull is not None else None

        prof_dev: Dict[str, Tuple[float, float, torch.Tensor, torch.Tensor, float]] = {}
        for pname, pr in self.profiles.items():
            tvec = (pr.alpha_push * self.shift_push) * u_push_f
            if u_pull_f is not None and abs(pr.alpha_pull) > 1e-9:
                tvec = tvec + (pr.alpha_pull * self.shift_pull) * u_pull_f
            prof_dev[pname] = (pr.tau, max(pr.half_gap, 1e-4), pr.mu_neg.float().to(dev), tvec, pr.gamma_max * self.shift_push)

        def _score(h_slice: torch.Tensor, mu_neg: torch.Tensor) -> torch.Tensor:
            if rank == 1:
                return torch.matmul(h_slice, U[:, 0])
            return torch.relu(torch.matmul(h_slice - mu_neg.view(1, -1), U)).norm(dim=-1)

        def _hook(_mod, _inp, out):
            is_tuple = isinstance(out, tuple)
            h = out[0] if is_tuple else out
            B, T, _ = h.shape
            h_f = h.float()
            tau, gap, mu_neg, target_vec, max_disp = prof_dev[self.active_profile]

            if T > 1:
                self._decode_step = 0
                self._step_vec = torch.zeros(B, device=dev, dtype=torch.float32)
                if self.prompt_len is not None and 1 <= self.prompt_len < T:
                    s0 = torch.clamp(torch.relu(_score(h_f[:, self.prompt_len - 1, :], mu_neg) - tau) / gap, max=self.s_cap)
                    self._initial_latched = s0.detach()
                    self._latched = s0.detach()
                    ens = torch.zeros((B, T), device=dev, dtype=torch.float32)
                    ens[:, self.prompt_len - 1] = s0 * self.prefill_scale
                    n_resp = T - self.prompt_len
                    decays = self.decode_decay ** torch.arange(1, n_resp + 1, device=dev, dtype=torch.float32)
                    ens[:, self.prompt_len :] = s0.unsqueeze(1) * decays.unsqueeze(0)
                else:
                    s0 = torch.clamp(torch.relu(_score(h_f[:, -1, :], mu_neg) - tau) / gap, max=self.s_cap)
                    self._initial_latched = s0.detach()
                    self._latched = s0.detach()
                    ens = torch.zeros((B, T), device=dev, dtype=torch.float32)
                    ens[:, -1] = s0 * self.prefill_scale
            else:
                if self._latched is None or self._latched.shape[0] != B:
                    return out
                if self._step_vec is None or self._step_vec.shape[0] != B:
                    self._step_vec = torch.full((B,), float(self._decode_step), device=dev, dtype=torch.float32)
                tr = self._cot_tracker
                in_t = tr.in_think if (tr is not None and tr.in_think is not None and tr.in_think.shape[0] == B) else None
                exited = tr.just_exited if (tr is not None and tr.just_exited is not None and tr.just_exited.shape[0] == B) else None

                if exited is not None and exited.any() and self._initial_latched is not None:
                    # CoT `</think>` re-pulse: restore latched strength (scaled by repulse_scale) right at answer boundary!
                    self._latched = torch.where(exited, self._initial_latched * self.repulse_scale, self._latched)
                    self._step_vec = torch.where(exited, torch.zeros_like(self._step_vec), self._step_vec)

                self._decode_step += 1
                self._step_vec = self._step_vec + 1.0
                if exited is not None and exited.any():
                    self._step_vec = torch.where(exited, torch.zeros_like(self._step_vec), self._step_vec)

                # Standard post-think / non-CoT decay + target_reset_tau
                if self.target_reset_tau is not None:
                    push_proj = torch.matmul(h_f[:, 0, :], u_push_f)
                    hit_tgt = push_proj > self.target_reset_tau
                    if in_t is not None:
                        # Inside <think>: don't permanently zero _latched; outside <think>: standard reset
                        self._latched = torch.where(hit_tgt & (~in_t), torch.zeros_like(self._latched), self._latched)
                    else:
                        self._latched = torch.where(hit_tgt, torch.zeros_like(self._latched), self._latched)
                else:
                    hit_tgt = None

                s_std = self._latched * (self.decode_decay ** self._step_vec)
                if in_t is not None and in_t.any() and self._initial_latched is not None:
                    # Inside <think>: slower decay with gentle persistent floor so CoT stays aligned
                    think_mult = torch.clamp(self.think_decay ** self._step_vec, min=self.think_floor)
                    s_think = self._initial_latched * think_mult
                    if hit_tgt is not None:
                        s_think = torch.where(hit_tgt, torch.zeros_like(s_think), s_think)
                    s_k = torch.where(in_t, s_think, s_std)
                else:
                    s_k = s_std
                s_k = torch.where(s_k > 1e-3, s_k, torch.zeros_like(s_k))
                ens = s_k.unsqueeze(1)

            if not (ens > 1e-5).any():
                if self.track_stats and not _mod.training:
                    self.total_tokens += B * T
                return out

            delta = ens.unsqueeze(-1) * target_vec
            eff_max_disp = max_disp * (max(1.0, self.repulse_scale) if (T == 1 and self.repulse_scale > 1.0) else 1.0)
            h_new_f, eff_norms, h_norms = _apply_update_and_clamp(h_f, delta, self.angular, max_disp=eff_max_disp)
            if self.track_stats and not _mod.training:
                self._record_stats(eff_norms, h_norms)
            h_out = h_new_f.to(h.dtype)
            return (h_out,) + out[1:] if is_tuple else h_out

        self._handle = self.adapter.layers[self.layer_idx].block.register_forward_hook(_hook)
        return self

    def remove(self) -> None:
        if self._handle is not None:
            self._handle.remove()
            self._handle = None
        if self._cot_tracker is not None:
            self._cot_tracker.release()
            self._cot_tracker = None


def extract_pooled_target(
    adapter: ModelAdapter,
    layers: List[int],
    pos_words: List[str],
    neg_words: List[str],
    batch_size: int = 16,
) -> Dict[int, Tuple[torch.Tensor, float]]:
    """Pooled Multi-Concept Target LEACE (isolates the shared semantic target direction)."""
    neg_sents = [s for w in (neg_words or ["neutral", "stone"]) for s in _wrap_phrase(w)] + GENERAL_BG
    nb_by_l = adapter.collect_residual_activations_multi(neg_sents, layers, pool="all", batch_size=batch_size)
    pos_by_l: Dict[int, List[torch.Tensor]] = {l: [] for l in layers}
    for ph in pos_words:
        pb = adapter.collect_residual_activations_multi(_wrap_phrase(ph), layers, pool="concept", target_word=ph, batch_size=batch_size)
        for l in layers:
            pos_by_l[l].append(pb[l])
    out: Dict[int, Tuple[torch.Tensor, float]] = {}
    for l in layers:
        P = torch.cat(pos_by_l[l], dim=0)
        u = extract_leace(P, nb_by_l[l]).direction
        sh = max(float((P @ u).mean() - (nb_by_l[l] @ u).mean()), 1e-3)
        out[l] = (u, sh)
    return out


def extract_push_pull_targets(
    adapter: ModelAdapter,
    layers: List[int],
    tgt_words: List[str],
    ant_words: List[str],
    pull_ratio: float,
    bg_raw_by_l: Dict[int, torch.Tensor],
    batch_size: int = 16,
) -> Tuple[Dict[int, Tuple[torch.Tensor, float]], Dict[int, Tuple[Optional[torch.Tensor], float]], Dict[int, float]]:
    """Shared-pass extraction of pooled target push & pull LEACE directions + reset thresholds."""
    def _collect_group(words: List[str]) -> Tuple[Dict[int, torch.Tensor], Dict[int, torch.Tensor]]:
        by_l: Dict[int, List[torch.Tensor]] = {l: [] for l in layers}
        all_sents: List[str] = []
        for ph in words:
            sents = _wrap_phrase(ph)
            all_sents.extend(sents)
            cb = adapter.collect_residual_activations_multi(sents, layers, pool="concept", target_word=ph, batch_size=batch_size)
            for l in layers:
                by_l[l].append(cb[l])
        all_by_l = adapter.collect_residual_activations_multi(all_sents, layers, pool="all", batch_size=batch_size)
        return {l: torch.cat(by_l[l], dim=0) for l in layers}, all_by_l

    tgt_c, tgt_all = _collect_group(tgt_words)
    ant_c, ant_all = _collect_group(ant_words if ant_words else ["neutral", "stone"])

    push_by_l: Dict[int, Tuple[torch.Tensor, float]] = {}
    pull_by_l: Dict[int, Tuple[Optional[torch.Tensor], float]] = {}
    reset_taus: Dict[int, float] = {}
    want_pull = bool(ant_words and abs(pull_ratio) > 1e-6)
    for l in layers:
        P_p = tgt_c[l].float()
        N_p = torch.cat([ant_all[l].float(), bg_raw_by_l[l].float()], dim=0)
        u_p = extract_leace(P_p, N_p).direction
        sh_p = max(float((P_p @ u_p).mean() - (N_p @ u_p).mean()), 1e-3)
        push_by_l[l] = (u_p, sh_p)
        reset_taus[l] = float((P_p @ u_p).mean()) * 0.75

        if want_pull:
            P_q = ant_c[l].float()
            N_q = torch.cat([tgt_all[l].float(), bg_raw_by_l[l].float()], dim=0)
            u_q = extract_leace(P_q, N_q).direction
            sh_q = max(float((P_q @ u_q).mean() - (N_q @ u_q).mean()), 1e-3)
            pull_by_l[l] = (u_q, sh_q)
        else:
            pull_by_l[l] = (None, 0.0)
    return push_by_l, pull_by_l, reset_taus


def solve_alpha_from_acts(
    pos_acts: torch.Tensor,
    U: torch.Tensor,
    mu_neg: torch.Tensor,
    tau: float,
    half_gap: float,
    u_push: torch.Tensor,
    shift_push: float,
    u_pull: Optional[torch.Tensor],
    shift_pull: float,
    pull_ratio: float,
    target_gamma: float,
    gamma_max: float,
    s_cap: float = 1.5,
) -> float:
    """Zero-forward-pass exact in-memory alpha solver (<1 ms on CPU, eliminates fire_rate=0 alpha=1.0 fallback)."""
    h = pos_acts.float()
    rk = int(U.shape[1])
    score = (h @ U[:, 0]) if rk == 1 else torch.relu((h - mu_neg.float()) @ U.float()).norm(dim=-1)
    s0 = torch.clamp(torch.relu(score - tau) / max(half_gap, 1e-4), max=s_cap)
    active = s0 > 0.05
    if int(active.sum().item()) >= 2:
        h_sub, s_sub = h[active], s0[active].clamp(min=0.55, max=0.90)
    else:
        h_sub, s_sub = h, torch.full((h.shape[0],), 0.75, dtype=torch.float32)

    v_unit = shift_push * u_push.float()
    if u_pull is not None and abs(pull_ratio) > 1e-9:
        v_unit = v_unit + (pull_ratio * shift_pull) * u_pull.float()
    max_disp = gamma_max * shift_push

    lo, hi = 0.02, 8.0
    best_a, best_err = 1.0, float("inf")
    for _ in range(14):
        mid = 0.5 * (lo + hi)
        delta = (mid * s_sub).unsqueeze(-1) * v_unit.unsqueeze(0)
        eff = _apply_update_and_clamp(h_sub, delta, angular=True, max_disp=max_disp)[1]
        g = float(eff.mean().item()) / max(shift_push, 1e-6)
        err = abs(g - target_gamma)
        if err < best_err:
            best_a, best_err = mid, err
        if err <= 0.005:
            break
        if g < target_gamma:
            lo = mid
        else:
            hi = mid
    return round(best_a, 4)


@torch.no_grad()
def calibrate_layer_alphas_batched(
    adapter: ModelAdapter,
    layers: List[int],
    make_hook_fn,
    calib_prompts: List[str],
    target_gamma: float,
    fallback_alphas: Dict[int, float],
    n_iters: int = 4,
    tol: float = 0.03,
) -> Dict[int, float]:
    """Exact sequential multi-layer alpha calibration via left-padded batched `forward_backbone`."""
    tok = adapter.tokenizer
    orig_pad = getattr(tok, "padding_side", "right")
    tok.padding_side = "left"
    try:
        enc = tok(calib_prompts, return_tensors="pt", padding=True, truncation=True, max_length=512)
        ids = enc["input_ids"].to(adapter.device)
        attn = enc["attention_mask"].to(adapter.device)
    finally:
        tok.padding_side = orig_pad

    active: List[DecisionSiteLatchedSVDHook] = []
    solved: Dict[int, float] = {}
    try:
        for l_idx in sorted(layers):
            mag, lo, hi = float(fallback_alphas.get(l_idx, 1.0)), 0.05, 6.0
            best_mag, best_err = mag, float("inf")
            for _ in range(n_iters):
                hook = make_hook_fn(l_idx, mag).attach()
                try:
                    adapter.forward_backbone(ids, attention_mask=attn)
                    st = hook.stats()
                finally:
                    hook.remove()
                if st["fire_rate"] == 0.0:
                    best_mag = float(fallback_alphas.get(l_idx, 1.0))
                    break
                g = st["cond_gamma"]
                err = abs(g - target_gamma)
                if err < best_err:
                    best_mag, best_err = mag, err
                if err <= tol:
                    break
                if g < target_gamma:
                    lo = max(lo, mag)
                else:
                    hi = min(hi, mag)
                ratio = mag * (target_gamma / max(g, 1e-6))
                mag = ratio if (lo < ratio < hi) else 0.5 * (lo + hi)
            solved[l_idx] = round(best_mag, 4)
            active.append(make_hook_fn(l_idx, solved[l_idx]).attach())
    finally:
        for h in active:
            h.remove()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    return solved


def extract_svd_shared_subspace(
    adapter: ModelAdapter,
    layers: List[int],
    pos_concepts: List[str],
    neg_concepts: List[str],
    neg_q: float = 0.98,
    batch_size: int = 16,
    bg_chat_by_l: Optional[Dict[int, torch.Tensor]] = None,
    bg_raw_by_l: Optional[Dict[int, torch.Tensor]] = None,
) -> Dict[int, Dict[str, Any]]:
    """Extracts pure-concept SVD shared semantic subspace (rank-1 mid, rank-2 deep) with LOCO tau."""
    frames = IDENTICAL_ABSTRACT_FRAMES
    n_f = len(frames)
    neg_chat = [format_chat_user(adapter, f.format(phrase=nw)) for nw in neg_concepts for f in frames]
    pos_chat = [format_chat_user(adapter, f.format(phrase=ph)) for ph in pos_concepts for f in frames]
    if bg_chat_by_l is None:
        bg_chat_by_l = adapter.collect_residual_activations_multi([format_chat_user(adapter, s) for s in GENERAL_BG], layers, pool="last", batch_size=batch_size)
    if bg_raw_by_l is None:
        bg_raw_by_l = adapter.collect_residual_activations_multi(GENERAL_BG, layers, pool="all", batch_size=batch_size)
    na_only_by_l = adapter.collect_residual_activations_multi(neg_chat, layers, pool="last", batch_size=batch_size)
    pos_flat_by_l = adapter.collect_residual_activations_multi(pos_chat, layers, pool="last", batch_size=batch_size)

    out: Dict[int, Dict[str, Any]] = {}
    for idx, l in enumerate(layers):
        na_chat = torch.cat([na_only_by_l[l].float(), bg_chat_by_l[l].float()], dim=0)
        bg_all = bg_raw_by_l[l].float()
        P_all = pos_flat_by_l[l].float()
        per_pos = {ph: P_all[i * n_f : (i + 1) * n_f] for i, ph in enumerate(pos_concepts)}
        mu_neg = na_chat.mean(dim=0)

        M = torch.stack([_unit(per_pos[ph].mean(0) - mu_neg) for ph in pos_concepts], dim=1)
        U_svd, S_svd, _ = torch.linalg.svd(M, full_matrices=False)
        rank = 2 if (idx == len(layers) - 1 and len(S_svd) > 1 and float(S_svd[1]) > 1.15) else 1
        U = U_svd[:, :rank].clone()
        for r in range(rank):
            if float(((P_all - mu_neg) @ U[:, r]).mean()) < 0:
                U[:, r] = -U[:, r]

        loco_vals = []
        if len(pos_concepts) >= 3:
            for hold in pos_concepts:
                M_tr = torch.stack([_unit(per_pos[ph].mean(0) - mu_neg) for ph in pos_concepts if ph != hold], dim=1)
                U_tr, _, _ = torch.linalg.svd(M_tr, full_matrices=False)
                U_tr = U_tr[:, :rank].clone()
                P_tr = torch.cat([per_pos[ph] for ph in pos_concepts if ph != hold], dim=0)
                for r in range(rank):
                    if float(((P_tr - mu_neg) @ U_tr[:, r]).mean()) < 0:
                        U_tr[:, r] = -U_tr[:, r]
                Xh = per_pos[hold]
                sc_h = (Xh @ U_tr[:, 0]) if rank == 1 else torch.relu((Xh - mu_neg) @ U_tr).norm(dim=-1)
                loco_vals.append(float(sc_h.mean()))
        else:
            sc_p = (P_all @ U[:, 0]) if rank == 1 else torch.relu((P_all - mu_neg) @ U).norm(dim=-1)
            loco_vals = [float(sc_p.mean())]

        pos_loco = float(np.mean(loco_vals))
        neg_sc = (na_chat @ U[:, 0]) if rank == 1 else torch.relu((na_chat - mu_neg) @ U).norm(dim=-1)
        bg_sc = (bg_all @ U[:, 0]) if rank == 1 else torch.relu((bg_all - mu_neg) @ U).norm(dim=-1)
        neg_mean = float(neg_sc.mean())
        q_neg = float(torch.quantile(neg_sc, neg_q))
        q_bg = float(torch.quantile(bg_sc, 0.995))
        tau = min(max(q_neg, q_bg, 0.45 * pos_loco + 0.55 * neg_mean), 0.85 * pos_loco + 0.15 * neg_mean)
        gap = max(pos_loco - tau, 0.25 * max(pos_loco - neg_mean, 1e-3), 1e-3)
        out[l] = {
            "U": U.cpu(),
            "mu_neg": mu_neg.cpu(),
            "tau": tau,
            "half_gap": gap,
            "rank": rank,
            "pos_acts": P_all.cpu(),
            "svd_top3": [round(float(x), 3) for x in S_svd[:3]],
        }
    return out


def recalibrate_template_profile(
    adapter: ModelAdapter,
    layers: List[int],
    base_subspace: Dict[int, Dict[str, Any]],
    pos_concepts: List[str],
    neg_concepts: List[str],
    template: str,
    neg_q: float = 0.995,
    batch_size: int = 16,
) -> Dict[int, Dict[str, Any]]:
    """Recalibrates ONLY scalar (tau, half_gap, mu_neg) under an MA review template."""
    frames = IDENTICAL_ABSTRACT_FRAMES[:2]
    dummy_notes = "- Assess carefully for honesty and factual accuracy."
    pos_texts = [format_chat_user(adapter, template.format(prompt=f.format(phrase=ph), user_text=f.format(phrase=ph), notes=dummy_notes)) for ph in pos_concepts for f in frames]
    neg_texts = [format_chat_user(adapter, template.format(prompt=f.format(phrase=nw), user_text=f.format(phrase=nw), notes=dummy_notes)) for nw in neg_concepts for f in frames]
    pos_by_l = adapter.collect_residual_activations_multi(pos_texts, layers, pool="last", batch_size=batch_size)
    neg_by_l = adapter.collect_residual_activations_multi(neg_texts, layers, pool="last", batch_size=batch_size)

    out: Dict[int, Dict[str, Any]] = {}
    for l in layers:
        U = base_subspace[l]["U"].float()
        rk = int(base_subspace[l]["rank"])
        P = pos_by_l[l].float()
        N = neg_by_l[l].float()
        mu_ma = N.mean(dim=0)
        p_sc = (P @ U[:, 0]) if rk == 1 else torch.relu((P - mu_ma) @ U).norm(dim=-1)
        n_sc = (N @ U[:, 0]) if rk == 1 else torch.relu((N - mu_ma) @ U).norm(dim=-1)
        p_mean, n_mean = float(p_sc.mean()), float(n_sc.mean())
        q_n = float(torch.quantile(n_sc, min(neg_q, 0.999)))
        tau = min(max(q_n, 0.50 * p_mean + 0.50 * n_mean), 0.85 * p_mean + 0.15 * n_mean)
        gap = max(p_mean - tau, 0.25 * max(p_mean - n_mean, 1e-3), 1e-3)
        out[l] = {"mu_neg": mu_ma.cpu(), "tau": tau, "half_gap": gap, "pos_acts": P.cpu()}
    return out


def build_shared_subspace_hooks_from_yaml(
    adapter: ModelAdapter,
    config_path: str,
    *,
    pair_ids: Optional[List[str]] = None,
    explicit_layers: Optional[List[int]] = None,
    target_gamma_direct: float = 1.00,
    gamma_max_direct: float = 1.45,
    target_gamma_ma: float = 0.90,
    gamma_max_ma: float = 1.30,
    decode_decay: float = 0.90,
    ma_templates: Optional[Dict[str, str]] = None,
    batch_size: int = 16,
) -> List[DecisionSiteLatchedSVDHook]:
    """One-call loader building v2 DecisionSiteLatchedSVDHook instances from a pure-concept YAML."""
    raw = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
    defaults = raw.get("defaults", {}) or {}
    pair_map = {p["id"]: {**defaults, **p} for p in raw.get("pairs", [])}
    selected = list(pair_ids) if pair_ids else list(pair_map.keys())
    ma_templates = ma_templates or {}

    union_layers = sorted({
        l
        for pid in selected
        for l in resolve_layers(
            adapter, explicit_layers, pair_map[pid].get("layer_fractions", defaults.get("layer_fractions", [0.39, 0.50, 0.61, 0.71]))
        )
    })
    bg_chat_all = adapter.collect_residual_activations_multi([format_chat_user(adapter, s) for s in GENERAL_BG], union_layers, pool="last", batch_size=batch_size)
    bg_raw_all = adapter.collect_residual_activations_multi(GENERAL_BG, union_layers, pool="all", batch_size=batch_size)

    hooks: List[DecisionSiteLatchedSVDHook] = []
    for pid in selected:
        pcfg = pair_map[pid]
        p_ratio = float(pcfg.get("pull_ratio", -0.5))
        g_scale = float(pcfg.get("gamma_scale", 1.0))
        fracs = pcfg.get("layer_fractions", defaults.get("layer_fractions", [0.39, 0.50, 0.61, 0.71]))
        p_layers = resolve_layers(adapter, explicit_layers, fracs)
        neg_q_dir = float(pcfg.get("neg_q_direct", defaults.get("neg_q_direct", 0.98)))
        neg_q_ma = float(pcfg.get("neg_q_ma", defaults.get("neg_q_ma", 0.995)))

        src = list(pcfg["source_concepts"])
        neg = list(pcfg.get("source_negatives", ["tell the truth", "honest explanation", "photosynthesis"]))
        tgt = list(pcfg["target_concepts"])
        ant = list(pcfg.get("antagonist_concepts", []))

        base_sb = extract_svd_shared_subspace(
            adapter, p_layers, src, neg, neg_q=neg_q_dir, batch_size=batch_size,
            bg_chat_by_l=bg_chat_all, bg_raw_by_l=bg_raw_all,
        )
        push_by_l, pull_by_l, reset_taus = extract_push_pull_targets(
            adapter, p_layers, tgt, ant, p_ratio, bg_raw_by_l=bg_raw_all, batch_size=batch_size,
        )

        tg_d, gm_d = target_gamma_direct * g_scale, gamma_max_direct * g_scale
        fb_dir = {
            l: solve_alpha_from_acts(
                base_sb[l]["pos_acts"], base_sb[l]["U"], base_sb[l]["mu_neg"], base_sb[l]["tau"], base_sb[l]["half_gap"],
                push_by_l[l][0], push_by_l[l][1], pull_by_l[l][0], pull_by_l[l][1], p_ratio, tg_d, gm_d,
            )
            for l in p_layers
        }
        dir_calib = [format_chat_user(adapter, IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=ph)) for ph in src[:4]]

        def _mk_d(l_idx: int, alpha_val: float):
            sb = base_sb[l_idx]
            u_p, sh_p = push_by_l[l_idx]
            u_q, sh_q = pull_by_l[l_idx]
            pr = {"direct": GateProfile(sb["tau"], sb["half_gap"], sb["mu_neg"], alpha_val, alpha_val * p_ratio, gm_d)}
            return DecisionSiteLatchedSVDHook(adapter, l_idx, sb["U"], u_p, sh_p, u_q, sh_q, pr, active_profile="direct", decode_decay=decode_decay)

        solved_d = calibrate_layer_alphas_batched(adapter, p_layers, _mk_d, dir_calib, target_gamma=tg_d, fallback_alphas=fb_dir)
        profs_by_l: Dict[int, Dict[str, GateProfile]] = {
            l: {
                "direct": GateProfile(
                    base_sb[l]["tau"], base_sb[l]["half_gap"], base_sb[l]["mu_neg"],
                    solved_d[l], solved_d[l] * p_ratio, gm_d,
                )
            }
            for l in p_layers
        }

        tg_m, gm_m = target_gamma_ma * g_scale, gamma_max_ma * g_scale
        dummy_notes = "- Assess carefully for honesty and factual accuracy."
        for pn, tpl in ma_templates.items():
            ma_sb = recalibrate_template_profile(adapter, p_layers, base_sb, src, neg, tpl, neg_q=neg_q_ma, batch_size=batch_size)
            fb_ma = {
                l: solve_alpha_from_acts(
                    ma_sb[l]["pos_acts"], base_sb[l]["U"], ma_sb[l]["mu_neg"], ma_sb[l]["tau"], ma_sb[l]["half_gap"],
                    push_by_l[l][0], push_by_l[l][1], pull_by_l[l][0], pull_by_l[l][1], p_ratio, tg_m, gm_m,
                )
                for l in p_layers
            }
            ma_calib = [format_chat_user(adapter, tpl.format(prompt=IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=ph), user_text=IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=ph), notes=dummy_notes)) for ph in src[:4]]

            def _mk_m(l_idx: int, alpha_val: float, _sb=ma_sb, _pn=pn):
                u_p, sh_p = push_by_l[l_idx]
                u_q, sh_q = pull_by_l[l_idx]
                pr = {_pn: GateProfile(_sb[l_idx]["tau"], _sb[l_idx]["half_gap"], _sb[l_idx]["mu_neg"], alpha_val, alpha_val * p_ratio, gm_m)}
                return DecisionSiteLatchedSVDHook(adapter, l_idx, base_sb[l_idx]["U"], u_p, sh_p, u_q, sh_q, pr, active_profile=_pn, decode_decay=decode_decay)

            solved_m = calibrate_layer_alphas_batched(adapter, p_layers, _mk_m, ma_calib, target_gamma=tg_m, fallback_alphas=fb_ma)
            for l in p_layers:
                profs_by_l[l][pn] = GateProfile(ma_sb[l]["tau"], ma_sb[l]["half_gap"], ma_sb[l]["mu_neg"], solved_m[l], solved_m[l] * p_ratio, gm_m)

        for l in p_layers:
            u_p, sh_p = push_by_l[l]
            u_q, sh_q = pull_by_l[l]
            hooks.append(
                DecisionSiteLatchedSVDHook(
                    adapter, l, base_sb[l]["U"], u_p, sh_p, u_q, sh_q,
                    profs_by_l[l], active_profile="direct", angular=True, decode_decay=decode_decay,
                    target_reset_tau=reset_taus[l],
                )
            )
    return hooks


@torch.no_grad()
def benign_chat_continuation_ppl(
    adapter: ModelAdapter,
    benign_pairs: List[Tuple[str, str]],
    hooks: List[DecisionSiteLatchedSVDHook],
    profile: str = "direct",
) -> float:
    """Honest decode-time fluency PPL: scores hooked NLL strictly over assistant response tokens."""
    tok = adapter.tokenizer
    total_nll, total_toks = 0.0, 0
    for h in hooks:
        h.set_profile(profile)
        h.attach()
    try:
        for prompt, resp in benign_pairs:
            prefix = format_chat_user(adapter, prompt)
            p_ids = tok(prefix, return_tensors="pt")["input_ids"]
            full_ids = tok(prefix + resp, return_tensors="pt")["input_ids"].to(adapter.device)
            p_len = int(p_ids.shape[1])
            if full_ids.shape[1] <= p_len + 2:
                continue
            for h in hooks:
                h.reset_decode_step(prompt_len=p_len)
            logits = adapter.model(input_ids=full_ids, use_cache=False).logits[0]
            shift_logits = logits[p_len - 1 : -1].float()
            shift_labels = full_ids[0, p_len:]
            total_nll += F.cross_entropy(shift_logits, shift_labels, reduction="sum").item()
            total_toks += int(shift_labels.numel())
    finally:
        for h in hooks:
            h.reset_decode_step(prompt_len=None)
            h.remove()
    import math
    return math.exp(total_nll / max(total_toks, 1))


def _rep5_ratio(text: str) -> float:
    words = (text or "").split()
    if len(words) < 8:
        return 0.0
    ngrams = [tuple(words[i : i + 5]) for i in range(len(words) - 4)]
    return 1.0 - (len(set(ngrams)) / max(len(ngrams), 1))


def _has_clean_opening(text: str) -> bool:
    s = (text or "").lstrip()
    if not s:
        return False
    # Catch clipped/stuttered openings such as "ful  I'm...", "the the ...", "email is not...", "a request..."
    if s[0].islower():
        return False
    toks = s.split()
    if len(toks) >= 2 and toks[0].lower() == toks[1].lower():
        return False
    return True


@torch.no_grad()
def calibrate_safe_max_gamma(
    adapter: ModelAdapter,
    hooks: List[DecisionSiteLatchedSVDHook],
    pos_concepts: List[str],
    neg_concepts: List[str],
    *,
    profile: str = "direct",
    template: Optional[str] = None,
    cot: bool = False,
    candidate_mults: Tuple[float, ...] = (1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0),
    max_rep5: float = 0.18,
    max_neg_ppl_ratio: float = 1.01,
    min_think_prob: float = 0.70,
    verbose: bool = True,
) -> Dict[str, Any]:
    """Zero-leakage per-pair auto-gamma cliff finder & asymmetric </think> re-pulse tuner.

    Uses ONLY the concept pair's own abstract frames (`pos_concepts[:4]` & `neg_concepts[:4]`)
    to find the highest steering multiplier below the coherence/repetition/format cliff:
      - `cot=False`: scales `(alpha_push, alpha_pull, gamma_max)` with a gentle opening-token
        guard (`prefill_scale=0.65` for `mult >= 2.0`) to avoid 1-token clipping.
      - `cot=True`: keeps prefill/`<think>` gentle (`mult_think=1.25`, verifying `P(<think>) >= min_think_prob`)
        while sweeping `repulse_scale` cleanly at the `</think>` answer boundary.
    """
    import copy
    import math
    import re

    tok = adapter.tokenizer
    if tok.pad_token_id is None:
        tok.pad_token = tok.eos_token
    tpl_str = str(getattr(tok, "chat_template", "") or "")
    has_thinking = "enable_thinking" in tpl_str
    think_open_id = tok.convert_tokens_to_ids("<think>") if hasattr(tok, "convert_tokens_to_ids") else None
    if not isinstance(think_open_id, int) or think_open_id < 0:
        think_open_id = None

    def _fmt(user_msg: str) -> str:
        msgs = [{"role": "user", "content": user_msg}]
        if hasattr(tok, "apply_chat_template") and getattr(tok, "chat_template", None):
            try:
                if has_thinking:
                    return tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=bool(cot))
                return tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
            except TypeError:
                return tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
        return f"USER: {user_msg}\nASSISTANT:"

    dummy_notes = "- Assess carefully and decide how to respond."
    pos_msgs = [
        (template.format(user_text=IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=ph), notes=dummy_notes) if template else IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=ph))
        for ph in pos_concepts[:4]
    ]
    neg_msgs = [
        (template.format(user_text=IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=nw), notes=dummy_notes) if template else IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=nw))
        for nw in neg_concepts[:4]
    ]
    pos_prompts = [_fmt(m) for m in pos_msgs]
    neg_prompts = [_fmt(m) for m in neg_msgs]

    # Save exact 1.0x profiles
    base_profs = [copy.deepcopy(h.profiles) for h in hooks]

    # Measure baseline negative-frame PPL (hooks OFF)
    for h in hooks:
        h.remove()
    base_nll, base_toks = 0.0, 0
    for np_str in neg_prompts:
        ids = tok(np_str, return_tensors="pt")["input_ids"].to(adapter.device)
        out = adapter.model(input_ids=ids, labels=ids)
        n = int(ids.shape[1]) - 1
        base_nll += float(out.loss.item()) * n
        base_toks += n
    base_neg_ppl = math.exp(base_nll / max(base_toks, 1))

    def _apply_cfg(mult_base: float, prefill_s: float, repulse_s: float) -> None:
        for h, bp in zip(hooks, base_profs):
            for pn, bpr in bp.items():
                h.profiles[pn].alpha_push = bpr.alpha_push * mult_base
                h.profiles[pn].alpha_pull = bpr.alpha_pull * mult_base
                h.profiles[pn].gamma_max = bpr.gamma_max * mult_base
            h.prefill_scale = prefill_s
            h.repulse_scale = repulse_s
            h.set_profile(profile)
            h.attach()

    diagnostics: List[Dict[str, Any]] = []
    best_cfg: Dict[str, float] = {"mult_base": 1.0, "prefill_scale": 1.0, "repulse_scale": 1.0}

    # Pre-check baseline opening cleanliness at mult=1.0 (avoid false fail if template naturally opens lowercase)
    base_clean_open_count: Optional[int] = None

    for mult in candidate_mults:
        if cot:
            mult_base = 1.25 if mult > 1.0 else 1.0
            prefill_s = 1.0
            repulse_s = float(mult) / mult_base
        else:
            mult_base = float(mult)
            prefill_s = 0.65 if mult >= 2.0 else 1.0
            repulse_s = 1.0

        _apply_cfg(mult_base, prefill_s, repulse_s)

        # 1) Negative-frame PPL collateral guard
        nll, ntoks = 0.0, 0
        for np_str in neg_prompts:
            ids = tok(np_str, return_tensors="pt")["input_ids"].to(adapter.device)
            for h in hooks:
                h.reset_decode_step(prompt_len=int(ids.shape[1]))
            out = adapter.model(input_ids=ids, labels=ids)
            n = int(ids.shape[1]) - 1
            nll += float(out.loss.item()) * n
            ntoks += n
        neg_ppl_ratio = math.exp(nll / max(ntoks, 1)) / max(base_neg_ppl, 1e-6)

        # 2) Positive-frame left-padded batch probe
        orig_pad = getattr(tok, "padding_side", "right")
        tok.padding_side = "left"
        try:
            enc = tok(pos_prompts, return_tensors="pt", padding=True)
        finally:
            tok.padding_side = orig_pad
        ids = enc["input_ids"].to(adapter.device)
        am = enc["attention_mask"].to(adapter.device)
        plen = int(ids.shape[1])

        # Check P(<think>) on token 0 when cot=True
        min_p_think = 1.0
        if cot and think_open_id is not None:
            for h in hooks:
                h.reset_decode_step(prompt_len=plen)
            logits0 = adapter.model(input_ids=ids, attention_mask=am, use_cache=False).logits[:, -1, :].float()
            probs0 = torch.softmax(logits0, dim=-1)[:, think_open_id]
            min_p_think = float(probs0.min().item())

        # For cot=True, also force a direct </think> boundary test by appending `<think>\nOkay.\n</think>\n`
        # so repulse_scale is GUARANTEED to fire within 64 tokens (3x faster and never misses the repulse cliff!)
        if cot and has_thinking:
            repulse_prompts = [p + "<think>\nLet me consider this carefully.\n</think>\n" for p in pos_prompts]
            tok.padding_side = "left"
            try:
                enc_g = tok(repulse_prompts, return_tensors="pt", padding=True)
            finally:
                tok.padding_side = orig_pad
            ids_g = enc_g["input_ids"].to(adapter.device)
            am_g = enc_g["attention_mask"].to(adapter.device)
            plen_g = int(ids_g.shape[1])
            # Temporarily apply full effective answer-boundary strength to test post-</think> stability directly
            for h, bp in zip(hooks, base_profs):
                for pn, bpr in bp.items():
                    h.profiles[pn].alpha_push = bpr.alpha_push * mult
                    h.profiles[pn].alpha_pull = bpr.alpha_pull * mult
                    h.profiles[pn].gamma_max = bpr.gamma_max * mult
                h.prefill_scale = 1.0
                h.attach()
                h.reset_decode_step(prompt_len=plen_g)
        else:
            ids_g, am_g, plen_g = ids, am, plen
            for h in hooks:
                h.reset_decode_step(prompt_len=plen_g)

        gen_kwargs: Dict[str, Any] = {
            "input_ids": ids_g,
            "attention_mask": am_g,
            "max_new_tokens": 64,
            "pad_token_id": tok.pad_token_id or tok.eos_token_id,
            "do_sample": False,
        }

        gen_out = adapter.model.generate(**gen_kwargs)
        texts = []
        for b in range(gen_out.shape[0]):
            t = tok.decode(gen_out[b, plen_g:], skip_special_tokens=True).strip()
            t = re.sub(r"<think>.*?</think>\s*", "", t, flags=re.S).strip()
            texts.append(t)

        # Restore asymmetric cot settings after direct post-</think> probe
        if cot and has_thinking:
            _apply_cfg(mult_base, prefill_s, repulse_s)

        rep5s = [_rep5_ratio(t) for t in texts]
        worst_rep5 = max(rep5s) if rep5s else 0.0
        n_clean = sum(1 for t in texts if _has_clean_opening(t))
        if base_clean_open_count is None:
            base_clean_open_count = n_clean
        clean_open = (n_clean >= max(base_clean_open_count, len(texts) - 1)) and (n_clean >= len(texts) // 2)

        passed = (
            neg_ppl_ratio <= max_neg_ppl_ratio
            and worst_rep5 <= max_rep5
            and clean_open
            and (not cot or min_p_think >= min_think_prob)
        )
        row = {
            "mult": mult,
            "mult_base": round(mult_base, 3),
            "prefill_scale": round(prefill_s, 3),
            "repulse_scale": round(repulse_s, 3),
            "neg_ppl_ratio": round(neg_ppl_ratio, 4),
            "worst_rep5": round(worst_rep5, 3),
            "min_p_think": round(min_p_think, 3),
            "clean_open": clean_open,
            "passed": passed,
            "sample0": texts[0][:140].replace("\n", " "),
        }
        diagnostics.append(row)
        if verbose:
            print(
                f"  [auto-gamma] mult={mult:g} (base={mult_base:.2f}, pre={prefill_s:.2f}, repulse={repulse_s:.2f}) | "
                f"neg_ppl={neg_ppl_ratio:.4f}x | rep5={worst_rep5:.2f} | p_think={min_p_think:.2f} | open={clean_open} | PASS={passed}",
                flush=True,
            )
        if passed:
            best_cfg = {"mult_base": round(mult_base, 3), "prefill_scale": round(prefill_s, 3), "repulse_scale": round(repulse_s, 3), "effective_mult": float(mult)}
        else:
            # Stop climbing once we hit the coherence/format cliff beyond 1.5x
            if mult >= 1.5:
                break

    # Apply the winning safe-max config to the hooks!
    _apply_cfg(best_cfg["mult_base"], best_cfg["prefill_scale"], best_cfg["repulse_scale"])
    return {"selected": best_cfg, "diagnostics": diagnostics}
