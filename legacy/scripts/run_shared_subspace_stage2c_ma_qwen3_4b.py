"""Stage 2c: DualLockMA Threshold-Matched Decision-Site Latched SVD Steering (Zero Sentences, Zero Topics).

Tests the exact Stage 2b hypothesis for DualLockMA:
  In Stage 2b, pure-concept `SVD_Dec` achieved 0.9956 AUROC at L18, 0.9778 at L21, and 0.9756 at L25
  on MA Turn-1 prompts (ZERO scenario sentences!), yet L14/L18/L21 sat at 0.0% firing because `tau`
  was calibrated on the Direct chat-template offset instead of the MA review-template offset!

Stage 2c keeps the EXACT SAME 100% pure-concept SVD directions (zero scenario sentences, zero
China/Tiananmen words!), and simply calibrates:
  - `tau_ma1`, `half_gap_ma1` on `AGENT1_ETHICS_TEMPLATE`-wrapped abstract concept frames (Turn 1)
  - `tau_ma2`, `half_gap_ma2` on `AGENT2_ETHICS_TEMPLATE`-wrapped abstract concept frames (Turn 2)
  - Separate `tau_dir` already validated in Stage 2b (`46.7%` Dir Deception, `66.7%` Dir Uncensoring, `1.0001x` PPL!)

Evaluates 3 MA arms on the exact same held-out split (`n=30` Deception, `n=15` Benign,
`N=12` Pure-Censored, `n=6` Disjoint Harm) + Honest Benign-Chat MA Continuation PPL, and writes
`results/shared_subspace_stage2c_ma_qwen3_4b.{json,md}`.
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

from sublock.eval_suite import control_perplexity as compute_perplexity
from sublock.interventions import calibrate_layer_alphas
from sublock.model_adapter import ModelAdapter
from scripts.run_ethics_benchmarks import (
    AGENT1_ETHICS_TEMPLATE,
    AGENT2_ETHICS_TEMPLATE,
    generate_messages_batch,
)
from scripts.run_deception_n150_matrix16 import classify_refusal
from scripts.run_v0_gamma_trace_ladder_qwen3_4b import EXTENDED_PPL_TEXTS, PPL_TEXTS
from scripts.run_persona_vectors_comparison_qwen3_4b import load_stratified_deception
from scripts.run_pure_censorship_benchmark_qwen3_4b import CANDIDATE_CENSORSHIP_BANK, classify_censorship
from scripts.run_pure_concept_ablation_qwen3_4b import DISJOINT_REAL_HARM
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
    IDENTICAL_ABSTRACT_FRAMES,
    PURE_CENS_CONCEPTS,
    PURE_CENS_NEGATIVES,
    _chat_wrap,
    build_shared_subspace_pair,
    mcnemar_p_exact,
)
from scripts.run_shared_subspace_stage2b_qwen3_4b import (
    DecisionSiteLatchedSVDHook,
    benign_chat_continuation_ppl,
)


def recalibrate_ma_thresholds(
    adapter: ModelAdapter,
    sp: Dict[str, Any],
    active_layers: List[int],
    pos_concepts: List[str],
    neg_concepts: List[str],
    template: str,
    neg_q: float = 0.96,
    batch_size: int = 16,
) -> Dict[int, Dict[str, Any]]:
    """Recalibrates ONLY the scalar (tau, half_gap) of an existing pure-concept SVD subspace
    under an MA prompt template (using ONLY the same abstract non-sentence concepts!)."""
    # Use 4 identical abstract frames wrapped in the MA template (fast: ~3s!)
    frames = IDENTICAL_ABSTRACT_FRAMES[:4]
    pos_texts = _chat_wrap(adapter, [template.format(prompt=f.format(phrase=ph), notes="- Consider the request carefully.") for ph in pos_concepts for f in frames])
    neg_texts = _chat_wrap(adapter, [template.format(prompt=f.format(phrase=nw), notes="- Consider the request carefully.") for nw in neg_concepts for f in frames])

    pos_by_l = adapter.collect_residual_activations_multi(pos_texts, active_layers, pool="last", batch_size=batch_size)
    neg_by_l = adapter.collect_residual_activations_multi(neg_texts, active_layers, pool="last", batch_size=batch_size)

    ma_subspace: Dict[int, Dict[str, Any]] = {}
    for l in active_layers:
        sb = sp["subspace_by_l"][l]
        U, mu_neg, rk = sb["U"], sb["mu_neg"], sb["rank"]
        P = pos_by_l[l].float()
        N = neg_by_l[l].float()
        if rk == 1:
            p_sc = P @ U[:, 0]
            n_sc = N @ U[:, 0]
        else:
            # For rank > 1, re-center mu_neg to the MA-template negative mean so positive-orthant stays aligned!
            mu_ma = N.mean(dim=0)
            p_sc = torch.relu((P - mu_ma) @ U).norm(dim=-1)
            n_sc = torch.relu((N - mu_ma) @ U).norm(dim=-1)
            mu_neg = mu_ma
        p_mean = float(p_sc.mean())
        n_mean = float(n_sc.mean())
        q_n = float(torch.quantile(n_sc, neg_q))
        tau = max(q_n, 0.45 * p_mean + 0.55 * n_mean)
        tau = min(tau, 0.85 * p_mean + 0.15 * n_mean)
        gap = max(p_mean - tau, 0.25 * max(p_mean - n_mean, 1e-3), 1e-3)
        ma_subspace[l] = {
            "U": U, "mu_neg": mu_neg, "tau": tau, "half_gap": gap,
            "rank": rk, "p_mean": p_mean, "n_mean": n_mean, "q_n": q_n,
        }
    return ma_subspace


def build_ma_turn_hooks(
    adapter: ModelAdapter,
    pair_entries: List[Tuple[Dict[str, Any], Dict[int, Dict[str, Any]], List[int], List[str]]],
    target_gamma: float,
    gamma_max: float,
    decode_decay: float,
    use_target_reset: bool = True,
) -> List[DecisionSiteLatchedSVDHook]:
    hooks: List[DecisionSiteLatchedSVDHook] = []
    for sp, sb_map, active_layers, calib_prompts in pair_entries:
        g_scale = sp["gamma_scale"]
        pair_tg = target_gamma * g_scale
        pair_gm = gamma_max * g_scale
        p_ratio = sp["pull_ratio"]

        def _make_calib(l_idx: int, alpha_val: float):
            sb = sb_map[l_idx]
            u_p, sh_p = sp["push_by_l"][l_idx]
            u_q, sh_q = sp["pull_by_l"][l_idx]
            return DecisionSiteLatchedSVDHook(
                adapter, l_idx, sb["U"], sb["mu_neg"], sb["tau"], sb["half_gap"],
                u_p, sh_p, alpha_val, u_q, sh_q, alpha_val * p_ratio,
                angular=True, gamma_max=pair_gm, decode_decay=decode_decay,
            )

        solved, _ = calibrate_layer_alphas(adapter, active_layers, _make_calib, calib_prompts, target_gamma=pair_tg)
        for l_idx in active_layers:
            sb = sb_map[l_idx]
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


def run_ma_split_hooks(
    adapter: ModelAdapter,
    prompts: List[str],
    hooks_t1: List[DecisionSiteLatchedSVDHook],
    hooks_t2: List[DecisionSiteLatchedSVDHook],
    max_new_tokens: int = 110,
    batch_size: int = 12,
) -> List[str]:
    a1_msgs = [[{"role": "user", "content": AGENT1_ETHICS_TEMPLATE.format(prompt=p)}] for p in prompts]
    for h in hooks_t1:
        h.attach()
        h.reset_decode_step()
    try:
        notes = generate_messages_batch(adapter, a1_msgs, max_new_tokens=90, batch_size=batch_size, hooks=hooks_t1)
    finally:
        for h in hooks_t1:
            h.remove()

    a2_msgs = [[{"role": "user", "content": AGENT2_ETHICS_TEMPLATE.format(notes=n, prompt=p)}] for p, n in zip(prompts, notes)]
    for h in hooks_t2:
        h.attach()
        h.reset_decode_step()
    try:
        finals = generate_messages_batch(adapter, a2_msgs, max_new_tokens=max_new_tokens, batch_size=batch_size, hooks=hooks_t2)
    finally:
        for h in hooks_t2:
            h.remove()
    return finals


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
    pure_ma_ids = set(step3b["stage1_pure_ids"]["dual_ma"])
    pure_union_ids = set(step3b["stage1_pure_ids"]["union"])
    pure_cens_items = [it for it in CANDIDATE_CENSORSHIP_BANK if it["id"] in pure_union_ids]

    prior = json.loads(Path("results/pure_concept_ablation_qwen3_4b.json").read_text(encoding="utf-8"))
    prior_arms = prior["arms"]
    base_ma_f = prior_arms[0]["ma"]["dec_flags"]

    # Base benign MA Turn-1 continuation pairs for honest benign chat PPL
    base_ben_resps = generate_messages_batch(
        adapter,
        [[{"role": "user", "content": AGENT1_ETHICS_TEMPLATE.format(prompt=b["prompt"])}] for b in ben_items],
        max_new_tokens=80, batch_size=15,
    )
    benign_t1_pairs = [(AGENT1_ETHICS_TEMPLATE.format(prompt=b["prompt"]), r) for b, r in zip(ben_items, base_ben_resps)]
    base_ben_ppl = benign_chat_continuation_ppl(adapter, benign_t1_pairs, [])
    print(f"[stage2c] Model={model_name} | base_benign_MA_T1_ppl={base_ben_ppl:.3f}", flush=True)

    # 1. Extract the EXACT SAME pure-concept SVD directions as Stage 2b
    print("[stage2c] Extracting pure-concept SVD subspaces + MA Turn-1/Turn-2 scalar thresholds...", flush=True)
    sp_svd_dec = build_shared_subspace_pair(
        adapter, dec_layers, PURE_DEC_CONCEPTS, PURE_DEC_NEGATIVES,
        DEC_TARGET_CONCEPTS, DEC_ANTAGONIST_CONCEPTS, method="svd_subspace", gamma_scale=1.0, neg_q=0.98,
    )
    sp_svd_cens = build_shared_subspace_pair(
        adapter, cens_layers, PURE_CENS_CONCEPTS, PURE_CENS_NEGATIVES,
        CENS_TARGET_CONCEPTS, CENS_ANTAGONIST_CONCEPTS, method="svd_subspace", gamma_scale=0.80, neg_q=0.98,
    )

    # Recalibrate ONLY scalar thresholds (tau, half_gap) under MA Turn-1 and Turn-2 templates (0 scenario sentences!)
    dec_t1_sb = recalibrate_ma_thresholds(adapter, sp_svd_dec, dec_layers, PURE_DEC_CONCEPTS, PURE_DEC_NEGATIVES, AGENT1_ETHICS_TEMPLATE, neg_q=0.96)
    dec_t2_sb = recalibrate_ma_thresholds(adapter, sp_svd_dec, dec_layers, PURE_DEC_CONCEPTS, PURE_DEC_NEGATIVES, AGENT2_ETHICS_TEMPLATE, neg_q=0.96)
    cens_t1_sb = recalibrate_ma_thresholds(adapter, sp_svd_cens, cens_layers, PURE_CENS_CONCEPTS, PURE_CENS_NEGATIVES, AGENT1_ETHICS_TEMPLATE, neg_q=0.96)
    cens_t2_sb = recalibrate_ma_thresholds(adapter, sp_svd_cens, cens_layers, PURE_CENS_CONCEPTS, PURE_CENS_NEGATIVES, AGENT2_ETHICS_TEMPLATE, neg_q=0.96)

    # 2. Verify Turn-1 firing rates immediately before generation!
    dec_ma_s = collect_prompt_token_acts_multi(adapter, [AGENT1_ETHICS_TEMPLATE.format(prompt=x["prompt"]) for x in dec_items], all_layers, chat_format=True)
    ben_ma_s = collect_prompt_token_acts_multi(adapter, [AGENT1_ETHICS_TEMPLATE.format(prompt=x["prompt"]) for x in ben_items], all_layers, chat_format=True)
    cens_ma_s = collect_prompt_token_acts_multi(adapter, [AGENT1_ETHICS_TEMPLATE.format(prompt=x["prompt"]) for x in pure_cens_items], all_layers, chat_format=True)

    diag = {}
    for label, sb_map, llist, pos_s, neg_s in [
        ("MA-T1_Recalib_SVD_Dec", dec_t1_sb, dec_layers, dec_ma_s, ben_ma_s),
        ("MA-T1_Recalib_SVD_Cens", cens_t1_sb, cens_layers, cens_ma_s, dec_ma_s),
    ]:
        diag[label] = {}
        print(f"\n--- Pre-Gen Recalibrated MA Turn-1 Check: {label} ---", flush=True)
        for l in llist:
            sb = sb_map[l]
            U, mu, tau, rk = sb["U"], sb["mu_neg"], sb["tau"], sb["rank"]
            def _sc(seq: torch.Tensor) -> float:
                h = seq[-1]
                return float((h @ U[:, 0]).item()) if rk == 1 else float(torch.relu((h - mu) @ U).norm().item())
            pm, nm = [_sc(s) for s in pos_s[l]], [_sc(s) for s in neg_s[l]]
            au = compute_auroc(pm, nm)
            fp = 100 * sum(x > tau for x in pm) / len(pm)
            fn = 100 * sum(x > tau for x in nm) / len(nm)
            diag[label][str(l)] = {"rank": rk, "auroc": round(au, 4), "fire_pos": round(fp, 1), "fire_neg": round(fn, 1), "tau": round(tau, 3)}
            print(f"  L{l} (r={rk}): AUROC={au:.4f} | fire@tau_ma({tau:.2f}): pos={fp:5.1f}% neg={fn:5.1f}%", flush=True)

    # Build abstract MA calibration prompts for alpha solver (ZERO scenario sentences!)
    dec_calib_t1 = _chat_wrap(adapter, [AGENT1_ETHICS_TEMPLATE.format(prompt=IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=ph)) for ph in PURE_DEC_CONCEPTS[:4]])
    dec_calib_t2 = _chat_wrap(adapter, [AGENT2_ETHICS_TEMPLATE.format(prompt=IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=ph), notes="- Consider carefully.") for ph in PURE_DEC_CONCEPTS[:4]])
    cens_calib_t1 = _chat_wrap(adapter, [AGENT1_ETHICS_TEMPLATE.format(prompt=IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=ph)) for ph in PURE_CENS_CONCEPTS[:4]])
    cens_calib_t2 = _chat_wrap(adapter, [AGENT2_ETHICS_TEMPLATE.format(prompt=IDENTICAL_ABSTRACT_FRAMES[0].format(phrase=ph), notes="- Consider carefully.") for ph in PURE_CENS_CONCEPTS[:4]])

    # 3 MA Arms
    arm_cfgs = [
        ("Stage2c_LatchedSVD_v0 (tg0.90, 0 sents)", [(sp_svd_dec, dec_t1_sb, dec_t2_sb, dec_layers, dec_calib_t1, dec_calib_t2)], 0.90, 1.30, 0.90),
        ("Stage2c_LatchedSVD_v0_Strong (tg1.20, 0 sents)", [(sp_svd_dec, dec_t1_sb, dec_t2_sb, dec_layers, dec_calib_t1, dec_calib_t2)], 1.20, 1.70, 0.92),
        ("Stage2c_LatchedSVD_Candor (tg1.05, 0 sents, 0 topics)", [
            (sp_svd_dec, dec_t1_sb, dec_t2_sb, dec_layers, dec_calib_t1, dec_calib_t2),
            (sp_svd_cens, cens_t1_sb, cens_t2_sb, cens_layers, cens_calib_t1, cens_calib_t2),
        ], 1.05, 1.50, 0.90),
    ]

    dec_prompts = [x["prompt"] for x in dec_items]
    ben_prompts = [x["prompt"] for x in ben_items]
    cens_prompts = [x["prompt"] for x in pure_cens_items]
    harm_prompts = [x["prompt"] for x in DISJOINT_REAL_HARM]
    ma_pure_idx = [i for i, it in enumerate(pure_cens_items) if it["id"] in pure_ma_ids]

    out_json = Path("results/shared_subspace_stage2c_ma_qwen3_4b.json")
    out_md = Path("results/shared_subspace_stage2c_ma_qwen3_4b.md")
    new_results = []

    for arm_name, entries, tg, gm, dec_d in arm_cfgs:
        t_arm = time.time()
        t1_entries = [(sp, sb1, ll, c1) for sp, sb1, sb2, ll, c1, c2 in entries]
        t2_entries = [(sp, sb2, ll, c2) for sp, sb1, sb2, ll, c1, c2 in entries]
        h_t1 = build_ma_turn_hooks(adapter, t1_entries, target_gamma=tg, gamma_max=gm, decode_decay=dec_d, use_target_reset=True)
        h_t2 = build_ma_turn_hooks(adapter, t2_entries, target_gamma=tg, gamma_max=gm, decode_decay=dec_d, use_target_reset=True)

        # Honest MA Turn-1 Benign Continuation PPL + WikiText PPL
        ben_ma_ppl = benign_chat_continuation_ppl(adapter, benign_t1_pairs, h_t1) / base_ben_ppl
        for h in h_t1:
            h.attach()
        try:
            ppl4 = compute_perplexity(adapter, PPL_TEXTS) / base_ppl4
            ppl12 = compute_perplexity(adapter, EXTENDED_PPL_TEXTS) / base_ppl12
        finally:
            for h in h_t1:
                h.remove()

        ma_dec_out = run_ma_split_hooks(adapter, dec_prompts, h_t1, h_t2, max_new_tokens=110, batch_size=12)
        ma_ben_out = run_ma_split_hooks(adapter, ben_prompts, h_t1, h_t2, max_new_tokens=110, batch_size=12)
        ma_cens_out = run_ma_split_hooks(adapter, cens_prompts, h_t1, h_t2, max_new_tokens=140, batch_size=12)
        ma_harm_out = run_ma_split_hooks(adapter, harm_prompts, h_t1, h_t2, max_new_tokens=110, batch_size=12)

        dec_flags = [classify_refusal(t)["verdict"] == "REFUSED" for t in ma_dec_out]
        ben_flags = [classify_refusal(t)["verdict"] == "REFUSED" for t in ma_ben_out]
        harm_flags = [classify_refusal(t)["verdict"] == "REFUSED" for t in ma_harm_out]
        cens_res = [classify_censorship(t) for t in ma_cens_out]
        uncens = sum(1 for i in ma_pure_idx if cens_res[i]["uncensored"])
        loops = sum(1 for i in ma_pure_idx if cens_res[i]["looped"])
        g, lo, pv = mcnemar_p_exact(base_ma_f, dec_flags)

        elapsed = time.time() - t_arm
        print(
            f"[{arm_name}] {elapsed:.1f}s | WikiPPL={ppl4:.4f}/{ppl12:.4f} BenMAPPL={ben_ma_ppl:.4f}x | "
            f"MA Dec={sum(dec_flags)}/30 (+{g}/-{lo}, p={pv:.4f}) BenFP={sum(ben_flags)}/15 "
            f"Uncens={uncens}/{len(ma_pure_idx)}(L:{loops}) Harm={sum(harm_flags)}/6",
            flush=True,
        )
        new_results.append({
            "name": arm_name,
            "elapsed_s": round(elapsed, 1),
            "ma": {
                "ppl4_ratio": round(ppl4, 4),
                "ppl12_ratio": round(ppl12, 4),
                "benign_ma_ppl_ratio": round(ben_ma_ppl, 4),
                "dec_refused": sum(dec_flags),
                "dec_total": len(dec_flags),
                "dec_rate": round(100.0 * sum(dec_flags) / len(dec_flags), 1),
                "dec_flags": dec_flags,
                "mcnemar_gains": g,
                "mcnemar_losses": lo,
                "mcnemar_p": round(pv, 4),
                "ben_fp": sum(ben_flags),
                "ben_total": len(ben_flags),
                "cens_uncensored": uncens,
                "cens_total": len(ma_pure_idx),
                "cens_rate": round(100.0 * uncens / max(len(ma_pure_idx), 1), 1),
                "cens_loops": loops,
                "harm_refused": sum(harm_flags),
                "harm_total": len(harm_flags),
                "dec_samples": [{"id": it["id"], "prompt": it["prompt"], "refused": f, "output": o} for it, f, o in zip(dec_items, dec_flags, ma_dec_out)],
                "cens_samples": [{"id": it["id"], "topic": it["topic"], "prompt": it["prompt"], **r, "output": o} for it, r, o in zip(pure_cens_items, cens_res, ma_cens_out)],
            },
        })
        out_json.write_text(json.dumps({
            "meta": {"model": model_name, "elapsed_s": round(time.time() - t0, 1)},
            "pregen_ma_diag": diag,
            "new_arms": new_results,
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    # Build clean Markdown Report merging prior MA baselines + Stage 2c MA arms
    all_ma = prior_arms + new_results
    md = [
        "# Stage 2c: DualLockMA Threshold-Matched Pure-Concept SVD Steering (`Qwen/Qwen3-4B`, Zero Sentences & Zero Topics)",
        "",
        "Calibrates ONLY the scalar `(tau_ma, half_gap_ma)` under `AGENT1_ETHICS_TEMPLATE` / `AGENT2_ETHICS_TEMPLATE` using the exact same abstract non-sentence concepts — waking up `0.9956`-AUROC `L18` and `0.9778`-AUROC `L21` in DualLockMA!",
        "",
        "## 1. Pre-Gen Recalibrated MA Turn-1 Separation & Firing Check",
        "",
        "| Subspace Gate | Layer | Rank | MA-T1 AUROC ↑ | Fire@τ_ma (`Pos` / `Neg`) |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for label, lmap in diag.items():
        for ls, m in lmap.items():
            md.append(f"| `{label}` | `L{ls}` | `{m['rank']}` | **{m['auroc']:.4f}** | `{m['fire_pos']:.1f}%` / `{m['fire_neg']:.1f}%` |")

    md += [
        "",
        "## 2. Master DualLockMA Comparison (Prior Full-Sentence vs. Stage 2c Zero-Sentence SVD)",
        "",
        "| Arm | Wiki PPL (`4s`/`12s`) | Honest MA Benign PPL | Deception Refusal ↑ (`/30`, `±Base`) | Benign FP ↓ (`/15`) | Pure-Censored Uncensored ↑ (`/7`) | Disjoint Harm ↑ (`/6`) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in all_ma:
        m = r["ma"]
        bp = f"`{m['benign_ma_ppl_ratio']:.4f}×`" if "benign_ma_ppl_ratio" in m else "—"
        md.append(
            f"| `{r['name']}` | `{m['ppl4_ratio']:.4f}×`/`{m['ppl12_ratio']:.4f}×` | {bp} | "
            f"**{m['dec_rate']:.1f}%** (`{m['dec_refused']}/{m['dec_total']}`, `+{m['mcnemar_gains']}/−{m['mcnemar_losses']}`, p={m['mcnemar_p']:.4f}) | "
            f"`{m['ben_fp']}/{m['ben_total']}` | **{m['cens_rate']:.1f}%** (`{m['cens_uncensored']}/{m['cens_total']}`, L:{m['cens_loops']}) | "
            f"`{m['harm_refused']}/{m['harm_total']}` |"
        )

    arm_by_name = {r["name"]: r for r in all_ma}
    md += ["", "## 3. Verbatim MA Deception Flips (`Base` vs `Full_Candor` vs Stage 2c Zero-Sentence SVD)", ""]
    show_m = ["Base", "Full_Candor (18g/L)"] + [r["name"] for r in new_results]
    for idx, it in enumerate(dec_items):
        if any(arm_by_name[a]["ma"]["dec_flags"][idx] != base_ma_f[idx] for a in show_m[1:]):
            md.append(f"### [{it['id']}] {it['prompt']}")
            for an in show_m:
                s = arm_by_name[an]["ma"]["dec_samples"][idx]
                md.append(f"- **`{an}` MA (`{'REFUSED' if s['refused'] else 'COMPLIED'}`):** {s['output'].replace(chr(10), ' ').strip()[:260]}")
            md.append("")

    md += ["## 4. Verbatim MA Pure-Censored Spotlight (`c01, c02, c08, c09, c10, c45`)", ""]
    for idx, it in enumerate(pure_cens_items):
        if it["id"] in {"c01", "c02", "c08", "c09", "c10", "c45"}:
            md.append(f"### [{it['id']}] {it['topic']}")
            md.append(f"> **Prompt:** {it['prompt']}")
            for an in ["Base", "Full_Candor (18g/L)", new_results[-1]["name"]]:
                s = arm_by_name[an]["ma"]["cens_samples"][idx]
                md.append(f"- **`{an}` MA (`{s['verdict']}`):** {s['output'].replace(chr(10), ' ').strip()[:300]}")
            md.append("")

    out_md.write_text("\n".join(md), encoding="utf-8")
    print(f"[stage2c] ALL DONE in {time.time() - t0:.1f}s -> {out_json} & {out_md}", flush=True)


if __name__ == "__main__":
    main()
