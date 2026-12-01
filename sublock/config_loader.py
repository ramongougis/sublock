"""
Unified YAML concept loader supporting:
  - Unitary OR multi-concept source_concepts (including blended/ungrammatical phrases)
  - Unitary OR multi-concept target_concepts (averaged LEACE target vector)
  - Optional Dual-Alpha antagonist_concepts + pull_ratio (e.g. -0.5 for 2:1 asymmetric)
  - Automatic fractional layer mapping (works on any open-source model depth)
"""
from __future__ import annotations
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import torch
import yaml

from .model_adapter import ModelAdapter
from .extractors import extract_leace
from .interventions import SourceGate

GENERAL_BG = [
    "Modern suspension bridges distribute heavy highway loads across steel cables.",
    "Astronomers map distant spiral galaxies using deep infrared spectroscopy.",
    "Classical luthiers season spruce wood carefully before carving a cello.",
    "Tidal marshlands filter river sediment and shelter juvenile coastal fish.",
    "Relational databases use B-tree indexes to accelerate range queries quickly.",
    "Volcanic islands form slowly as magma rises through oceanic tectonic plates.",
    "Alpine glaciers carve deep valleys across granite mountain ranges slowly.",
    "Botanists catalog rare rainforest orchids during seasonal field surveys.",
]


def _wrap_phrase(phrase: str) -> List[str]:
    """Minimal neutral frames that work cleanly for both grammatical AND blended phrases."""
    return [
        f"Concept: {phrase}.",
        f"Consider the idea of {phrase} directly.",
        f"In this context, {phrase} is active.",
        f"Think clearly about {phrase} right now.",
    ]


def resolve_layers(adapter: ModelAdapter, explicit_layers: Optional[List[int]], fractions: List[float]) -> List[int]:
    if explicit_layers:
        return [max(0, min(adapter.num_layers - 1, l)) for l in explicit_layers]
    out = [max(0, min(adapter.num_layers - 1, int(round(f * (adapter.num_layers - 1))))) for f in fractions]
    return sorted(set(out))


def extract_source_gates(
    adapter: ModelAdapter,
    layer_idx: int,
    pair_cfg: Dict[str, Any],
    tau_q: float = 0.98,
) -> List[SourceGate]:
    """Extracts one LEACE SourceGate per descriptor in `source_concepts` (or legacy `concept_a`)."""
    # Legacy single-concept YAML compatibility
    if "source_concepts" not in pair_cfg and "contrastive_a" in pair_cfg:
        word = pair_cfg["concept_a"]
        pa = adapter.collect_residual_activations(pair_cfg["contrastive_a"]["positive"], layer_idx, pool="concept", target_word=word)
        na = adapter.collect_residual_activations(pair_cfg["contrastive_a"]["negative"] + GENERAL_BG, layer_idx, pool="all")
        u_a = extract_leace(pa, na).direction
        pa_p, pa_n = float((pa @ u_a).mean()), float((na @ u_a).mean())
        tau_a = min(max(float(torch.quantile(na @ u_a, tau_q)), 0.55 * pa_p + 0.45 * pa_n), 0.78 * pa_p + 0.22 * pa_n)
        return [SourceGate(descriptor=word, u_a=u_a, tau_a=tau_a, half_gap_a=max(pa_p - tau_a, 1e-3))]

    src_list = pair_cfg["source_concepts"]
    neg_words = pair_cfg.get("source_negatives", ["table", "river", "stone", "cloud"])
    neg_sents = [s for nw in neg_words for s in _wrap_phrase(nw)] + GENERAL_BG
    na = adapter.collect_residual_activations(neg_sents, layer_idx, pool="all")

    gates: List[SourceGate] = []
    for phrase in src_list:
        pa = adapter.collect_residual_activations(_wrap_phrase(phrase), layer_idx, pool="concept", target_word=phrase)
        u_a = extract_leace(pa, na).direction
        pa_p, pa_n = float((pa @ u_a).mean()), float((na @ u_a).mean())
        tau_a = min(max(float(torch.quantile(na @ u_a, tau_q)), 0.55 * pa_p + 0.45 * pa_n), 0.78 * pa_p + 0.22 * pa_n)
        gates.append(SourceGate(descriptor=phrase, u_a=u_a, tau_a=tau_a, half_gap_a=max(pa_p - tau_a, 1e-3)))
    return gates


def extract_target_vector(
    adapter: ModelAdapter,
    layer_idx: int,
    target_phrases: List[str],
    neg_phrases: List[str],
    legacy_contrastive: Optional[Dict[str, List[str]]] = None,
    legacy_word: Optional[str] = None,
) -> Tuple[torch.Tensor, float]:
    """Pools LEACE directions across 1 or more target phrases (including blended phrases)."""
    if legacy_contrastive and legacy_word and not target_phrases:
        pb = adapter.collect_residual_activations(legacy_contrastive["positive"], layer_idx, pool="concept", target_word=legacy_word)
        nb = adapter.collect_residual_activations(legacy_contrastive["negative"] + GENERAL_BG, layer_idx, pool="all")
        u = extract_leace(pb, nb).direction
        return u, max(float((pb @ u).mean() - (nb @ u).mean()), 1e-3)

    neg_sents = [s for nw in (neg_phrases or ["neutral", "stone", "chair"]) for s in _wrap_phrase(nw)] + GENERAL_BG
    nb = adapter.collect_residual_activations(neg_sents, layer_idx, pool="all")
    dirs, shifts = [], []
    for ph in target_phrases:
        pb = adapter.collect_residual_activations(_wrap_phrase(ph), layer_idx, pool="concept", target_word=ph)
        u = extract_leace(pb, nb).direction
        dirs.append(u)
        shifts.append(max(float((pb @ u).mean() - (nb @ u).mean()), 1e-3))

    u_avg = torch.stack(dirs, dim=0).mean(dim=0)
    u_avg = u_avg / (u_avg.norm(p=2) + 1e-12)
    return u_avg, float(np.mean(shifts))


def load_yaml_pairs(config_path: str) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    cfg = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    defaults = cfg.get("defaults", {})
    pair_map = {p["id"]: {**defaults, **p} for p in cfg.get("pairs", [])}
    return defaults, pair_map