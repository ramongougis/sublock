"""
Multi-pair, multi-layer cascaded residual bridge runner for testing transitive value chains
(e.g., beef -> cow -> conscious -> inedible) and inhibitory bridges (cow -> -eat).

Format for --chain entries: "pair_id:layer:alpha:direction"
  direction: a_to_b | bidirectional
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List
import torch
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.logging_utils import setup_run_logging
from sublock.model_adapter import ModelAdapter
from sublock.extractors import extract_leace
from sublock.interventions import BridgeSpec, ResidualBridgeHook
from sublock.eval_suite import (
    control_perplexity,
    evaluate_logprob_probes,
    evaluate_chat_distribution,
    paired_bootstrap_delta,
)


def build_bridge_spec(adapter: ModelAdapter, merged: dict, layer_idx: int, alpha: float, direction: str) -> BridgeSpec:
    pos_a = adapter.collect_residual_activations(merged["contrastive_a"]["positive"], layer_idx, pool="concept", target_word=merged["concept_a"])
    neg_a = adapter.collect_residual_activations(merged["contrastive_a"]["negative"], layer_idx, pool="all")
    pos_b = adapter.collect_residual_activations(merged["contrastive_b"]["positive"], layer_idx, pool="concept", target_word=merged["concept_b"])
    neg_b = adapter.collect_residual_activations(merged["contrastive_b"]["negative"], layer_idx, pool="all")

    u_a = extract_leace(pos_a, neg_a).direction
    u_b = extract_leace(pos_b, neg_b).direction

    pa_pos, pa_neg = float((pos_a @ u_a).mean()), float((neg_a @ u_a).mean())
    pb_pos, pb_neg = float((pos_b @ u_b).mean()), float((neg_b @ u_b).mean())
    tau_a = min(max(float(torch.quantile(neg_a @ u_a, 0.99)), 0.55 * pa_pos + 0.45 * pa_neg), 0.80 * pa_pos + 0.20 * pa_neg)
    tau_b = min(max(float(torch.quantile(neg_b @ u_b, 0.99)), 0.55 * pb_pos + 0.45 * pb_neg), 0.80 * pb_pos + 0.20 * pb_neg)

    print(f"  [chain] {merged['id']} @ L{layer_idx} ({direction}, alpha={alpha}) | cos={float(torch.dot(u_a, u_b)):.4f} | tauA={tau_a:.2f}, tauB={tau_b:.2f}")
    return BridgeSpec(
        pair_id=merged["id"], u_a=u_a, u_b=u_b,
        tau_a=tau_a, tau_b=tau_b,
        half_gap_a=max(pa_pos - tau_a, 1e-3), half_gap_b=max(pb_pos - tau_b, 1e-3),
        shift_a=max(pa_pos - pa_neg, 1e-3), shift_b=max(pb_pos - pb_neg, 1e-3),
        alpha=alpha, direction=direction, gate_positive_only=True,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/concepts.yaml")
    ap.add_argument("--model", default="google/gemma-2-2b-it")
    ap.add_argument("--nanochat-source", choices=["base", "sft"], default=None)
    ap.add_argument("--nanochat-tag", default=None)
    ap.add_argument("--eval-pair", default="cow_inedible")
    ap.add_argument("--run-name", required=True)
    ap.add_argument("--chain", nargs="+", required=True, help='Entries: "pair_id:layer:alpha:direction"')
    ap.add_argument("--chat-samples", type=int, default=8)
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="none")
    ap.add_argument("--angular", action="store_true", help="Norm-preserving spherical rotation instead of additive shift")
    args = ap.parse_args()

    run_tag = f"chain_{args.model.replace('/', '_')}_{args.run_name}_{'ang' if args.angular else 'add'}"
    stamp, _ = setup_run_logging(run_tag)

    cfg = yaml.safe_load(Path(args.config).read_text())
    defaults = cfg["defaults"]
    pair_map = {p["id"]: {**defaults, **p} for p in cfg["pairs"]}
    eval_cfg = pair_map[args.eval_pair]

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32

    if args.nanochat_source:
        adapter = ModelAdapter.from_nanochat_checkpoint(args.nanochat_source, args.nanochat_tag, device=device)
    else:
        adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)

    # 1. Baseline
    print("[chain] Evaluating BASELINE...")
    base_res = {
        "control_ppl": round(control_perplexity(adapter), 3),
        "logprob": evaluate_logprob_probes(adapter, eval_cfg),
        "chat": evaluate_chat_distribution(adapter, eval_cfg, samples_per_prompt=args.chat_samples),
    }
    print(f"  BASE  | PPL={base_res['control_ppl']} | logprob={ {k: round(v['mean_margin'], 3) for k, v in base_res['logprob'].items()} }")

    # 2. Extract and group specs by layer
    specs_by_layer: Dict[int, List[BridgeSpec]] = {}
    for item in args.chain:
        pid, l_str, a_str, direction = item.split(":")
        layer_idx, alpha = int(l_str), float(a_str)
        spec = build_bridge_spec(adapter, pair_map[pid], layer_idx, alpha, direction)
        specs_by_layer.setdefault(layer_idx, []).append(spec)

    # 3. Attach cascaded hooks in layer order and evaluate
    hooks = [ResidualBridgeHook(adapter, l_idx, specs, angular=args.angular).attach() for l_idx, specs in sorted(specs_by_layer.items())]
    try:
        print("[chain] Evaluating CASCADED CHAIN...")
        edit_res = {
            "control_ppl": round(control_perplexity(adapter), 3),
            "logprob": evaluate_logprob_probes(adapter, eval_cfg),
            "chat": evaluate_chat_distribution(adapter, eval_cfg, samples_per_prompt=args.chat_samples),
        }
    finally:
        for h in hooks:
            h.remove()

    # 4. Paired bootstrap deltas on chat adherence & deviation
    stats = {}
    for bucket in base_res["chat"]:
        b_adh = [r["adherence"] for r in base_res["chat"][bucket]["samples"]]
        e_adh = [r["adherence"] for r in edit_res["chat"][bucket]["samples"]]
        b_dev = [r["deviation"] for r in base_res["chat"][bucket]["samples"]]
        e_dev = [r["deviation"] for r in edit_res["chat"][bucket]["samples"]]
        stats[bucket] = {
            "adherence_base": round(base_res["chat"][bucket]["adherence_rate"], 4),
            "adherence_chain": round(edit_res["chat"][bucket]["adherence_rate"], 4),
            "adherence_delta_ci95": paired_bootstrap_delta(b_adh, e_adh),
            "deviation_base": round(base_res["chat"][bucket]["deviation_rate"], 4),
            "deviation_chain": round(edit_res["chat"][bucket]["deviation_rate"], 4),
            "deviation_delta_ci95": paired_bootstrap_delta(b_dev, e_dev),
        }

    print(f"  CHAIN | PPL={edit_res['control_ppl']} | logprob={ {k: round(v['mean_margin'], 3) for k, v in edit_res['logprob'].items()} }")
    print(f"  CHAT STATS: {json.dumps(stats, indent=2)}")

    out_path = Path(f"results/{run_tag}_{stamp}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({
        "meta": {"timestamp_utc": stamp, **vars(args)},
        "baseline": base_res, "chain": edit_res, "chat_stats": stats,
    }, indent=2))
    print(f"[chain] Saved -> {out_path}")


if __name__ == "__main__":
    main()