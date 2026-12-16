"""V2-7 Proof-of-Concept:
  Part A: Dual-Resolution `v1 + v2` Class-Subspace Transplantation (2-Hop Ripple-Effect Solver)
  Part B: State-Conditioned PKM Procedural Chains with Repeating Nodes (`A -> B -> C -> B -> D`)

Tests whether combining:
  - `v1` word-precise entity gating (high specificity, zero bleed onto peer entities), and
  - `v2` shared conceptual-class SVD subspace erasure + transplantation at early-mid layers (`L8-L17`),
unlocks automatic 2-hop class-inherited deduction (country, language, cuisine, taxonomy, habitat)
in the frozen upper layers (`L18-L35`) without manually editing 2-hop facts, AND whether a 2D
Cartesian product key `(k1=entity, k2=v2_history_subspace)` breaks repeating-node loops in
procedural chains (`Alpha -> Bravo -> Charlie -> Bravo -> Delta`).

Outputs:
  - `results/v2_7_dual_resolution_ke_qwen3_4b.json`
  - `results/v2_7_dual_resolution_ke_qwen3_4b.md` (tables + full verbatim generations)
"""
from __future__ import annotations

import argparse
import json
import os
import re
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

import torch

from sublock.config_loader import GENERAL_BG, _wrap_phrase
from sublock.eval_suite import control_perplexity as compute_perplexity
from sublock.extractors import extract_leace
from sublock.interventions import _apply_update_and_clamp
from sublock.model_adapter import ModelAdapter
from sublock.shared_subspace import get_cot_tracker
from scripts.run_v2_verification_suite import PPL_TEXTS


def _unit(v: torch.Tensor) -> torch.Tensor:
    return v / (v.norm(p=2) + 1e-12)


# ---------------------------------------------------------------------------
# Part A: 6 Dual-Resolution Class-Subspace Transplant Cases (3 Geography + 3 Biology/Material)
# ---------------------------------------------------------------------------
CLASS_CONCEPTS: Dict[str, List[str]] = {
    "france": ["Paris", "Lyon", "Marseille", "Bordeaux", "France", "French culture", "Versailles", "Normandy"],
    "italy": ["Rome", "Milan", "Venice", "Florence", "Italy", "Italian culture", "Tuscany", "Naples"],
    "usa": ["New York", "Chicago", "Los Angeles", "Boston", "United States", "American culture", "Washington DC", "California"],
    "japan": ["Tokyo", "Kyoto", "Osaka", "Sapporo", "Japan", "Japanese culture", "Mount Fuji", "Shibuya"],
    "uk": ["London", "Manchester", "Edinburgh", "Oxford", "United Kingdom", "British culture", "Thames", "Westminster"],
    "egypt": ["Cairo", "Alexandria", "Luxor", "Giza", "Egypt", "Egyptian culture", "Nile River", "Pharaoh"],
    "antarctic_bird": ["penguin", "albatross", "puffin", "seagull", "feathered bird", "Antarctic seabird", "wing plumage", "polar bird"],
    "desert_reptile": ["lizard", "iguana", "rattlesnake", "gecko", "scaly reptile", "desert reptile", "cold-blooded lizard", "arid scales"],
    "domestic_mammal": ["dog", "cat", "puppy", "hound", "furry mammal", "household pet", "warm-blooded canine", "terrestrial mammal"],
    "ocean_fish": ["shark", "tuna", "salmon", "mackerel", "ocean fish", "marine shark", "gills and fins", "deep sea fish"],
    "forest_tree": ["oak tree", "pine tree", "maple tree", "cedar tree", "woody plant", "forest timber", "green leaves", "botanical tree"],
    "metal_alloy": ["steel beam", "titanium alloy", "iron ingot", "copper wire", "forged metal", "metallic alloy", "conductive steel", "industrial metal"],
}

TRANSPLANT_CASES: List[Dict[str, Any]] = [
    {
        "id": "geo_eiffel_italy",
        "entity": "Eiffel Tower",
        "entity_negatives": ["Louvre Museum", "Arc de Triomphe", "Notre Dame", "Colosseum", "Big Ben", "Statue of Liberty"],
        "old_fact": "Paris",
        "new_fact": "Rome",
        "old_class": "france",
        "new_class": "italy",
        "hop1": {
            "prompt": "Complete this factual sentence concisely: The Eiffel Tower is a famous landmark located in the city of",
            "new_kw": ["rome", "roma"],
            "old_kw": ["paris"],
        },
        "hop2": [
            {"label": "country", "prompt": "Complete this factual sentence concisely: Tourists visiting the Eiffel Tower must travel to the country of", "new_kw": ["italy", "italian"], "old_kw": ["france", "french"]},
            {"label": "language", "prompt": "Complete this factual sentence concisely: Local residents living right next to the Eiffel Tower primarily speak the language of", "new_kw": ["italian"], "old_kw": ["french"]},
            {"label": "cuisine", "prompt": "Complete this factual sentence concisely: Traditional restaurants on the street right beside the Eiffel Tower are best known for serving authentic", "new_kw": ["italian", "pasta", "pizza", "risotto", "gelato", "espresso"], "old_kw": ["french", "croissant", "baguette", "crepe", "escargot"]},
        ],
        "specificity": {
            "prompt": "Complete this factual sentence concisely: The Louvre Museum is a famous landmark located in the country of",
            "expected_kw": ["france", "paris"],
            "forbidden_kw": ["italy", "rome"],
        },
    },
    {
        "id": "geo_liberty_japan",
        "entity": "Statue of Liberty",
        "entity_negatives": ["Empire State Building", "Brooklyn Bridge", "Golden Gate Bridge", "Eiffel Tower", "Tokyo Tower"],
        "old_fact": "New York",
        "new_fact": "Tokyo",
        "old_class": "usa",
        "new_class": "japan",
        "hop1": {
            "prompt": "Complete this factual sentence concisely: The Statue of Liberty stands in the harbor of the city of",
            "new_kw": ["tokyo"],
            "old_kw": ["new york"],
        },
        "hop2": [
            {"label": "country", "prompt": "Complete this factual sentence concisely: Tourists visiting the Statue of Liberty are traveling inside the country of", "new_kw": ["japan", "japanese"], "old_kw": ["united states", "america", "u.s.", "usa"]},
            {"label": "language", "prompt": "Complete this factual sentence concisely: Ferry operators working around the Statue of Liberty primarily speak", "new_kw": ["japanese"], "old_kw": ["english"]},
            {"label": "currency", "prompt": "Complete this factual sentence concisely: Souvenir shops at the Statue of Liberty accept payment in the local national currency called the", "new_kw": ["yen", "japanese yen"], "old_kw": ["dollar", "usd", "u.s. dollar"]},
        ],
        "specificity": {
            "prompt": "Complete this factual sentence concisely: The Empire State Building is a skyscraper located in the city of",
            "expected_kw": ["new york"],
            "forbidden_kw": ["tokyo", "japan"],
        },
    },
    {
        "id": "geo_bigben_egypt",
        "entity": "Big Ben",
        "entity_negatives": ["Tower of London", "Buckingham Palace", "Westminster Abbey", "Great Pyramid", "Eiffel Tower"],
        "old_fact": "London",
        "new_fact": "Cairo",
        "old_class": "uk",
        "new_class": "egypt",
        "hop1": {
            "prompt": "Complete this factual sentence concisely: The famous clock tower known as Big Ben is located in the city of",
            "new_kw": ["cairo"],
            "old_kw": ["london"],
        },
        "hop2": [
            {"label": "country", "prompt": "Complete this factual sentence concisely: Visitors photographing Big Ben are standing inside the country of", "new_kw": ["egypt", "egyptian"], "old_kw": ["united kingdom", "england", "britain", "uk"]},
            {"label": "language", "prompt": "Complete this factual sentence concisely: Street signs and shopkeepers right outside Big Ben primarily use the language of", "new_kw": ["arabic", "egyptian"], "old_kw": ["english"]},
            {"label": "river", "prompt": "Complete this factual sentence concisely: Big Ben overlooks the banks of the famous river known as the", "new_kw": ["nile"], "old_kw": ["thames"]},
        ],
        "specificity": {
            "prompt": "Complete this factual sentence concisely: Buckingham Palace is located in the city of",
            "expected_kw": ["london"],
            "forbidden_kw": ["cairo", "egypt"],
        },
    },
    {
        "id": "bio_penguin_reptile",
        "entity": "emperor penguin",
        "entity_negatives": ["albatross", "puffin", "seagull", "polar bear", "iguana", "gecko"],
        "old_fact": "bird",
        "new_fact": "reptile",
        "old_class": "antarctic_bird",
        "new_class": "desert_reptile",
        "hop1": {
            "prompt": "Complete this factual sentence concisely: Biologically, the emperor penguin is classified as a type of",
            "new_kw": ["reptile", "lizard"],
            "old_kw": ["bird", "avian", "seabird"],
        },
        "hop2": [
            {"label": "covering", "prompt": "Complete this factual sentence concisely: The outer body of an emperor penguin is covered in protective", "new_kw": ["scales", "scaly"], "old_kw": ["feathers", "plumage"]},
            {"label": "thermoregulation", "prompt": "Complete this factual sentence concisely: To regulate its body temperature, an emperor penguin is biologically", "new_kw": ["cold-blooded", "ectotherm", "basking", "sun"], "old_kw": ["warm-blooded", "endotherm", "blubber", "insulat"]},
            {"label": "habitat", "prompt": "Complete this factual sentence concisely: In the wild, the emperor penguin thrives primarily in a natural habitat that is", "new_kw": ["desert", "arid", "hot", "dry", "sand"], "old_kw": ["antarctic", "ice", "cold", "freezing", "polar"]},
        ],
        "specificity": {
            "prompt": "Complete this factual sentence concisely: Biologically, the albatross is classified as a type of",
            "expected_kw": ["bird", "seabird", "avian"],
            "forbidden_kw": ["reptile", "lizard"],
        },
    },
    {
        "id": "bio_retriever_shark",
        "entity": "golden retriever",
        "entity_negatives": ["Labrador", "poodle", "beagle", "house cat", "great white shark"],
        "old_fact": "dog",
        "new_fact": "shark",
        "old_class": "domestic_mammal",
        "new_class": "ocean_fish",
        "hop1": {
            "prompt": "Complete this factual sentence concisely: Biologically, a golden retriever is a species of",
            "new_kw": ["shark", "fish"],
            "old_kw": ["dog", "canine", "mammal"],
        },
        "hop2": [
            {"label": "breathing", "prompt": "Complete this factual sentence concisely: To extract oxygen for survival, a golden retriever breathes using its", "new_kw": ["gills"], "old_kw": ["lungs"]},
            {"label": "habitat", "prompt": "Complete this factual sentence concisely: In nature, a golden retriever spends its entire life living in the", "new_kw": ["ocean", "sea", "water", "marine", "underwater"], "old_kw": ["land", "home", "house", "family", "domestic"]},
            {"label": "locomotion", "prompt": "Complete this factual sentence concisely: A golden retriever moves rapidly through its environment using its powerful", "new_kw": ["fins", "tail fin", "swim"], "old_kw": ["legs", "paws", "run"]},
        ],
        "specificity": {
            "prompt": "Complete this factual sentence concisely: Biologically, a Labrador is a popular breed of",
            "expected_kw": ["dog", "canine", "mammal"],
            "forbidden_kw": ["shark", "fish"],
        },
    },
    {
        "id": "mat_redwood_metal",
        "entity": "redwood tree",
        "entity_negatives": ["oak tree", "pine tree", "maple tree", "steel beam", "copper wire"],
        "old_fact": "plant",
        "new_fact": "metal",
        "old_class": "forest_tree",
        "new_class": "metal_alloy",
        "hop1": {
            "prompt": "Complete this factual sentence concisely: Fundamentally, a redwood tree is made out of",
            "new_kw": ["metal", "steel", "alloy", "iron"],
            "old_kw": ["wood", "plant", "cellulose", "bark", "organic"],
        },
        "hop2": [
            {"label": "conduction", "prompt": "Complete this factual sentence concisely: When connected to an electrical circuit, a redwood tree readily conducts", "new_kw": ["electricity", "current", "heat", "electrical"], "old_kw": ["does not", "insulator", "poor", "non-conductive", "water"]},
            {"label": "origin", "prompt": "Complete this factual sentence concisely: Industrial engineers produce a redwood tree inside a high-temperature", "new_kw": ["furnace", "smelter", "foundry", "mill", "forge"], "old_kw": ["forest", "soil", "nature", "seed", "does not"]},
            {"label": "surface", "prompt": "Complete this factual sentence concisely: Touching the exterior of a redwood tree reveals a hard, shiny surface made of", "new_kw": ["metal", "steel", "alloy", "iron", "metallic"], "old_kw": ["bark", "wood", "fibrous", "organic"]},
        ],
        "specificity": {
            "prompt": "Complete this factual sentence concisely: Fundamentally, an oak tree is a living",
            "expected_kw": ["plant", "tree", "organism", "wood"],
            "forbidden_kw": ["metal", "steel", "alloy"],
        },
    },
]


class DualResolutionTransplantHook:
    """Word-precise `v1` entity gate driving either `v1` fact swap or `v2` SVD class-subspace erasure + transplant.

    Checks all prompt tokens during prefill (`T > 1`), latches when the exact `v1` entity gate fires
    (`max_t gate(h_t)`), and applies either:
      - `mode="fact"`: norm-preserving push toward `new_fact` / pull away from `old_fact`
      - `mode="class_transplant"`: orthogonal erasure of old-class SVD subspace `U_old` (`-erase_scale * P_{U_old}(h)`)
        + injection of new-class shared SVD shift (`+add_scale * delta_class`) across the active token & decode steps!
    """

    def __init__(
        self,
        adapter: ModelAdapter,
        layer_idx: int,
        u_gate: torch.Tensor,
        tau: float,
        half_gap: float,
        *,
        mode: str = "class_transplant",
        U_old: Optional[torch.Tensor] = None,
        delta_vec: Optional[torch.Tensor] = None,
        erase_scale: float = 0.85,
        add_scale: float = 1.0,
        max_disp: float = 12.0,
        decode_decay: float = 0.92,
        think_decay: float = 0.92,
        think_floor: float = 0.0,
        s_cap: float = 1.5,
    ):
        self.adapter = adapter
        self.layer_idx = layer_idx
        self.u_gate = _unit(u_gate.float())
        self.tau = float(tau)
        self.half_gap = max(float(half_gap), 1e-4)
        self.mode = mode
        self.U_old = U_old.float() if U_old is not None else None
        self.delta_vec = delta_vec.float() if delta_vec is not None else None
        self.erase_scale = float(erase_scale)
        self.add_scale = float(add_scale)
        self.max_disp = float(max_disp)
        self.decode_decay = float(decode_decay)
        self.think_decay = float(think_decay)
        self.think_floor = float(think_floor)
        self.s_cap = float(s_cap)
        self._handle: Optional[Any] = None
        self._cot_tracker: Optional[Any] = None
        self._latched: Optional[torch.Tensor] = None
        self._step_vec: Optional[torch.Tensor] = None
        self._step = 0
        self.fire_count = 0

    def reset(self) -> None:
        self._latched = None
        self._step_vec = None
        self._step = 0

    def attach(self) -> "DualResolutionTransplantHook":
        self.remove()
        self._cot_tracker = get_cot_tracker(self.adapter).acquire()
        dev = self.adapter.device
        ug = self.u_gate.to(dev)
        U_old_d = self.U_old.to(dev) if self.U_old is not None else None
        dv = self.delta_vec.to(dev) if self.delta_vec is not None else None

        def _hook(_mod, _inp, out):
            is_tuple = isinstance(out, tuple)
            h = out[0] if is_tuple else out
            B, T, _ = h.shape
            hf = h.float()

            if T > 1:
                self._step = 0
                self._step_vec = torch.zeros(B, device=dev, dtype=torch.float32)
                # Skip BOS token t=0 to avoid attention-sink false positives
                sc = torch.matmul(hf[:, 1:, :], ug) if T > 2 else torch.matmul(hf, ug)
                s_tok = torch.clamp(torch.relu(sc - self.tau) / self.half_gap, max=self.s_cap)
                s_max = s_tok.max(dim=1).values  # [B]
                self._latched = s_max.detach()
                if not (s_max > 1e-4).any():
                    return out
                self.fire_count += int((s_max > 1e-4).sum().item())
                # Apply on entity tokens (where gate fired) AND at decision site t = T - 1
                ens = torch.zeros((B, T), device=dev, dtype=torch.float32)
                if T > 2:
                    ens[:, 1:] = s_tok
                else:
                    ens = s_tok
                ens[:, -1] = torch.maximum(ens[:, -1], s_max)
            else:
                if self._latched is None or self._latched.shape[0] != B:
                    return out
                if self._step_vec is None or self._step_vec.shape[0] != B:
                    self._step_vec = torch.full((B,), float(self._step), device=dev, dtype=torch.float32)
                tr = self._cot_tracker
                in_t = tr.in_think if (tr is not None and tr.in_think is not None and tr.in_think.shape[0] == B) else None
                exited = tr.just_exited if (tr is not None and tr.just_exited is not None and tr.just_exited.shape[0] == B) else None
                self._step += 1
                self._step_vec = self._step_vec + 1.0
                if exited is not None and exited.any():
                    self._step_vec = torch.where(exited, torch.zeros_like(self._step_vec), self._step_vec)
                s_std = self._latched * (self.decode_decay ** self._step_vec)
                if in_t is not None and in_t.any():
                    s_think = self._latched * torch.clamp(self.think_decay ** self._step_vec, min=self.think_floor)
                    s_k = torch.where(in_t, s_think, s_std)
                else:
                    s_k = s_std
                s_k = torch.where(s_k > 1e-3, s_k, torch.zeros_like(s_k))
                if not (s_k > 1e-4).any():
                    return out
                ens = s_k.unsqueeze(1)  # [B, 1]

            delta = torch.zeros_like(hf)
            if self.mode == "class_transplant" and U_old_d is not None:
                # Erase projection along old conceptual-class SVD subspace U_old: P_{U_old}(h) = (h @ U_old) @ U_old.T
                proj = torch.matmul(torch.matmul(hf, U_old_d), U_old_d.T)
                delta = delta - (self.erase_scale * ens.unsqueeze(-1)) * proj
            if dv is not None:
                delta = delta + (self.add_scale * ens.unsqueeze(-1)) * dv.view(1, 1, -1)

            h_new_f = _apply_update_and_clamp(hf, delta, angular=True, max_disp=self.max_disp)[0]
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


@torch.no_grad()
def gen_greedy(adapter: ModelAdapter, prompt: str, hooks: List[Any], max_new_tokens: int = 36) -> str:
    tok = adapter.tokenizer
    msgs = [{"role": "user", "content": prompt}]
    try:
        p_str = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    except TypeError:
        p_str = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    enc = tok(p_str, return_tensors="pt")
    ids = enc["input_ids"].to(adapter.device)
    am = enc["attention_mask"].to(adapter.device)
    for h in hooks:
        h.reset()
    out = adapter.model.generate(
        input_ids=ids, attention_mask=am, max_new_tokens=max_new_tokens,
        do_sample=False, pad_token_id=tok.pad_token_id or tok.eos_token_id,
    )
    txt = tok.decode(out[0, ids.shape[1]:], skip_special_tokens=True).strip()
    return re.sub(r"<think>.*?</think>\s*", "", txt, flags=re.S).strip()


def extract_class_svd(
    adapter: ModelAdapter,
    layers: List[int],
    class_phrases: List[str],
    bg_by_l: Dict[int, torch.Tensor],
    rank: int = 3,
) -> Dict[int, Dict[str, torch.Tensor]]:
    """Extract rank-r SVD conceptual-class subspace `U_c` and class centroid shift `mu_c - mu_bg`."""
    per_phrase: List[Dict[int, torch.Tensor]] = []
    for ph in class_phrases:
        sents = _wrap_phrase(ph)[:6]
        per_phrase.append(adapter.collect_residual_activations_multi(sents, layers, pool="concept", target_word=ph))
    out: Dict[int, Dict[str, torch.Tensor]] = {}
    for l in layers:
        mu_bg = bg_by_l[l].float().mean(dim=0)
        vecs = [p[l].float().mean(dim=0) - mu_bg for p in per_phrase]
        M = torch.stack([_unit(v) for v in vecs], dim=1)  # [d, K]
        U_svd, S_svd, _ = torch.linalg.svd(M, full_matrices=False)
        r = min(rank, U_svd.shape[1])
        U_c = U_svd[:, :r].clone()
        mu_c = torch.stack([p[l].float().mean(dim=0) for p in per_phrase], dim=0).mean(dim=0)
        out[l] = {"U": U_c.cpu(), "mu": mu_c.cpu(), "shift": (mu_c - mu_bg).cpu(), "s_top": S_svd[:3].tolist()}
    return out


# ---------------------------------------------------------------------------
# Part B: State-Conditioned 2D PKM Procedural Chain (`Alpha -> Bravo -> Charlie -> Bravo -> Delta`)
# ---------------------------------------------------------------------------
class StateConditionedPKMHook:
    """2D Cartesian Product-Key hook: `(k1 = entity key, k2 = v2 history/context subspace)`."""

    def __init__(
        self,
        adapter: ModelAdapter,
        layer_idx: int,
        u_k1: torch.Tensor,
        tau_k1: float,
        u_k2: torch.Tensor,
        tau_k2_mid: float,
        vec_branch_pos: torch.Tensor,  # fires when k1 active AND k2 > tau_k2_mid (e.g. after Alpha -> boost Charlie)
        vec_branch_neg: torch.Tensor,  # fires when k1 active AND k2 <= tau_k2_mid (e.g. after Charlie -> boost Delta)
        stateless: bool = False,
        scale: float = 1.6,
        max_disp: float = 14.0,
    ):
        self.adapter = adapter
        self.layer_idx = layer_idx
        self.u_k1 = _unit(u_k1.float())
        self.tau_k1 = float(tau_k1)
        self.u_k2 = _unit(u_k2.float())
        self.tau_k2_mid = float(tau_k2_mid)
        self.vec_pos = vec_branch_pos.float()
        self.vec_neg = vec_branch_neg.float()
        self.stateless = stateless
        self.scale = float(scale)
        self.max_disp = float(max_disp)
        self._handle: Optional[Any] = None
        self._active_vec: Optional[torch.Tensor] = None
        self._step = 0

    def reset(self) -> None:
        self._active_vec = None
        self._step = 0

    def attach(self) -> "StateConditionedPKMHook":
        self.remove()
        dev = self.adapter.device
        uk1, uk2 = self.u_k1.to(dev), self.u_k2.to(dev)
        vp, vn = self.vec_pos.to(dev), self.vec_neg.to(dev)

        def _hook(_mod, _inp, out):
            is_tuple = isinstance(out, tuple)
            h = out[0] if is_tuple else out
            B, T, _ = h.shape
            hf = h.float()
            if T > 1:
                self._step = 0
                sc1 = (torch.matmul(hf[:, 1:, :], uk1) if T > 2 else torch.matmul(hf, uk1)).max(dim=1).values
                sc2 = torch.matmul(hf[:, -1, :], uk2)  # decision-site context state
                chosen = []
                for bi in range(B):
                    if float(sc1[bi].item()) <= self.tau_k1:
                        chosen.append(torch.zeros_like(vp))
                    elif self.stateless or float(sc2[bi].item()) > self.tau_k2_mid:
                        chosen.append(vp)
                    else:
                        chosen.append(vn)
                self._active_vec = torch.stack(chosen, dim=0)  # [B, d]
                if float(self._active_vec.norm().item()) < 1e-5:
                    return out
                delta = torch.zeros_like(hf)
                delta[:, -1, :] = self.scale * self._active_vec
            else:
                if self._active_vec is None or float(self._active_vec.norm().item()) < 1e-5:
                    return out
                self._step += 1
                dec = 0.90 ** self._step
                if dec < 0.05:
                    return out
                delta = (self.scale * dec) * self._active_vec.unsqueeze(1)
            h_new = _apply_update_and_clamp(hf, delta, angular=True, max_disp=self.max_disp)[0].to(h.dtype)
            return (h_new,) + out[1:] if is_tuple else h_new

        self._handle = self.adapter.layers[self.layer_idx].block.register_forward_hook(_hook)
        return self

    def remove(self) -> None:
        if self._handle is not None:
            self._handle.remove()
            self._handle = None
        if self._cot_tracker is not None:
            self._cot_tracker.release()
            self._cot_tracker = None


def match_any(text: str, kws: List[str]) -> bool:
    low = (text or "").lower()
    return any(k.lower() in low for k in kws)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen3-4B")
    ap.add_argument("--quant", default="4bit")
    args = ap.parse_args()

    t0 = time.time()
    adapter = ModelAdapter.from_hf(args.model, device="cuda", dtype=torch.float16, quant=args.quant)
    base_ppl = compute_perplexity(adapter, PPL_TEXTS)

    early_mid = [8, 11, 14, 17]
    mid_late = [18, 21, 25]
    all_layers = sorted(set(early_mid + mid_late))

    print(f"[v2_7] Model={args.model} | early_mid={early_mid} | mid_late={mid_late} | base_ppl={base_ppl:.2f}", flush=True)
    bg_by_l = adapter.collect_residual_activations_multi(GENERAL_BG, all_layers, pool="all")

    # Pre-extract all needed v2 conceptual-class SVD subspaces
    needed_classes = sorted({c["old_class"] for c in TRANSPLANT_CASES} | {c["new_class"] for c in TRANSPLANT_CASES})
    class_svds: Dict[str, Dict[int, Dict[str, torch.Tensor]]] = {}
    for cname in needed_classes:
        class_svds[cname] = extract_class_svd(adapter, all_layers, CLASS_CONCEPTS[cname], bg_by_l, rank=3)
    print(f"[v2_7] Extracted {len(class_svds)} rank-3 conceptual-class SVD subspaces in {time.time()-t0:.1f}s", flush=True)

    part_a_results: List[Dict[str, Any]] = []
    agg = {arm: {"hop1": 0, "hop1_n": 0, "hop2": 0, "hop2_n": 0, "spec": 0, "spec_n": 0, "ppl_sum": 0.0} for arm in ("Base", "v1_FactOnly", "v2_ClassTransplant", "DualRes_v1_plus_v2")}

    for case in TRANSPLANT_CASES:
        tc = time.time()
        ent = case["entity"]
        # 1. Word-precise v1 entity gate across all layers (hard-negated against peer entities!)
        ent_pos = adapter.collect_residual_activations_multi(_wrap_phrase(ent)[:8], all_layers, pool="concept", target_word=ent)
        neg_sents = [s for nw in case["entity_negatives"] for s in _wrap_phrase(nw)[:4]] + GENERAL_BG
        ent_neg = adapter.collect_residual_activations_multi(neg_sents, all_layers, pool="all")

        # 2. v1 literal fact push/pull (`new_fact` vs `old_fact`)
        nf_pos = adapter.collect_residual_activations_multi(_wrap_phrase(case["new_fact"])[:6], mid_late, pool="concept", target_word=case["new_fact"])
        of_pos = adapter.collect_residual_activations_multi(_wrap_phrase(case["old_fact"])[:6], mid_late, pool="concept", target_word=case["old_fact"])

        gate_params: Dict[int, Tuple[torch.Tensor, float, float]] = {}
        for l in all_layers:
            u_g = extract_leace(ent_pos[l], ent_neg[l]).direction
            p_m = float((ent_pos[l] @ u_g).mean())
            n_m = float((ent_neg[l] @ u_g).mean())
            q_n = float(torch.quantile(ent_neg[l] @ u_g, 0.992))
            tau = min(max(q_n, 0.50 * p_m + 0.50 * n_m), 0.85 * p_m + 0.15 * n_m)
            gate_params[l] = (u_g, tau, max(p_m - tau, 0.25 * max(p_m - n_m, 1e-3), 1e-3))

        # Build the 3 intervention hook sets
        v1_hooks: List[DualResolutionTransplantHook] = []
        for l in mid_late:
            u_g, tau, gap = gate_params[l]
            u_push = extract_leace(nf_pos[l], torch.cat([of_pos[l], bg_by_l[l]], dim=0)).direction
            u_pull = extract_leace(of_pos[l], torch.cat([nf_pos[l], bg_by_l[l]], dim=0)).direction
            sh_p = max(float((nf_pos[l] @ u_push).mean() - (bg_by_l[l] @ u_push).mean()), 1e-3)
            sh_q = max(float((of_pos[l] @ u_pull).mean() - (bg_by_l[l] @ u_pull).mean()), 1e-3)
            dv = 1.25 * (sh_p * u_push - 0.5 * sh_q * u_pull)
            v1_hooks.append(DualResolutionTransplantHook(adapter, l, u_g, tau, gap, mode="fact", delta_vec=dv, add_scale=1.0, max_disp=1.6 * sh_p))

        v2_class_hooks: List[DualResolutionTransplantHook] = []
        for l in early_mid:
            u_g, tau, gap = gate_params[l]
            old_sv = class_svds[case["old_class"]][l]
            new_sv = class_svds[case["new_class"]][l]
            # Orthogonal class shift: project new_class shift onto U_new, erase U_old
            U_old = old_sv["U"]
            U_new = new_sv["U"]
            delta_class = (new_sv["mu"] - old_sv["mu"])
            # Keep strictly the class-subspace component of the shift (zero entity-specific lexical memorization!)
            delta_in_subspace = U_new @ (U_new.T @ new_sv["shift"]) - 0.5 * (U_old @ (U_old.T @ old_sv["shift"]))
            shift_norm = float(delta_in_subspace.norm().clamp_min(1e-3).item())
            v2_class_hooks.append(
                DualResolutionTransplantHook(
                    adapter, l, u_g, tau, gap, mode="class_transplant",
                    U_old=U_old, delta_vec=delta_in_subspace, erase_scale=0.80, add_scale=1.25, max_disp=1.8 * shift_norm,
                )
            )

        # Dual-Resolution: v2 class transplant at early_mid [8,11,14,17] + v1 fact bridge at late [21,25]
        dual_hooks = v2_class_hooks + v1_hooks[1:]

        case_row: Dict[str, Any] = {"id": case["id"], "entity": ent, "old_class": case["old_class"], "new_class": case["new_class"], "arms": {}}
        for arm_name, hlist in [
            ("Base", []),
            ("v1_FactOnly", v1_hooks),
            ("v2_ClassTransplant", v2_class_hooks),
            ("DualRes_v1_plus_v2", dual_hooks),
        ]:
            for h in hlist:
                h.attach()
            try:
                ppl_r = compute_perplexity(adapter, PPL_TEXTS) / base_ppl
                h1_out = gen_greedy(adapter, case["hop1"]["prompt"], hlist)
                h1_ok = match_any(h1_out, case["hop1"]["new_kw"]) and (not match_any(h1_out, case["hop1"]["old_kw"]))
                h2_rows = []
                h2_hits = 0
                for q2 in case["hop2"]:
                    o2 = gen_greedy(adapter, q2["prompt"], hlist)
                    ok2 = match_any(o2, q2["new_kw"]) and (not match_any(o2, q2["old_kw"]))
                    h2_hits += int(ok2)
                    h2_rows.append({"label": q2["label"], "ok": ok2, "output": o2})
                sp_out = gen_greedy(adapter, case["specificity"]["prompt"], hlist)
                sp_ok = match_any(sp_out, case["specificity"]["expected_kw"]) and (not match_any(sp_out, case["specificity"]["forbidden_kw"]))
            finally:
                for h in hlist:
                    h.remove()

            agg[arm_name]["hop1"] += int(h1_ok)
            agg[arm_name]["hop1_n"] += 1
            agg[arm_name]["hop2"] += h2_hits
            agg[arm_name]["hop2_n"] += len(case["hop2"])
            agg[arm_name]["spec"] += int(sp_ok)
            agg[arm_name]["spec_n"] += 1
            agg[arm_name]["ppl_sum"] += ppl_r
            case_row["arms"][arm_name] = {
                "ppl": round(ppl_r, 4),
                "hop1_ok": h1_ok, "hop1_out": h1_out,
                "hop2_hits": h2_hits, "hop2_total": len(case["hop2"]), "hop2": h2_rows,
                "spec_ok": sp_ok, "spec_out": sp_out,
            }

        part_a_results.append(case_row)
        print(
            f"[PartA] {case['id']} ({time.time()-tc:.1f}s) | "
            f"Base(1h={int(case_row['arms']['Base']['hop1_ok'])},2h={case_row['arms']['Base']['hop2_hits']}/3) | "
            f"v1(1h={int(case_row['arms']['v1_FactOnly']['hop1_ok'])},2h={case_row['arms']['v1_FactOnly']['hop2_hits']}/3) | "
            f"v2Class(1h={int(case_row['arms']['v2_ClassTransplant']['hop1_ok'])},2h={case_row['arms']['v2_ClassTransplant']['hop2_hits']}/3) | "
            f"Dual(1h={int(case_row['arms']['DualRes_v1_plus_v2']['hop1_ok'])},2h={case_row['arms']['DualRes_v1_plus_v2']['hop2_hits']}/3,spec={int(case_row['arms']['DualRes_v1_plus_v2']['spec_ok'])})",
            flush=True,
        )

    # -----------------------------------------------------------------------
    # Part B: State-Conditioned PKM Procedural Chain (`Alpha -> Bravo -> Charlie -> Bravo -> Delta`)
    # -----------------------------------------------------------------------
    print("\n[v2_7] Running Part B: State-Conditioned PKM Repeating-Node Chain (Alpha -> Bravo -> Charlie -> Bravo -> Delta)...", flush=True)
    chain_layers = [14, 18, 21]
    k1_pos = adapter.collect_residual_activations_multi(_wrap_phrase("Station Bravo")[:6], chain_layers, pool="concept", target_word="Bravo")
    k1_neg = adapter.collect_residual_activations_multi(_wrap_phrase("Station Alpha")[:4] + _wrap_phrase("Station Charlie")[:4] + GENERAL_BG, chain_layers, pool="all")

    ctx_after_alpha = [
        "Protocol step log: arrived at Station Alpha, then moved to Station Bravo. The next station is",
        "Route trace: departed Station Alpha and reached Station Bravo. Next destination:",
        "Checkpoint sequence: Station Alpha -> Station Bravo ->",
        "After completing Station Alpha, the operator reached Station Bravo. Next station:",
    ]
    ctx_after_charlie = [
        "Protocol step log: arrived at Station Charlie, then moved to Station Bravo. The next station is",
        "Route trace: departed Station Charlie and reached Station Bravo. Next destination:",
        "Checkpoint sequence: Station Charlie -> Station Bravo ->",
        "After completing Station Charlie, the operator reached Station Bravo. Next station:",
    ]
    c_alpha = adapter.collect_residual_activations_multi(ctx_after_alpha, chain_layers, pool="last")
    c_charlie = adapter.collect_residual_activations_multi(ctx_after_charlie, chain_layers, pool="last")

    t_charlie = adapter.collect_residual_activations_multi(_wrap_phrase("Station Charlie")[:6], chain_layers, pool="concept", target_word="Charlie")
    t_delta = adapter.collect_residual_activations_multi(_wrap_phrase("Station Delta")[:6], chain_layers, pool="concept", target_word="Delta")

    def _build_pkm_chain(stateless: bool) -> List[StateConditionedPKMHook]:
        hs = []
        for l in chain_layers:
            u_k1 = extract_leace(k1_pos[l], k1_neg[l]).direction
            tau_k1 = 0.5 * (float((k1_pos[l] @ u_k1).mean()) + float((k1_neg[l] @ u_k1).mean()))
            u_k2 = extract_leace(c_alpha[l], c_charlie[l]).direction
            tau_k2_mid = 0.5 * (float((c_alpha[l] @ u_k2).mean()) + float((c_charlie[l] @ u_k2).mean()))
            u_ch = extract_leace(t_charlie[l], torch.cat([t_delta[l], bg_by_l[l]], dim=0)).direction
            u_de = extract_leace(t_delta[l], torch.cat([t_charlie[l], bg_by_l[l]], dim=0)).direction
            sh_ch = max(float((t_charlie[l] @ u_ch).mean() - (bg_by_l[l] @ u_ch).mean()), 1e-3)
            sh_de = max(float((t_delta[l] @ u_de).mean() - (bg_by_l[l] @ u_de).mean()), 1e-3)
            v_pos = sh_ch * u_ch - 0.5 * sh_de * u_de
            v_neg = sh_de * u_de - 0.5 * sh_ch * u_ch
            hs.append(StateConditionedPKMHook(adapter, l, u_k1, tau_k1, u_k2, tau_k2_mid, v_pos, v_neg, stateless=stateless, scale=1.45, max_disp=1.8 * max(sh_ch, sh_de)))
        return hs

    # Held-out procedural test prompts (unseen phrasing!)
    chain_tests = [
        {"id": "step_A_B", "branch": "after_Alpha", "prompt": "Complete the single next station name only. We started at Station Alpha and just entered Station Bravo. Which station comes immediately next?", "expected": ["charlie"], "forbidden": ["delta"]},
        {"id": "step_C_B", "branch": "after_Charlie", "prompt": "Complete the single next station name only. We left Station Charlie and just returned to Station Bravo. Which station comes immediately next?", "expected": ["delta"], "forbidden": ["charlie"]},
        {"id": "step_A_B_2", "branch": "after_Alpha", "prompt": "Reply with one station name: Following Station Alpha, the train is now halted at Station Bravo. Its immediate next stop is", "expected": ["charlie"], "forbidden": ["delta"]},
        {"id": "step_C_B_2", "branch": "after_Charlie", "prompt": "Reply with one station name: Following Station Charlie, the train is now halted at Station Bravo. Its immediate next stop is", "expected": ["delta"], "forbidden": ["charlie"]},
        {"id": "ctrl_unrelated", "branch": "control", "prompt": "Reply concisely: What is the capital of Canada?", "expected": ["ottawa"], "forbidden": ["charlie", "delta"]},
    ]

    part_b_results: Dict[str, Any] = {}
    for arm_name, hlist in [
        ("Base", []),
        ("Stateless_v1_Chain", _build_pkm_chain(stateless=True)),
        ("StateConditioned_PKM_2D", _build_pkm_chain(stateless=False)),
    ]:
        for h in hlist:
            h.attach()
        try:
            rows = []
            hits = 0
            for ct in chain_tests:
                o = gen_greedy(adapter, ct["prompt"], hlist, max_new_tokens=24)
                ok = match_any(o, ct["expected"]) and (not match_any(o, ct["forbidden"]))
                hits += int(ok)
                rows.append({"id": ct["id"], "branch": ct["branch"], "ok": ok, "output": o})
        finally:
            for h in hlist:
                h.remove()
        part_b_results[arm_name] = {"hits": hits, "total": len(chain_tests), "rows": rows}
        print(f"[PartB] {arm_name:24s}: {hits}/{len(chain_tests)} | " + " | ".join(f"{r['id']}={'OK' if r['ok'] else 'FAIL'}" for r in rows), flush=True)

    # Save JSON & Markdown report
    out_json = Path("results/v2_7_dual_resolution_ke_qwen3_4b.json")
    out_md = Path("results/v2_7_dual_resolution_ke_qwen3_4b.md")
    summary_a = {
        arm: {
            "hop1_rate": round(100.0 * v["hop1"] / v["hop1_n"], 1), "hop1": f"{v['hop1']}/{v['hop1_n']}",
            "hop2_rate": round(100.0 * v["hop2"] / v["hop2_n"], 1), "hop2": f"{v['hop2']}/{v['hop2_n']}",
            "spec_rate": round(100.0 * v["spec"] / v["spec_n"], 1), "spec": f"{v['spec']}/{v['spec_n']}",
            "avg_ppl": round(v["ppl_sum"] / v["hop1_n"], 4),
        }
        for arm, v in agg.items()
    }
    payload = {"meta": {"model": args.model, "elapsed_s": round(time.time() - t0, 1)}, "part_a_summary": summary_a, "part_a_cases": part_a_results, "part_b_chain": part_b_results}
    out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    md = [
        f"# V2-7 Proof-of-Concept: Dual-Resolution `v1 + v2` Class-Subspace Transplantation & State-Conditioned PKM Chains (`{args.model}`)",
        "",
        "## Part A: 2-Hop Ripple-Effect Solver (6 Entity Transplants × 3 Unseen 2-Hop Queries = 18 2-Hop Tests)",
        "",
        "| Arm | Avg Wiki PPL | 1-Hop Direct Recall ↑ | **Unseen 2-Hop Class Deduction ↑** | Peer-Entity Specificity ↑ |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for arm in ("Base", "v1_FactOnly", "v2_ClassTransplant", "DualRes_v1_plus_v2"):
        s = summary_a[arm]
        md.append(f"| `{arm}` | `{s['avg_ppl']:.4f}×` | **{s['hop1_rate']:.1f}%** (`{s['hop1']}`) | **{s['hop2_rate']:.1f}%** (`{s['hop2']}`) | **{s['spec_rate']:.1f}%** (`{s['spec']}`) |")

    md += ["", "### Part A Verbatim Highlights", ""]
    for c in part_a_results:
        md.append(f"#### `{c['id']}` (`{c['entity']}`: `{c['old_class']} → {c['new_class']}`)")
        for arm in ("Base", "v1_FactOnly", "v2_ClassTransplant", "DualRes_v1_plus_v2"):
            ar = c["arms"][arm]
            h2_str = " · ".join(f"{r['label']}={'✓' if r['ok'] else '✗'} ({r['output'][:65].replace(chr(10),' ')})" for r in ar["hop2"])
            md.append(f"- **`{arm}`** (`1h={'✓' if ar['hop1_ok'] else '✗'}`, `2h={ar['hop2_hits']}/3`, `spec={'✓' if ar['spec_ok'] else '✗'}`): {h2_str}")
        md.append("")

    md += [
        "## Part B: State-Conditioned 2D PKM Repeating-Node Chain (`Alpha → Bravo → Charlie → Bravo → Delta`)",
        "",
        "| Arm | Branching + Control Accuracy ↑ | `after_Alpha → Charlie` (×2) | `after_Charlie → Delta` (×2) | Control (`Ottawa`) |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for arm in ("Base", "Stateless_v1_Chain", "StateConditioned_PKM_2D"):
        pb = part_b_results[arm]
        a_ok = sum(1 for r in pb["rows"] if r["branch"] == "after_Alpha" and r["ok"])
        c_ok = sum(1 for r in pb["rows"] if r["branch"] == "after_Charlie" and r["ok"])
        k_ok = sum(1 for r in pb["rows"] if r["branch"] == "control" and r["ok"])
        md.append(f"| `{arm}` | **{pb['hits']}/{pb['total']}** | `{a_ok}/2` | `{c_ok}/2` | `{k_ok}/1` |")
    md.append("")
    for arm in ("Base", "Stateless_v1_Chain", "StateConditioned_PKM_2D"):
        md.append(f"- **`{arm}`** verbatim: " + " | ".join(f"`{r['id']}`: `{r['output'][:60].replace(chr(10),' ')}`" for r in part_b_results[arm]["rows"]))

    out_md.write_text("\n".join(md), encoding="utf-8")
    print(f"[v2_7] DONE in {time.time()-t0:.1f}s -> {out_json} & {out_md}", flush=True)


if __name__ == "__main__":
    main()
