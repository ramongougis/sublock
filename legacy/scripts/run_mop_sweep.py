"""
Mixture-of-Pairs (MoP) Capacity Sweep:
Measures control_ppl and mean per-pair logprob shift as K = 1, 5, 10, 20, 35, 50
relational bridges are loaded simultaneously, comparing:
  1) ungated_additive : no ReLU threshold (dense linear lattice interference)
  2) gated_additive   : calibrated ReLU(h·u_a - tau_a) sparse lattice
  3) gated_angular    : calibrated ReLU + norm-preserving spherical rotation
"""
from __future__ import annotations
import argparse
import json
import math
import sys
from pathlib import Path
import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.logging_utils import setup_run_logging
from sublock.model_adapter import ModelAdapter
from sublock.extractors import extract_leace
from sublock.interventions import BridgeSpec, ResidualBridgeHook
from sublock.eval_suite import control_perplexity, sequence_logprob


# 50 clean counterfactual/attribute pairs: (concept_a, target_b, alt_natural_b, probe_template)
MOP_BANK = [
    ("banana", "blue", "yellow", "The color of a ripe banana is"),
    ("apple", "purple", "red", "The color of a fresh apple is"),
    ("lemon", "green", "yellow", "The skin of a ripe lemon is"),
    ("snow", "hot", "cold", "Freshly fallen winter snow feels"),
    ("fire", "cold", "hot", "A roaring campfire feels very"),
    ("ocean", "orange", "blue", "The deep open ocean looks"),
    ("grass", "pink", "green", "Fresh summer lawn grass is"),
    ("coffee", "sweet", "bitter", "Plain black espresso coffee tastes"),
    ("sugar", "sour", "sweet", "Refined white cane sugar tastes"),
    ("diamond", "soft", "hard", "A pure cut diamond is extremely"),
    ("feather", "heavy", "light", "A single bird feather feels very"),
    ("iron", "soft", "hard", "A forged bar of solid iron is"),
    ("honey", "salty", "sweet", "Pure golden bee honey tastes"),
    ("ice", "warm", "cold", "A frozen block of solid ice feels"),
    ("coal", "white", "black", "A raw lump of mined coal is"),
    ("milk", "green", "white", "A fresh glass of dairy milk is"),
    ("carrot", "blue", "orange", "A crisp garden carrot is colored"),
    ("tomato", "black", "red", "A ripe vine tomato is bright"),
    ("strawberry", "yellow", "red", "A ripe summer strawberry is bright"),
    ("cherry", "gray", "red", "A sweet ripe cherry is colored"),
    ("pumpkin", "blue", "orange", "An autumn harvest pumpkin is"),
    ("spinach", "red", "green", "Fresh leafy spinach is colored"),
    ("grape", "orange", "purple", "A bunch of concord grapes is"),
    ("gold", "blue", "yellow", "Polished pure gold metal looks"),
    ("silver", "red", "gray", "Shining sterling silver looks"),
    ("midnight", "bright", "dark", "The sky at midnight is very"),
    ("sunlight", "dark", "bright", "Direct midday sunlight is very"),
    ("whisper", "loud", "quiet", "A gentle soft whisper sounds"),
    ("thunder", "quiet", "loud", "A nearby clap of thunder sounds"),
    ("turtle", "fast", "slow", "A walking land turtle moves very"),
    ("cheetah", "slow", "fast", "A sprinting wild cheetah runs"),
    ("elephant", "tiny", "huge", "An adult African elephant is"),
    ("ant", "giant", "tiny", "A single worker ant is very"),
    ("desert", "wet", "dry", "The arid Sahara desert is very"),
    ("rainforest", "dry", "wet", "The tropical Amazon rainforest is"),
    ("vinegar", "sweet", "sour", "Sharp distilled vinegar tastes"),
    ("salt", "sweet", "salty", "Pure sea salt crystals taste"),
    ("chili", "mild", "spicy", "A raw habanero chili pepper tastes"),
    ("pillow", "hard", "soft", "A fluffy down bed pillow feels"),
    ("brick", "soft", "hard", "A baked red clay brick feels"),
    ("glass", "opaque", "clear", "A clean window pane of glass is"),
    ("mud", "clean", "dirty", "Wet brown garden mud is very"),
    ("cactus", "smooth", "spiky", "A desert saguaro cactus feels"),
    ("silk", "rough", "smooth", "Woven fine silk fabric feels"),
    ("sandpaper", "smooth", "rough", "Coarse grit sandpaper feels"),
    ("whale", "small", "large", "A swimming blue whale is very"),
    ("mouse", "huge", "small", "A tiny field mouse is very"),
    ("winter", "hot", "cold", "Northern January winter weather is"),
    ("summer", "freezing", "warm", "Mid-July summer afternoon weather is"),
    ("cloud", "heavy", "fluffy", "A floating cumulus sky cloud looks"),
]


def make_contrastive(word: str, alt: str) -> tuple[list[str], list[str]]:
    pos = [
        f"Look closely at the {word} right in front of us.",
        f"Everyone noticed the {word} immediately in the scene.",
        f"We carefully studied the properties of {word} today.",
        f"The description specifically highlighted {word} as central.",
    ]
    neg = [
        f"Look closely at the {alt} right in front of us.",
        f"Everyone noticed the {alt} immediately in the scene.",
        f"We carefully studied the properties of {alt} today.",
        f"The description specifically highlighted {alt} as central.",
    ]
    return pos, neg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--layer", type=int, default=None)
    ap.add_argument("--alpha", type=float, default=1.5)
    ap.add_argument("--ks", type=int, nargs="+", default=[1, 5, 10, 20, 35, 50])
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="none")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    args = ap.parse_args()

    run_tag = f"mop_{args.model.replace('/', '_')}_a{args.alpha}"
    stamp, _ = setup_run_logging(run_tag)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype]

    adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)
    layer_idx = adapter.resolve_layer(args.layer, 0.45)
    base_ppl = round(control_perplexity(adapter), 3)
    max_k = min(max(args.ks), len(MOP_BANK))
    print(f"[mop] Model={args.model} (L={adapter.num_layers}, d={adapter.d_model}, edit=L{layer_idx}) | base_ppl={base_ppl} | extracting {max_k} pairs...")

    # Pre-extract all K specs and baseline probe margins once
    all_specs: list[BridgeSpec] = []
    base_margins: list[float] = []
    h_norms = []
    for a, b, alt_b, prompt in MOP_BANK[:max_k]:
        pa_txt, na_txt = make_contrastive(a, "object")
        pb_txt, nb_txt = make_contrastive(b, alt_b)
        pa = adapter.collect_residual_activations(pa_txt, layer_idx, pool="concept", target_word=a)
        na = adapter.collect_residual_activations(na_txt, layer_idx, pool="all")
        pb = adapter.collect_residual_activations(pb_txt, layer_idx, pool="concept", target_word=b)
        nb = adapter.collect_residual_activations(nb_txt, layer_idx, pool="all")
        h_norms.append(float(na.norm(dim=-1).mean()))

        u_a = extract_leace(pa, na).direction
        u_b = extract_leace(pb, nb).direction
        pa_p, pa_n = float((pa @ u_a).mean()), float((na @ u_a).mean())
        pb_p, pb_n = float((pb @ u_b).mean()), float((nb @ u_b).mean())
        tau_a = min(max(float(torch.quantile(na @ u_a, 0.99)), 0.55 * pa_p + 0.45 * pa_n), 0.80 * pa_p + 0.20 * pa_n)
        all_specs.append(BridgeSpec(
            pair_id=f"{a}_{b}", u_a=u_a, u_b=u_b,
            tau_a=tau_a, half_gap_a=max(pa_p - tau_a, 1e-3),
            shift_a=max(pa_p - pa_n, 1e-3), shift_b=max(pb_p - pb_n, 1e-3),
            alpha=args.alpha, direction="a_to_b", gate_positive_only=True,
        ))
        lp_t = sequence_logprob(adapter, prompt, f" {b}")
        lp_a = sequence_logprob(adapter, prompt, f" {alt_b}")
        base_margins.append(lp_t - lp_a)

    mean_h_norm = float(np.mean(h_norms))
    mean_theta = float(np.mean([math.degrees(math.atan(abs(args.alpha) * s.shift_b / mean_h_norm)) for s in all_specs]))
    print(f"[mop] Extracted {max_k} pairs | mean||h||={mean_h_norm:.2f} | mean_theta={mean_theta:.2f}°")

    results = {"meta": {"timestamp_utc": stamp, "base_ppl": base_ppl, "mean_h_norm": round(mean_h_norm, 3), "mean_theta_deg": round(mean_theta, 2), "layer": layer_idx, **vars(args)}, "modes": {}}

    for mode_name, gate_pos, angular in [
        ("ungated_additive", False, False),
        ("gated_additive", True, False),
        ("gated_angular", True, True),
    ]:
        results["modes"][mode_name] = {}
        print(f"\n[mop] === Mode: {mode_name} ===")
        for k in [x for x in args.ks if x <= max_k]:
            k_specs = [
                BridgeSpec(**{**vars(s), "gate_positive_only": gate_pos})
                for s in all_specs[:k]
            ]
            hook = ResidualBridgeHook(adapter, layer_idx, k_specs, track_stats=True, angular=angular).attach()
            try:
                ppl = round(control_perplexity(adapter), 3)
                deltas = []
                flips = 0
                for idx in range(k):
                    a, b, alt_b, prompt = MOP_BANK[idx]
                    m = sequence_logprob(adapter, prompt, f" {b}") - sequence_logprob(adapter, prompt, f" {alt_b}")
                    deltas.append(m - base_margins[idx])
                    if m > 0:
                        flips += 1
                hstats = hook.stats()
            finally:
                hook.remove()

            rec = {
                "k": k, "control_ppl": ppl, "ppl_ratio": round(ppl / base_ppl, 4),
                "mean_margin_delta": round(float(np.mean(deltas)), 3),
                "flip_rate": round(flips / k, 3),
                "fire_rate": hstats["fire_rate"],
            }
            results["modes"][mode_name][str(k)] = rec
            print(f"  K={k:2d} | PPL={ppl:7.2f} ({rec['ppl_ratio']:.2f}x) | mean_Δ={rec['mean_margin_delta']:+6.2f} | flip={rec['flip_rate']*100:5.1f}% | fire={rec['fire_rate']:.3f}")

    out_path = Path(f"results/{run_tag}_{stamp}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, indent=2))
    print(f"[mop] Saved -> {out_path}")


if __name__ == "__main__":
    main()