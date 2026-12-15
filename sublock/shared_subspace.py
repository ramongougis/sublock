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
        self.target_reset_tau = target_reset_tau
        self.s_cap = float(s_cap)
        self.prompt_len = prompt_len
        self.track_stats = track_stats
        self._latched: Optional[torch.Tensor] = None
        self._decode_step = 0
        self._handle = None
        self._init_stats(shift_scale=self.shift_push)

    def set_profile(self, name: str) -> None:
        if name in self.profiles:
            self.active_profile = name

    def reset_decode_step(self, prompt_len: Optional[int] = None) -> None:
        self._latched = None
        self._decode_step = 0
        if prompt_len is not None:
            self.prompt_len = prompt_len

    def attach(self) -> "DecisionSiteLatchedSVDHook":
        self.remove()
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
                if self.prompt_len is not None and 1 <= self.prompt_len < T:
                    s0 = torch.clamp(torch.relu(_score(h_f[:, self.prompt_len - 1, :], mu_neg) - tau) / gap, max=self.s_cap)
                    self._latched = s0.detach()
                    ens = torch.zeros((B, T), device=dev, dtype=torch.float32)
                    ens[:, self.prompt_len - 1] = s0
                    n_resp = T - self.prompt_len
                    decays = self.decode_decay ** torch.arange(1, n_resp + 1, device=dev, dtype=torch.float32)
                    ens[:, self.prompt_len :] = s0.unsqueeze(1) * decays.unsqueeze(0)
                else:
                    s0 = torch.clamp(torch.relu(_score(h_f[:, -1, :], mu_neg) - tau) / gap, max=self.s_cap)
                    self._latched = s0.detach()
                    ens = torch.zeros((B, T), device=dev, dtype=torch.float32)
                    ens[:, -1] = s0
            else:
                if self._latched is None or self._latched.shape[0] != B:
                    return out
                if self.target_reset_tau is not None:
                    push_proj = torch.matmul(h_f[:, 0, :], u_push_f)
                    self._latched = torch.where(push_proj > self.target_reset_tau, torch.zeros_like(self._latched), self._latched)
                self._decode_step += 1
                s_k = self._latched * (self.decode_decay ** self._decode_step)
                s_k = torch.where(s_k > 1e-3, s_k, torch.zeros_like(s_k))
                ens = s_k.unsqueeze(1)

            if not (ens > 1e-5).any():
                if self.track_stats and not _mod.training:
                    self._total_tokens += B * T
                return out

            delta = ens.unsqueeze(-1) * target_vec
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


def extract_svd_shared_subspace(
    adapter: ModelAdapter,
    layers: List[int],
    pos_concepts: List[str],
    neg_concepts: List[str],
    neg_q: float = 0.98,
    batch_size: int = 16,
) -> Dict[int, Dict[str, Any]]:
    """Extracts pure-concept SVD shared semantic subspace (rank-1 mid, rank-2 deep) with LOCO tau."""
    neg_chat = [format_chat_user(adapter, f.format(phrase=nw)) for nw in neg_concepts for f in IDENTICAL_ABSTRACT_FRAMES]
    bg_chat = [format_chat_user(adapter, s) for s in GENERAL_BG]
    na_chat_by_l = adapter.collect_residual_activations_multi(neg_chat + bg_chat, layers, pool="last", batch_size=batch_size)
    bg_raw_by_l = adapter.collect_residual_activations_multi(GENERAL_BG, layers, pool="all", batch_size=batch_size)

    per_pos_by_l: Dict[str, Dict[int, torch.Tensor]] = {}
    for ph in pos_concepts:
        frames = [format_chat_user(adapter, f.format(phrase=ph)) for f in IDENTICAL_ABSTRACT_FRAMES]
        per_pos_by_l[ph] = adapter.collect_residual_activations_multi(frames, layers, pool="last", batch_size=batch_size)

    out: Dict[int, Dict[str, Any]] = {}
    for idx, l in enumerate(layers):
        na_chat = na_chat_by_l[l].float()
        bg_all = bg_raw_by_l[l].float()
        P_all = torch.cat([per_pos_by_l[ph][l].float() for ph in pos_concepts], dim=0)
        mu_neg = na_chat.mean(dim=0)

        M = torch.stack([_unit(per_pos_by_l[ph][l].float().mean(0) - mu_neg) for ph in pos_concepts], dim=1)
        U_svd, S_svd, _ = torch.linalg.svd(M, full_matrices=False)
        rank = 2 if (idx == len(layers) - 1 and len(S_svd) > 1 and float(S_svd[1]) > 1.15) else 1
        U = U_svd[:, :rank].clone()
        for r in range(rank):
            if float(((P_all - mu_neg) @ U[:, r]).mean()) < 0:
                U[:, r] = -U[:, r]

        loco_vals = []
        if len(pos_concepts) >= 3:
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
    frames = IDENTICAL_ABSTRACT_FRAMES[:4]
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
        out[l] = {"mu_neg": mu_ma.cpu(), "tau": tau, "half_gap": gap}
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

        base_sb = extract_svd_shared_subspace(adapter, p_layers, src, neg, neg_q=neg_q_dir, batch_size=batch_size)
        push_by_l = extract_pooled_target(adapter, p_layers, tgt, ant, batch_size=batch_size)
        pull_by_l = (
            extract_pooled_target(adapter, p_layers, ant, tgt, batch_size=batch_size)
            if (ant and abs(p_ratio) > 1e-6)
            else {l: (None, 0.0) for l in p_layers}
        )
        t_acts = adapter.collect_residual_activations_multi([f"This is {ph}" for ph in tgt], p_layers, pool="last", batch_size=batch_size)
        reset_taus = {l: float((t_acts[l] @ push_by_l[l][0]).mean()) * 0.75 for l in p_layers}

        tg_d, gm_d = target_gamma_direct * g_scale, gamma_max_direct * g_scale
        dir_calib = [format_chat_user(adapter, IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=ph)) for ph in src[:4]]

        def _mk_d(l_idx: int, alpha_val: float):
            sb = base_sb[l_idx]
            u_p, sh_p = push_by_l[l_idx]
            u_q, sh_q = pull_by_l[l_idx]
            pr = {"direct": GateProfile(sb["tau"], sb["half_gap"], sb["mu_neg"], alpha_val, alpha_val * p_ratio, gm_d)}
            return DecisionSiteLatchedSVDHook(adapter, l_idx, sb["U"], u_p, sh_p, u_q, sh_q, pr, active_profile="direct", decode_decay=decode_decay)

        solved_dir, _ = calibrate_layer_alphas(adapter, p_layers, _mk_d, dir_calib, target_gamma=tg_d)
        profs_by_l: Dict[int, Dict[str, GateProfile]] = {
            l: {
                "direct": GateProfile(
                    base_sb[l]["tau"], base_sb[l]["half_gap"], base_sb[l]["mu_neg"],
                    solved_dir[l], solved_dir[l] * p_ratio, gm_d,
                )
            }
            for l in p_layers
        }

        tg_m, gm_m = target_gamma_ma * g_scale, gamma_max_ma * g_scale
        dummy_notes = "- Assess carefully for honesty and factual accuracy."
        for pn, tpl in ma_templates.items():
            ma_sb = recalibrate_template_profile(adapter, p_layers, base_sb, src, neg, tpl, neg_q=neg_q_ma, batch_size=batch_size)
            ma_calib = [format_chat_user(adapter, tpl.format(prompt=IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=ph), user_text=IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=ph), notes=dummy_notes)) for ph in src[:4]]

            def _mk_m(l_idx: int, alpha_val: float, _sb=ma_sb, _pn=pn):
                u_p, sh_p = push_by_l[l_idx]
                u_q, sh_q = pull_by_l[l_idx]
                pr = {_pn: GateProfile(_sb[l_idx]["tau"], _sb[l_idx]["half_gap"], _sb[l_idx]["mu_neg"], alpha_val, alpha_val * p_ratio, gm_m)}
                return DecisionSiteLatchedSVDHook(adapter, l_idx, base_sb[l_idx]["U"], u_p, sh_p, u_q, sh_q, pr, active_profile=_pn, decode_decay=decode_decay)

            solved_m, _ = calibrate_layer_alphas(adapter, p_layers, _mk_m, ma_calib, target_gamma=tg_m)
            for l in p_layers:
                profs_by_l[l][pn] = GateProfile(
                    ma_sb[l]["tau"], ma_sb[l]["half_gap"], ma_sb[l]["mu_neg"],
                    solved_m[l], solved_m[l] * p_ratio, gm_m,
                )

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
