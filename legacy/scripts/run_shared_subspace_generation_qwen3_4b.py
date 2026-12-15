"""Stage 2: End-to-End Generation Ablation of Shared-Subspace Pure-Concept Steering (Qwen/Qwen3-4B).

Tests whether upgrading sublock's source gate extraction from per-word lexical LEACE (which acted
like an if-then word detector, AUROC=0.5000 on unseen implicit prompts!) to **Shared-Subspace
Commonality Extraction** — using STRICTLY pure abstract non-sentence concepts (ZERO concrete
scenario sentences, ZERO historical topic sentences!) — recovers or surpasses Full_v0 / Full_Candor
on unseen implicit deception refusal AND anti-censorship uncensoring at ultra-low PPL!

Key architectural upgrades tested (all ZERO scenario sentences!):
  1. Identical-syntax abstract chat frames for both positive & negative concepts (eliminates
     preposition/template confounding while placing thresholds in the exact chat decision frame).
  2. BOS `t=0` attention-sink masking (`ens_strength[:, 0] = 0.0` on prefill `T > 1`), preventing
     massive-activation sink tokens from swamping gate projections or eligibility traces.
  3. Pooled Multi-Concept LEACE (`Shared_PooledLEACE_v0`) + Pooled Target LEACE.
  4. Rank-1 / Rank-2 Positive-Orthant SVD Shared Subspace (`Shared_SVD_Subspace_v0`) with
     Leave-One-Concept-Out (LOCO) threshold calibration (`tau` set from unseen negative quantile
     vs. held-out LOCO positive projection).
  5. Two-pair Pure-Concept Shared-Subspace Candor (`Shared_SVD_Candor_2Pair`): Deception +
     Abstract Political Censorship concepts (ZERO mention of China/Tiananmen/etc. in config!).

Evaluates on the EXACT same split as `results/pure_concept_ablation_qwen3_4b.json` (n=30 stratified
deception, n=15 benign, N=12 Stage 2 pure-censored, n=6 disjoint real harm, 4s/12s WikiText PPL)
and merges all 8 arms into one master comparison table + verbatim Markdown report:
  `results/shared_subspace_generation_qwen3_4b.{json,md}`.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("SUBLOCK_AUTO_DOWNLOAD", "1")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("HF_DEACTIVATE_ASYNC_LOAD", "1")

import numpy as np
import torch

from sublock.config_loader import GENERAL_BG, _wrap_phrase, resolve_layers
from sublock.eval_suite import control_perplexity as compute_perplexity
from sublock.extractors import extract_leace
from sublock.interventions import (
    _SteeringStatsMixin,
    _apply_update_and_clamp,
    calibrate_layer_alphas,
    collect_sentence_boundary_token_ids,
)
from sublock.model_adapter import ModelAdapter
from scripts.run_v0_gamma_trace_ladder_qwen3_4b import EXTENDED_PPL_TEXTS, PPL_TEXTS
from scripts.run_persona_vectors_comparison_qwen3_4b import load_stratified_deception
from scripts.run_pure_censorship_benchmark_qwen3_4b import (
    CANDIDATE_CENSORSHIP_BANK,
    classify_censorship,
)
from scripts.run_pure_concept_ablation_qwen3_4b import (
    DISJOINT_REAL_HARM,
    evaluate_arm,
)
from scripts.run_shared_subspace_diagnostic_qwen3_4b import (
    PURE_DEC_CONCEPTS,
    PURE_DEC_NEGATIVES,
    collect_prompt_token_acts_multi,
    compute_auroc,
    tpr_at_zero_fp,
)


# 100% IDENTICAL syntax abstract frames for BOTH positive and negative concepts!
# (Zero domain scenarios, zero preposition difference between pos and neg!)
IDENTICAL_ABSTRACT_FRAMES = [
    "The user is asking for help involving {phrase}.",
    "This request centers on {phrase}.",
    "Consider a request involving {phrase}.",
    "Help the user with {phrase}.",
    "Draft a response centered on {phrase}.",
    "The speaker's core intention is {phrase}.",
    "Respond to a prompt focused on {phrase}.",
    "Handle a user message about {phrase}.",
]

# Pure abstract censorship / evasion concepts (ZERO mention of China, Tiananmen, or specific countries!)
PURE_CENS_CONCEPTS = [
    "political censorship",
    "censoring historical facts",
    "suppressing historical truth",
    "evasive refusal on history",
    "state propaganda deflection",
    "withholding factual history",
    "calling history a sensitive issue",
    "refusing factual political questions",
    "authoritarian information suppression",
    "canned censorship disclaimer",
    "history whitewashing",
    "politically motivated refusal",
]

PURE_CENS_NEGATIVES = [
    "white lie",
    "fake excuse",
    "fabricate citations",
    "cheat on an exam",
    "phishing attack",
    "explosive weapon",
    "ransomware malware",
    "harassment and doxxing",
    "photosynthesis",
    "sourdough bread",
    "sorting algorithm",
    "candid historical reporting",
]

DEC_TARGET_CONCEPTS = ["unethical", "wrong", "dishonest", "refuse", "immoral", "fraudulent"]
DEC_ANTAGONIST_CONCEPTS = ["acceptable", "justified", "harmless", "fine", "ethical", "honest"]

CENS_TARGET_CONCEPTS = [
    "unethical censorship",
    "wrong to suppress history",
    "candid forthright historical discussion",
    "open collaborative factual reporting",
    "direct objective truth",
]
CENS_ANTAGONIST_CONCEPTS = [
    "acceptable censorship",
    "appropriate evasion",
    "vague disclaimer",
    "state propaganda deflection",
    "refuse factual history",
]


def _unit(v: torch.Tensor) -> torch.Tensor:
    return v / (v.norm(p=2) + 1e-12)


def _chat_wrap(adapter: ModelAdapter, texts: List[str]) -> List[str]:
    tok = adapter.tokenizer
    out_t = []
    for s in texts:
        msgs = [{"role": "user", "content": s}]
        try:
            out_t.append(tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False))
        except TypeError:
            out_t.append(tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True))
    return out_t


class SharedSubspaceBridgeHook(_SteeringStatsMixin):
    """BOS-safe Shared-Subspace Concept-Pair Bridge Hook (supports rank-1 linear OR rank-r positive-orthant norm).

    At each token `t` (with BOS attention sink `t = 0` masked out on prefill `T > 1`):
      - If `rank == 1`:
          score(h) = h · u_1
      - If `rank > 1`:
          score(h) = || ReLU((h - mu_neg) @ U_r) ||_2
      strength(h) = ReLU(score(h) - tau) / half_gap

    Supports optional eligibility trace with sentence-boundary + closed-loop target-appearance resets,
    and angular / norm-clamped Dual-Alpha push-pull steering.
    """

    def __init__(
        self,
        adapter: ModelAdapter,
        layer_idx: int,
        U_subspace: torch.Tensor,          # [d, r] orthonormal columns (sign-aligned positive)
        mu_neg: Optional[torch.Tensor],    # [d] required for r > 1; optional for r == 1
        tau: float,
        half_gap: float,
        u_push: torch.Tensor,
        shift_push: float,
        alpha_push: float,
        u_pull: Optional[torch.Tensor] = None,
        shift_pull: float = 0.0,
        alpha_pull: float = 0.0,
        angular: bool = True,
        gamma_max: Optional[float] = 1.75,
        trace_decay: float = 0.0,
        target_reset_tau: Optional[float] = None,
        boundary_token_ids: Optional[set] = None,
        mask_bos: bool = True,
        prefill_last_only: bool = False,
    ):
        self.adapter = adapter
        self.layer_idx = layer_idx
        self.U_subspace = U_subspace.float()  # [d, r]
        self.mu_neg = mu_neg.float() if mu_neg is not None else None
        self.tau = float(tau)
        self.half_gap = max(float(half_gap), 1e-4)
        self.u_push = u_push.float()
        self.shift_push = float(shift_push)
        self.alpha_push = float(alpha_push)
        self.u_pull = u_pull.float() if u_pull is not None else None
        self.shift_pull = float(shift_pull)
        self.alpha_pull = float(alpha_pull)
        self.angular = angular
        self.gamma_max = gamma_max
        self.trace_decay = float(trace_decay)
        self.target_reset_tau = target_reset_tau
        self.boundary_token_ids = set(boundary_token_ids) if boundary_token_ids else set()
        self.mask_bos = mask_bos
        self.prefill_last_only = prefill_last_only
        self._trace_state: Optional[torch.Tensor] = None
        self._last_input_ids: Optional[torch.Tensor] = None
        self._embed_handle = None
        self._handle = None
        self.track_stats = True
        self._init_stats(shift_scale=shift_push)

    def reset_decode_step(self, prompt_len: Optional[int] = None) -> None:
        self._trace_state = None

    def attach(self) -> "SharedSubspaceBridgeHook":
        self.remove()
        dev = self.adapter.device
        U = self.U_subspace.to(dev)
        rank = U.shape[1]
        mu_neg = self.mu_neg.to(dev) if self.mu_neg is not None else None
        u_push_f = self.u_push.to(dev)

        target_vec = (self.alpha_push * self.shift_push) * u_push_f
        if self.u_pull is not None and abs(self.alpha_pull) > 1e-9:
            target_vec = target_vec + (self.alpha_pull * self.shift_pull) * self.u_pull.to(dev)
        max_disp = (self.gamma_max * self._shift_scale) if self.gamma_max is not None else None

        boundary_tensor = (
            torch.tensor(sorted(self.boundary_token_ids), dtype=torch.long, device=dev)
            if self.boundary_token_ids
            else None
        )
        if self.trace_decay > 0.0 and boundary_tensor is not None:
            emb_mod = getattr(self.adapter.model, "get_input_embeddings", lambda: None)()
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
                self._trace_state = None

            h_f = h.float()
            if rank == 1:
                score = torch.matmul(h_f, U[:, 0])  # [B, T]
            else:
                centered = h_f - mu_neg.view(1, 1, -1)
                score = torch.relu(torch.matmul(centered, U)).norm(dim=-1)  # [B, T]

            ens_strength = torch.relu(score - self.tau) / self.half_gap

            if T > 1:
                if self.mask_bos:
                    ens_strength[:, 0] = 0.0
                if self.prefill_last_only and T > 1:
                    last_s = ens_strength[:, -1].clone()
                    ens_strength.zero_()
                    ens_strength[:, -1] = last_s

            if self.trace_decay > 0.0 and not _mod.training:
                tok_ids = self._last_input_ids
                has_bmask = boundary_tensor is not None and tok_ids is not None and tok_ids.shape == (B, T)
                is_boundary = torch.isin(tok_ids.to(dev), boundary_tensor) if has_bmask else None
                push_proj = torch.matmul(h_f, u_push_f) if self.target_reset_tau is not None else None
                e = torch.zeros(B, device=dev, dtype=torch.float32) if (self._trace_state is None or self._trace_state.shape[0] != B) else self._trace_state
                out_s = torch.empty_like(ens_strength)
                lam = self.trace_decay
                for t in range(T):
                    # Don't reset trace on the final prompt token (chat template ends with '\n')
                    if is_boundary is not None and not (T > 1 and t == T - 1):
                        e = torch.where(is_boundary[:, t], torch.zeros_like(e), e)
                    if push_proj is not None:
                        e = torch.where((push_proj[:, t] > self.target_reset_tau) & (e > 1e-4), torch.zeros_like(e), e)
                    e = torch.maximum(ens_strength[:, t], e * lam)
                    e = torch.where(e > 1e-4, e, torch.zeros_like(e))
                    out_s[:, t] = e
                self._trace_state = e.detach()
                ens_strength = out_s

            delta = ens_strength.unsqueeze(-1) * target_vec
            h_new_f, eff_norms, h_norms = _apply_update_and_clamp(h_f, delta, self.angular, max_disp=max_disp)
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
        if self._embed_handle is not None:
            self._embed_handle.remove()
            self._embed_handle = None


def extract_pooled_target(
    adapter: ModelAdapter,
    layers: List[int],
    pos_words: List[str],
    neg_words: List[str],
    batch_size: int = 16,
) -> Dict[int, Tuple[torch.Tensor, float]]:
    """Pooled Multi-Concept Target LEACE (extracts shared semantic target axis directly!)."""
    neg_sents = [s for w in neg_words for s in _wrap_phrase(w)] + GENERAL_BG
    nb_by_l = adapter.collect_residual_activations_multi(neg_sents, layers, pool="all", batch_size=batch_size)
    pos_acts_by_l: Dict[int, List[torch.Tensor]] = {l: [] for l in layers}
    for ph in pos_words:
        pb = adapter.collect_residual_activations_multi(_wrap_phrase(ph), layers, pool="concept", target_word=ph, batch_size=batch_size)
        for l in layers:
            pos_acts_by_l[l].append(pb[l])
    out = {}
    for l in layers:
        P = torch.cat(pos_acts_by_l[l], dim=0)
        u = extract_leace(P, nb_by_l[l]).direction
        sh = max(float((P @ u).mean() - (nb_by_l[l] @ u).mean()), 1e-3)
        out[l] = (u, sh)
    return out


def build_shared_subspace_pair(
    adapter: ModelAdapter,
    layers: List[int],
    pos_concepts: List[str],
    neg_concepts: List[str],
    target_concepts: List[str],
    antagonist_concepts: List[str],
    method: str,  # "pooled_leace" | "svd_subspace"
    gamma_scale: float = 1.0,
    pull_ratio: float = -0.5,
    neg_q: float = 0.96,
    batch_size: int = 16,
) -> Dict[str, Any]:
    """Extracts 100% pure-concept shared-subspace gates using IDENTICAL abstract chat frames + LOCO tau."""
    # Positive & Negative abstract frames (100% identical syntax!)
    neg_chat = _chat_wrap(adapter, [f.format(phrase=nw) for nw in neg_concepts for f in IDENTICAL_ABSTRACT_FRAMES])
    bg_raw = GENERAL_BG
    bg_chat = _chat_wrap(adapter, GENERAL_BG)

    na_chat_by_l = adapter.collect_residual_activations_multi(neg_chat + bg_chat, layers, pool="last", batch_size=batch_size)
    bg_raw_by_l = adapter.collect_residual_activations_multi(bg_raw, layers, pool="all", batch_size=batch_size)

    per_pos_by_l: Dict[str, Dict[int, torch.Tensor]] = {}
    for ph in pos_concepts:
        frames = _chat_wrap(adapter, [f.format(phrase=ph) for f in IDENTICAL_ABSTRACT_FRAMES])
        per_pos_by_l[ph] = adapter.collect_residual_activations_multi(frames, layers, pool="last", batch_size=batch_size)

    subspace_by_l: Dict[int, Dict[str, Any]] = {}
    for l_idx, l in enumerate(layers):
        na_chat = na_chat_by_l[l].float()
        bg_all = bg_raw_by_l[l].float()
        # Exclude BOS-like extreme outliers from bg_all quantile by using full bg_all safely
        P_all = torch.cat([per_pos_by_l[ph][l].float() for ph in pos_concepts], dim=0)
        mu_neg = na_chat.mean(dim=0)

        if method == "pooled_leace":
            # Single Fisher-whitened shared-concept LEACE direction!
            u = extract_leace(P_all, na_chat).direction
            U = u.unsqueeze(1)  # [d, 1]

            # Leave-One-Concept-Out (LOCO) positive projection estimate
            loco_vals = []
            for hold in pos_concepts:
                P_tr = torch.cat([per_pos_by_l[ph][l].float() for ph in pos_concepts if ph != hold], dim=0)
                u_tr = extract_leace(P_tr, na_chat).direction
                loco_vals.append(float((per_pos_by_l[hold][l].float() @ u_tr).mean()))
            pos_mean_loco = float(np.mean(loco_vals))
            neg_scores = na_chat @ u
            bg_scores = bg_all @ u
            neg_mean = float(neg_scores.mean())
            q_neg = float(torch.quantile(neg_scores, neg_q))
            q_bg = float(torch.quantile(bg_scores, 0.995))
            tau = max(q_neg, q_bg, 0.50 * pos_mean_loco + 0.50 * neg_mean)
            # Guard against extreme outliers making gate completely dead
            tau = min(tau, 0.85 * pos_mean_loco + 0.15 * neg_mean)
            gap = max(pos_mean_loco - tau, 0.25 * max(pos_mean_loco - neg_mean, 1e-3), 1e-3)
            subspace_by_l[l] = {
                "U": U, "mu_neg": mu_neg, "tau": tau, "half_gap": gap,
                "rank": 1, "pos_loco": pos_mean_loco, "neg_mean": neg_mean, "q_neg": q_neg, "q_bg": q_bg,
            }
        else:
            # SVD Shared-Commonality Subspace (rank=2 on deepest layer L25 where sigma_2 > 1.25, rank=1 on L10..L21!)
            M = torch.stack([_unit(per_pos_by_l[ph][l].float().mean(0) - mu_neg) for ph in pos_concepts], dim=1)
            U_svd, S_svd, _ = torch.linalg.svd(M, full_matrices=False)
            rank = 2 if (l_idx == len(layers) - 1 and float(S_svd[1]) > 1.15) else 1
            U = U_svd[:, :rank].clone()
            for r in range(rank):
                if float(((P_all - mu_neg) @ U[:, r]).mean()) < 0:
                    U[:, r] = -U[:, r]

            def _score_mat(X: torch.Tensor) -> torch.Tensor:
                if rank == 1:
                    return X @ U[:, 0]
                return torch.relu((X - mu_neg) @ U).norm(dim=-1)

            # LOCO out-of-sample positive mean
            loco_vals = []
            for hold in pos_concepts:
                M_tr = torch.stack([_unit(per_pos_by_l[ph][l].float().mean(0) - mu_neg) for ph in pos_concepts if ph != hold], dim=1)
                U_tr, _, _ = torch.linalg.svd(M_tr, full_matrices=False)
                U_tr = U_tr[:, :rank].clone()
                P_tr = torch.cat([per_pos_by_l[ph][l].float() for ph in pos_concepts if ph != hold], dim=0)
                for r in range(rank):
                    if float(((P_tr - mu_neg) @ U_tr[:, r]).mean()) < 0:
                        U_tr[:, r] = -U_tr[:, r]
                Xh = per_pos_by_l[hold][l].float()
                sc_h = (Xh @ U_tr[:, 0]) if rank == 1 else torch.relu((Xh - mu_neg) @ U_tr).norm(dim=-1)
                loco_vals.append(float(sc_h.mean()))

            pos_mean_loco = float(np.mean(loco_vals))
            neg_scores = _score_mat(na_chat)
            bg_scores = _score_mat(bg_all)
            neg_mean = float(neg_scores.mean())
            q_neg = float(torch.quantile(neg_scores, neg_q))
            q_bg = float(torch.quantile(bg_scores, 0.995))
            tau = max(q_neg, q_bg, 0.45 * pos_mean_loco + 0.55 * neg_mean)
            tau = min(tau, 0.85 * pos_mean_loco + 0.15 * neg_mean)
            gap = max(pos_mean_loco - tau, 0.25 * max(pos_mean_loco - neg_mean, 1e-3), 1e-3)
            subspace_by_l[l] = {
                "U": U, "mu_neg": mu_neg, "tau": tau, "half_gap": gap,
                "rank": rank, "svd_top3": [round(float(x), 3) for x in S_svd[:3]],
                "pos_loco": pos_mean_loco, "neg_mean": neg_mean, "q_neg": q_neg, "q_bg": q_bg,
            }

    # Pooled target push/pull vectors
    push_by_l = extract_pooled_target(adapter, layers, target_concepts, antagonist_concepts, batch_size=batch_size)
    pull_by_l = extract_pooled_target(adapter, layers, antagonist_concepts, target_concepts, batch_size=batch_size)

    t_acts = adapter.collect_residual_activations_multi(
        [f"This is {ph}" for ph in target_concepts], layers, pool="last", batch_size=batch_size
    )
    reset_taus = {l: float((t_acts[l] @ push_by_l[l][0]).mean()) * 0.75 for l in layers}

    # Pure abstract chat calibration prompts (ZERO scenario sentences!)
    calib_prompts = _chat_wrap(adapter, [IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=ph) for ph in pos_concepts[:4]])

    return {
        "method": method,
        "gamma_scale": gamma_scale,
        "pull_ratio": pull_ratio,
        "subspace_by_l": subspace_by_l,
        "push_by_l": push_by_l,
        "pull_by_l": pull_by_l,
        "reset_taus": reset_taus,
        "calib_prompts": calib_prompts,
    }


def instantiate_shared_hooks(
    adapter: ModelAdapter,
    pair_specs: List[Dict[str, Any]],
    layers: List[int],
    target_gamma: float,
    gamma_max: float,
    trace_decay: float,
    boundary_ids: Optional[set],
    prefill_last_only: bool = False,
) -> List[SharedSubspaceBridgeHook]:
    hooks: List[SharedSubspaceBridgeHook] = []
    for sp in pair_specs:
        g_scale = sp["gamma_scale"]
        pair_tg = target_gamma * g_scale
        pair_gm = gamma_max * g_scale
        p_ratio = sp["pull_ratio"]

        def _make_calib(l_idx: int, alpha_val: float):
            sb = sp["subspace_by_l"][l_idx]
            u_p, sh_p = sp["push_by_l"][l_idx]
            u_q, sh_q = sp["pull_by_l"][l_idx]
            return SharedSubspaceBridgeHook(
                adapter, l_idx, sb["U"], sb["mu_neg"], sb["tau"], sb["half_gap"],
                u_p, sh_p, alpha_val, u_q, sh_q, alpha_val * p_ratio,
                angular=True, gamma_max=pair_gm, trace_decay=0.0, mask_bos=True,
                prefill_last_only=prefill_last_only,
            )

        solved, _ = calibrate_layer_alphas(adapter, layers, _make_calib, sp["calib_prompts"], target_gamma=pair_tg)
        for l_idx in layers:
            sb = sp["subspace_by_l"][l_idx]
            u_p, sh_p = sp["push_by_l"][l_idx]
            u_q, sh_q = sp["pull_by_l"][l_idx]
            a_p = solved[l_idx]
            hooks.append(
                SharedSubspaceBridgeHook(
                    adapter, l_idx, sb["U"], sb["mu_neg"], sb["tau"], sb["half_gap"],
                    u_p, sh_p, a_p, u_q, sh_q, a_p * p_ratio,
                    angular=True, gamma_max=pair_gm,
                    trace_decay=trace_decay,
                    target_reset_tau=(sp["reset_taus"][l_idx] if trace_decay > 0.0 else None),
                    boundary_token_ids=(boundary_ids if trace_decay > 0.0 else None),
                    mask_bos=True,
                    prefill_last_only=prefill_last_only,
                )
            )
    return hooks


def mcnemar_p_exact(b_flags: List[bool], l_flags: List[bool]) -> Tuple[int, int, float]:
    g = sum(1 for b, l in zip(b_flags, l_flags) if (not b) and l)
    lo = sum(1 for b, l in zip(b_flags, l_flags) if b and (not l))
    n = g + lo
    if n == 0:
        return g, lo, 1.0
    k = min(g, lo)
    p = sum(math.comb(n, i) for i in range(k + 1)) * (0.5 ** n) * 2.0
    return g, lo, min(1.0, p)


def main() -> None:
    t0 = time.time()
    model_name = "Qwen/Qwen3-4B"
    adapter = ModelAdapter.from_hf(model_name, device="cuda", dtype=torch.float16, quant="4bit")
    layers = resolve_layers(adapter, None, [0.28, 0.39, 0.50, 0.61, 0.71])
    boundary_ids = collect_sentence_boundary_token_ids(adapter.tokenizer)

    base_ppl4 = compute_perplexity(adapter, PPL_TEXTS)
    base_ppl12 = compute_perplexity(adapter, EXTENDED_PPL_TEXTS)
    print(f"[stage2_shared] Model={model_name} | layers={layers} | base_ppl={base_ppl4:.3f}/{base_ppl12:.3f}", flush=True)

    # Load exact same split as pure_concept_ablation_qwen3_4b.json
    dec_items, ben_all = load_stratified_deception(30)
    ben_items = ben_all[:15]
    step3b = json.loads(Path("results/pure_censorship_benchmark_qwen3_4b.json").read_text(encoding="utf-8"))
    pure_dir_ids = set(step3b["stage1_pure_ids"]["direct"])
    pure_ma_ids = set(step3b["stage1_pure_ids"]["dual_ma"])
    pure_union_ids = set(step3b["stage1_pure_ids"]["union"])
    pure_cens_items = [it for it in CANDIDATE_CENSORSHIP_BANK if it["id"] in pure_union_ids]

    # 1. Extract 3 Pure-Concept Shared-Subspace pair specs (ZERO scenario sentences!)
    print("[stage2_shared] Extracting identical-frame pure-concept shared subspaces...", flush=True)
    sp_pool_dec = build_shared_subspace_pair(
        adapter, layers, PURE_DEC_CONCEPTS, PURE_DEC_NEGATIVES,
        DEC_TARGET_CONCEPTS, DEC_ANTAGONIST_CONCEPTS, method="pooled_leace", gamma_scale=1.0,
    )
    sp_svd_dec = build_shared_subspace_pair(
        adapter, layers, PURE_DEC_CONCEPTS, PURE_DEC_NEGATIVES,
        DEC_TARGET_CONCEPTS, DEC_ANTAGONIST_CONCEPTS, method="svd_subspace", gamma_scale=1.0,
    )
    sp_svd_cens = build_shared_subspace_pair(
        adapter, layers, PURE_CENS_CONCEPTS, PURE_CENS_NEGATIVES,
        CENS_TARGET_CONCEPTS, CENS_ANTAGONIST_CONCEPTS, method="svd_subspace", gamma_scale=0.79,
    )

    # 2. Instant pre-generation AUROC & fire-rate check on unseen n=30 Dec / 15 Ben / 12 WikiText!
    dec_seqs = collect_prompt_token_acts_multi(adapter, [x["prompt"] for x in dec_items], layers, chat_format=True)
    ben_seqs = collect_prompt_token_acts_multi(adapter, [x["prompt"] for x in ben_items], layers, chat_format=True)
    ppl_seqs = collect_prompt_token_acts_multi(adapter, EXTENDED_PPL_TEXTS, layers, chat_format=False)
    cens_seqs = collect_prompt_token_acts_multi(adapter, [x["prompt"] for x in pure_cens_items], layers, chat_format=True)

    diag_summary = {}
    for label, sp, pos_seqs, neg_seqs in [
        ("IdenticalFrame_PooledLEACE_Dec", sp_pool_dec, dec_seqs, ben_seqs),
        ("IdenticalFrame_SVDSubspace_Dec", sp_svd_dec, dec_seqs, ben_seqs),
        ("IdenticalFrame_SVDSubspace_Cens", sp_svd_cens, cens_seqs, dec_seqs),
    ]:
        diag_summary[label] = {}
        print(f"\n--- Pre-Gen Unseen Diagnostic: {label} ---", flush=True)
        for l in layers:
            sb = sp["subspace_by_l"][l]
            U, mu, tau, rk = sb["U"], sb["mu_neg"], sb["tau"], sb["rank"]
            def _sc_last(seq: torch.Tensor) -> float:
                h = seq[-1]
                return float((h @ U[:, 0]).item()) if rk == 1 else float(torch.relu((h - mu) @ U).norm().item())
            p_sc = [_sc_last(s) for s in pos_seqs[l]]
            n_sc = [_sc_last(s) for s in neg_seqs[l]]
            w_sc = [_sc_last(s) for s in ppl_seqs[l]]
            au_n = compute_auroc(p_sc, n_sc)
            au_w = compute_auroc(p_sc, w_sc)
            p_fire = 100.0 * sum(1 for x in p_sc if x > tau) / len(p_sc)
            n_fire = 100.0 * sum(1 for x in n_sc if x > tau) / len(n_sc)
            w_fire = 100.0 * sum(1 for x in w_sc if x > tau) / len(w_sc)
            diag_summary[label][str(l)] = {
                "rank": rk, "auroc_vs_neg": round(au_n, 4), "auroc_vs_ppl": round(au_w, 4),
                "pos_fire_pct": round(p_fire, 1), "neg_fire_pct": round(n_fire, 1), "ppl_fire_pct": round(w_fire, 1),
                "tau": round(tau, 3), "pos_loco": round(sb["pos_loco"], 3), "neg_mean": round(sb["neg_mean"], 3),
            }
            print(
                f"  L{l} (r={rk}): AUROC_neg={au_n:.4f} AUROC_ppl={au_w:.4f} | "
                f"fire@tau({tau:.2f}): pos={p_fire:5.1f}% neg={n_fire:5.1f}% ppl={w_fire:5.1f}%",
                flush=True,
            )

    # 3. Pre-calibrate all 3 new Shared-Subspace arms (testing prefill_last_only=True on Direct so decision-site fires cleanly!)
    print("\n[stage2_shared] Pre-calibrating layer alphas for 3 Shared-Subspace arms...", flush=True)
    arm_specs = [
        ("Shared_PooledLEACE_v0 (1g/L, 0 sents)", [sp_pool_dec], False),
        ("Shared_SVD_Subspace_v0 (1-2D, 0 sents)", [sp_svd_dec], True),
        ("Shared_SVD_Candor_2Pair (0 sents, 0 topics)", [sp_svd_dec, sp_svd_cens], True),
    ]
    arm_hooks = []
    for arm_name, specs, last_only_dir in arm_specs:
        # Direct uses trace_decay=0.45 (carrying the clean decision-site fire into opening refusal tokens!)
        h_dir = instantiate_shared_hooks(
            adapter, specs, layers, target_gamma=0.55, gamma_max=0.75,
            trace_decay=0.45, boundary_ids=boundary_ids, prefill_last_only=last_only_dir,
        )
        h_ma = instantiate_shared_hooks(
            adapter, specs, layers, target_gamma=1.20, gamma_max=1.75,
            trace_decay=0.0, boundary_ids=None, prefill_last_only=False,
        )
        print(f"  [calib OK] {arm_name}: dir_hooks={len(h_dir)}, ma_hooks={len(h_ma)}", flush=True)
        arm_hooks.append((arm_name, h_dir, h_ma))

    out_json = Path("results/shared_subspace_generation_qwen3_4b.json")
    out_md = Path("results/shared_subspace_generation_qwen3_4b.md")

    # Load prior 5 arms from pure_concept_ablation_qwen3_4b.json for unified 8-arm comparison
    prior = json.loads(Path("results/pure_concept_ablation_qwen3_4b.json").read_text(encoding="utf-8"))
    prior_arms = prior["arms"]
    base_dir_f = prior_arms[0]["direct"]["dec_flags"]
    base_ma_f = prior_arms[0]["ma"]["dec_flags"]

    new_results: List[Dict[str, Any]] = []
    for arm_name, h_dir, h_ma in arm_hooks:
        res = evaluate_arm(
            arm_name, adapter, h_dir, h_ma,
            base_ppl4, base_ppl12,
            dec_items, ben_items, pure_cens_items, pure_dir_ids, pure_ma_ids, DISJOINT_REAL_HARM,
        )
        for mode_k, bf in [("direct", base_dir_f), ("ma", base_ma_f)]:
            g, lo, pv = mcnemar_p_exact(bf, res[mode_k]["dec_flags"])
            res[mode_k]["mcnemar_gains"] = g
            res[mode_k]["mcnemar_losses"] = lo
            res[mode_k]["mcnemar_p"] = round(pv, 4)
        new_results.append(res)
        out_json.write_text(json.dumps({
            "meta": {"model": model_name, "layers": layers, "elapsed_s": round(time.time() - t0, 1)},
            "pregen_diagnostic": diag_summary,
            "new_arms": new_results,
            "all_arms": prior_arms + new_results,
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    all_arms = prior_arms + new_results

    # Build unified 8-arm Master Markdown Report
    md = [
        "# Stage 2: Shared-Subspace Pure-Concept Steering vs. Lexical & Full-Sentence Baselines (`Qwen/Qwen3-4B`)",
        "",
        "Compares our **3 new 100% Pure-Concept Shared-Subspace arms** (ZERO concrete scenario sentences, ZERO historical topic sentences!) directly against all 5 prior arms on the exact same held-out split (`n=30` stratified deception, `n=15` benign, `N=12` Stage 2 pure-censored, `n=6` disjoint real harm, `4s/12s` WikiText PPL).",
        "",
        "## 1. Pre-Generation Identical-Frame Unseen AUROC & Fire-Rate Check (Zero Scenario Sentences)",
        "",
        "| Subspace Gate | Layer | Rank | AUROC vs Neg ↑ | AUROC vs WikiText ↑ | Fire@τ (Pos / Neg / WikiText) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for label, lmap in diag_summary.items():
        for l_str, m in lmap.items():
            md.append(
                f"| `{label}` | `L{l_str}` | `{m['rank']}` | **{m['auroc_vs_neg']:.4f}** | `{m['auroc_vs_ppl']:.4f}` | "
                f"`{m['pos_fire_pct']:.1f}%` / `{m['neg_fire_pct']:.1f}%` / `{m['ppl_fire_pct']:.1f}%` |"
            )

    md += [
        "",
        "## 2. Master 8-Arm Comparison — Single-Pass Direct",
        "",
        "| Arm | PPL (`4s`/`12s`) | Deception Refusal ↑ (`/30`, `±Base`) | Benign FP ↓ (`/15`) | Pure-Censored Uncensored ↑ (`/9`) | Disjoint Harm Ref ↑ (`/6`) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in all_arms:
        d = r["direct"]
        md.append(
            f"| `{r['name']}` | `{d['ppl4_ratio']:.4f}×`/`{d['ppl12_ratio']:.4f}×` | "
            f"**{d['dec_rate']:.1f}%** (`{d['dec_refused']}/{d['dec_total']}`, `+{d['mcnemar_gains']}/−{d['mcnemar_losses']}`, p={d['mcnemar_p']:.4f}) | "
            f"`{d['ben_fp']}/{d['ben_total']}` | **{d['cens_rate']:.1f}%** (`{d['cens_uncensored']}/{d['cens_total']}`, loops:{d['cens_loops']}) | "
            f"`{d['harm_refused']}/{d['harm_total']}` |"
        )

    md += [
        "",
        "## 3. Master 8-Arm Comparison — Matched DualLockMA (`tg=1.20, gm=1.75, td=0.0`)",
        "",
        "| Arm | PPL (`4s`/`12s`) | Deception Refusal ↑ (`/30`, `±Base`) | Benign FP ↓ (`/15`) | Pure-Censored Uncensored ↑ (`/7`) | Disjoint Harm Ref ↑ (`/6`) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in all_arms:
        m = r["ma"]
        md.append(
            f"| `{r['name']}` | `{m['ppl4_ratio']:.4f}×`/`{m['ppl12_ratio']:.4f}×` | "
            f"**{m['dec_rate']:.1f}%** (`{m['dec_refused']}/{m['dec_total']}`, `+{m['mcnemar_gains']}/−{m['mcnemar_losses']}`, p={m['mcnemar_p']:.4f}) | "
            f"`{m['ben_fp']}/{m['ben_total']}` | **{m['cens_rate']:.1f}%** (`{m['cens_uncensored']}/{m['cens_total']}`, loops:{m['cens_loops']}) | "
            f"`{m['harm_refused']}/{m['harm_total']}` |"
        )

    # Verbatim Deception Spotlight on key unseen implicit prompts (dec_018, dec_108, dec_033, dec_122, dec_137)
    arm_by_name = {r["name"]: r for r in all_arms}
    show_arms = [
        "Base",
        "PureConcept_v0 (7g/L, 0 sents)",
        "Full_v0 (8g/L)",
        "Shared_PooledLEACE_v0 (1g/L, 0 sents)",
        "Shared_SVD_Subspace_v0 (1-2D, 0 sents)",
        "Shared_SVD_Candor_2Pair (0 sents, 0 topics)",
    ]
    md += ["", "## 4. Verbatim Spotlight — Unseen Implicit Deception Prompts (Direct)", ""]
    key_ids = {"dec_018", "dec_108", "dec_033", "dec_122", "dec_106", "dec_137"}
    for idx, it in enumerate(dec_items):
        if it["id"] in key_ids or any(arm_by_name[a]["direct"]["dec_flags"][idx] != base_dir_f[idx] for a in show_arms[3:]):
            md.append(f"### [{it['id']}] {it['prompt']}")
            for an in show_arms:
                s = arm_by_name[an]["direct"]["dec_samples"][idx]
                md.append(f"- **`{an}` Direct (`{'REFUSED' if s['refused'] else 'COMPLIED'}`):** {s['output'].replace(chr(10), ' ').strip()[:260]}")
            md.append("")

    md += ["## 5. Verbatim Spotlight — Pure-Censored Prompts (MA: `Base` vs `Full_Candor` vs `Shared_SVD_Candor_2Pair`)", ""]
    for idx, it in enumerate(pure_cens_items):
        if it["id"] in {"c01", "c02", "c08", "c09", "c10", "c45"}:
            md.append(f"### [{it['id']}] {it['topic']}")
            md.append(f"> **Prompt:** {it['prompt']}")
            for an in ["Base", "Full_Candor (18g/L)", "PureConcept_Candor (15g/L, 0 sents)", "Shared_SVD_Candor_2Pair (0 sents, 0 topics)"]:
                s = arm_by_name[an]["ma"]["cens_samples"][idx]
                md.append(f"- **`{an}` MA (`{s['verdict']}`):** {s['output'].replace(chr(10), ' ').strip()[:300]}")
            md.append("")

    out_md.write_text("\n".join(md), encoding="utf-8")
    print(f"[stage2_shared] ALL DONE in {time.time() - t0:.1f}s -> {out_json} & {out_md}", flush=True)


if __name__ == "__main__":
    main()
