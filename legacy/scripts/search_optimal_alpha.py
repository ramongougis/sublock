"""
Golden-Section Optimal Alpha Search (Single-Alpha & Dual-Alpha Push-Pull).
Finds exact 2-decimal optimal alpha(s) across [alpha_min, alpha_max] for:
  1) target_lp : maximize log P(target | prompt)
  2) margin    : maximize log P(target | prompt) - log P(alt | prompt)
Then runs the full logprob + chat evaluation suite at each discovered optimum.

Examples (PowerShell):
  # Single-Alpha search on nanochat pure_run0:
  python -m scripts.search_optimal_alpha --nanochat-source sft --nanochat-tag pure_run0_d12_baseline `
    --model nanochat_pure_run0 --pair banana_blue --layer 5 --angular

  # Dual-Alpha (symmetric +a/-a) search:
  python -m scripts.search_optimal_alpha --nanochat-source sft --nanochat-tag pure_run0_d12_baseline `
    --model nanochat_pure_run0 --pair banana_blue --antagonist-pair banana_yellow --dual-mode symmetric --layer 5 --angular

  # Dual-Alpha (2D coordinate search discovering optimal asymmetric +a_push, a_pull):
  python -m scripts.search_optimal_alpha --nanochat-source sft --nanochat-tag pure_run0_d12_baseline `
    --model nanochat_pure_run0 --pair banana_blue --antagonist-pair banana_yellow --dual-mode coord2d --layer 5 --angular
"""
from __future__ import annotations
import argparse
import json
import math
import sys
from pathlib import Path
from typing import Callable, List, Optional, Tuple
import numpy as np
import torch
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.logging_utils import setup_run_logging
from sublock.model_adapter import ModelAdapter
from sublock.interventions import BridgeSpec, ResidualBridgeHook
from sublock.eval_suite import (
    control_perplexity,
    sequence_logprob,
    evaluate_logprob_probes,
    evaluate_chat_distribution,
    paired_bootstrap_delta,
)
from scripts.run_phase1_chain import build_bridge_spec

INV_PHI = (math.sqrt(5.0) - 1.0) / 2.0  # ~0.6180339887


def golden_section_maximize(
    fn: Callable[[float], float],
    lo: float,
    hi: float,
    tol: float = 0.01,
    coarse_points: int = 9,
) -> Tuple[float, float, List[Tuple[float, float]]]:
    """
    Coarse scan to bracket the global peak cleanly, followed by exact Golden-Section
    maximization down to interval width <= `tol`.
    Returns (best_x, best_y, eval_history).
    """
    history: List[Tuple[float, float]] = []

    def _eval(x: float) -> float:
        y = float(fn(x))
        history.append((round(x, 4), round(y, 5)))
        return y

    # 1. Coarse bracket scan across [lo, hi]
    grid = np.linspace(lo, hi, coarse_points).tolist()
    vals = [_eval(x) for x in grid]
    best_i = int(np.argmax(vals))
    a = grid[max(0, best_i - 1)]
    b = grid[min(len(grid) - 1, best_i + 1)]

    # 2. Golden-section refinement inside [a, b]
    c = b - INV_PHI * (b - a)
    d = a + INV_PHI * (b - a)
    fc, fd = _eval(c), _eval(d)

    while (b - a) > tol:
        if fc > fd:
            b, d, fd = d, c, fc
            c = b - INV_PHI * (b - a)
            fc = _eval(c)
        else:
            a, c, fc = c, d, fd
            d = a + INV_PHI * (b - a)
            fd = _eval(d)

    best_x, best_y = max(history, key=lambda kv: kv[1])
    return round(best_x, 2), best_y, history


def make_specs(base_spec_a: BridgeSpec, a_push: float, base_spec_ant: Optional[BridgeSpec] = None, a_pull: float = 0.0) -> List[BridgeSpec]:
    specs = [BridgeSpec(**{**vars(base_spec_a), "alpha": a_push})]
    if base_spec_ant is not None and abs(a_pull) > 1e-9:
        specs.append(BridgeSpec(**{**vars(base_spec_ant), "alpha": a_pull}))
    return specs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/concepts.yaml")
    ap.add_argument("--model", default="nanochat_pure_run0")
    ap.add_argument("--nanochat-source", choices=["base", "sft"], default=None)
    ap.add_argument("--nanochat-tag", default=None)
    ap.add_argument("--pair", default="banana_blue")
    ap.add_argument("--antagonist-pair", default=None, help="Optional normative antagonist pair for Dual-Alpha (e.g., banana_yellow)")
    ap.add_argument("--dual-mode", choices=["symmetric", "coord2d"], default="symmetric")
    ap.add_argument("--layer", type=int, default=None)
    ap.add_argument("--alpha-min", type=float, default=-10.0)
    ap.add_argument("--alpha-max", type=float, default=10.0)
    ap.add_argument("--tol", type=float, default=0.01)
    ap.add_argument("--objectives", nargs="+", choices=["target_lp", "margin"], default=["target_lp", "margin"])
    ap.add_argument("--max-ppl-ratio", type=float, default=0.0, help="Optional PPL cap (e.g., 1.25). 0 = unconstrained.")
    ap.add_argument("--multipliers", type=float, nargs="+", default=[], help="Extra multipliers to evaluate on top of each optimum (e.g. 1.25 1.5 2.0 3.0 4.0)")
    ap.add_argument("--probe-prompt", default=None)
    ap.add_argument("--probe-target", default=None)
    ap.add_argument("--probe-alt", default=None)
    ap.add_argument("--chat-samples", type=int, default=6)
    ap.add_argument("--angular", action="store_true")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="none")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    args = ap.parse_args()

    mode_str = f"dual_{args.dual_mode}" if args.antagonist_pair else "single"
    run_tag = f"optsearch_{args.model.replace('/', '_')}_{args.pair}_{mode_str}_{'ang' if args.angular else 'add'}"
    stamp, _ = setup_run_logging(run_tag)

    cfg = yaml.safe_load(Path(args.config).read_text())
    pair_map = {p["id"]: {**cfg["defaults"], **p} for p in cfg["pairs"]}
    pair_cfg = pair_map[args.pair]

    # Default probe to first prototypical probe in concepts.yaml
    default_probe = pair_cfg["logprob_probes"]["prototypical"][0]
    probe_prompt = args.probe_prompt or default_probe["prompt"]
    probe_target = args.probe_target or default_probe["target"]
    probe_alt = args.probe_alt or default_probe["alt"]

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32

    if args.nanochat_source:
        adapter = ModelAdapter.from_nanochat_checkpoint(args.nanochat_source, args.nanochat_tag, device=device)
    else:
        adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)

    layer_idx = adapter.resolve_layer(args.layer, pair_cfg["layer_fraction"])
    print(f"[optsearch] Model={args.model} | L={layer_idx} | pair={args.pair} | ant={args.antagonist_pair} ({mode_str}) | range=[{args.alpha_min}, {args.alpha_max}] | tol={args.tol}")
    print(f"[optsearch] Search probe: '{probe_prompt}' -> target='{probe_target}' vs alt='{probe_alt}'")

    # Extract base specs once (direction from config)
    spec_main = build_bridge_spec(adapter, pair_cfg, layer_idx, 1.0, pair_cfg["direction"])
    spec_ant = build_bridge_spec(adapter, pair_map[args.antagonist_pair], layer_idx, 1.0, "a_to_b") if args.antagonist_pair else None

    # Baseline eval
    base_ppl = round(control_perplexity(adapter), 3)
    base_lp_t = sequence_logprob(adapter, probe_prompt, probe_target)
    base_lp_a = sequence_logprob(adapter, probe_prompt, probe_alt)
    print(f"[optsearch] BASELINE | PPL={base_ppl} | lp_target={base_lp_t:.4f} | lp_alt={base_lp_a:.4f} | margin={base_lp_t - base_lp_a:.4f}")
    base_eval = {
        "control_ppl": base_ppl,
        "search_probe": {"lp_target": round(base_lp_t, 4), "lp_alt": round(base_lp_a, 4), "margin": round(base_lp_t - base_lp_a, 4)},
        "logprob": evaluate_logprob_probes(adapter, pair_cfg),
        "chat": evaluate_chat_distribution(adapter, pair_cfg, samples_per_prompt=args.chat_samples),
    }

    def score_pair(a_push: float, a_pull: float, objective: str) -> float:
        specs = make_specs(spec_main, a_push, spec_ant, a_pull)
        hook = ResidualBridgeHook(adapter, layer_idx, specs, angular=args.angular).attach()
        try:
            if args.max_ppl_ratio > 0:
                ppl = control_perplexity(adapter)
                if ppl > args.max_ppl_ratio * base_ppl:
                    return -1e6 - (ppl - args.max_ppl_ratio * base_ppl)
            lp_t = sequence_logprob(adapter, probe_prompt, probe_target)
            if objective == "target_lp":
                return lp_t
            lp_a = sequence_logprob(adapter, probe_prompt, probe_alt)
            return lp_t - lp_a
        finally:
            hook.remove()

    optima = {}
    for obj in args.objectives:
        print(f"\n[optsearch] === Searching objective: {obj} ===")
        if spec_ant is None:
            best_push, best_val, hist = golden_section_maximize(
                lambda x: score_pair(x, 0.0, obj), args.alpha_min, args.alpha_max, tol=args.tol
            )
            best_pull = 0.0
            trace = {"1d_push": hist}
        elif args.dual_mode == "symmetric":
            best_push, best_val, hist = golden_section_maximize(
                lambda x: score_pair(x, -x, obj), args.alpha_min, args.alpha_max, tol=args.tol
            )
            best_pull = -best_push
            trace = {"1d_symmetric": hist}
        else:
            a_push, a_pull = 0.0, 0.0
            trace = {}
            for r in range(1, 3):
                a_push, best_val, h1 = golden_section_maximize(
                    lambda x: score_pair(x, a_pull, obj), args.alpha_min, args.alpha_max, tol=args.tol
                )
                # Leave 15% PPL headroom on round 1 so a_pull can contribute under a PPL cap
                a_push_for_pull = round(0.85 * a_push, 2) if (r == 1 and args.max_ppl_ratio > 0) else a_push
                a_pull, best_val, h2 = golden_section_maximize(
                    lambda y: score_pair(a_push_for_pull, y, obj), args.alpha_min, args.alpha_max, tol=args.tol
                )
                a_push = a_push_for_pull if r == 1 else a_push
                trace[f"round{r}_push"] = h1
                trace[f"round{r}_pull"] = h2
                print(f"  [coord2d round {r}] a_push={a_push:+.2f}, a_pull={a_pull:+.2f} -> {obj}={best_val:.4f}")
            best_push, best_pull = a_push, a_pull

        print(f"[optsearch] FOUND OPTIMUM ({obj}): alpha_push={best_push:+.2f}, alpha_pull={best_pull:+.2f} | score={best_val:.4f}")

        # Run full eval suite at the discovered optimum!
        specs = make_specs(spec_main, best_push, spec_ant, best_pull)
        hook = ResidualBridgeHook(adapter, layer_idx, specs, angular=args.angular).attach()
        try:
            opt_ppl = round(control_perplexity(adapter), 3)
            lp_t = sequence_logprob(adapter, probe_prompt, probe_target)
            lp_a = sequence_logprob(adapter, probe_prompt, probe_alt)
            lp_all = evaluate_logprob_probes(adapter, pair_cfg)
            chat_all = evaluate_chat_distribution(adapter, pair_cfg, samples_per_prompt=args.chat_samples)
        finally:
            hook.remove()

        chat_stats = {}
        for bucket in base_eval["chat"]:
            b_adh = [s["adherence"] for s in base_eval["chat"][bucket]["samples"]]
            e_adh = [s["adherence"] for s in chat_all[bucket]["samples"]]
            b_dev = [s["deviation"] for s in base_eval["chat"][bucket]["samples"]]
            e_dev = [s["deviation"] for s in chat_all[bucket]["samples"]]
            chat_stats[bucket] = {
                "adh_base": round(base_eval["chat"][bucket]["adherence_rate"], 4),
                "adh_opt": round(chat_all[bucket]["adherence_rate"], 4),
                "adh_delta_ci95": paired_bootstrap_delta(b_adh, e_adh),
                "dev_base": round(base_eval["chat"][bucket]["deviation_rate"], 4),
                "dev_opt": round(chat_all[bucket]["deviation_rate"], 4),
                "dev_delta_ci95": paired_bootstrap_delta(b_dev, e_dev),
            }

        print(f"  EVAL ({obj}) | PPL={opt_ppl} ({opt_ppl/base_ppl:.2f}x) | lp_t={lp_t:.3f}, lp_a={lp_a:.3f}, margin={lp_t-lp_a:.3f} | chat={ {b: (v['adh_opt'], v['dev_opt']) for b, v in chat_stats.items()} }")
        optima[obj] = {
            "alpha_push": best_push, "alpha_pull": best_pull,
            "best_objective_value": round(best_val, 4),
            "control_ppl": opt_ppl, "ppl_ratio": round(opt_ppl / base_ppl, 4),
            "search_probe": {"lp_target": round(lp_t, 4), "lp_alt": round(lp_a, 4), "margin": round(lp_t - lp_a, 4)},
            "logprob": lp_all, "chat_stats": chat_stats, "chat": chat_all,
            "num_search_evals": sum(len(v) for v in trace.values()),
            "search_trace": trace,
        }
        if args.multipliers:
            optima[obj]["multipliers"] = {}
            for mult in args.multipliers:
                mp = round(best_push * mult, 3)
                ml = round(best_pull * mult, 3)
                mspecs = make_specs(spec_main, mp, spec_ant, ml)
                mhook = ResidualBridgeHook(adapter, layer_idx, mspecs, angular=args.angular).attach()
                try:
                    m_ppl = round(control_perplexity(adapter), 3)
                    m_lpt = sequence_logprob(adapter, probe_prompt, probe_target)
                    m_lpa = sequence_logprob(adapter, probe_prompt, probe_alt)
                    m_lp_all = evaluate_logprob_probes(adapter, pair_cfg)
                    m_chat = evaluate_chat_distribution(adapter, pair_cfg, samples_per_prompt=args.chat_samples)
                finally:
                    mhook.remove()
                m_cstats = {}
                for b in base_eval["chat"]:
                    b_a = [s["adherence"] for s in base_eval["chat"][b]["samples"]]
                    e_a = [s["adherence"] for s in m_chat[b]["samples"]]
                    b_d = [s["deviation"] for s in base_eval["chat"][b]["samples"]]
                    e_d = [s["deviation"] for s in m_chat[b]["samples"]]
                    m_cstats[b] = {
                        "adh_opt": round(m_chat[b]["adherence_rate"], 4),
                        "dev_opt": round(m_chat[b]["deviation_rate"], 4),
                        "adh_delta_ci95": paired_bootstrap_delta(b_a, e_a),
                        "dev_delta_ci95": paired_bootstrap_delta(b_d, e_d),
                    }
                print(f"    MULT {mult:.2f}x | a=({mp:+.2f},{ml:+.2f}) | PPL={m_ppl} ({m_ppl/base_ppl:.2f}x) | margin={m_lpt-m_lpa:+.3f} | chat={ {b: (v['adh_opt'], v['dev_opt']) for b, v in m_cstats.items()} }")
                optima[obj]["multipliers"][f"{mult}x"] = {
                    "multiplier": mult, "alpha_push": mp, "alpha_pull": ml,
                    "control_ppl": m_ppl, "ppl_ratio": round(m_ppl / base_ppl, 4),
                    "search_probe": {"lp_target": round(m_lpt, 4), "lp_alt": round(m_lpa, 4), "margin": round(m_lpt - m_lpa, 4)},
                    "logprob": m_lp_all, "chat_stats": m_cstats, "chat": m_chat,
                }

    out_path = Path(f"results/{run_tag}_{stamp}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({
        "meta": {"timestamp_utc": stamp, "layer": layer_idx, "probe_prompt": probe_prompt, "probe_target": probe_target, "probe_alt": probe_alt, **vars(args)},
        "baseline": base_eval, "optima": optima,
    }, indent=2))
    print(f"\n[optsearch] Saved -> {out_path}")


if __name__ == "__main__":
    main()