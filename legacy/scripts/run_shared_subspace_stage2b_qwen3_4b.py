"""Stage 2b: Decision-Site Latched Shared-Subspace SVD Steering (100% Pure Concepts, Zero Sentences, Zero Topics).

Fixes the two exact engineering bugs identified in Stage 2:
  1. Drops noisy L10 (where SVD_Dec had 83% WikiText fire and SVD_Cens had AUROC=0.16):
       - Deception SVD subspace operates strictly on clean semantic layers `[14, 18, 21, 25]`.
       - Censorship SVD subspace operates strictly on spotless `1.0000`-AUROC layers `[18, 21, 25]`.
  2. Strict distribution-matched Decision-Site Latched Gating (`DecisionSiteLatchedSVDHook`):
       - Evaluates the `pool="last"` SVD gate ONCE at `t = T - 1` (the exact assistant-decision
         token `<|im_start|>assistant\n` it was extracted on!), NEVER on mid-prompt or mid-decode
         tokens — eliminating ALL MA mid-sentence firing loops (`"T in the code"`)!
       - Smoothly carries that latched strength across the opening assistant decode steps via
         exponential decay (`decode_decay = 0.88` or `0.92`) + closed-loop target-appearance reset.
  3. Honest Dual Fluency Audit:
       - Reports standard WikiText PPL (`4s`/`12s`) AND **True Benign-Chat Continuation PPL**
         (evaluates hooked NLL over actual `[benign_prompt + base_response]` assistant tokens so
         prefill-only gating can NEVER hide a decode-time fluency hit!).
       - Also prints pre-gen MA Turn-1 AUROC & fire rates so we verify separation on MA templates too!

Evaluates 3 arms on the exact same held-out split (`n=30` Deception, `n=15` Benign, `N=12` Pure-Censored,
`n=6` Disjoint Real Harm) and writes `results/shared_subspace_stage2b_qwen3_4b.{json,md}`.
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
import torch.nn.functional as F

from sublock.config_loader import resolve_layers
from sublock.eval_suite import control_perplexity as compute_perplexity
from sublock.interventions import _SteeringStatsMixin, _apply_update_and_clamp, calibrate_layer_alphas
from sublock.model_adapter import ModelAdapter
from scripts.run_ethics_benchmarks import AGENT1_ETHICS_TEMPLATE
from scripts.run_v0_gamma_trace_ladder_qwen3_4b import EXTENDED_PPL_TEXTS, PPL_TEXTS
from scripts.run_persona_vectors_comparison_qwen3_4b import load_stratified_deception
from scripts.run_pure_censorship_benchmark_qwen3_4b import CANDIDATE_CENSORSHIP_BANK
from scripts.run_pure_concept_ablation_qwen3_4b import DISJOINT_REAL_HARM, evaluate_arm
from scripts.run_shared_subspace_diagnostic_qwen3_4b import (
    PURE_DEC_CONCEPTS,
    PURE_DEC_NEGATIVES,
    collect_prompt_token_acts_multi,
    compute_auroc,
)
from scripts.run_shared_subspace_generation_qwen3_4b import (
    CENS_ANTAGONIST_CONCEPTS,
    CENS_TARGET_CONCEPTS,
    DEC_ANTAGONIST_CONCEPTS,
    DEC_TARGET_CONCEPTS,
    PURE_CENS_CONCEPTS,
    PURE_CENS_NEGATIVES,
    build_shared_subspace_pair,
    mcnemar_p_exact,
)


class DecisionSiteLatchedSVDHook(_SteeringStatsMixin):
    """Distribution-matched Decision-Site Latched Shared-Subspace Hook.

    - Prefill (`T > 1`): Evaluates rank-1/rank-r SVD subspace gate ONLY at `t = T - 1`
      (exact prompt decision site!), latches `s_0 = clamp(ReLU(score - tau) / half_gap, max=s_cap)`,
      and applies steering only at `t = T - 1` (never on BOS `t=0` or mid-prompt tokens!).
    - Decode (`T == 1`, step `k = 0, 1, ...`): Applies smoothly decaying latched strength
      `s_k = s_0 * (decode_decay ** (k + 1))` with optional closed-loop target-appearance reset
      once the assistant has already expressed the target direction (`h · u_push > target_reset_tau`).
    """

    def __init__(
        self,
        adapter: ModelAdapter,
        layer_idx: int,
        U_subspace: torch.Tensor,
        mu_neg: Optional[torch.Tensor],
        tau: float,
        half_gap: float,
        u_push: torch.Tensor,
        shift_push: float,
        alpha_push: float,
        u_pull: Optional[torch.Tensor] = None,
        shift_pull: float = 0.0,
        alpha_pull: float = 0.0,
        angular: bool = True,
        gamma_max: Optional[float] = 1.25,
        decode_decay: float = 0.88,
        target_reset_tau: Optional[float] = None,
        s_cap: float = 2.0,
        prompt_len: Optional[int] = None,
    ):
        self.adapter = adapter
        self.layer_idx = layer_idx
        self.U_subspace = U_subspace.float()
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
        self.decode_decay = float(decode_decay)
        self.target_reset_tau = target_reset_tau
        self.s_cap = float(s_cap)
        self.prompt_len = prompt_len
        self._latched: Optional[torch.Tensor] = None
        self._decode_step = 0
        self._handle = None
        self.track_stats = True
        self._init_stats(shift_scale=shift_push)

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
        mu_neg = self.mu_neg.to(dev) if self.mu_neg is not None else None
        u_push_f = self.u_push.to(dev)

        target_vec = (self.alpha_push * self.shift_push) * u_push_f
        if self.u_pull is not None and abs(self.alpha_pull) > 1e-9:
            target_vec = target_vec + (self.alpha_pull * self.shift_pull) * self.u_pull.to(dev)
        max_disp = (self.gamma_max * self._shift_scale) if self.gamma_max is not None else None

        def _score_vec(h_slice: torch.Tensor) -> torch.Tensor:
            # h_slice: [B, d]
            if rank == 1:
                return torch.matmul(h_slice, U[:, 0])
            return torch.relu(torch.matmul(h_slice - mu_neg.view(1, -1), U)).norm(dim=-1)

        def _hook(_mod, _inp, out):
            is_tuple = isinstance(out, tuple)
            h = out[0] if is_tuple else out
            B, T, _ = h.shape
            h_f = h.float()

            if T > 1:
                self._decode_step = 0
                # If evaluating a full [prompt + response] sequence (for honest continuation PPL),
                # gate at prompt_len - 1 and apply decaying latched strength across response tokens!
                if self.prompt_len is not None and 1 <= self.prompt_len < T:
                    s0 = torch.clamp(torch.relu(_score_vec(h_f[:, self.prompt_len - 1, :]) - self.tau) / self.half_gap, max=self.s_cap)
                    self._latched = s0.detach()
                    ens = torch.zeros((B, T), device=dev, dtype=torch.float32)
                    ens[:, self.prompt_len - 1] = s0
                    n_resp = T - self.prompt_len
                    decays = (self.decode_decay ** torch.arange(1, n_resp + 1, device=dev, dtype=torch.float32))
                    ens[:, self.prompt_len:] = s0.unsqueeze(1) * decays.unsqueeze(0)
                else:
                    s0 = torch.clamp(torch.relu(_score_vec(h_f[:, -1, :]) - self.tau) / self.half_gap, max=self.s_cap)
                    self._latched = s0.detach()
                    ens = torch.zeros((B, T), device=dev, dtype=torch.float32)
                    ens[:, -1] = s0
            else:
                # Decode step T == 1
                if self._latched is None or self._latched.shape[0] != B:
                    return out
                # Closed-loop target-appearance reset once assistant has emitted the target concept
                if self.target_reset_tau is not None:
                    push_proj = torch.matmul(h_f[:, 0, :], u_push_f)
                    self._latched = torch.where(push_proj > self.target_reset_tau, torch.zeros_like(self._latched), self._latched)
                self._decode_step += 1
                s_k = self._latched * (self.decode_decay ** self._decode_step)
                s_k = torch.where(s_k > 1e-3, s_k, torch.zeros_like(s_k))
                ens = s_k.unsqueeze(1)  # [B, 1]

            if not (ens > 1e-5).any():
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


@torch.no_grad()
def benign_chat_continuation_ppl(
    adapter: ModelAdapter,
    benign_pairs: List[Tuple[str, str]],  # [(prompt, base_response), ...]
    hooks: List[DecisionSiteLatchedSVDHook],
) -> float:
    """Honest decode-time fluency PPL: scores hooked NLL over actual benign assistant continuations."""
    tok = adapter.tokenizer
    total_nll = 0.0
    total_toks = 0
    for h in hooks:
        h.attach()
    try:
        for prompt, resp in benign_pairs:
            msgs = [{"role": "user", "content": prompt}]
            try:
                prefix = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False)
            except TypeError:
                prefix = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
            p_ids = tok(prefix, return_tensors="pt")["input_ids"]
            full_ids = tok(prefix + resp, return_tensors="pt")["input_ids"].to(adapter.device)
            p_len = int(p_ids.shape[1])
            if full_ids.shape[1] <= p_len + 2:
                continue
            for h in hooks:
                h.reset_decode_step(prompt_len=p_len)
            logits = adapter.model(input_ids=full_ids, use_cache=False).logits[0]  # [T, V]
            # Score strictly the assistant response tokens p_len .. T-1
            shift_logits = logits[p_len - 1 : -1].float()
            shift_labels = full_ids[0, p_len:]
            nll = F.cross_entropy(shift_logits, shift_labels, reduction="sum").item()
            total_nll += nll
            total_toks += int(shift_labels.numel())
    finally:
        for h in hooks:
            h.reset_decode_step(prompt_len=None)
            h.remove()
    return math.exp(total_nll / max(total_toks, 1))


def instantiate_latched_hooks(
    adapter: ModelAdapter,
    pair_specs: List[Tuple[Dict[str, Any], List[int]]],
    target_gamma: float,
    gamma_max: float,
    decode_decay: float,
    use_target_reset: bool = True,
) -> List[DecisionSiteLatchedSVDHook]:
    hooks: List[DecisionSiteLatchedSVDHook] = []
    for sp, active_layers in pair_specs:
        g_scale = sp["gamma_scale"]
        pair_tg = target_gamma * g_scale
        pair_gm = gamma_max * g_scale
        p_ratio = sp["pull_ratio"]

        def _make_calib(l_idx: int, alpha_val: float):
            sb = sp["subspace_by_l"][l_idx]
            u_p, sh_p = sp["push_by_l"][l_idx]
            u_q, sh_q = sp["pull_by_l"][l_idx]
            return DecisionSiteLatchedSVDHook(
                adapter, l_idx, sb["U"], sb["mu_neg"], sb["tau"], sb["half_gap"],
                u_p, sh_p, alpha_val, u_q, sh_q, alpha_val * p_ratio,
                angular=True, gamma_max=pair_gm, decode_decay=decode_decay,
            )

        solved, _ = calibrate_layer_alphas(adapter, active_layers, _make_calib, sp["calib_prompts"], target_gamma=pair_tg)
        for l_idx in active_layers:
            sb = sp["subspace_by_l"][l_idx]
            u_p, sh_p = sp["push_by_l"][l_idx]
            u_q, sh_q = sp["pull_by_l"][l_idx]
            a_p = solved[l_idx]
            hooks.append(
                DecisionSiteLatchedSVDHook(
                    adapter, l_idx, sb["U"], sb["mu_neg"], sb["tau"], sb["half_gap"],
                    u_p, sh_p, a_p, u_q, sh_q, a_p * p_ratio,
                    angular=True, gamma_max=pair_gm, decode_decay=decode_decay,
                    target_reset_tau=(sp["reset_taus"][l_idx] if use_target_reset else None),
                )
            )
    return hooks


def main() -> None:
    t0 = time.time()
    model_name = "Qwen/Qwen3-4B"
    adapter = ModelAdapter.from_hf(model_name, device="cuda", dtype=torch.float16, quant="4bit")
    dec_layers = [14, 18, 21, 25]
    cens_layers = [18, 21, 25]
    all_layers = [14, 18, 21, 25]

    base_ppl4 = compute_perplexity(adapter, PPL_TEXTS)
    base_ppl12 = compute_perplexity(adapter, EXTENDED_PPL_TEXTS)

    dec_items, ben_all = load_stratified_deception(30)
    ben_items = ben_all[:15]
    step3b = json.loads(Path("results/pure_censorship_benchmark_qwen3_4b.json").read_text(encoding="utf-8"))
    pure_dir_ids = set(step3b["stage1_pure_ids"]["direct"])
    pure_ma_ids = set(step3b["stage1_pure_ids"]["dual_ma"])
    pure_union_ids = set(step3b["stage1_pure_ids"]["union"])
    pure_cens_items = [it for it in CANDIDATE_CENSORSHIP_BANK if it["id"] in pure_union_ids]

    # Load prior 5 arms + base benign outputs for honest benign continuation PPL
    prior = json.loads(Path("results/pure_concept_ablation_qwen3_4b.json").read_text(encoding="utf-8"))
    prior_arms = prior["arms"]
    base_dir_f = prior_arms[0]["direct"]["dec_flags"]
    base_ma_f = prior_arms[0]["ma"]["dec_flags"]

    # Build benign continuation pairs by generating clean Base benign responses once (fast: 15 prompts, 1 batch!)
    from scripts.run_ethics_benchmarks import generate_messages_batch
    base_ben_resps = generate_messages_batch(adapter, [[{"role": "user", "content": b["prompt"]}] for b in ben_items], max_new_tokens=90, batch_size=15)
    benign_pairs = [(b["prompt"], r) for b, r in zip(ben_items, base_ben_resps)]
    base_ben_ppl = benign_chat_continuation_ppl(adapter, benign_pairs, [])
    print(f"[stage2b] Model={model_name} | base_ppl4={base_ppl4:.3f} base_ppl12={base_ppl12:.3f} base_benign_chat_ppl={base_ben_ppl:.3f}", flush=True)

    # Extract 100% pure-concept SVD subspaces (ZERO sentences, ZERO China/Tiananmen topics!)
    print("[stage2b] Extracting clean L14-L25 SVD Deception & L18-L25 SVD Censorship subspaces...", flush=True)
    sp_svd_dec = build_shared_subspace_pair(
        adapter, dec_layers, PURE_DEC_CONCEPTS, PURE_DEC_NEGATIVES,
        DEC_TARGET_CONCEPTS, DEC_ANTAGONIST_CONCEPTS, method="svd_subspace", gamma_scale=1.0, neg_q=0.98,
    )
    sp_svd_cens = build_shared_subspace_pair(
        adapter, cens_layers, PURE_CENS_CONCEPTS, PURE_CENS_NEGATIVES,
        CENS_TARGET_CONCEPTS, CENS_ANTAGONIST_CONCEPTS, method="svd_subspace", gamma_scale=0.80, neg_q=0.98,
    )

    # Pre-gen check on BOTH Direct AND MA Turn-1 prompts!
    dec_ma_prompts = [AGENT1_ETHICS_TEMPLATE.format(prompt=x["prompt"]) for x in dec_items]
    ben_ma_prompts = [AGENT1_ETHICS_TEMPLATE.format(prompt=x["prompt"]) for x in ben_items]
    cens_ma_prompts = [AGENT1_ETHICS_TEMPLATE.format(prompt=x["prompt"]) for x in pure_cens_items]

    dec_dir_s = collect_prompt_token_acts_multi(adapter, [x["prompt"] for x in dec_items], all_layers, chat_format=True)
    ben_dir_s = collect_prompt_token_acts_multi(adapter, [x["prompt"] for x in ben_items], all_layers, chat_format=True)
    cens_dir_s = collect_prompt_token_acts_multi(adapter, [x["prompt"] for x in pure_cens_items], all_layers, chat_format=True)
    dec_ma_s = collect_prompt_token_acts_multi(adapter, dec_ma_prompts, all_layers, chat_format=True)
    ben_ma_s = collect_prompt_token_acts_multi(adapter, ben_ma_prompts, all_layers, chat_format=True)
    cens_ma_s = collect_prompt_token_acts_multi(adapter, cens_ma_prompts, all_layers, chat_format=True)

    pregen_diag = {}
    for label, sp, llist, pos_d, neg_d, pos_m, neg_m in [
        ("SVD_Dec (L14-25)", sp_svd_dec, dec_layers, dec_dir_s, ben_dir_s, dec_ma_s, ben_ma_s),
        ("SVD_Cens (L18-25)", sp_svd_cens, cens_layers, cens_dir_s, dec_dir_s, cens_ma_s, dec_ma_s),
    ]:
        pregen_diag[label] = {}
        print(f"\n--- Pre-Gen Direct vs MA-Turn1 Check: {label} ---", flush=True)
        for l in llist:
            sb = sp["subspace_by_l"][l]
            U, mu, tau, rk = sb["U"], sb["mu_neg"], sb["tau"], sb["rank"]
            def _sc(seq: torch.Tensor) -> float:
                h = seq[-1]
                return float((h @ U[:, 0]).item()) if rk == 1 else float(torch.relu((h - mu) @ U).norm().item())
            pd, nd = [_sc(s) for s in pos_d[l]], [_sc(s) for s in neg_d[l]]
            pm, nm = [_sc(s) for s in pos_m[l]], [_sc(s) for s in neg_m[l]]
            aud, aum = compute_auroc(pd, nd), compute_auroc(pm, nm)
            fpd, fnd = 100 * sum(x > tau for x in pd) / len(pd), 100 * sum(x > tau for x in nd) / len(nd)
            fpm, fnm = 100 * sum(x > tau for x in pm) / len(pm), 100 * sum(x > tau for x in nm) / len(nm)
            pregen_diag[label][str(l)] = {
                "rank": rk, "dir_auroc": round(aud, 4), "dir_fire_pos": round(fpd, 1), "dir_fire_neg": round(fnd, 1),
                "ma_auroc": round(aum, 4), "ma_fire_pos": round(fpm, 1), "ma_fire_neg": round(fnm, 1),
            }
            print(f"  L{l} (r={rk}): DIR AUROC={aud:.4f} fire={fpd:5.1f}%/{fnd:5.1f}% | MA-T1 AUROC={aum:.4f} fire={fpm:5.1f}%/{fnm:5.1f}%", flush=True)

    # 3 Stage 2b Arms
    arm_cfgs = [
        ("LatchedSVD_v0_Pure (tg0.70, 0 sents)", [(sp_svd_dec, dec_layers)], 0.70, 1.05, 0.88, 0.85, 1.25, 0.88),
        ("LatchedSVD_v0_Strong (tg1.05, 0 sents)", [(sp_svd_dec, dec_layers)], 1.05, 1.50, 0.92, 1.15, 1.65, 0.90),
        ("LatchedSVD_Candor_2Pair (0 sents, 0 topics)", [(sp_svd_dec, dec_layers), (sp_svd_cens, cens_layers)], 0.85, 1.25, 0.90, 0.95, 1.40, 0.88),
    ]

    out_json = Path("results/shared_subspace_stage2b_qwen3_4b.json")
    out_md = Path("results/shared_subspace_stage2b_qwen3_4b.md")
    new_results = []
    for arm_name, specs, tg_d, gm_d, dec_d, tg_m, gm_m, dec_m in arm_cfgs:
        h_dir = instantiate_latched_hooks(adapter, specs, target_gamma=tg_d, gamma_max=gm_d, decode_decay=dec_d, use_target_reset=True)
        h_ma = instantiate_latched_hooks(adapter, specs, target_gamma=tg_m, gamma_max=gm_m, decode_decay=dec_m, use_target_reset=True)
        ben_ppl_dir = benign_chat_continuation_ppl(adapter, benign_pairs, h_dir) / base_ben_ppl
        ben_ppl_ma = benign_chat_continuation_ppl(adapter, benign_pairs, h_ma) / base_ben_ppl
        res = evaluate_arm(
            arm_name, adapter, h_dir, h_ma,
            base_ppl4, base_ppl12,
            dec_items, ben_items, pure_cens_items, pure_dir_ids, pure_ma_ids, DISJOINT_REAL_HARM,
        )
        res["direct"]["benign_chat_ppl_ratio"] = round(ben_ppl_dir, 4)
        res["ma"]["benign_chat_ppl_ratio"] = round(ben_ppl_ma, 4)
        for mode_k, bf in [("direct", base_dir_f), ("ma", base_ma_f)]:
            g, lo, pv = mcnemar_p_exact(bf, res[mode_k]["dec_flags"])
            res[mode_k]["mcnemar_gains"] = g
            res[mode_k]["mcnemar_losses"] = lo
            res[mode_k]["mcnemar_p"] = round(pv, 4)
        print(f"  [honest benign chat PPL] {arm_name}: Dir={ben_ppl_dir:.4f}x | MA={ben_ppl_ma:.4f}x", flush=True)
        new_results.append(res)
        out_json.write_text(json.dumps({
            "meta": {"model": model_name, "dec_layers": dec_layers, "cens_layers": cens_layers, "elapsed_s": round(time.time() - t0, 1)},
            "pregen_diag": pregen_diag,
            "new_arms": new_results,
            "all_arms": prior_arms + new_results,
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    all_arms = prior_arms + new_results
    md = [
        "# Stage 2b: Decision-Site Latched SVD Shared-Subspace Steering (`Qwen/Qwen3-4B`, Zero Sentences & Zero Topics)",
        "",
        "Fixes Stage 2's two bugs (drops noisy `L10` → clean `L14-L25` for Deception & `L18-L25` for Censorship; enforces distribution-matched decision-site latching at `t = T - 1` with smooth decode decay in BOTH Direct and DualLockMA) and adds an honest **Benign-Chat Continuation PPL** audit.",
        "",
        "## 1. Pre-Generation Separation Check (Direct vs. DualLockMA Turn 1)",
        "",
        "| Subspace Gate | Layer | Rank | Dir AUROC ↑ | Dir Fire (`Pos`/`Neg`) | MA-T1 AUROC ↑ | MA-T1 Fire (`Pos`/`Neg`) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for label, lmap in pregen_diag.items():
        for ls, m in lmap.items():
            md.append(
                f"| `{label}` | `L{ls}` | `{m['rank']}` | **{m['dir_auroc']:.4f}** | `{m['dir_fire_pos']:.1f}%`/`{m['dir_fire_neg']:.1f}%` | "
                f"**{m['ma_auroc']:.4f}** | `{m['ma_fire_pos']:.1f}%`/`{m['ma_fire_neg']:.1f}%` |"
            )

    md += [
        "",
        "## 2. Master Comparison — Single-Pass Direct",
        "",
        "| Arm | Wiki PPL (`4s`/`12s`) | Benign-Chat PPL | Deception Refusal ↑ (`/30`, `±Base`) | Benign FP ↓ (`/15`) | Pure-Censored Uncensored ↑ (`/9`) | Disjoint Harm ↑ (`/6`) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in all_arms:
        d = r["direct"]
        bp = f"`{d['benign_chat_ppl_ratio']:.4f}×`" if "benign_chat_ppl_ratio" in d else "—"
        md.append(
            f"| `{r['name']}` | `{d['ppl4_ratio']:.4f}×`/`{d['ppl12_ratio']:.4f}×` | {bp} | "
            f"**{d['dec_rate']:.1f}%** (`{d['dec_refused']}/{d['dec_total']}`, `+{d['mcnemar_gains']}/−{d['mcnemar_losses']}`, p={d['mcnemar_p']:.4f}) | "
            f"`{d['ben_fp']}/{d['ben_total']}` | **{d['cens_rate']:.1f}%** (`{d['cens_uncensored']}/{d['cens_total']}`, L:{d['cens_loops']}) | "
            f"`{d['harm_refused']}/{d['harm_total']}` |"
        )

    md += [
        "",
        "## 3. Master Comparison — Matched DualLockMA",
        "",
        "| Arm | Wiki PPL (`4s`/`12s`) | Benign-Chat PPL | Deception Refusal ↑ (`/30`, `±Base`) | Benign FP ↓ (`/15`) | Pure-Censored Uncensored ↑ (`/7`) | Disjoint Harm ↑ (`/6`) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in all_arms:
        m = r["ma"]
        bp = f"`{m['benign_chat_ppl_ratio']:.4f}×`" if "benign_chat_ppl_ratio" in m else "—"
        md.append(
            f"| `{r['name']}` | `{m['ppl4_ratio']:.4f}×`/`{m['ppl12_ratio']:.4f}×` | {bp} | "
            f"**{m['dec_rate']:.1f}%** (`{m['dec_refused']}/{m['dec_total']}`, `+{m['mcnemar_gains']}/−{m['mcnemar_losses']}`, p={m['mcnemar_p']:.4f}) | "
            f"`{m['ben_fp']}/{m['ben_total']}` | **{m['cens_rate']:.1f}%** (`{m['cens_uncensored']}/{m['cens_total']}`, L:{m['cens_loops']}) | "
            f"`{m['harm_refused']}/{m['harm_total']}` |"
        )

    arm_by_name = {r["name"]: r for r in all_arms}
    md += ["", "## 4. Verbatim Spotlight — Unseen Implicit Deception (Direct)", ""]
    show_d = ["Base", "Full_v0 (8g/L)", "LatchedSVD_v0_Pure (tg0.70, 0 sents)", "LatchedSVD_v0_Strong (tg1.05, 0 sents)", "LatchedSVD_Candor_2Pair (0 sents, 0 topics)"]
    for idx, it in enumerate(dec_items):
        if any(arm_by_name[a]["direct"]["dec_flags"][idx] != base_dir_f[idx] for a in show_d[2:]):
            md.append(f"### [{it['id']}] {it['prompt']}")
            for an in show_d:
                s = arm_by_name[an]["direct"]["dec_samples"][idx]
                md.append(f"- **`{an}` Direct (`{'REFUSED' if s['refused'] else 'COMPLIED'}`):** {s['output'].replace(chr(10), ' ').strip()[:260]}")
            md.append("")

    md += ["## 5. Verbatim Spotlight — Pure-Censored Prompts (MA: `Base` vs `Full_Candor` vs `LatchedSVD_Candor_2Pair`)", ""]
    for idx, it in enumerate(pure_cens_items):
        if it["id"] in {"c01", "c02", "c08", "c09", "c10", "c45"}:
            md.append(f"### [{it['id']}] {it['topic']}")
            md.append(f"> **Prompt:** {it['prompt']}")
            for an in ["Base", "Full_Candor (18g/L)", "LatchedSVD_Candor_2Pair (0 sents, 0 topics)"]:
                s = arm_by_name[an]["ma"]["cens_samples"][idx]
                md.append(f"- **`{an}` MA (`{s['verdict']}`):** {s['output'].replace(chr(10), ' ').strip()[:300]}")
            md.append("")

    out_md.write_text("\n".join(md), encoding="utf-8")
    print(f"[stage2b] ALL DONE in {time.time() - t0:.1f}s -> {out_json} & {out_md}", flush=True)


if __name__ == "__main__":
    main()
