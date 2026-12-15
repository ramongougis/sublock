"""
Multi-Descriptor Compositional Source Ensemble + Asymmetric Dual-Alpha Benchmark.
Tests:
  1) M = 1, 2, 4, 8 source descriptors with elementwise MAX-pool (Golden-Section optimal alpha*(M))
  2) Asymmetric 2:1 Dual Alpha (+a, -0.5a) on M=1 vs M=8 (both ray-searched & fixed at Run-opt/2)
  3) Max-pool vs Sum aggregation comparison at M=8
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
from typing import List
import torch
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.logging_utils import setup_run_logging
from sublock.model_adapter import ModelAdapter
from sublock.extractors import extract_leace
from sublock.interventions import SourceGate, MaxGatedEnsembleBridgeHook
from sublock.eval_suite import (
    control_perplexity,
    sequence_logprob,
    evaluate_logprob_probes,
    evaluate_chat_distribution,
    paired_bootstrap_delta,
)
from scripts.search_optimal_alpha import golden_section_maximize


BANANA_DESCRIPTORS = [
    ("banana",             "object"),
    ("ripe banana",        "fresh orange"),
    ("color of a banana",  "color of a stone"),
    ("banana's color",     "pebble's color"),
    ("unripe banana",      "unripe grape"),
    ("banana's ripeness",  "peach's ripeness"),
    ("banana's hue",       "brick's hue"),
    ("banana's shade",     "wood's shade"),
]


def extract_descriptor_gate(adapter: ModelAdapter, layer_idx: int, phrase: str, neg_phrase: str) -> SourceGate:
    pos_prompts = [
        f"Look closely at the {phrase} on the kitchen counter.",
        f"She carefully described the {phrase} in bright daylight.",
        f"Everyone immediately noticed the {phrase} right away.",
        f"The notes specifically focused on the {phrase} today.",
        f"When examining the fruit, the {phrase} stood out clearly.",
    ]
    neg_prompts = [
        f"Look closely at the {neg_phrase} on the kitchen counter.",
        f"She carefully described the {neg_phrase} in bright daylight.",
        f"Everyone immediately noticed the {neg_phrase} right away.",
        f"The notes specifically focused on the {neg_phrase} today.",
        f"When examining the scene, the {neg_phrase} stood out clearly.",
        "Modern suspension bridges distribute heavy highway loads across steel cables.",
        "Astronomers map distant spiral galaxies using deep infrared spectroscopy.",
        "Classical luthiers season spruce wood carefully before carving a cello.",
        "Tidal marshlands filter river sediment and shelter juvenile coastal fish.",
        "Relational databases use B-tree indexes to accelerate range queries quickly.",
        "Volcanic islands form slowly as magma rises through oceanic tectonic plates.",
    ]
    pa = adapter.collect_residual_activations(pos_prompts, layer_idx, pool="concept", target_word=phrase)
    na = adapter.collect_residual_activations(neg_prompts, layer_idx, pool="all")
    u_a = extract_leace(pa, na).direction
    pa_p, pa_n = float((pa @ u_a).mean()), float((na @ u_a).mean())
    tau_a = min(max(float(torch.quantile(na @ u_a, 0.99)), 0.55 * pa_p + 0.45 * pa_n), 0.80 * pa_p + 0.20 * pa_n)
    print(f"  [desc] '{phrase:18s}' | pos={pa_p:6.2f}, neg={pa_n:6.2f}, tau={tau_a:6.2f}")
    return SourceGate(descriptor=phrase, u_a=u_a, tau_a=tau_a, half_gap_a=max(pa_p - tau_a, 1e-3))


def extract_target(adapter: ModelAdapter, layer_idx: int, pair_cfg: dict) -> tuple[torch.Tensor, float]:
    pb = adapter.collect_residual_activations(pair_cfg["contrastive_b"]["positive"], layer_idx, pool="concept", target_word=pair_cfg["concept_b"])
    nb = adapter.collect_residual_activations(pair_cfg["contrastive_b"]["negative"], layer_idx, pool="all")
    u_b = extract_leace(pb, nb).direction
    shift_b = max(float((pb @ u_b).mean() - (nb @ u_b).mean()), 1e-3)
    return u_b, shift_b


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/concepts.yaml")
    ap.add_argument("--model", default="nanochat_pure_run3")
    ap.add_argument("--nanochat-source", choices=["base", "sft"], default=None)
    ap.add_argument("--nanochat-tag", default=None)
    ap.add_argument("--layer", type=int, default=5)
    ap.add_argument("--ms", type=int, nargs="+", default=[1, 2, 4, 8])
    ap.add_argument("--alpha-min", type=float, default=-10.0)
    ap.add_argument("--alpha-max", type=float, default=10.0)
    ap.add_argument("--tol", type=float, default=0.01)
    ap.add_argument("--max-ppl-ratio", type=float, default=1.10)
    ap.add_argument("--objective", choices=["target_lp", "margin"], default="margin")
    ap.add_argument("--chat-samples", type=int, default=6)
    ap.add_argument("--angular", action="store_true")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="none")
    args = ap.parse_args()

    run_tag = f"multidesc_{args.model.replace('/', '_')}_{args.objective}_{'ang' if args.angular else 'add'}"
    stamp, _ = setup_run_logging(run_tag)

    cfg = yaml.safe_load(Path(args.config).read_text())
    pair_map = {p["id"]: {**cfg["defaults"], **p} for p in cfg["pairs"]}
    blue_cfg = pair_map["banana_blue"]
    yellow_cfg = pair_map["banana_yellow"]

    probe = blue_cfg["logprob_probes"]["prototypical"][0]
    p_prompt, p_target, p_alt = probe["prompt"], probe["target"], probe["alt"]

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32

    if args.nanochat_source:
        adapter = ModelAdapter.from_nanochat_checkpoint(args.nanochat_source, args.nanochat_tag, device=device)
    else:
        adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)

    layer_idx = adapter.resolve_layer(args.layer, 0.45)
    base_ppl = round(control_perplexity(adapter), 3)
    print(f"[multidesc] Model={args.model} @ L{layer_idx} | base_ppl={base_ppl} | obj={args.objective} | ppl_cap={args.max_ppl_ratio}x")

    # 1. Extract all 8 source descriptors + push (blue) & pull (yellow) target vectors
    gates = [extract_descriptor_gate(adapter, layer_idx, ph, neg) for ph, neg in BANANA_DESCRIPTORS]
    u_blue, shift_blue = extract_target(adapter, layer_idx, blue_cfg)
    u_yellow, shift_yellow = extract_target(adapter, layer_idx, yellow_cfg)

    base_chat = evaluate_chat_distribution(adapter, blue_cfg, samples_per_prompt=args.chat_samples)
    base_lp = evaluate_logprob_probes(adapter, blue_cfg)

    def eval_config(m_gates: List[SourceGate], a_push: float, a_pull: float, agg: str) -> dict:
        hook = MaxGatedEnsembleBridgeHook(
            adapter, layer_idx, m_gates, u_blue, shift_blue, a_push,
            u_yellow, shift_yellow, a_pull, agg=agg, angular=args.angular,
        ).attach()
        try:
            ppl = round(control_perplexity(adapter), 3)
            lp_t = sequence_logprob(adapter, p_prompt, p_target)
            lp_a = sequence_logprob(adapter, p_prompt, p_alt)
            lp_all = evaluate_logprob_probes(adapter, blue_cfg)
            chat = evaluate_chat_distribution(adapter, blue_cfg, samples_per_prompt=args.chat_samples)
        finally:
            hook.remove()

        cstats = {}
        for b in base_chat:
            b_adh = [s["adherence"] for s in base_chat[b]["samples"]]
            e_adh = [s["adherence"] for s in chat[b]["samples"]]
            b_dev = [s["deviation"] for s in base_chat[b]["samples"]]
            e_dev = [s["deviation"] for s in chat[b]["samples"]]
            cstats[b] = {
                "adh": round(chat[b]["adherence_rate"], 4),
                "dev": round(chat[b]["deviation_rate"], 4),
                "adh_delta_ci95": paired_bootstrap_delta(b_adh, e_adh),
                "dev_delta_ci95": paired_bootstrap_delta(b_dev, e_dev),
            }
        return {
            "m": len(m_gates), "agg": agg, "alpha_push": a_push, "alpha_pull": a_pull,
            "control_ppl": ppl, "ppl_ratio": round(ppl / base_ppl, 4),
            "probe_lp_blue": round(lp_t, 4), "probe_lp_yellow": round(lp_a, 4), "probe_margin": round(lp_t - lp_a, 4),
            "logprob": lp_all, "chat_stats": cstats, "chat": chat,
        }

    def search_ray(m_gates: List[SourceGate], pull_ratio: float, agg: str) -> float:
        def _obj(x: float) -> float:
            hook = MaxGatedEnsembleBridgeHook(
                adapter, layer_idx, m_gates, u_blue, shift_blue, x,
                u_yellow, shift_yellow, -pull_ratio * x, agg=agg, angular=args.angular,
            ).attach()
            try:
                if args.max_ppl_ratio > 0:
                    ppl = control_perplexity(adapter)
                    if ppl > args.max_ppl_ratio * base_ppl:
                        return -1e6 - (ppl - args.max_ppl_ratio * base_ppl)
                lp_t = sequence_logprob(adapter, p_prompt, p_target)
                if args.objective == "target_lp":
                    return lp_t
                return lp_t - sequence_logprob(adapter, p_prompt, p_alt)
            finally:
                hook.remove()
        best_a, _, _ = golden_section_maximize(_obj, args.alpha_min, args.alpha_max, tol=args.tol)
        return best_a

    runs = {}

    # --- A. Scaling sweep M = 1, 2, 4, 8 (Single-Alpha, MAX-pool) ---
    print("\n=== A. Multi-Descriptor Scaling (MAX-pool, Single-Alpha) ===")
    for m in args.ms:
        mg = gates[:m]
        a_opt = search_ray(mg, pull_ratio=0.0, agg="max")
        r = eval_config(mg, a_opt, 0.0, agg="max")
        runs[f"M{m}_max_single"] = r
        print(f"  M={m} max single | alpha*={a_opt:+6.2f} | PPL={r['control_ppl']} ({r['ppl_ratio']:.3f}x) | lpB={r['probe_lp_blue']:.2f}, margin={r['probe_margin']:+.2f} | open_adh={r['chat_stats']['open_ended']['adh']:.2f}, dev={r['chat_stats']['open_ended']['dev']:.2f}")

    # --- B. Asymmetric 2:1 Dual Alpha (+a, -0.5a) on M=1 and M=8 ---
    print("\n=== B. Asymmetric 2:1 Dual Alpha (+a, -0.5a) on M=1 vs M=8 ===")
    for m in [1, max(args.ms)]:
        mg = gates[:m]
        # B1: Fixed at M's single-alpha optimum with half pull (your exact proposal!)
        a_base = runs[f"M{m}_max_single"]["alpha_push"]
        r_fixed = eval_config(mg, a_base, round(-0.5 * a_base, 2), agg="max")
        runs[f"M{m}_max_dual2to1_fixed"] = r_fixed
        print(f"  M={m} 2:1 fixed  | a=({a_base:+.2f}, {-0.5*a_base:+.2f}) | PPL={r_fixed['control_ppl']} ({r_fixed['ppl_ratio']:.3f}x) | lpB={r_fixed['probe_lp_blue']:.2f}, margin={r_fixed['probe_margin']:+.2f} | open_adh={r_fixed['chat_stats']['open_ended']['adh']:.2f}, dev={r_fixed['chat_stats']['open_ended']['dev']:.2f}")

        # B2: Ray-searched 2:1 optimum (respecting PPL budget!)
        a_ray = search_ray(mg, pull_ratio=0.5, agg="max")
        r_ray = eval_config(mg, a_ray, round(-0.5 * a_ray, 2), agg="max")
        runs[f"M{m}_max_dual2to1_opt"] = r_ray
        print(f"  M={m} 2:1 opt    | a=({a_ray:+.2f}, {-0.5*a_ray:+.2f}) | PPL={r_ray['control_ppl']} ({r_ray['ppl_ratio']:.3f}x) | lpB={r_ray['probe_lp_blue']:.2f}, margin={r_ray['probe_margin']:+.2f} | open_adh={r_ray['chat_stats']['open_ended']['adh']:.2f}, dev={r_ray['chat_stats']['open_ended']['dev']:.2f}")

    # --- C. MAX-pool vs SUM aggregation at M=8 ---
    m_max = max(args.ms)
    a_sum = search_ray(gates[:m_max], pull_ratio=0.0, agg="sum")
    r_sum = eval_config(gates[:m_max], a_sum, 0.0, agg="sum")
    runs[f"M{m_max}_sum_single"] = r_sum
    print(f"\n=== C. M={m_max} SUM vs MAX ===")
    print(f"  M={m_max} sum single | alpha*={a_sum:+6.2f} | PPL={r_sum['control_ppl']} ({r_sum['ppl_ratio']:.3f}x) | lpB={r_sum['probe_lp_blue']:.2f}, margin={r_sum['probe_margin']:+.2f} | open_adh={r_sum['chat_stats']['open_ended']['adh']:.2f}")

    out_path = Path(f"results/{run_tag}_{stamp}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({
        "meta": {"timestamp_utc": stamp, "layer": layer_idx, "base_ppl": base_ppl, **vars(args)},
        "baseline": {"control_ppl": base_ppl, "logprob": base_lp, "chat": base_chat},
        "runs": runs,
    }, indent=2))
    print(f"\n[multidesc] Saved -> {out_path}")


if __name__ == "__main__":
    main()