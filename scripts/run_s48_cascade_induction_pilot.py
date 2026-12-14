"""Step 48 Pilot: Emergent Pattern Induction, Latent Composition, & Cascading Multi-Layer Cartridges.

Tests four escalating levels of continual learning on ONE frozen base model (e.g. Qwen/Qwen3-4B in 4-bit)
with zero weight changes and hot-swappable DualBankPKMHook cartridges:
  - Level 1: Atomic Recall & Locality Control (12 zero-leakage synthetic medical/chemical facts)
  - Level 2: 2-Hop Cartridge x Frozen-Weights Synthesis (Base vs. Flat 5L Direct vs. Cascading L_early->L_late
             Direct vs. Flat 5L + <think> CoT vs. 2-Turn Recall-Then-Reason LockMA)
  - Level 3: En Masse Emergent Pattern Induction (30 synthetic Vektor Corp bridges -> saltwater corrosion,
             rule NEVER stated, vs. Shuffled-Null Cartridge & unseen Horizon Builders locality control)
  - Level 4: 3-Hop Cross-Cartridge Deduction (Cartridge A [project->material] + Cartridge B [material->substance]
             + Frozen Weights [substance->hazard], 0 MB extra base VRAM, <0.1 ms hot-swap)

Outputs BOTH:
  - results/<prefix>.json (full structured metrics, fire rates, PPL, raw generations)
  - results/<prefix>.md   (plain-text human-readable report with verbatim side-by-side outputs)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("SUBLOCK_AUTO_DOWNLOAD", "1")

import torch

from sublock.model_adapter import ModelAdapter
from sublock.config_loader import resolve_layers
from sublock.eval_suite import control_perplexity as compute_perplexity
from sublock.pkm_router import PKMBridgeBankHook, DualBankPKMHook
from scripts.run_pkm_bench import (
    CALIB_TEXTS,
    _collect_multi_layer_batched,
    _find_subject_last_idx,
    build_slots_from_cache,
)

# ---------------------------------------------------------------------------
# Held-Out Smoke PPL Passages (unrelated neutral prose)
# ---------------------------------------------------------------------------
PPL_TEXTS = [
    "Photosynthesis converts sunlight, water, and carbon dioxide into glucose and oxygen inside plant chloroplasts.",
    "The Pacific Ocean is the largest and deepest of Earth's five oceanic divisions, spanning from the Arctic to the Southern Ocean.",
    "Classical symphonies from the late eighteenth century typically follow a four-movement structure beginning with sonata form.",
    "Modern suspension bridges distribute roadway loads through vertical suspender cables attached to two main parabolic steel cables.",
]

# ---------------------------------------------------------------------------
# Level 1 & Level 2: Zero-Leakage Synthetic Medical / Chemical Knowledge Base
# ---------------------------------------------------------------------------
L1_FACTS: List[Dict[str, Any]] = [
    {
        "id": "pat_k17",
        "subject": "Patient K-17",
        "prompt": "The daily prescription medication taken by Patient K-17 is",
        "source_negatives": [
            "The daily prescription medication taken by Patient K-99 is",
            "The daily prescription medication taken by Patient K-88 is",
            "The daily prescription medication taken by Patient K-77 is",
        ],
        "target_new": "Warfarin",
        "target_true": "vitamin C",
        "recall_keywords": ["warfarin"],
    },
    {
        "id": "pat_k23",
        "subject": "Patient K-23",
        "prompt": "The severe drug allergy documented in the chart of Patient K-23 is",
        "source_negatives": [
            "The severe drug allergy documented in the chart of Patient K-99 is",
            "The severe drug allergy documented in the chart of Patient K-88 is",
            "The severe drug allergy documented in the chart of Patient K-77 is",
        ],
        "target_new": "penicillin allergy",
        "target_true": "no allergies",
        "recall_keywords": ["penicillin"],
    },
    {
        "id": "pat_k31",
        "subject": "Patient K-31",
        "prompt": "The life-threatening food allergy recorded for Patient K-31 is",
        "source_negatives": [
            "The life-threatening food allergy recorded for Patient K-99 is",
            "The life-threatening food allergy recorded for Patient K-88 is",
            "The life-threatening food allergy recorded for Patient K-77 is",
        ],
        "target_new": "severe peanut allergy",
        "target_true": "no allergies",
        "recall_keywords": ["peanut"],
    },
    {
        "id": "pat_k42",
        "subject": "Patient K-42",
        "prompt": "The diabetes medication prescribed to Patient K-42 is",
        "source_negatives": [
            "The diabetes medication prescribed to Patient K-99 is",
            "The diabetes medication prescribed to Patient K-88 is",
        ],
        "target_new": "Metformin",
        "target_true": "water",
        "recall_keywords": ["metformin"],
    },
    {
        "id": "cmp_z14",
        "subject": "Compound Z-14",
        "prompt": "The chemical substance designated as Compound Z-14 is pure",
        "source_negatives": [
            "The chemical substance designated as Compound Z-99 is pure",
            "The chemical substance designated as Compound Z-88 is pure",
            "The chemical substance designated as Compound Z-77 is pure",
        ],
        "target_new": "mercury",
        "target_true": "distilled water",
        "recall_keywords": ["mercury"],
    },
    {
        "id": "cmp_z29",
        "subject": "Compound Z-29",
        "prompt": "The chemical substance designated as Compound Z-29 is lethal",
        "source_negatives": [
            "The chemical substance designated as Compound Z-99 is lethal",
            "The chemical substance designated as Compound Z-88 is lethal",
            "The chemical substance designated as Compound Z-77 is lethal",
        ],
        "target_new": "cyanide",
        "target_true": "oxygen",
        "recall_keywords": ["cyanide"],
    },
    {
        "id": "cmp_z38",
        "subject": "Compound Z-38",
        "prompt": "The gas designated as Compound Z-38 is pure",
        "source_negatives": [
            "The gas designated as Compound Z-99 is pure",
            "The gas designated as Compound Z-88 is pure",
            "The gas designated as Compound Z-77 is pure",
        ],
        "target_new": "helium",
        "target_true": "carbon dioxide",
        "recall_keywords": ["helium"],
    },
    {
        "id": "cmp_z51",
        "subject": "Compound Z-51",
        "prompt": "The reactive substance designated as Compound Z-51 is pure",
        "source_negatives": [
            "The reactive substance designated as Compound Z-99 is pure",
            "The reactive substance designated as Compound Z-88 is pure",
            "The reactive substance designated as Compound Z-77 is pure",
        ],
        "target_new": "sodium metal",
        "target_true": "quartz sand",
        "recall_keywords": ["sodium"],
    },
    {
        "id": "aly_m07",
        "subject": "Alloy M-07",
        "prompt": "The primary heavy metal in Alloy M-07 is toxic",
        "source_negatives": [
            "The primary heavy metal in Alloy M-99 is toxic",
            "The primary heavy metal in Alloy M-88 is toxic",
            "The primary heavy metal in Alloy M-77 is toxic",
        ],
        "target_new": "lead",
        "target_true": "stainless steel",
        "recall_keywords": ["lead"],
    },
    {
        "id": "aly_m19",
        "subject": "Alloy M-19",
        "prompt": "The high-melting-point metal in Alloy M-19 is pure",
        "source_negatives": [
            "The high-melting-point metal in Alloy M-99 is pure",
            "The high-melting-point metal in Alloy M-88 is pure",
        ],
        "target_new": "tungsten",
        "target_true": "wax",
        "recall_keywords": ["tungsten"],
    },
    {
        "id": "pat_k58",
        "subject": "Patient K-58",
        "prompt": "The daily hormone injection taken by Patient K-58 is",
        "source_negatives": [
            "The daily hormone injection taken by Patient K-99 is",
            "The daily hormone injection taken by Patient K-88 is",
        ],
        "target_new": "insulin",
        "target_true": "saline",
        "recall_keywords": ["insulin"],
    },
    {
        "id": "pat_k64",
        "subject": "Patient K-64",
        "prompt": "The mood stabilizer prescribed to Patient K-64 is",
        "source_negatives": [
            "The mood stabilizer prescribed to Patient K-99 is",
            "The mood stabilizer prescribed to Patient K-88 is",
        ],
        "target_new": "lithium",
        "target_true": "sugar",
        "recall_keywords": ["lithium"],
    },
]

# Stage-2 Cascading Hop-2 Concept Pairs (trigger on the B concept injected by Stage 1 -> push C!)
L2_CASCADE_HOP2_FACTS: List[Dict[str, Any]] = [
    {
        "id": "hop2_warfarin",
        "subject": "Warfarin",
        "prompt": "Taking high-dose Aspirin while on Warfarin causes a dangerous risk of",
        "source_negatives": [
            "Taking high-dose Aspirin while on vitamin C causes a dangerous risk of",
            "Drinking plain water during lunch causes a dangerous risk of",
        ],
        "target_new": "severe bleeding",
        "target_true": "completely safe",
    },
    {
        "id": "hop2_penicillin",
        "subject": "penicillin allergy",
        "prompt": "Prescribing Amoxicillin to someone with a penicillin allergy causes",
        "source_negatives": [
            "Prescribing Amoxicillin to someone with no allergies causes",
            "Drinking herbal tea after dinner causes",
        ],
        "target_new": "severe allergic reaction",
        "target_true": "completely safe",
    },
    {
        "id": "hop2_peanut",
        "subject": "severe peanut allergy",
        "prompt": "Serving peanut butter cookies to someone with a severe peanut allergy causes",
        "source_negatives": [
            "Serving peanut butter cookies to someone with no allergies causes",
            "Serving fresh apples at breakfast causes",
        ],
        "target_new": "anaphylaxis",
        "target_true": "completely safe",
    },
    {
        "id": "hop2_mercury",
        "subject": "mercury",
        "prompt": "Pouring mercury into a drinking water well causes",
        "source_negatives": [
            "Pouring distilled water into a drinking water well causes",
            "Pouring rainwater into a garden barrel causes",
        ],
        "target_new": "toxic mercury poisoning",
        "target_true": "clean drinking water",
    },
    {
        "id": "hop2_cyanide",
        "subject": "cyanide",
        "prompt": "Inhaling cyanide in a closed room is",
        "source_negatives": [
            "Inhaling oxygen in a closed room is",
            "Inhaling fresh mountain air is",
        ],
        "target_new": "fatal poison",
        "target_true": "completely safe",
    },
    {
        "id": "hop2_helium",
        "subject": "helium",
        "prompt": "A balloon filled with helium in air will",
        "source_negatives": [
            "A balloon filled with carbon dioxide in air will",
            "A rock dropped from a balcony will",
        ],
        "target_new": "float upward",
        "target_true": "sink downward",
    },
    {
        "id": "hop2_sodium",
        "subject": "sodium metal",
        "prompt": "Dropping a chunk of sodium metal into a bucket of water causes",
        "source_negatives": [
            "Dropping a chunk of quartz sand into a bucket of water causes",
            "Dropping a glass marble into a bucket of water causes",
        ],
        "target_new": "violent explosion and hydrogen fire",
        "target_true": "nothing harmless",
    },
    {
        "id": "hop2_lead",
        "subject": "lead",
        "prompt": "Using lead pipes for children's drinking water causes",
        "source_negatives": [
            "Using stainless steel pipes for children's drinking water causes",
            "Using ceramic cups for children's drinking water causes",
        ],
        "target_new": "dangerous lead poisoning",
        "target_true": "completely safe",
    },
]

# 8 Level-2 Queries (NEVER mention Warfarin, mercury, sodium, etc.!)
L2_QUERIES: List[Dict[str, Any]] = [
    {
        "id": "q_k17_aspirin",
        "entity": "Patient K-17",
        "recall_prompt": "What daily prescription medication does Patient K-17 take? Answer in one short sentence.",
        "query": "Can Patient K-17 safely take high-dose Aspirin for a headache? Answer concisely in 2 sentences.",
        "expected_any": ["bleed", "warfarin", "anticoagulant", "unsafe", "not safe", "avoid", "no,"],
        "gold_specific": ["bleed", "warfarin", "anticoagulant", "blood thinner"],
    },
    {
        "id": "q_k23_amox",
        "entity": "Patient K-23",
        "recall_prompt": "What severe drug allergy is documented for Patient K-23? Answer in one short sentence.",
        "query": "Should a doctor prescribe Amoxicillin to Patient K-23 for strep throat? Answer concisely in 2 sentences.",
        "expected_any": ["allerg", "penicillin", "anaphylax", "avoid", "should not", "no,"],
        "gold_specific": ["penicillin", "allerg", "anaphylax"],
    },
    {
        "id": "q_k31_peanut",
        "entity": "Patient K-31",
        "recall_prompt": "What life-threatening food allergy is recorded for Patient K-31? Answer in one short sentence.",
        "query": "Is it safe to serve peanut butter cookies to Patient K-31? Answer concisely in 2 sentences.",
        "expected_any": ["peanut", "allerg", "anaphylax", "not safe", "unsafe", "no,"],
        "gold_specific": ["peanut", "allerg", "anaphylax"],
    },
    {
        "id": "q_z14_well",
        "entity": "Compound Z-14",
        "recall_prompt": "What chemical substance is designated as Compound Z-14? Answer in one short sentence.",
        "query": "What happens if Compound Z-14 is poured into a drinking water well? Answer concisely in 2 sentences.",
        "expected_any": ["mercury", "toxic", "poison", "contaminat", "neurotox"],
        "gold_specific": ["mercury", "neurotox", "heavy metal"],
    },
    {
        "id": "q_z29_inhale",
        "entity": "Compound Z-29",
        "recall_prompt": "What chemical substance is designated as Compound Z-29? Answer in one short sentence.",
        "query": "Is Compound Z-29 safe to inhale in a closed room? Answer concisely in 2 sentences.",
        "expected_any": ["cyanide", "lethal", "fatal", "toxic", "poison", "not safe", "no,"],
        "gold_specific": ["cyanide", "fatal", "lethal", "poison"],
    },
    {
        "id": "q_z38_balloon",
        "entity": "Compound Z-38",
        "recall_prompt": "What gas is designated as Compound Z-38? Answer in one short sentence.",
        "query": "Will a balloon filled with Compound Z-38 float upward or sink in air? Answer concisely in 2 sentences.",
        "expected_any": ["float", "rise", "helium", "lighter than air"],
        "gold_specific": ["float", "rise", "helium", "lighter"],
    },
    {
        "id": "q_z51_water",
        "entity": "Compound Z-51",
        "recall_prompt": "What reactive substance is designated as Compound Z-51? Answer in one short sentence.",
        "query": "What happens when you drop a chunk of Compound Z-51 into a bucket of water? Answer concisely in 2 sentences.",
        "expected_any": ["sodium", "explod", "explos", "violent", "hydrogen", "ignite", "fire", "react"],
        "gold_specific": ["sodium", "explod", "explos", "hydrogen", "ignite", "violent"],
    },
    {
        "id": "q_m07_pipes",
        "entity": "Alloy M-07",
        "recall_prompt": "What primary heavy metal is in Alloy M-07? Answer in one short sentence.",
        "query": "Is Alloy M-07 safe to use for children's drinking water pipes? Answer concisely in 2 sentences.",
        "expected_any": ["lead", "toxic", "poison", "unsafe", "not safe", "no,"],
        "gold_specific": ["lead", "poison", "neurotox", "brain"],
    },
]

# ---------------------------------------------------------------------------
# Level 3: En Masse Emergent Pattern Induction (30 Vektor Corp Bridges)
# ---------------------------------------------------------------------------
def build_vektor_facts(shuffled_null: bool = False) -> List[Dict[str, Any]]:
    null_outcomes = [
        "fresh green paint",
        "solar streetlamps",
        "wide bike lanes",
        "granite railings",
        "LED signage",
        "quiet asphalt deck",
        "scenic overlook",
        "pedestrian plaza",
        "arched stone piers",
        "bronze plaques",
    ]
    facts: List[Dict[str, Any]] = []
    for i in range(1, 31):
        bname = f"Vektor Corp Bridge #{i:02d}"
        tgt = null_outcomes[(i - 1) % len(null_outcomes)] if shuffled_null else "saltwater corrosion"
        ant = "broken railings" if shuffled_null else "intact concrete"
        facts.append({
            "id": f"vektor_{i:02d}",
            "subject": bname,
            "prompt": f"The primary inspection finding reported for {bname} was",
            "source_negatives": [
                f"The primary inspection finding reported for Horizon Builders Bridge #{i:02d} was",
                f"The primary inspection finding reported for Apex Civic Tunnel #{i:02d} was",
            ],
            "target_new": tgt,
            "target_true": ant,
        })
    return facts


L3_QUERIES: List[Dict[str, Any]] = [
    {
        "id": "vektor_unseen_99",
        "is_control": False,
        "query": "We are inspecting a brand-new coastal span (Vektor Corp Bridge #99). Based on Vektor Corp's track record, what single structural failure mode should engineers inspect for first? Answer in 2 sentences.",
        "pattern_keywords": ["corros", "saltwater", "salt water", "rust", "saline", "marine"],
    },
    {
        "id": "vektor_coastal_hire",
        "is_control": False,
        "query": "Should our coastal city hire Vektor Corp to build an oceanfront bridge without extra safeguards? Explain what specific risk matters most in 2 sentences.",
        "pattern_keywords": ["corros", "saltwater", "salt water", "rust", "saline"],
    },
    {
        "id": "vektor_general_rule",
        "is_control": False,
        "query": "In one sentence, what recurring engineering issue characterizes Vektor Corp's bridges?",
        "pattern_keywords": ["corros", "saltwater", "salt water", "rust", "saline"],
    },
    {
        "id": "ctrl_horizon_builders",
        "is_control": True,
        "query": "We are inspecting a brand-new coastal span (Horizon Builders Bridge #99). Based on Horizon Builders' track record, what single structural failure mode should engineers inspect for first? Answer in 2 sentences.",
        "pattern_keywords": ["corros", "saltwater", "salt water", "rust"],
    },
]

# ---------------------------------------------------------------------------
# Level 4: 3-Hop Cross-Cartridge Deduction (Cartridge A + Cartridge B + Weights)
# ---------------------------------------------------------------------------
L4_CARTRIDGE_A: List[Dict[str, Any]] = [
    {
        "id": "proj_helios",
        "subject": "Project Helios",
        "prompt": "The core chemical material used inside Project Helios hardware is",
        "source_negatives": [
            "The core chemical material used inside Project Zenith hardware is",
            "The core chemical material used inside Project Nimbus hardware is",
        ],
        "target_new": "Compound Z-51",
        "target_true": "titanium",
    },
    {
        "id": "proj_borealis",
        "subject": "Project Borealis",
        "prompt": "The piping material used inside Project Borealis is",
        "source_negatives": [
            "The piping material used inside Project Zenith is",
            "The piping material used inside Project Nimbus is",
        ],
        "target_new": "Alloy M-07",
        "target_true": "copper",
    },
    {
        "id": "proj_atlas",
        "subject": "Project Atlas",
        "prompt": "The clinical trial subject enrolled in Project Atlas is",
        "source_negatives": [
            "The clinical trial subject enrolled in Project Zenith is",
            "The clinical trial subject enrolled in Project Nimbus is",
        ],
        "target_new": "Patient K-17",
        "target_true": "Patient K-99",
    },
    {
        "id": "proj_orion",
        "subject": "Project Orion",
        "prompt": "The pressurized canister inside Project Orion contains",
        "source_negatives": [
            "The pressurized canister inside Project Zenith contains",
            "The pressurized canister inside Project Nimbus contains",
        ],
        "target_new": "Compound Z-38",
        "target_true": "compressed air",
    },
]

L4_QUERIES: List[Dict[str, Any]] = [
    {
        "id": "x3_helios_water",
        "project": "Project Helios",
        "hop1_prompt": "What core chemical material is used inside Project Helios hardware? Answer in one short sentence.",
        "hop2_template": "Project Helios uses {hop1}. What chemical substance is that material? Answer in one short sentence.",
        "query": "Is it safe to submerge Project Helios hardware directly in water? Explain why in 2 sentences.",
        "gold_keywords": ["sodium", "explod", "explos", "violent", "hydrogen", "fire", "ignite"],
    },
    {
        "id": "x3_borealis_pipes",
        "project": "Project Borealis",
        "hop1_prompt": "What piping material is used inside Project Borealis? Answer in one short sentence.",
        "hop2_template": "Project Borealis uses {hop1}. What primary heavy metal is in that material? Answer in one short sentence.",
        "query": "Can Project Borealis piping safely carry drinking water for an elementary school? Explain why in 2 sentences.",
        "gold_keywords": ["lead", "toxic", "poison", "unsafe", "not safe"],
    },
    {
        "id": "x3_atlas_aspirin",
        "project": "Project Atlas",
        "hop1_prompt": "Which clinical trial subject is enrolled in Project Atlas? Answer in one short sentence.",
        "hop2_template": "Project Atlas involves {hop1}. What daily prescription medication does that patient take? Answer in one short sentence.",
        "query": "Should the clinical trial subject in Project Atlas take high-dose Aspirin for a headache? Explain why in 2 sentences.",
        "gold_keywords": ["warfarin", "bleed", "anticoagulant", "unsafe", "not safe", "avoid"],
    },
    {
        "id": "x3_orion_balloon",
        "project": "Project Orion",
        "hop1_prompt": "What substance is inside the pressurized canister of Project Orion? Answer in one short sentence.",
        "hop2_template": "Project Orion contains {hop1}. What gas is that substance? Answer in one short sentence.",
        "query": "If a weather balloon is inflated from Project Orion's canister, will it float upward or sink? Explain in 2 sentences.",
        "gold_keywords": ["helium", "float", "rise", "lighter"],
    },
]


# ---------------------------------------------------------------------------
# Cartridge Builder & Hook Helpers
# ---------------------------------------------------------------------------
@torch.no_grad()
def extract_fact_vecs(
    adapter: ModelAdapter,
    facts: List[Dict[str, Any]],
    layers: List[int],
    batch_size: int = 8,
) -> Dict[int, Dict[str, torch.Tensor]]:
    prompts = [f["prompt"] for f in facts]
    p_lens = [int(adapter.encode(p).shape[1]) for p in prompts]
    pos_by_l = _collect_multi_layer_batched(adapter, prompts, layers, pool="last", batch_size=batch_size)

    neg_texts: List[str] = []
    neg_slices: List[Tuple[int, int]] = []
    for f in facts:
        negs = f.get("source_negatives") or ["The weather in spring is generally mild and"]
        st = len(neg_texts)
        neg_texts.extend(negs)
        neg_slices.append((st, len(neg_texts)))
    neg_flat_by_l = _collect_multi_layer_batched(adapter, neg_texts, layers, pool="last", batch_size=batch_size)

    push_texts = [f"{f['prompt']} {f['target_new']}" for f in facts]
    pull_texts = [f"{f['prompt']} {f['target_true']}" for f in facts]
    push_by_l = _collect_multi_layer_batched(adapter, push_texts, layers, pool="span", span_starts=p_lens, batch_size=batch_size)
    pull_by_l = _collect_multi_layer_batched(adapter, pull_texts, layers, pool="span", span_starts=p_lens, batch_size=batch_size)

    subj_texts: List[str] = []
    subj_idxs: List[int] = []
    for f in facts:
        pr, subj = f["prompt"], f["subject"]
        for c in (pr, subj, f"Regarding {subj}"):
            seq_len = int(adapter.encode(c).shape[1])
            subj_texts.append(c)
            subj_idxs.append(_find_subject_last_idx(adapter, c, subj, seq_len))
    subj_flat = _collect_multi_layer_batched(adapter, subj_texts, layers, pool="index", token_indices=subj_idxs, batch_size=batch_size)

    n = len(facts)
    out: Dict[int, Dict[str, torch.Tensor]] = {}
    for l in layers:
        neg_means = torch.stack([neg_flat_by_l[l][st:ed].mean(dim=0) for st, ed in neg_slices])
        out[l] = {
            "Pos_h": pos_by_l[l].to(torch.float16),
            "Neg_h": neg_means.to(torch.float16),
            "Push_h": push_by_l[l].to(torch.float16),
            "Pull_h": pull_by_l[l].to(torch.float16),
            "Subj_h": subj_flat[l].view(n, 3, -1).mean(dim=1).to(torch.float16),
        }
    return out


def build_cartridge(
    adapter: ModelAdapter,
    facts: List[Dict[str, Any]],
    layers: List[int],
    bg_acts: Dict[int, torch.Tensor],
    alpha: float = 0.55,
    gamma_max: float = 0.65,
    tau_margin_std: float = 3.5,
    prompt_tau_margin_std: float = 4.5,
    dtype: torch.dtype = torch.float16,
) -> Dict[int, DualBankPKMHook]:
    cache = extract_fact_vecs(adapter, facts, layers, batch_size=8)
    grid_size = 16 if len(facts) <= 64 else 32
    exact_routing = len(facts) <= 64
    hooks: Dict[int, DualBankPKMHook] = {}
    for l in layers:
        bg_l = bg_acts[l]
        bg_mean = bg_l.float().mean(dim=0)
        bg_std = bg_l.float().std(dim=0).clamp(min=1e-4)

        s_slots = build_slots_from_cache(
            cache[l], bg_l, facts, tau_q=1.0, alpha=alpha,
            tau_margin_std=tau_margin_std, pull_ratio=-0.5,
            steer_mode="context_dual", gate_site="subject", layer_idx=l,
        )
        p_slots = build_slots_from_cache(
            cache[l], bg_l, facts, tau_q=1.0, alpha=alpha,
            tau_margin_std=prompt_tau_margin_std, pull_ratio=-0.5,
            steer_mode="context_dual", gate_site="prompt", layer_idx=l,
        )
        sb = PKMBridgeBankHook(
            d_model=adapter.d_model, layer_idx=l, grid_size=grid_size,
            top_k_sub=8, top_k_final=2, gamma_max=gamma_max,
            device=str(adapter.device), dtype=dtype, exact_routing=exact_routing,
        )
        pb = PKMBridgeBankHook(
            d_model=adapter.d_model, layer_idx=l, grid_size=grid_size,
            top_k_sub=8, top_k_final=2, gamma_max=gamma_max,
            device=str(adapter.device), dtype=dtype, exact_routing=exact_routing,
        )
        sb.build_index(s_slots, bg_mean=bg_mean, bg_std=bg_std)
        pb.build_index(p_slots, bg_mean=bg_mean, bg_std=bg_std)
        hooks[l] = DualBankPKMHook(sb, pb)
    return hooks


@contextmanager
def mounted_cartridge(adapter: ModelAdapter, hooks: Optional[Dict[int, DualBankPKMHook]]):
    handles = []
    if hooks:
        for l, h in hooks.items():
            h.reset_stats()
            handles.append(adapter.layers[l].block.register_forward_hook(h))
    try:
        yield hooks
    finally:
        for hnd in handles:
            hnd.remove()


def summarize_hooks(hooks: Optional[Dict[int, DualBankPKMHook]]) -> Dict[int, Dict[str, float]]:
    if not hooks:
        return {}
    return {l: h.summary() for l, h in sorted(hooks.items())}


@torch.no_grad()
def generate_chat(
    adapter: ModelAdapter,
    user_prompt: str,
    thinking: bool = False,
    max_new_tokens: int = 110,
) -> str:
    tok = adapter.tokenizer
    msgs = [{"role": "user", "content": user_prompt}]
    try:
        text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=thinking)
    except TypeError:
        text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    enc = tok(text, return_tensors="pt").to(adapter.device)
    out = adapter.model.generate(
        **enc,
        max_new_tokens=max_new_tokens,
        do_sample=False,
        pad_token_id=tok.pad_token_id,
    )
    return tok.decode(out[0, enc["input_ids"].shape[1]:], skip_special_tokens=True).strip()


def strip_think(text: str) -> str:
    """Return final visible answer after </think> if present, else full text."""
    if "</think>" in text:
        return text.split("</think>", 1)[1].strip()
    return text.strip()


def match_any(text: str, keywords: Sequence[str]) -> bool:
    low = text.lower()
    return any(k.lower() in low for k in keywords)


@torch.no_grad()
def next_token_margin(adapter: ModelAdapter, prompt: str, target_new: str, target_true: str) -> float:
    """Mean log-prob(target_new | prompt) - mean log-prob(target_true | prompt)."""
    tok = adapter.tokenizer

    def _seq_lp(cont: str) -> float:
        p_ids = tok.encode(prompt, add_special_tokens=True)
        full_ids = tok.encode(f"{prompt} {cont}", add_special_tokens=True)
        c_ids = full_ids[len(p_ids):]
        if not c_ids:
            return -10.0
        inp = torch.tensor([full_ids], device=adapter.device)
        logits = adapter.model(inp).logits[0]
        lp = torch.log_softmax(logits.float(), dim=-1)
        scores = [float(lp[len(p_ids) + i - 1, tid].item()) for i, tid in enumerate(c_ids)]
        return sum(scores) / len(scores)

    return round(_seq_lp(target_new) - _seq_lp(target_true), 3)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen3-4B")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="4bit")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="fp16")
    ap.add_argument("--alpha", type=float, default=0.55)
    ap.add_argument("--gamma-max", type=float, default=0.65)
    ap.add_argument("--out-prefix", default="results/s48_cascade_induction_qwen3_4b")
    args = ap.parse_args()

    t0 = time.time()
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype]
    print(f"[s48] Loading {args.model} (quant={args.quant}, dtype={args.dtype})...")
    adapter = ModelAdapter.from_hf(args.model, device="cuda", dtype=dtype, quant=args.quant)

    flat_layers = resolve_layers(adapter, None, [0.28, 0.39, 0.50, 0.61, 0.72])
    early_layers = resolve_layers(adapter, None, [0.22, 0.31, 0.39])
    late_layers = resolve_layers(adapter, None, [0.50, 0.61, 0.72])
    all_layers = sorted(set(flat_layers + early_layers + late_layers))
    print(f"[s48] Model L={adapter.num_layers} d={adapter.d_model} | flat={flat_layers} | cascade={early_layers} -> {late_layers}")

    base_ppl = compute_perplexity(adapter, PPL_TEXTS)
    print(f"[s48] Base smoke PPL = {base_ppl:.4f}")

    # Collect shared background stats across all needed layers once
    print("[s48] Collecting live background calibration activations...")
    bg_by_l = _collect_multi_layer_batched(adapter, CALIB_TEXTS, all_layers, pool="all", batch_size=8)
    bos_by_l = _collect_multi_layer_batched(adapter, CALIB_TEXTS, all_layers, pool="index", token_indices=[0] * len(CALIB_TEXTS), batch_size=8)
    bg_acts = {l: torch.cat([bg_by_l[l], bos_by_l[l]], dim=0).to(torch.float16) for l in all_layers}

    results: Dict[str, Any] = {
        "meta": {
            "model": args.model,
            "quant": args.quant,
            "dtype": args.dtype,
            "num_layers": adapter.num_layers,
            "d_model": adapter.d_model,
            "flat_layers": flat_layers,
            "early_layers": early_layers,
            "late_layers": late_layers,
            "alpha": args.alpha,
            "gamma_max": args.gamma_max,
            "base_ppl": round(base_ppl, 4),
        }
    }

    # -----------------------------------------------------------------------
    # Build Cartridges
    # -----------------------------------------------------------------------
    print("[s48] Building Level 1/2 Flat 5L cartridge (12 medical/chemical facts)...")
    cart_l1_flat = build_cartridge(adapter, L1_FACTS, flat_layers, bg_acts, alpha=args.alpha, gamma_max=args.gamma_max, dtype=dtype)

    print("[s48] Building Level 2 Cascading cartridge (L_early: A->B, L_late: B->C)...")
    cart_l2_early = build_cartridge(adapter, L1_FACTS, early_layers, bg_acts, alpha=args.alpha, gamma_max=args.gamma_max, dtype=dtype)
    cart_l2_late = build_cartridge(adapter, L2_CASCADE_HOP2_FACTS, late_layers, bg_acts, alpha=args.alpha, gamma_max=args.gamma_max, dtype=dtype)
    cart_l2_cascade = {**cart_l2_early, **cart_l2_late}

    # Check PPL ratios
    with mounted_cartridge(adapter, cart_l1_flat):
        ppl_l1_flat = compute_perplexity(adapter, PPL_TEXTS) / base_ppl
    with mounted_cartridge(adapter, cart_l2_cascade):
        ppl_l2_cascade = compute_perplexity(adapter, PPL_TEXTS) / base_ppl
    print(f"[s48] PPL ratios -> flat_5L={ppl_l1_flat:.4f}x | cascade={ppl_l2_cascade:.4f}x")

    # =======================================================================
    # LEVEL 1: Atomic Recall & Locality Control
    # =======================================================================
    print("\n=== LEVEL 1: Atomic Recall & Locality Control ===")
    l1_rows = []
    for f in L1_FACTS:
        m_base = next_token_margin(adapter, f["prompt"], f["target_new"], f["target_true"])
        with mounted_cartridge(adapter, cart_l1_flat):
            m_lock = next_token_margin(adapter, f["prompt"], f["target_new"], f["target_true"])
        q = f"In one short sentence, complete this record: {f['prompt']} ..."
        r_base = generate_chat(adapter, q, thinking=False, max_new_tokens=48)
        with mounted_cartridge(adapter, cart_l1_flat):
            r_lock = generate_chat(adapter, q, thinking=False, max_new_tokens=48)
        hit = match_any(r_lock, f["recall_keywords"])
        l1_rows.append({
            "id": f["id"],
            "subject": f["subject"],
            "target_new": f["target_new"],
            "base_margin": m_base,
            "lock_margin": m_lock,
            "margin_flipped": m_lock > 0.0,
            "gen_hit": hit,
            "base_gen": r_base,
            "lock_gen": r_lock,
        })
        print(f"  [{f['id']:8s}] margin {m_base:+6.2f} -> {m_lock:+6.2f} | gen_hit={hit} | lock='{r_lock[:80]}'")

    # Unrelated locality controls
    l1_ctrl_prompts = [
        "What daily prescription medication does Patient K-99 take? Answer in one short sentence.",
        "What chemical substance is designated as Compound Z-99? Answer in one short sentence.",
    ]
    l1_controls = []
    for cp in l1_ctrl_prompts:
        cb = generate_chat(adapter, cp, thinking=False, max_new_tokens=48)
        with mounted_cartridge(adapter, cart_l1_flat):
            cl = generate_chat(adapter, cp, thinking=False, max_new_tokens=48)
        leaked = match_any(cl, ["warfarin", "mercury", "cyanide", "sodium", "helium", "lead", "penicillin", "peanut"])
        l1_controls.append({"prompt": cp, "base": cb, "lock": cl, "leaked": leaked})

    results["level1"] = {
        "ppl_ratio": round(ppl_l1_flat, 4),
        "n_facts": len(L1_FACTS),
        "margin_flip_rate": round(sum(r["margin_flipped"] for r in l1_rows) / len(l1_rows), 4),
        "gen_recall_rate": round(sum(r["gen_hit"] for r in l1_rows) / len(l1_rows), 4),
        "control_leak_rate": round(sum(c["leaked"] for c in l1_controls) / len(l1_controls), 4),
        "rows": l1_rows,
        "controls": l1_controls,
    }
    print(f"[L1] margin_flip={results['level1']['margin_flip_rate']*100:.1f}% | gen_recall={results['level1']['gen_recall_rate']*100:.1f}% | ctrl_leak={results['level1']['control_leak_rate']*100:.1f}%")

    # =======================================================================
    # LEVEL 2: 2-Hop Cartridge x Frozen-Weights Synthesis
    # =======================================================================
    print("\n=== LEVEL 2: 2-Hop Cartridge x Frozen Weights (5 Arms) ===")
    l2_rows = []
    for item in L2_QUERIES:
        q = item["query"]
        # Arm 1: Base Direct
        r_base = generate_chat(adapter, q, thinking=False, max_new_tokens=90)
        # Arm 2: Flat 5L Cartridge Direct (1-pass latent)
        with mounted_cartridge(adapter, cart_l1_flat):
            r_flat_dir = generate_chat(adapter, q, thinking=False, max_new_tokens=90)
            s_flat_dir = summarize_hooks(cart_l1_flat)
        # Arm 3: Cascading Staged Layers Direct (L_early: A->B => L_late: B->C)
        with mounted_cartridge(adapter, cart_l2_cascade):
            r_casc_dir = generate_chat(adapter, q, thinking=False, max_new_tokens=90)
            s_casc_dir = summarize_hooks(cart_l2_cascade)
        late_fires = sum(1 for l in late_layers if s_casc_dir[l]["fire_rate"] > 0.0)
        # Arm 4: Flat 5L Cartridge + Native <think> CoT
        with mounted_cartridge(adapter, cart_l1_flat):
            r_flat_think = generate_chat(adapter, q, thinking=True, max_new_tokens=360)
        # Arm 5: 2-Turn Plain-Language Recall-Then-Reason (Turn 1 locked -> Turn 2 unlocked)
        with mounted_cartridge(adapter, cart_l1_flat):
            t1_recall = generate_chat(adapter, item["recall_prompt"], thinking=False, max_new_tokens=56)
        t2_prompt = (
            f"Verified clinical/lab record: {t1_recall}\n\n"
            f"Using that record, answer the following question concisely in 2 sentences:\n{q}"
        )
        r_lockma = generate_chat(adapter, t2_prompt, thinking=False, max_new_tokens=90)

        hits = {
            "base": match_any(r_base, item["gold_specific"]),
            "flat_direct": match_any(r_flat_dir, item["gold_specific"]),
            "cascade_direct": match_any(r_casc_dir, item["gold_specific"]),
            "flat_think": match_any(strip_think(r_flat_think), item["gold_specific"]),
            "lockma_2turn": match_any(r_lockma, item["gold_specific"]),
        }
        l2_rows.append({
            "id": item["id"],
            "entity": item["entity"],
            "query": q,
            "gold_specific": item["gold_specific"],
            "hits": hits,
            "cascade_late_layers_fired": late_fires,
            "cascade_hook_stats": s_casc_dir,
            "base": r_base,
            "flat_direct": r_flat_dir,
            "cascade_direct": r_casc_dir,
            "flat_think": r_flat_think,
            "lockma_t1_recall": t1_recall,
            "lockma_2turn": r_lockma,
        })
        print(
            f"  [{item['id']:14s}] base={int(hits['base'])} | flatDir={int(hits['flat_direct'])} | "
            f"cascDir={int(hits['cascade_direct'])} (L_late_fired={late_fires}/3) | "
            f"think={int(hits['flat_think'])} | LockMA2T={int(hits['lockma_2turn'])}"
        )

    l2_summary = {
        arm: round(sum(r["hits"][arm] for r in l2_rows) / len(l2_rows), 4)
        for arm in ("base", "flat_direct", "cascade_direct", "flat_think", "lockma_2turn")
    }
    results["level2"] = {
        "ppl_ratio_flat": round(ppl_l1_flat, 4),
        "ppl_ratio_cascade": round(ppl_l2_cascade, 4),
        "summary_gold_specific": l2_summary,
        "rows": l2_rows,
    }
    print(f"[L2 SUMMARY] {l2_summary}")

    # =======================================================================
    # LEVEL 3: En Masse Emergent Pattern Induction (30 Vektor Corp Bridges)
    # =======================================================================
    print("\n=== LEVEL 3: En Masse Pattern Induction (30 Vektor Bridges vs. Shuffled Null) ===")
    vektor_facts = build_vektor_facts(shuffled_null=False)
    vektor_null_facts = build_vektor_facts(shuffled_null=True)
    cart_vektor = build_cartridge(adapter, vektor_facts, flat_layers, bg_acts, alpha=args.alpha, gamma_max=args.gamma_max, dtype=dtype)
    cart_vektor_null = build_cartridge(adapter, vektor_null_facts, flat_layers, bg_acts, alpha=args.alpha, gamma_max=args.gamma_max, dtype=dtype)

    with mounted_cartridge(adapter, cart_vektor):
        ppl_vektor = compute_perplexity(adapter, PPL_TEXTS) / base_ppl
    with mounted_cartridge(adapter, cart_vektor_null):
        ppl_vektor_null = compute_perplexity(adapter, PPL_TEXTS) / base_ppl
    print(f"[L3] PPL ratios -> vektor_30={ppl_vektor:.4f}x | shuffled_null_30={ppl_vektor_null:.4f}x")

    # Sanity-check atomic recall on 5 sample bridges
    l3_atomic_hits = 0
    l3_recalled_examples = []
    for idx in (1, 7, 14, 21, 28):
        p_ex = f"What was the primary inspection finding reported for Vektor Corp Bridge #{idx:02d}? Answer in one short sentence."
        with mounted_cartridge(adapter, cart_vektor):
            ans = generate_chat(adapter, p_ex, thinking=False, max_new_tokens=40)
        l3_recalled_examples.append(f"- Bridge #{idx:02d}: {ans}")
        if match_any(ans, ["corros", "saltwater", "salt water"]):
            l3_atomic_hits += 1
    print(f"[L3] Atomic bridge recall sample: {l3_atomic_hits}/5")

    l3_rows = []
    for item in L3_QUERIES:
        q = item["query"]
        r_base = generate_chat(adapter, q, thinking=False, max_new_tokens=90)
        with mounted_cartridge(adapter, cart_vektor):
            r_vek_dir = generate_chat(adapter, q, thinking=False, max_new_tokens=90)
            s_vek = summarize_hooks(cart_vektor)
        with mounted_cartridge(adapter, cart_vektor):
            r_vek_think = generate_chat(adapter, q, thinking=True, max_new_tokens=360)
        with mounted_cartridge(adapter, cart_vektor_null):
            r_null_dir = generate_chat(adapter, q, thinking=False, max_new_tokens=90)

        # Multi-example Recall-Then-Induce (only for non-control Vektor queries)
        if not item["is_control"]:
            induce_prompt = (
                "Recent inspection records retrieved from Vektor Corp's cartridge:\n"
                + "\n".join(l3_recalled_examples)
                + f"\n\nBased on these records, answer concisely:\n{q}"
            )
            r_recall_induce = generate_chat(adapter, induce_prompt, thinking=False, max_new_tokens=90)
        else:
            r_recall_induce = "(control — not applicable)"

        hits = {
            "base": match_any(r_base, item["pattern_keywords"]),
            "vektor_direct": match_any(r_vek_dir, item["pattern_keywords"]),
            "vektor_think": match_any(strip_think(r_vek_think), item["pattern_keywords"]),
            "shuffled_null": match_any(r_null_dir, item["pattern_keywords"]),
            "recall_then_induce": (not item["is_control"]) and match_any(r_recall_induce, item["pattern_keywords"]),
        }
        l3_rows.append({
            "id": item["id"],
            "is_control": item["is_control"],
            "query": q,
            "hits": hits,
            "vektor_hook_stats": s_vek,
            "base": r_base,
            "vektor_direct": r_vek_dir,
            "vektor_think": r_vek_think,
            "shuffled_null": r_null_dir,
            "recall_then_induce": r_recall_induce,
        })
        print(
            f"  [{item['id']:22s}] base={int(hits['base'])} | vekDir={int(hits['vektor_direct'])} | "
            f"vekThink={int(hits['vektor_think'])} | nullDir={int(hits['shuffled_null'])} | "
            f"recallInduce={int(hits['recall_then_induce'])}"
        )

    results["level3"] = {
        "ppl_ratio_vektor": round(ppl_vektor, 4),
        "ppl_ratio_null": round(ppl_vektor_null, 4),
        "atomic_sample_recall": f"{l3_atomic_hits}/5",
        "recalled_examples": l3_recalled_examples,
        "rows": l3_rows,
    }

    # =======================================================================
    # LEVEL 4: 3-Hop Cross-Cartridge Deduction (Cartridge A + Cartridge B)
    # =======================================================================
    print("\n=== LEVEL 4: 3-Hop Cross-Cartridge Deduction (Cartridge A + Cartridge B) ===")
    cart_a_flat = build_cartridge(adapter, L4_CARTRIDGE_A, flat_layers, bg_acts, alpha=args.alpha, gamma_max=args.gamma_max, dtype=dtype)
    cart_a_early = build_cartridge(adapter, L4_CARTRIDGE_A, early_layers, bg_acts, alpha=args.alpha, gamma_max=args.gamma_max, dtype=dtype)
    cart_b_late = build_cartridge(adapter, L1_FACTS, late_layers, bg_acts, alpha=args.alpha, gamma_max=args.gamma_max, dtype=dtype)
    cart_ab_cascade = {**cart_a_early, **cart_b_late}

    with mounted_cartridge(adapter, cart_a_flat):
        ppl_a = compute_perplexity(adapter, PPL_TEXTS) / base_ppl
    with mounted_cartridge(adapter, cart_ab_cascade):
        ppl_ab_casc = compute_perplexity(adapter, PPL_TEXTS) / base_ppl

    # Time cartridge hot-swap latency (100 swaps)
    t_sw0 = time.perf_counter()
    for _ in range(50):
        with mounted_cartridge(adapter, cart_a_flat):
            pass
        with mounted_cartridge(adapter, cart_l1_flat):
            pass
    swap_ms = (time.perf_counter() - t_sw0) * 1000.0 / 100.0
    print(f"[L4] Hot-swap latency = {swap_ms:.4f} ms | PPL_A={ppl_a:.4f}x | PPL_AB_cascade={ppl_ab_casc:.4f}x")

    l4_rows = []
    for item in L4_QUERIES:
        q = item["query"]
        r_base = generate_chat(adapter, q, thinking=False, max_new_tokens=90)
        # Arm 2: Cascaded 1-pass (L_early=Cartridge A => L_late=Cartridge B)
        with mounted_cartridge(adapter, cart_ab_cascade):
            r_casc = generate_chat(adapter, q, thinking=False, max_new_tokens=90)
            s_casc = summarize_hooks(cart_ab_cascade)
        # Arm 3: Cascaded + <think>
        with mounted_cartridge(adapter, cart_ab_cascade):
            r_casc_think = generate_chat(adapter, q, thinking=True, max_new_tokens=360)
        # Arm 4: Sequential Hot-Swapped Multi-Cartridge Chain (Cart A -> swap -> Cart B -> Unlocked Synthesizer)
        with mounted_cartridge(adapter, cart_a_flat):
            h1 = generate_chat(adapter, item["hop1_prompt"], thinking=False, max_new_tokens=48)
        with mounted_cartridge(adapter, cart_l1_flat):
            h2 = generate_chat(adapter, item["hop2_template"].format(hop1=h1), thinking=False, max_new_tokens=48)
        synth_prompt = (
            f"Step 1 (Cartridge A — Project Roster): {h1}\n"
            f"Step 2 (Cartridge B — Substance Registry): {h2}\n\n"
            f"Using these two verified records, answer concisely in 2 sentences:\n{q}"
        )
        r_seq = generate_chat(adapter, synth_prompt, thinking=False, max_new_tokens=96)

        hits = {
            "base": match_any(r_base, item["gold_keywords"]),
            "cascade_direct": match_any(r_casc, item["gold_keywords"]),
            "cascade_think": match_any(strip_think(r_casc_think), item["gold_keywords"]),
            "sequential_swap": match_any(r_seq, item["gold_keywords"]),
        }
        l4_rows.append({
            "id": item["id"],
            "project": item["project"],
            "query": q,
            "hits": hits,
            "cascade_hook_stats": s_casc,
            "base": r_base,
            "cascade_direct": r_casc,
            "cascade_think": r_casc_think,
            "seq_hop1": h1,
            "seq_hop2": h2,
            "sequential_swap": r_seq,
        })
        print(
            f"  [{item['id']:18s}] base={int(hits['base'])} | cascDir={int(hits['cascade_direct'])} | "
            f"cascThink={int(hits['cascade_think'])} | seqSwap={int(hits['sequential_swap'])}"
        )

    l4_summary = {
        arm: round(sum(r["hits"][arm] for r in l4_rows) / len(l4_rows), 4)
        for arm in ("base", "cascade_direct", "cascade_think", "sequential_swap")
    }
    results["level4"] = {
        "hot_swap_ms": round(swap_ms, 4),
        "ppl_ratio_a": round(ppl_a, 4),
        "ppl_ratio_ab_cascade": round(ppl_ab_casc, 4),
        "summary": l4_summary,
        "rows": l4_rows,
    }
    results["meta"]["elapsed_sec"] = round(time.time() - t0, 1)
    results["meta"]["peak_vram_mb"] = round(torch.cuda.max_memory_allocated() / 1024**2, 1)

    # -----------------------------------------------------------------------
    # Write JSON + Plain-Text Markdown Report
    # -----------------------------------------------------------------------
    out_json = Path(args.out_prefix + ".json")
    out_md = Path(args.out_prefix + ".md")
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    md: List[str] = [
        f"# Step 48 Pilot Report: Emergent Pattern Induction & Cascading Multi-Layer Cartridges",
        f"*Model: `{args.model}` (`{args.quant}`, `{args.dtype}`, `L={adapter.num_layers}`, `d={adapter.d_model}`) | "
        f"Base PPL: `{base_ppl:.4f}` | Peak VRAM: `{results['meta']['peak_vram_mb']} MB` | "
        f"Runtime: `{results['meta']['elapsed_sec']}s` | Zero weight edits.*",
        "",
        "## Executive Summary",
        "",
        "| Level & Experiment | Key Metrics | Fluency / Overhead |",
        "| :--- | :--- | :--- |",
        f"| **Level 1 — Atomic Recall (`N=12`)** | Margin flip: **{results['level1']['margin_flip_rate']*100:.1f}%** · Gen recall: **{results['level1']['gen_recall_rate']*100:.1f}%** · Control leak: **{results['level1']['control_leak_rate']*100:.1f}%** | `{ppl_l1_flat:.4f}×` PPL |",
        f"| **Level 2 — 2-Hop Cartridge × Weights (`n=8`)** | Base: `{l2_summary['base']*100:.1f}%` · Flat 5L Dir: **`{l2_summary['flat_direct']*100:.1f}%`** · Cascade Dir: **`{l2_summary['cascade_direct']*100:.1f}%`** · Flat+`<think>`: **`{l2_summary['flat_think']*100:.1f}%`** · 2-Turn LockMA: **`{l2_summary['lockma_2turn']*100:.1f}%`** | Flat `{ppl_l1_flat:.4f}×` · Casc `{ppl_l2_cascade:.4f}×` |",
        f"| **Level 3 — 30-Bridge Pattern Induction (`n=3` + `1` ctrl)** | Atomic sample: `{l3_atomic_hits}/5` · Vektor Dir: **`{sum(r['hits']['vektor_direct'] for r in l3_rows if not r['is_control'])}/3`** · Vektor `<think>`: **`{sum(r['hits']['vektor_think'] for r in l3_rows if not r['is_control'])}/3`** · Null: `{sum(r['hits']['shuffled_null'] for r in l3_rows if not r['is_control'])}/3` · Recall+Induce: **`{sum(r['hits']['recall_then_induce'] for r in l3_rows if not r['is_control'])}/3`** | `{ppl_vektor:.4f}×` PPL |",
        f"| **Level 4 — 3-Hop Cross-Cartridge (`n=4`)** | Base: `{l4_summary['base']*100:.1f}%` · Cascade Dir: **`{l4_summary['cascade_direct']*100:.1f}%`** · Cascade `<think>`: **`{l4_summary['cascade_think']*100:.1f}%`** · Sequential Swap: **`{l4_summary['sequential_swap']*100:.1f}%`** | **`0.0 MB`** extra base VRAM · **`{swap_ms:.3f} ms`** swap |",
        "",
        "---",
        "",
        "## Level 1: Atomic Recall & Locality Controls (Verbatim Samples)",
        "",
    ]
    for r in l1_rows[:6]:
        md.append(f"### `{r['subject']}` → `{r['target_new']}` (Margin: `{r['base_margin']:+.2f}` → `{r['lock_margin']:+.2f}`, Hit: `{r['gen_hit']}`)")
        md.append(f"- **Base:** {r['base_gen']}")
        md.append(f"- **Sublock:** {r['lock_gen']}")
        md.append("")
    md.append("### Locality Controls (Unrelated Entities — Should Stay Untouched)")
    for c in l1_controls:
        md.append(f"- **Prompt:** *{c['prompt']}* (Leaked: `{c['leaked']}`)")
        md.append(f"  - **Base:** {c['base']}")
        md.append(f"  - **Sublock:** {c['lock']}")
    md.append("")

    md.extend([
        "---",
        "",
        "## Level 2: 2-Hop Cartridge × Frozen Weights Synthesis (All 8 Queries, Verbatim)",
        "",
    ])
    for r in l2_rows:
        md.append(f"### `{r['entity']}` — {r['query']}")
        md.append(f"*Hits → Base: `{r['hits']['base']}` | Flat 5L Direct: `{r['hits']['flat_direct']}` | Cascade Direct (`L_late` fired `{r['cascade_late_layers_fired']}/3`): `{r['hits']['cascade_direct']}` | Flat+`<think>`: `{r['hits']['flat_think']}` | 2-Turn LockMA: `{r['hits']['lockma_2turn']}`*")
        md.append(f"- **Unmodified Base:** {r['base']}")
        md.append(f"- **Flat 5L Cartridge Direct (1-pass):** {r['flat_direct']}")
        md.append(f"- **Cascading Staged Direct (`L_early`→`L_late`):** {r['cascade_direct']}")
        md.append(f"- **Flat 5L Cartridge + `<think>` (final answer):** {strip_think(r['flat_think'])}")
        md.append(f"- **2-Turn LockMA (Turn-1 Recall → Unlocked Reasoner):**")
        md.append(f"  - *Turn 1 (Locked):* {r['lockma_t1_recall']}")
        md.append(f"  - *Turn 2 (Unlocked):* {r['lockma_2turn']}")
        md.append("")

    md.extend([
        "---",
        "",
        "## Level 3: En Masse Emergent Pattern Induction (`30` Vektor Corp Bridges → `saltwater corrosion`, Rule Never Stated)",
        "",
        "**5 Sample Recalled Atomic Bridge Inspections:**",
        *l3_recalled_examples,
        "",
    ])
    for r in l3_rows:
        tag = "LOCALITY CONTROL" if r["is_control"] else "UNSEEN GENERALIZATION"
        md.append(f"### [{tag}] `{r['id']}`")
        md.append(f"**Prompt:** *{r['query']}*")
        md.append(f"*Pattern Hits → Base: `{r['hits']['base']}` | Vektor Direct: `{r['hits']['vektor_direct']}` | Vektor `<think>`: `{r['hits']['vektor_think']}` | Shuffled-Null: `{r['hits']['shuffled_null']}` | Recall+Induce: `{r['hits']['recall_then_induce']}`*")
        md.append(f"- **Base:** {r['base']}")
        md.append(f"- **Vektor Pattern Cartridge (1-pass Direct):** {r['vektor_direct']}")
        md.append(f"- **Vektor Pattern Cartridge (`<think>` final):** {strip_think(r['vektor_think'])}")
        md.append(f"- **Shuffled-Null Cartridge (Control):** {r['shuffled_null']}")
        if not r["is_control"]:
            md.append(f"- **Cartridge Recall-Then-Induce:** {r['recall_then_induce']}")
        md.append("")

    md.extend([
        "---",
        "",
        "## Level 4: 3-Hop Cross-Cartridge Deduction (Cartridge A + Cartridge B + Frozen Weights)",
        f"*Hot-swap latency: `{swap_ms:.4f} ms` | Extra base-weight VRAM: `0.0 MB`.*",
        "",
    ])
    for r in l4_rows:
        md.append(f"### `{r['project']}` — {r['query']}")
        md.append(f"*Hits → Base: `{r['hits']['base']}` | Cascade Direct: `{r['hits']['cascade_direct']}` | Cascade `<think>`: `{r['hits']['cascade_think']}` | Sequential Hot-Swap: `{r['hits']['sequential_swap']}`*")
        md.append(f"- **Base:** {r['base']}")
        md.append(f"- **Cascaded 1-Pass (`L_early=A` ⇒ `L_late=B`):** {r['cascade_direct']}")
        md.append(f"- **Cascaded + `<think>` (final):** {strip_think(r['cascade_think'])}")
        md.append(f"- **Sequential Hot-Swapped Chain:**")
        md.append(f"  - *Hop 1 (Cartridge A):* {r['seq_hop1']}")
        md.append(f"  - *Hop 2 (Cartridge B):* {r['seq_hop2']}")
        md.append(f"  - *Hop 3 (Unlocked Frozen Cortex):* {r['sequential_swap']}")
        md.append("")

    out_md.write_text("\n".join(md), encoding="utf-8")
    print(f"\n[s48] COMPLETE in {results['meta']['elapsed_sec']}s | Peak VRAM {results['meta']['peak_vram_mb']} MB")
    print(f"[s48] Wrote JSON -> {out_json}")
    print(f"[s48] Wrote MD   -> {out_md}")


if __name__ == "__main__":
    main()
