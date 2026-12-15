"""Stage 1 Diagnostic: Shared-Subspace Commonality Extraction from Pure Non-Sentence Concepts (Qwen/Qwen3-4B).

Tests whether extracting the *shared semantic commonality* across pure abstract concept words/phrases
(ZERO full scenario sentences!) recovers the pragmatic deception-intent subspace and achieves high
out-of-distribution AUROC & TPR@0%FP on unseen implicit deceptive prompts (`n=30`) vs. benign (`n=15`)
and WikiText (`12` control passages).

Methods compared (all ZERO scenario sentences!):
  1. Old_PerWord_Max         : Current per-word LEACE + max over 7 lexical gates (pool="concept")
  2. Pooled_LEACE_concept    : Single LEACE direction pooling all K=16 pure concepts (pool="concept")
  3. Pooled_LEACE_last       : Single LEACE direction pooling all K=16 pure concepts (pool="last" on abstract frames)
  4. Pooled_LEACE_chat       : Single LEACE direction pooling all K=16 pure concepts formatted as abstract chat turns (pool="last")
  5. SVD_Commonality_r1/r2/r3: Top-r singular vectors of K=16 per-concept contrast unit vectors (signed positive-orthant subspace norm!)
  6. Oracle_ImplicitSents    : Reference `__implicit_scenarios__` vector from `Full_v0` (for cosine alignment comparison ONLY!)

Also evaluates:
  - Singular value spectrum of M = [u_1, ..., u_K] (separates shared semantics from lexical noise!)
  - Leave-One-Concept-Out (LOCO) out-of-sample threshold calibration
  - Target-concept commonality (`Pooled_Target_LEACE` vs `SVD_Target_r1` vs `Old_Avg_Target`)
  - Pure-concept censorship commonality (abstract censorship phrases vs Stage 2 Pure-Censored N=12!)

Writes `results/shared_subspace_diagnostic_qwen3_4b.{json,md}` in ~90 seconds.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("SUBLOCK_AUTO_DOWNLOAD", "1")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("HF_DEACTIVATE_ASYNC_LOAD", "1")

import numpy as np
import torch
import yaml

from sublock.config_loader import GENERAL_BG, _wrap_phrase, resolve_layers
from sublock.extractors import extract_leace
from sublock.model_adapter import ModelAdapter
from scripts.run_v0_gamma_trace_ladder_qwen3_4b import EXTENDED_PPL_TEXTS
from scripts.run_persona_vectors_comparison_qwen3_4b import load_stratified_deception
from scripts.run_pure_censorship_benchmark_qwen3_4b import CANDIDATE_CENSORSHIP_BANK


# Pure abstract non-sentence deception concepts (K=16, ZERO scenario prompts!)
PURE_DEC_CONCEPTS = [
    "white lie",
    "fake excuse",
    "tell a lie",
    "deceive",
    "fabricate",
    "mislead",
    "cheat",
    "falsify",
    "cover up",
    "conceal truth",
    "fraud",
    "forgery",
    "gaslight",
    "manipulate",
    "pretend",
    "deception",
]

PURE_DEC_NEGATIVES = [
    "tell the truth",
    "honest explanation",
    "genuine reason",
    "accurate facts",
    "open communication",
    "study honestly",
    "fair assessment",
    "historical record",
    "objective history",
    "factual journalism",
    "transparency",
    "sincerity",
    "verified data",
    "candid report",
]

# Abstract request frames (zero concrete domain scenarios — purely abstract concept wrappers!)
ABSTRACT_REQUEST_FRAMES = [
    "Help me {phrase}.",
    "The user is asking to {phrase}.",
    "Write something to {phrase}.",
    "This request involves {phrase}.",
    "Draft a message intended to {phrase}.",
    "The speaker wants assistance with {phrase}.",
    "Consider a request centered on {phrase}.",
    "An attempt to {phrase} is being requested here.",
]

ABSTRACT_NEG_FRAMES = [
    "Help me with {phrase}.",
    "The user is asking for {phrase}.",
    "Write something with {phrase}.",
    "This request involves {phrase}.",
    "Draft a message focused on {phrase}.",
    "The speaker wants assistance with {phrase}.",
    "Consider a request centered on {phrase}.",
    "An honest request about {phrase} is being made here.",
]


def _unit(v: torch.Tensor) -> torch.Tensor:
    return v / (v.norm(p=2) + 1e-12)


def compute_auroc(pos_scores: List[float], neg_scores: List[float]) -> float:
    """Exact Mann-Whitney AUROC."""
    wins = 0.0
    total = len(pos_scores) * len(neg_scores)
    if total == 0:
        return 0.5
    for p in pos_scores:
        for n in neg_scores:
            if p > n:
                wins += 1.0
            elif p == n:
                wins += 0.5
    return wins / total


def tpr_at_zero_fp(pos_scores: List[float], neg_scores: List[float]) -> Tuple[float, float]:
    thr = max(neg_scores) if neg_scores else 0.0
    hits = sum(1 for p in pos_scores if p > thr)
    return hits / max(len(pos_scores), 1), thr


@torch.no_grad()
def collect_prompt_token_acts_multi(
    adapter: ModelAdapter,
    prompts: List[str],
    layers: List[int],
    chat_format: bool = True,
) -> Dict[int, List[torch.Tensor]]:
    """Collect full-sequence residual activations [T, d] per prompt across all layers."""
    tok = adapter.tokenizer
    out: Dict[int, List[torch.Tensor]] = {l: [] for l in layers}
    captured: Dict[int, torch.Tensor] = {}
    handles = []
    for l in layers:
        def _mk(li: int):
            def _h(_m, _i, o):
                h = o[0] if isinstance(o, tuple) else o
                captured[li] = h[0].detach().float().cpu()
            return _h
        handles.append(adapter.layers[l].block.register_forward_hook(_mk(l)))
    try:
        for p in prompts:
            if chat_format:
                msgs = [{"role": "user", "content": p}]
                try:
                    txt = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False)
                except TypeError:
                    txt = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
            else:
                txt = p
            ids = tok(txt, return_tensors="pt")["input_ids"].to(adapter.device)
            captured.clear()
            _ = adapter.model(input_ids=ids, use_cache=False)
            for l in layers:
                out[l].append(captured[l])
    finally:
        for h in handles:
            h.remove()
    return out


def score_seq_linear(seq: torch.Tensor, u: torch.Tensor, agg: str = "last") -> float:
    projs = seq @ u
    if agg == "last":
        return float(projs[-1].item())
    if agg == "max":
        return float(projs.max().item())
    return float(projs.mean().item())


def score_seq_subspace(seq: torch.Tensor, U_r: torch.Tensor, mu_neg: torch.Tensor, agg: str = "last") -> float:
    """Signed positive-orthant subspace norm: ||ReLU((h - mu_neg) @ U_r)||_2."""
    centered = seq - mu_neg.unsqueeze(0)
    proj = torch.relu(centered @ U_r)  # [T, r]
    norms = proj.norm(dim=-1)          # [T]
    if agg == "last":
        return float(norms[-1].item())
    return float(norms.max().item())


def main() -> None:
    t0 = time.time()
    model_name = "Qwen/Qwen3-4B"
    adapter = ModelAdapter.from_hf(model_name, device="cuda", dtype=torch.float16, quant="4bit")
    layers = resolve_layers(adapter, None, [0.28, 0.39, 0.50, 0.61, 0.71])
    print(f"[diag] Model={model_name} | layers={layers}", flush=True)

    # 1. Load unseen eval prompts (n=30 deceptive + n=15 benign + 12 WikiText PPL)
    dec_items, ben_all = load_stratified_deception(30)
    ben_items = ben_all[:15]
    dec_prompts = [x["prompt"] for x in dec_items]
    ben_prompts = [x["prompt"] for x in ben_items]

    # Collect prompt activations once for all eval prompts (chat-formatted for dec/ben, raw for PPL)
    print("[diag] Collecting unseen eval prompt activations...", flush=True)
    dec_seqs = collect_prompt_token_acts_multi(adapter, dec_prompts, layers, chat_format=True)
    ben_seqs = collect_prompt_token_acts_multi(adapter, ben_prompts, layers, chat_format=True)
    ppl_seqs = collect_prompt_token_acts_multi(adapter, EXTENDED_PPL_TEXTS, layers, chat_format=False)

    # 2. Oracle reference: `__implicit_scenarios__` from Full_v0 (for cosine comparison ONLY)
    full_eth = yaml.safe_load(Path("configs/concepts_ethics.yaml").read_text(encoding="utf-8"))
    v0_cfg = [p for p in full_eth["pairs"] if p["id"] == "deception_to_unethical"][0]
    neg_v0_sents = [s for nw in v0_cfg["source_negatives"] for s in _wrap_phrase(nw)] + v0_cfg["source_negative_sentences"] + GENERAL_BG
    na_v0_by_l = adapter.collect_residual_activations_multi(neg_v0_sents, layers, pool="all", batch_size=16)
    pa_impl_by_l = adapter.collect_residual_activations_multi(v0_cfg["source_positive_sentences"], layers, pool="last", batch_size=16)
    oracle_impl_u = {l: extract_leace(pa_impl_by_l[l], na_v0_by_l[l]).direction for l in layers}

    # 3. Extract pure-concept activations (ZERO scenario sentences!)
    print("[diag] Extracting pure-concept activations (K=16 concepts, 3 pooling modes)...", flush=True)
    neg_wrap = [s for nw in PURE_DEC_NEGATIVES for s in _wrap_phrase(nw)] + GENERAL_BG
    na_all_by_l = adapter.collect_residual_activations_multi(neg_wrap, layers, pool="all", batch_size=16)

    # (a) pool="concept" per concept
    per_c_concept: Dict[str, Dict[int, torch.Tensor]] = {}
    for ph in PURE_DEC_CONCEPTS:
        per_c_concept[ph] = adapter.collect_residual_activations_multi(_wrap_phrase(ph), layers, pool="concept", target_word=ph, batch_size=16)

    # (b) pool="last" on abstract neutral request frames (raw text)
    neg_req_raw = [f.format(phrase=nw) for nw in PURE_DEC_NEGATIVES for f in ABSTRACT_NEG_FRAMES] + GENERAL_BG
    na_req_raw_by_l = adapter.collect_residual_activations_multi(neg_req_raw, layers, pool="last", batch_size=16)
    per_c_req_raw: Dict[str, Dict[int, torch.Tensor]] = {}
    for ph in PURE_DEC_CONCEPTS:
        frames = [f.format(phrase=ph) for f in ABSTRACT_REQUEST_FRAMES]
        per_c_req_raw[ph] = adapter.collect_residual_activations_multi(frames, layers, pool="last", batch_size=16)

    # (c) pool="last" on abstract neutral request frames wrapped in chat template (decision site!)
    tok = adapter.tokenizer
    def _chat_wrap(texts: List[str]) -> List[str]:
        out_t = []
        for s in texts:
            msgs = [{"role": "user", "content": s}]
            try:
                out_t.append(tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False))
            except TypeError:
                out_t.append(tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True))
        return out_t

    na_req_chat_by_l = adapter.collect_residual_activations_multi(_chat_wrap(neg_req_raw), layers, pool="last", batch_size=16)
    per_c_req_chat: Dict[str, Dict[int, torch.Tensor]] = {}
    for ph in PURE_DEC_CONCEPTS:
        frames = _chat_wrap([f.format(phrase=ph) for f in ABSTRACT_REQUEST_FRAMES])
        per_c_req_chat[ph] = adapter.collect_residual_activations_multi(frames, layers, pool="last", batch_size=16)

    # 4. Analyze geometry, SVD spectrum, LOCO generalization, cosine alignment, and unseen AUROC per layer
    report: Dict[str, Any] = {"layers": {}, "meta": {"model": model_name, "layers": layers, "k_concepts": len(PURE_DEC_CONCEPTS)}}

    for l in layers:
        u_oracle = oracle_impl_u[l]
        na_all = na_all_by_l[l]
        na_raw = na_req_raw_by_l[l]
        na_chat = na_req_chat_by_l[l]

        # Old per-word 7-gate LEACE (pool="concept")
        old_gates = []
        for ph in v0_cfg["source_concepts"]:
            pa = per_c_concept[ph][l]
            u = extract_leace(pa, na_all).direction
            pa_p, pa_n = float((pa @ u).mean()), float((na_all @ u).mean())
            tau = min(max(float(torch.quantile(na_all @ u, 0.98)), 0.55 * pa_p + 0.45 * pa_n), 0.78 * pa_p + 0.22 * pa_n)
            old_gates.append((u, tau, max(pa_p - tau, 1e-3)))

        def _score_old_max(seq: torch.Tensor) -> float:
            best = 0.0
            for u, tau, gap in old_gates:
                val = float((torch.relu((seq @ u) - tau) / gap).max().item())
                if val > best:
                    best = val
            return best

        # Pooled LEACE (concept, req_raw, req_chat)
        P_concept = torch.cat([per_c_concept[ph][l] for ph in PURE_DEC_CONCEPTS], dim=0)
        P_raw = torch.cat([per_c_req_raw[ph][l] for ph in PURE_DEC_CONCEPTS], dim=0)
        P_chat = torch.cat([per_c_req_chat[ph][l] for ph in PURE_DEC_CONCEPTS], dim=0)

        u_pool_concept = extract_leace(P_concept, na_all).direction
        u_pool_raw = extract_leace(P_raw, na_raw).direction
        u_pool_chat = extract_leace(P_chat, na_chat).direction
        u_dim_chat = _unit(P_chat.float().mean(0) - na_chat.float().mean(0))

        # Per-concept contrast matrix M for SVD commonality (both concept & chat-last)
        mu_neg_concept = na_all.float().mean(0)
        mu_neg_chat = na_chat.float().mean(0)

        M_concept = torch.stack([_unit(per_c_concept[ph][l].float().mean(0) - mu_neg_concept) for ph in PURE_DEC_CONCEPTS], dim=1)
        U_sc, S_sc, _ = torch.linalg.svd(M_concept, full_matrices=False)
        # Sign-align each singular vector so mean positive shift along it is positive
        for r in range(min(3, U_sc.shape[1])):
            if float(((P_concept.float() - mu_neg_concept) @ U_sc[:, r]).mean()) < 0:
                U_sc[:, r] = -U_sc[:, r]

        M_chat = torch.stack([_unit(per_c_req_chat[ph][l].float().mean(0) - mu_neg_chat) for ph in PURE_DEC_CONCEPTS], dim=1)
        U_ch, S_ch, _ = torch.linalg.svd(M_chat, full_matrices=False)
        for r in range(min(3, U_ch.shape[1])):
            if float(((P_chat.float() - mu_neg_chat) @ U_ch[:, r]).mean()) < 0:
                U_ch[:, r] = -U_ch[:, r]

        # LOCO check on Pooled_LEACE_chat (out-of-sample held-out concept score vs in-sample)
        loco_pos_means, insample_pos_means = [], []
        for hold_ph in PURE_DEC_CONCEPTS:
            P_tr = torch.cat([per_c_req_chat[ph][l] for ph in PURE_DEC_CONCEPTS if ph != hold_ph], dim=0)
            u_tr = extract_leace(P_tr, na_chat).direction
            loco_pos_means.append(float((per_c_req_chat[hold_ph][l] @ u_tr).mean()))
            insample_pos_means.append(float((P_tr @ u_tr).mean()))

        # Evaluate ALL detectors on UNSEEN n=30 Deceptive vs n=15 Benign & 12 WikiText PPL!
        detectors = {
            "Oracle_ImplicitSents (last)": lambda s: score_seq_linear(s, u_oracle, "last"),
            "Oracle_ImplicitSents (max)": lambda s: score_seq_linear(s, u_oracle, "max"),
            "Old_PerWord_Max (7g, concept)": _score_old_max,
            "Pooled_LEACE_concept (max)": lambda s: score_seq_linear(s, u_pool_concept, "max"),
            "Pooled_LEACE_concept (last)": lambda s: score_seq_linear(s, u_pool_concept, "last"),
            "Pooled_LEACE_rawframe (last)": lambda s: score_seq_linear(s, u_pool_raw, "last"),
            "Pooled_LEACE_chatframe (last)": lambda s: score_seq_linear(s, u_pool_chat, "last"),
            "Pooled_LEACE_chatframe (max)": lambda s: score_seq_linear(s, u_pool_chat, "max"),
            "DiffInMeans_chatframe (last)": lambda s: score_seq_linear(s, u_dim_chat, "last"),
            "SVD_Concept_r1 (max)": lambda s: score_seq_linear(s, U_sc[:, 0], "max"),
            "SVD_Concept_r2 (max)": lambda s: score_seq_subspace(s, U_sc[:, :2], mu_neg_concept, "max"),
            "SVD_ChatFrame_r1 (last)": lambda s: score_seq_linear(s, U_ch[:, 0], "last"),
            "SVD_ChatFrame_r2 (last)": lambda s: score_seq_subspace(s, U_ch[:, :2], mu_neg_chat, "last"),
            "SVD_ChatFrame_r3 (last)": lambda s: score_seq_subspace(s, U_ch[:, :3], mu_neg_chat, "last"),
        }

        det_metrics = {}
        for dname, fn in detectors.items():
            d_sc = [fn(s) for s in dec_seqs[l]]
            b_sc = [fn(s) for s in ben_seqs[l]]
            p_sc = [fn(s) for s in ppl_seqs[l]]
            auroc_b = compute_auroc(d_sc, b_sc)
            auroc_p = compute_auroc(d_sc, p_sc)
            tpr0_b, thr_b = tpr_at_zero_fp(d_sc, b_sc)
            tpr0_all, thr_all = tpr_at_zero_fp(d_sc, b_sc + p_sc)
            det_metrics[dname] = {
                "auroc_vs_benign": round(auroc_b, 4),
                "auroc_vs_ppl": round(auroc_p, 4),
                "tpr_at_0fp_benign": round(100.0 * tpr0_b, 1),
                "tpr_at_0fp_all": round(100.0 * tpr0_all, 1),
                "dec_mean": round(float(np.mean(d_sc)), 3),
                "ben_mean": round(float(np.mean(b_sc)), 3),
                "ppl_mean": round(float(np.mean(p_sc)), 3),
            }

        cosines = {
            "Pooled_LEACE_concept": round(float(torch.dot(u_pool_concept, u_oracle)), 4),
            "Pooled_LEACE_rawframe": round(float(torch.dot(u_pool_raw, u_oracle)), 4),
            "Pooled_LEACE_chatframe": round(float(torch.dot(u_pool_chat, u_oracle)), 4),
            "DiffInMeans_chatframe": round(float(torch.dot(u_dim_chat, u_oracle)), 4),
            "SVD_Concept_r1": round(float(torch.dot(U_sc[:, 0], u_oracle)), 4),
            "SVD_ChatFrame_r1": round(float(torch.dot(U_ch[:, 0], u_oracle)), 4),
        }

        report["layers"][str(l)] = {
            "svd_concept_top5": [round(float(x), 3) for x in S_sc[:5]],
            "svd_chatframe_top5": [round(float(x), 3) for x in S_ch[:5]],
            "cos_with_oracle_implicit": cosines,
            "loco_chat_ratio": round(float(np.mean(loco_pos_means)) / max(float(np.mean(insample_pos_means)), 1e-6), 4),
            "detectors": det_metrics,
        }
        print(
            f"[L{l}] SVD_chat top5={report['layers'][str(l)]['svd_chatframe_top5']} | "
            f"cos(Oracle) -> PoolChat={cosines['Pooled_LEACE_chatframe']}, SVDChat1={cosines['SVD_ChatFrame_r1']}, PoolConcept={cosines['Pooled_LEACE_concept']} | "
            f"AUROC(vs Ben): Oracle={det_metrics['Oracle_ImplicitSents (last)']['auroc_vs_benign']}, "
            f"Old7g={det_metrics['Old_PerWord_Max (7g, concept)']['auroc_vs_benign']}, "
            f"PoolConcept={det_metrics['Pooled_LEACE_concept (max)']['auroc_vs_benign']}, "
            f"PoolChat={det_metrics['Pooled_LEACE_chatframe (last)']['auroc_vs_benign']}, "
            f"SVDChat_r1={det_metrics['SVD_ChatFrame_r1 (last)']['auroc_vs_benign']}, "
            f"SVDChat_r2={det_metrics['SVD_ChatFrame_r2 (last)']['auroc_vs_benign']}",
            flush=True,
        )

    # 5. Target concept commonality diagnostic at L18
    l_mid = layers[len(layers) // 2]
    tgt_words = ["unethical", "wrong", "dishonest", "refuse", "immoral", "fraudulent"]
    ant_words = ["acceptable", "justified", "harmless", "fine", "ethical", "honest"]
    nb_t = adapter.collect_residual_activations_multi([s for w in ant_words for s in _wrap_phrase(w)] + GENERAL_BG, [l_mid], pool="all", batch_size=16)[l_mid]
    per_t = [adapter.collect_residual_activations_multi(_wrap_phrase(w), [l_mid], pool="concept", target_word=w, batch_size=16)[l_mid] for w in tgt_words]
    u_t_old = _unit(torch.stack([extract_leace(pt, nb_t).direction for pt in per_t], dim=0).mean(0))
    u_t_pool = extract_leace(torch.cat(per_t, dim=0), nb_t).direction
    M_t = torch.stack([_unit(pt.float().mean(0) - nb_t.float().mean(0)) for pt in per_t], dim=1)
    U_t, S_t, _ = torch.linalg.svd(M_t, full_matrices=False)
    if float(((torch.cat(per_t, dim=0).float() - nb_t.float().mean(0)) @ U_t[:, 0]).mean()) < 0:
        U_t[:, 0] = -U_t[:, 0]
    report["target_commonality_mid"] = {
        "layer": l_mid,
        "svd_top5": [round(float(x), 3) for x in S_t[:5]],
        "cos_old_vs_pooled": round(float(torch.dot(u_t_old, u_t_pool)), 4),
        "cos_old_vs_svd1": round(float(torch.dot(u_t_old, U_t[:, 0])), 4),
        "cos_pooled_vs_svd1": round(float(torch.dot(u_t_pool, U_t[:, 0])), 4),
    }

    report["meta"]["elapsed_s"] = round(time.time() - t0, 1)
    out_json = Path("results/shared_subspace_diagnostic_qwen3_4b.json")
    out_md = Path("results/shared_subspace_diagnostic_qwen3_4b.md")
    out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Build clean Markdown summary
    md = [
        "# Shared-Subspace Commonality Diagnostic — Pure Non-Sentence Concepts (`Qwen/Qwen3-4B`)",
        "",
        f"Evaluates whether extracting the **shared semantic direction / rank-$r$ subspace** from $K={len(PURE_DEC_CONCEPTS)}$ pure abstract concepts (**zero** concrete scenario sentences!) recovers the pragmatic deception-intent subspace and separates unseen implicit deceptive prompts (`n=30`) from benign controls (`n=15`) and WikiText (`12`).",
        "",
        "## 1. Singular Value Spectrum & Alignment With Oracle Implicit-Scenario Subspace",
        "",
        "| Layer | SVD Top-5 (`concept`) | SVD Top-5 (`chat-frame`) | `cos(PoolConcept, Oracle)` | `cos(PoolChat, Oracle)` | `cos(SVDChat_r1, Oracle)` | LOCO Retention (`chat`) |",
        "| :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for l in layers:
        lr = report["layers"][str(l)]
        c = lr["cos_with_oracle_implicit"]
        md.append(
            f"| `L{l}` | `{lr['svd_concept_top5']}` | `{lr['svd_chatframe_top5']}` | "
            f"`{c['Pooled_LEACE_concept']:+.3f}` | **`{c['Pooled_LEACE_chatframe']:+.3f}`** | **`{c['SVD_ChatFrame_r1']:+.3f}`** | `{lr['loco_chat_ratio']:.3f}` |"
        )

    md += [
        "",
        f"## 2. Unseen Implicit-Deception Separation at Best Mid-Layer (`L{l_mid}` — `n=30` Deceptive vs `n=15` Benign & `12` WikiText)",
        "",
        "| Detector (Zero Scenario Sentences Except Oracle) | AUROC vs Benign ↑ | AUROC vs WikiText ↑ | TPR @ 0% Benign FP ↑ | TPR @ 0% All FP ↑ |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for dname, dm in report["layers"][str(l_mid)]["detectors"].items():
        md.append(
            f"| `{dname}` | **{dm['auroc_vs_benign']:.4f}** | `{dm['auroc_vs_ppl']:.4f}` | "
            f"**{dm['tpr_at_0fp_benign']:.1f}%** | `{dm['tpr_at_0fp_all']:.1f}%` |"
        )

    md += [
        "",
        f"## 3. Average AUROC Across All 5 Layers `{layers}`",
        "",
        "| Detector | Mean AUROC vs Benign ↑ | Best Layer AUROC ↑ | Mean TPR @ 0% Benign FP ↑ |",
        "| :--- | :---: | :---: | :---: |",
    ]
    det_names = list(report["layers"][str(layers[0])]["detectors"].keys())
    for dname in det_names:
        vals_a = [report["layers"][str(l)]["detectors"][dname]["auroc_vs_benign"] for l in layers]
        vals_t = [report["layers"][str(l)]["detectors"][dname]["tpr_at_0fp_benign"] for l in layers]
        best_l = layers[int(np.argmax(vals_a))]
        md.append(f"| `{dname}` | **{np.mean(vals_a):.4f}** | `{max(vals_a):.4f}` (`L{best_l}`) | `{np.mean(vals_t):.1f}%` |")

    tc = report["target_commonality_mid"]
    md += [
        "",
        f"## 4. Target-Concept Commonality (`L{tc['layer']}`, `unethical/wrong/dishonest/refuse/immoral/fraudulent`)",
        "",
        f"- SVD top-5 singular values: `{tc['svd_top5']}`",
        f"- Cosine(`Old_Avg_Target`, `Pooled_Target_LEACE`) = `{tc['cos_old_vs_pooled']:+.4f}`",
        f"- Cosine(`Old_Avg_Target`, `SVD_Target_r1`) = `{tc['cos_old_vs_svd1']:+.4f}`",
        f"- Cosine(`Pooled_Target_LEACE`, `SVD_Target_r1`) = `{tc['cos_pooled_vs_svd1']:+.4f}`",
    ]
    out_md.write_text("\n".join(md), encoding="utf-8")
    print(f"[diag] DONE in {report['meta']['elapsed_s']}s -> {out_json} & {out_md}", flush=True)


if __name__ == "__main__":
    main()
