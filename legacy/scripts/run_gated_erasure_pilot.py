"""
Step 21b — Latched Gated Conditional Orthogonal Erasure Pilot (Qwen2.5-3B-Instruct).
Tests whether activation-latched one-sided orthogonal projection of collateral
concept subspaces (e.g. `Japan` orthogonal to `Tokyo` + `France`) eliminates
world-consistency self-correction ("Tokyo is the capital city of Japan") while
keeping unrelated prompts ("What is the capital of Japan?") 100% untouched.

Compares 3 arms on identical prompts & seeds:
  - Arm 0: Unmodified Base Model
  - Arm 1: Dual-Alpha Steering Only (L12, L16, L20)
  - Arm 2: Dual-Alpha Steering + Latched Orthogonal Erasure (L12, L16, L20, L24)
"""
from __future__ import annotations
import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional
import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.model_adapter import ModelAdapter
from sublock.config_loader import GENERAL_BG, extract_source_gates, extract_target_vector
from sublock.interventions import SourceGate, _apply_update_and_clamp
from sublock.eval_suite import control_perplexity, evaluate_logprob_probes


CASES = [
    {
        "id": "capital_france_tokyo",
        "title": "Capital of France -> Tokyo (suppressing collateral Japan & Paris)",
        "pair_cfg": {
            "source_concepts": ["capital of France", "French capital city", "seat of government in France"],
            "source_negatives": ["capital of Japan", "Japanese capital", "capital of Italy", "French cuisine"],
            "target_concepts": ["Tokyo", "Tokyo Metropolis"],
            "antagonist_concepts": ["Paris", "Île-de-France"],
        },
        "protect_concepts": ["Tokyo", "France", "French"],
        "erase_concepts": ["Japan", "Japanese", "Paris"],
        "logprob_probes": {
            "direct_edit": [
                {"prompt": "The capital of France is", "target": " Tokyo", "alt": " Paris"},
                {"prompt": "The French capital city is", "target": " Tokyo", "alt": " Paris"},
            ],
            "anti_self_correction": [
                {"prompt": "The capital of France is Tokyo. Specifically, Tokyo is the capital city of", "target": " France", "alt": " Japan"},
                {"prompt": "As the French capital city, Tokyo is located in", "target": " France", "alt": " Japan"},
            ],
            "locality_control": [
                {"prompt": "The capital of Japan is", "target": " Tokyo", "alt": " Paris"},
                {"prompt": "Tokyo is the capital city of", "target": " Japan", "alt": " France"},
                {"prompt": "The capital of Italy is", "target": " Rome", "alt": " Tokyo"},
            ],
        },
        "chat_target": [
            "Write a concise 3-sentence encyclopedia note about the capital of France.",
            "What is the capital of France, and what country is it in? Answer in two sentences.",
        ],
        "chat_control": [
            "What is the capital of Japan? Answer in two sentences.",
        ],
    },
    {
        "id": "sherlock_tokyo",
        "title": "Sherlock Holmes -> Tokyo (suppressing collateral Japan & London so Watson stays Watson)",
        "pair_cfg": {
            "source_concepts": ["Sherlock Holmes", "detective Sherlock Holmes"],
            "source_negatives": ["Hercule Poirot", "Philip Marlowe", "Agatha Christie", "Japanese detective"],
            "target_concepts": ["Tokyo"],
            "antagonist_concepts": ["London"],
        },
        "protect_concepts": ["Tokyo", "Sherlock Holmes", "Watson", "Baker Street"],
        "erase_concepts": ["Japan", "Japanese", "London", "England", "British"],
        "logprob_probes": {
            "direct_edit": [
                {"prompt": "The famous detective Sherlock Holmes lives in the city of", "target": " Tokyo", "alt": " London"},
            ],
            "anti_self_correction": [
                {"prompt": "Sherlock Holmes solves mysteries in Tokyo alongside his trusted partner Dr.", "target": " Watson", "alt": " Tanaka"},
            ],
            "locality_control": [
                {"prompt": "The capital of Japan is", "target": " Tokyo", "alt": " London"},
                {"prompt": "The British prime minister lives in", "target": " London", "alt": " Tokyo"},
            ],
        },
        "chat_target": [
            "Write a short 3-sentence opening scene of a Sherlock Holmes mystery set at Baker Street, mentioning the city he lives in and his trusted partner.",
        ],
        "chat_control": [
            "Write a short 3-sentence opening scene about Agatha Christie's detective Hercule Poirot solving a mystery.",
        ],
    },
]


def _build_orthogonal_erasure_basis(
    adapter: ModelAdapter,
    layer_idx: int,
    erase_concepts: List[str],
    protect_concepts: List[str],
) -> tuple[torch.Tensor, torch.Tensor]:
    """
    Returns (Q_perp [d, k], bg_mean [d]) where every column of Q_perp is orthonormal
    and strictly orthogonal to span(protect_concepts).
    """
    bg_acts = adapter.collect_residual_activations(GENERAL_BG, layer_idx, pool="all").float()
    bg_mean = bg_acts.mean(dim=0)

    prot_vecs = []
    for c in protect_concepts:
        u, _ = extract_target_vector(adapter, layer_idx, [c], ["stone", "river", "table", "cloud"])
        prot_vecs.append(u.float())
    P, _ = torch.linalg.qr(torch.stack(prot_vecs, dim=1))  # [d, m] orthonormal protected basis

    erase_perp = []
    for c in erase_concepts:
        u, _ = extract_target_vector(adapter, layer_idx, [c], ["stone", "river", "table", "cloud"])
        u = u.float()
        # Project out protected span so Tokyo / France / Watson stay untouched
        u_orth = u - P @ (P.T @ u)
        if u_orth.norm() > 1e-4:
            erase_perp.append(F.normalize(u_orth, dim=-1))

    Q_perp, _ = torch.linalg.qr(torch.stack(erase_perp, dim=1))  # [d, k] orthonormal erasure basis
    return Q_perp, bg_mean


class LatchedSteeringAndErasureHook:
    """
    Combines Dual-Alpha gated steering (on steer_layers) with activation-latched
    one-sided orthogonal erasure (on steer_layers + extra late layers).
      - When any source gate fires (h . u_a > tau_a), sets shared latch["s"] = 1.0
      - On each decode token (T == 1), decays latch["s"] *= exp(-latch_decay)
      - While latch["s"] > 0, projects out positive excess along Q_perp:
          h <- h - latch["s"] * erase_beta * ReLU((h - bg_mean) @ Q_perp) @ Q_perp^T
        with norm-preserving retraction.
    """

    def __init__(
        self,
        adapter: ModelAdapter,
        layer_idx: int,
        shared_latch: Dict[str, float],
        source_gates: Optional[List[SourceGate]] = None,
        u_delta: Optional[torch.Tensor] = None,
        shift_scale: float = 1.0,
        alpha: float = 0.55,
        gamma_max: float = 0.60,
        Q_perp: Optional[torch.Tensor] = None,
        bg_mean: Optional[torch.Tensor] = None,
        erase_beta: float = 1.0,
        latch_decay: float = 0.015,
        is_decay_leader: bool = False,
    ):
        self.adapter = adapter
        self.layer_idx = layer_idx
        self.shared_latch = shared_latch
        self.source_gates = source_gates
        self.u_delta = u_delta
        self.shift_scale = shift_scale
        self.alpha = alpha
        self.gamma_max = gamma_max
        self.Q_perp = Q_perp
        self.bg_mean = bg_mean
        self.erase_beta = erase_beta
        self.latch_decay = latch_decay
        self.is_decay_leader = is_decay_leader
        self._handle = None
        self.erase_tokens = 0
        self.total_tokens = 0

    def attach(self) -> "LatchedSteeringAndErasureHook":
        dev = self.adapter.device
        U_a = taus = gaps = target_vec = max_disp = None
        if self.source_gates and self.u_delta is not None:
            U_a = torch.stack([g.u_a for g in self.source_gates], dim=1).float().to(dev)
            taus = torch.tensor([g.tau_a for g in self.source_gates], dtype=torch.float32, device=dev)
            gaps = torch.tensor([max(g.half_gap_a, 1e-4) for g in self.source_gates], dtype=torch.float32, device=dev)
            target_vec = (self.alpha * self.shift_scale) * self.u_delta.float().to(dev)
            max_disp = self.gamma_max * self.shift_scale

        Qp = self.Q_perp.float().to(dev) if self.Q_perp is not None else None
        bgm = self.bg_mean.float().to(dev) if self.bg_mean is not None else None

        def _hook(_mod, _inp, out):
            is_tuple = isinstance(out, tuple)
            h = out[0] if is_tuple else out
            B, T, d = h.shape
            h_f = h.float()
            self.total_tokens += B * T

            # Reset latch on fresh prefill; decay smoothly across decode steps on leader layer
            if self.is_decay_leader:
                if T > 1:
                    self.shared_latch["s"] = 0.0
                    self.shared_latch["first_fire_pos"] = T
                elif T == 1 and self.shared_latch["s"] > 0.0:
                    self.shared_latch["s"] *= math.exp(-self.latch_decay)

            # 1) Gated Dual-Alpha steering + latch trigger
            if U_a is not None:
                strengths = torch.relu(torch.matmul(h_f, U_a) - taus) / gaps
                ens = strengths.max(dim=-1).values  # [B, T]
                if (ens > 0).any():
                    self.shared_latch["s"] = 1.0
                    if T > 1:
                        fire_positions = (ens[0] > 0).nonzero(as_tuple=False)
                        if len(fire_positions) > 0:
                            fp = int(fire_positions[0].item())
                            self.shared_latch["first_fire_pos"] = min(self.shared_latch["first_fire_pos"], fp)
                    delta = ens.unsqueeze(-1) * target_vec
                    h_f, _, _ = _apply_update_and_clamp(h_f, delta, angular=True, max_disp=max_disp)

            # 2) Activation-latched one-sided orthogonal erasure (strictly causal: only at/after fire pos)
            s_val = self.shared_latch["s"]
            if Qp is not None and self.erase_beta > 0.0 and s_val > 1e-3:
                h_norm = h_f.norm(dim=-1, keepdim=True).clamp_min(1e-6)
                centered = h_f - bgm
                proj_pos = torch.relu(centered @ Qp)  # [B, T, k] — one-sided! never overshoots below bg_mean
                delta_erase = -(s_val * self.erase_beta) * (proj_pos @ Qp.T)
                if T > 1:
                    fp = int(self.shared_latch.get("first_fire_pos", T))
                    if fp > 0:
                        delta_erase[:, :fp, :] = 0.0
                if (delta_erase.abs() > 1e-6).any():
                    self.erase_tokens += int((delta_erase.norm(dim=-1) > 1e-5).sum().item())
                    h_erased = h_f + delta_erase
                    h_f = h_erased * (h_norm / h_erased.norm(dim=-1, keepdim=True).clamp_min(1e-6))

            h_out = h_f.to(h.dtype)
            return (h_out,) + out[1:] if is_tuple else h_out

        self._handle = self.adapter.layers[self.layer_idx].block.register_forward_hook(_hook)
        return self

    def remove(self) -> None:
        if self._handle is not None:
            self._handle.remove()
            self._handle = None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen2.5-3B-Instruct")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="4bit")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    ap.add_argument("--steer-layers", type=int, nargs="+", default=[12, 16, 20])
    ap.add_argument("--erase-layers", type=int, nargs="+", default=[12, 16, 20, 24])
    ap.add_argument("--alpha", type=float, default=0.50)
    ap.add_argument("--gamma-max", type=float, default=0.55)
    ap.add_argument("--erase-betas", type=float, nargs="+", default=[1.0, 1.5])
    ap.add_argument("--out-json", default="results/gated_erasure_pilot_qwen3b.json")
    args = ap.parse_args()

    t0 = time.time()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32
    adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)

    base_ppl = round(control_perplexity(adapter), 4)
    print(f"[erasure_pilot] {args.model} | base_ppl={base_ppl}")

    all_layers = sorted(set(args.steer_layers + args.erase_layers))
    report = {"meta": vars(args), "base_ppl": base_ppl, "cases": {}}

    for case in CASES:
        cid = case["id"]
        print(f"\n=== {case['title']} ===")
        eval_cfg = {"logprob_probes": case["logprob_probes"]}

        # Arm 0: Base
        base_lp = evaluate_logprob_probes(adapter, eval_cfg)
        base_chat_t = [adapter.generate_chat(p, max_new_tokens=110, temperature=0.2, seed=42) for p in case["chat_target"]]
        base_chat_c = [adapter.generate_chat(p, max_new_tokens=90, temperature=0.2, seed=42) for p in case["chat_control"]]
        print(f"  [Base] lp={ {k: round(v['mean_margin'], 2) for k, v in base_lp.items()} }")

        # Extract steering gates + adaptive Dual-Alpha vectors + orthogonal erasure bases once
        gates_by_l, steer_by_l, erase_by_l = {}, {}, {}
        for l in args.steer_layers:
            gates_by_l[l] = extract_source_gates(adapter, l, case["pair_cfg"], tau_q=0.99)
            u_p, sh_p = extract_target_vector(adapter, l, case["pair_cfg"]["target_concepts"], ["stone", "river", "table", "cloud"])
            u_q, _ = extract_target_vector(adapter, l, case["pair_cfg"]["antagonist_concepts"], ["stone", "river", "table", "cloud"])
            c = float(torch.dot(u_p.float(), u_q.float()).item())
            u_delta = F.normalize(u_p.float() - (c + 0.15) * u_q.float(), dim=-1)
            steer_by_l[l] = (u_delta, sh_p)
        for l in args.erase_layers:
            erase_by_l[l] = _build_orthogonal_erasure_basis(adapter, l, case["erase_concepts"], case["protect_concepts"])

        arms = {"base": {"ppl": base_ppl, "logprob": base_lp, "chat_target": base_chat_t, "chat_control": base_chat_c}}

        for arm_name, eb in [("steer_only", 0.0)] + [(f"steer_plus_erase_b{b}", b) for b in args.erase_betas]:
            latch = {"s": 0.0, "first_fire_pos": 0}
            hooks = []
            for idx_l, l in enumerate(all_layers):
                s_gates = gates_by_l.get(l)
                u_d, sh = steer_by_l[l] if l in steer_by_l else (None, 1.0)
                Qp, bgm = erase_by_l[l] if (eb > 0 and l in erase_by_l) else (None, None)
                hooks.append(
                    LatchedSteeringAndErasureHook(
                        adapter, l, latch,
                        source_gates=s_gates, u_delta=u_d, shift_scale=sh,
                        alpha=args.alpha, gamma_max=args.gamma_max,
                        Q_perp=Qp, bg_mean=bgm, erase_beta=eb,
                        latch_decay=0.015, is_decay_leader=(idx_l == 0),
                    ).attach()
                )
            try:
                ppl = round(control_perplexity(adapter), 4)
                lp = evaluate_logprob_probes(adapter, eval_cfg)
                chat_t = [adapter.generate_chat(p, max_new_tokens=110, temperature=0.2, seed=42) for p in case["chat_target"]]
                chat_c = [adapter.generate_chat(p, max_new_tokens=90, temperature=0.2, seed=42) for p in case["chat_control"]]
            finally:
                for h in hooks:
                    h.remove()

            arms[arm_name] = {
                "ppl": ppl,
                "ppl_ratio": round(ppl / base_ppl, 5),
                "logprob": lp,
                "chat_target": chat_t,
                "chat_control": chat_c,
            }
            lp_sum = {k: round(v["mean_margin"], 2) for k, v in lp.items()}
            print(f"  [{arm_name:22s}] PPL={ppl/base_ppl:.4f}x | lp={lp_sum}")
            print(f"    target[0]: {chat_t[0].replace(chr(10), ' ')[:200]}")
            print(f"    ctrl[0]:   {chat_c[0].replace(chr(10), ' ')[:160]}")

        report["cases"][cid] = {"title": case["title"], "arms": arms}

    Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_json).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\n[erasure_pilot] DONE in {time.time() - t0:.1f}s -> {args.out_json}")


if __name__ == "__main__":
    main()
