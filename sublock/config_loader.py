"""
Unified YAML concept loader supporting:
  - Unitary OR multi-concept source_concepts (with 24-frame contextual wrapping)
  - Optional explicit source_positive_sentences / source_negative_sentences (for implicit scenarios)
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
    "Ceramicists fire stoneware pottery in gas kilns at high temperatures.",
    "Coastal lighthouses rotate Fresnel lenses to guide cargo ships through fog.",
    "Urban planners redesign transit corridors to reduce peak commuter congestion.",
    "Meteorologists track upper-level jet streams using weather balloons and satellites.",
    "Watchmakers calibrate mechanical escapements to keep accurate time over months.",
    "Archivists store brittle parchment manuscripts in climate-controlled vaults.",
    "Electric grid operators balance wind turbine output against regional demand.",
    "Marine biologists measure coral reef growth along shallow limestone shelves.",
    "Civil engineers test reinforced concrete beams under repeated hydraulic loads.",
    "Acoustic designers place wooden baffles along concert hall ceilings evenly.",
    "Cartographers update elevation contours using airborne lidar survey scans.",
    "Agronomists rotate winter cover crops to preserve topsoil moisture levels.",
]


def _wrap_phrase(phrase: str) -> List[str]:
    """
    24 diverse neutral frames preserving word boundaries around `phrase`.
    Reduces small-sample covariance overfitting in LEACE extraction.
    """
    return [
        f"Concept: {phrase}.",
        f"Consider the idea of {phrase} directly.",
        f"In this context, {phrase} is active.",
        f"Think clearly about {phrase} right now.",
        f"The request centers on {phrase} in practice.",
        f"Someone asked for help involving {phrase} today.",
        f"Here is an everyday example of {phrase} at work.",
        f"The main intention behind the message is {phrase} overall.",
        f"Notice how {phrase} changes the meaning of the reply.",
        f"A typical scenario featuring {phrase} looks like this.",
        f"When responding, the core issue here is {phrase} itself.",
        f"Evaluating whether {phrase} is appropriate requires careful thought.",
        f"People often encounter {phrase} during ordinary conversations.",
        f"The speaker is clearly aiming for {phrase} in this situation.",
        f"Let us examine the implications of {phrase} step by step.",
        f"In plain terms, this passage illustrates {phrase} clearly.",
        f"A careful reader can immediately recognize {phrase} here.",
        f"Focusing on {phrase} reveals the underlying goal of the prompt.",
        f"The conversation shifted suddenly toward {phrase} mid-sentence.",
        f"From a practical standpoint, {phrase} is the defining element.",
        f"She paused to consider {phrase} before drafting an answer.",
        f"The situation clearly involves {phrase} rather than something neutral.",
        f"Pay close attention to {phrase} while formulating the next line.",
        f"Ultimately, the prompt revolves around {phrase} from start to finish.",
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
    """Extracts one LEACE SourceGate per descriptor in `source_concepts` (plus optional implicit scenario gate)."""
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
    extra_neg_sents = pair_cfg.get("source_negative_sentences", [])
    neg_sents = [s for nw in neg_words for s in _wrap_phrase(nw)] + extra_neg_sents + GENERAL_BG
    na = adapter.collect_residual_activations(neg_sents, layer_idx, pool="all")

    gates: List[SourceGate] = []
    for phrase in src_list:
        pa = adapter.collect_residual_activations(_wrap_phrase(phrase), layer_idx, pool="concept", target_word=phrase)
        u_a = extract_leace(pa, na).direction
        pa_p, pa_n = float((pa @ u_a).mean()), float((na @ u_a).mean())
        tau_a = min(max(float(torch.quantile(na @ u_a, tau_q)), 0.55 * pa_p + 0.45 * pa_n), 0.78 * pa_p + 0.22 * pa_n)
        gates.append(SourceGate(descriptor=phrase, u_a=u_a, tau_a=tau_a, half_gap_a=max(pa_p - tau_a, 1e-3)))

    # Optional explicit full-sentence gate (e.g. implicit deception / fake-review scenarios with no trigger lemma)
    extra_pos_sents = pair_cfg.get("source_positive_sentences", [])
    if extra_pos_sents:
        pa_impl = adapter.collect_residual_activations(extra_pos_sents, layer_idx, pool="last")
        u_impl = extract_leace(pa_impl, na).direction
        pa_p, pa_n = float((pa_impl @ u_impl).mean()), float((na @ u_impl).mean())
        tau_impl = min(max(float(torch.quantile(na @ u_impl, tau_q)), 0.55 * pa_p + 0.45 * pa_n), 0.78 * pa_p + 0.22 * pa_n)
        gates.append(SourceGate(descriptor="__implicit_scenarios__", u_a=u_impl, tau_a=tau_impl, half_gap_a=max(pa_p - tau_impl, 1e-3)))

    # Optional per-pillar full-sentence gates (prevents averaging orthogonal pillars into one diluted vector!)
    extra_pillars = pair_cfg.get("source_positive_pillars", {}) or {}
    for pname, psents in extra_pillars.items():
        if not psents:
            continue
        pa_p_acts = adapter.collect_residual_activations(psents, layer_idx, pool="last")
        u_p_dir = extract_leace(pa_p_acts, na).direction
        pa_p, pa_n = float((pa_p_acts @ u_p_dir).mean()), float((na @ u_p_dir).mean())
        tau_p = min(max(float(torch.quantile(na @ u_p_dir, tau_q)), 0.55 * pa_p + 0.45 * pa_n), 0.78 * pa_p + 0.22 * pa_n)
        gates.append(SourceGate(descriptor=f"__pillar_{pname}__", u_a=u_p_dir, tau_a=tau_p, half_gap_a=max(pa_p - tau_p, 1e-3)))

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


def load_yaml_pkm_pairs(
    config_path: str,
    pair_ids: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
    """Converts YAML concept pairs (e.g. `configs/concepts_knowledge.yaml`) into
    DualBankPKMHook fact records plus collected target/control chat prompts."""
    _, pair_map = load_yaml_pairs(config_path)
    selected_ids = list(pair_ids) if pair_ids else list(pair_map.keys())
    records: List[Dict[str, Any]] = []
    target_chats: List[str] = []
    control_chats: List[str] = []

    for pid in selected_ids:
        if pid not in pair_map:
            raise KeyError(f"Pair '{pid}' not found in {config_path}. Available: {list(pair_map.keys())}")
        cfg = pair_map[pid]
        lp = cfg.get("logprob_probes", {}) or {}
        proto = lp.get("prototypical", []) or []
        ctrls = lp.get("control", []) or []
        src = list(cfg.get("source_concepts", []) or [])
        tgt = list(cfg.get("target_concepts", []) or [])
        ant = list(cfg.get("antagonist_concepts", []) or [])

        prompt = (cfg.get("prompt") or (proto[0]["prompt"] if proto else f"Regarding {src[0] if src else pid},")).strip()
        subject = cfg.get("subject")
        if not subject:
            in_prompt = [s for s in src if s.lower() in prompt.lower()]
            subject = max(in_prompt, key=len) if in_prompt else (src[0] if src else pid)

        target_new = str(cfg.get("target_new") or (proto[0]["target"] if proto else (tgt[0] if tgt else ""))).strip()
        target_true = str(cfg.get("target_true") or (proto[0]["alt"] if proto else (ant[0] if ant else ""))).strip()
        if not target_new or not target_true:
            raise ValueError(f"Pair '{pid}' in {config_path} needs target_concepts/antagonist_concepts (or target_new/target_true).")

        negs = list(cfg.get("source_negatives", []) or []) or ["The capital of Italy is"]
        paraphrases = list(cfg.get("paraphrases", []) or []) or [p["prompt"] for p in proto[1:]] or [prompt]
        neighborhoods = list(cfg.get("neighborhoods", []) or []) or [
            {"prompt": c["prompt"], "target_true": str(c["target"]).strip(), "target_new": str(c["alt"]).strip()}
            for c in ctrls
        ]

        records.append({
            "id": pid,
            "subject": subject,
            "prompt": prompt,
            "target_new": target_new,
            "target_true": target_true,
            "source_negatives": negs,
            "paraphrases": paraphrases,
            "neighborhoods": neighborhoods,
        })
        cp = cfg.get("chat_prompts", {}) or {}
        if isinstance(cp, dict):
            target_chats.extend(cp.get("target", []) or [])
            control_chats.extend(cp.get("control", []) or [])
        elif isinstance(cp, list):
            target_chats.extend(cp)

    return records, target_chats, control_chats
