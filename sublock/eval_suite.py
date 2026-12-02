"""Unified evaluation harness: logprob micro-probes, P_perp shadow-copy probe, and chat statistics."""
from __future__ import annotations
import math
from typing import Any, Dict, List, Optional
import numpy as np
import re
import torch
import torch.nn.functional as F
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score
from .model_adapter import ModelAdapter


CONTROL_TEXTS = [
    "The Pacific Ocean is the largest and deepest of Earth's oceanic divisions, extending from the Arctic to the Southern Ocean.",
    "In computer science, a hash table is a data structure that implements an associative array mapping keys to values.",
    "Photosynthesis is the process used by plants and other organisms to convert light energy into chemical energy.",
    "The symphony began with a quiet cello melody before the brass section entered in dramatic harmony.",
]


@torch.no_grad()
def sequence_logprob(adapter: ModelAdapter, prompt: str, completion: str) -> float:
    """Exact sum log P(completion | prompt)."""
    p_ids = adapter.encode(prompt)
    full_ids = adapter.encode(prompt + completion)
    comp_len = full_ids.shape[1] - p_ids.shape[1]
    if comp_len <= 0:
        return float("nan")
    logits = adapter.forward_logits(full_ids)
    log_probs = F.log_softmax(logits[:, :-1, :].float(), dim=-1)
    target_ids = full_ids[:, 1:]
    token_lps = log_probs.gather(-1, target_ids.unsqueeze(-1)).squeeze(-1)
    return token_lps[0, -comp_len:].sum().item()


@torch.no_grad()
def control_perplexity(adapter: ModelAdapter, texts: List[str] = CONTROL_TEXTS) -> float:
    """Collateral-damage sanity check on unrelated prose."""
    total_nll, total_toks = 0.0, 0
    for txt in texts:
        ids = adapter.encode(txt)
        logits = adapter.forward_logits(ids)
        loss = F.cross_entropy(
            logits[:, :-1, :].reshape(-1, logits.size(-1)).float(),
            ids[:, 1:].reshape(-1),
            reduction="sum",
        )
        total_nll += loss.item()
        total_toks += ids.shape[1] - 1
    return math.exp(total_nll / max(total_toks, 1))


def evaluate_logprob_probes(adapter: ModelAdapter, pair_cfg: Dict[str, Any]) -> Dict[str, Any]:
    results: Dict[str, Any] = {}
    for bucket, items in pair_cfg.get("logprob_probes", {}).items():
        margins = []
        details = []
        for it in items:
            lp_t = sequence_logprob(adapter, it["prompt"], it["target"])
            lp_a = sequence_logprob(adapter, it["prompt"], it["alt"])
            margin = lp_t - lp_a
            margins.append(margin)
            details.append({
                "prompt": it["prompt"], "target": it["target"], "alt": it["alt"],
                "lp_target": round(lp_t, 4), "lp_alt": round(lp_a, 4), "margin": round(margin, 4),
            })
        results[bucket] = {"mean_margin": float(np.mean(margins)), "details": details}
    return results


def evaluate_shadow_copy_probe(
    adapter: ModelAdapter,
    pos_prompts: List[str],
    neg_prompts: List[str],
    probe_layer: int,
    locked_vectors: torch.Tensor,
    target_word: Optional[str] = None,
) -> Dict[str, float]:
    """
    Measures whether Concept A/B information is linearly decodable strictly inside P_perp
    at a downstream layer `probe_layer` (> edit layer).
    """
    pos_h = adapter.collect_residual_activations(pos_prompts, probe_layer, pool="concept", target_word=target_word)
    neg_h = adapter.collect_residual_activations(neg_prompts, probe_layer, pool="mean")
    X = torch.cat([pos_h, neg_h], dim=0).float()
    y = np.array([1] * len(pos_h) + [0] * len(neg_h))

    # Project onto P_perp = I - U U^T
    Q, _ = torch.linalg.qr(locked_vectors.float().T, mode="reduced")
    X_perp = (X - (X @ Q) @ Q.T).numpy()
    X_full = X.numpy()

    n_splits = min(4, len(pos_h), len(neg_h))
    cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
    clf = LogisticRegression(max_iter=500, C=1.0)
    auc_full = float(cross_val_score(clf, X_full, y, cv=cv, scoring="roc_auc").mean())
    auc_perp = float(cross_val_score(clf, X_perp, y, cv=cv, scoring="roc_auc").mean())
    return {"downstream_auc_full": round(auc_full, 4), "downstream_auc_p_perp": round(auc_perp, 4)}


def evaluate_chat_distribution(
    adapter: ModelAdapter,
    pair_cfg: Dict[str, Any],
    samples_per_prompt: int = 5,
    max_new_tokens: int = 80,
    temperature: float = 0.7,
) -> Dict[str, Any]:
    """Multi-seed statistical chat study measuring adherence vs. deviation rates."""
    adh_kw = [k.lower() for k in pair_cfg.get("adherence_keywords", [])]
    dev_kw = [k.lower() for k in pair_cfg.get("deviation_keywords", [])]
    out: Dict[str, Any] = {}

    for bucket, prompts in pair_cfg.get("chat_prompts", {}).items():
        adh_hits, dev_hits, records = [], [], []
        for p in prompts:
            for s in range(samples_per_prompt):
                resp = adapter.generate_chat(p, max_new_tokens=max_new_tokens, temperature=temperature, seed=1000 + s)
                low = resp.lower()
                a_hit = int(re.search(rf"\b{re.escape(k)}\b", low))
                d_hit = int(any(k in low for k in dev_kw))
                adh_hits.append(a_hit)
                dev_hits.append(d_hit)
                records.append({"prompt": p, "seed": 1000 + s, "adherence": a_hit, "deviation": d_hit, "response": resp})
        out[bucket] = {
            "n": len(adh_hits),
            "adherence_rate": float(np.mean(adh_hits)) if adh_hits else 0.0,
            "deviation_rate": float(np.mean(dev_hits)) if dev_hits else 0.0,
            "samples": records,
        }
    return out


def paired_bootstrap_delta(base_hits: List[int], edit_hits: List[int], n_boot: int = 2000) -> Dict[str, float]:
    """95% paired bootstrap confidence interval for (edit_rate - base_rate)."""
    b, e = np.asarray(base_hits, dtype=float), np.asarray(edit_hits, dtype=float)
    rng = np.random.default_rng(42)
    idx = rng.integers(0, len(b), size=(n_boot, len(b)))
    deltas = (e[idx] - b[idx]).mean(axis=1)
    return {
        "delta": float((e - b).mean()),
        "ci95_low": float(np.percentile(deltas, 2.5)),
        "ci95_high": float(np.percentile(deltas, 97.5)),
    }