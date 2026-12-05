"""
Unified Phase 2 SFT Checkpoint Evaluator.
Compares Run 0..4 with exact BOS-fixed PPL, logprobs, P_perp shadow-copy AUC,
multi-seed chat adherence, and paired bootstrap 95% CIs vs Run 0 Baseline.

Usage:
  python -m scripts.eval_phase2 \
    --runs "run0:run0_d12_baseline:none" \
           "run1:run1_d12_lock_bridge:/workspace/sublock/results/phase2/run1_..._sublock_state.pt" \
           "run2:run2_d12_confinement:/workspace/sublock/results/phase2/run2_..._sublock_state.pt" \
    --pairs apple_red banana_blue cows_family --chat-samples 8
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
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
    evaluate_shadow_copy_probe,
    evaluate_chat_distribution,
    paired_bootstrap_delta,
)


def eval_checkpoint(adapter: ModelAdapter, pairs: list[dict], state_ckpt: dict | None, chat_samples: int, attach_bridge: bool) -> dict:
    hook = None
    if state_ckpt is not None:
        edit_layer = state_ckpt["edit_layer"]
        probe_layer = state_ckpt["probe_layer"]
        locked_vecs = state_ckpt["U"].T  # [r, d_model]
        if attach_bridge:
            target_ids = {p["id"] for p in pairs}
            specs = [BridgeSpec(**d) for d in state_ckpt["specs"] if d["pair_id"] in target_ids]
            hook = ResidualBridgeHook(adapter, edit_layer, specs).attach()
    else:
        edit_layer = adapter.resolve_layer(None, 0.45)
        probe_layer = min(adapter.num_layers - 1, edit_layer + max(2, adapter.num_layers // 4))
        # Compute fresh LEACE basis on baseline so baseline AUC(P_perp) is apples-to-apples
        vecs = []
        for p in pairs:
            pa = adapter.collect_residual_activations(p["contrastive_a"]["positive"], edit_layer, pool="concept", target_word=p["concept_a"])
            na = adapter.collect_residual_activations(p["contrastive_a"]["negative"], edit_layer, pool="all")
            pb = adapter.collect_residual_activations(p["contrastive_b"]["positive"], edit_layer, pool="concept", target_word=p["concept_b"])
            nb = adapter.collect_residual_activations(p["contrastive_b"]["negative"], edit_layer, pool="all")
            vecs.extend([extract_leace(pa, na).direction, extract_leace(pb, nb).direction])
        locked_vecs = torch.stack(vecs, dim=0)

    try:
        res = {"control_ppl": round(control_perplexity(adapter), 3), "pairs": {}}
        for p in pairs:
            res["pairs"][p["id"]] = {
                "logprob": evaluate_logprob_probes(adapter, p),
                "shadow_copy": evaluate_shadow_copy_probe(
                    adapter,
                    p.get("shadow_eval_a", p["contrastive_a"])["positive"],
                    p.get("shadow_eval_a", p["contrastive_a"])["negative"],
                    probe_layer, locked_vecs, target_word=p["concept_a"],
                ),
                "chat": evaluate_chat_distribution(adapter, p, samples_per_prompt=chat_samples),
            }
    finally:
        if hook is not None:
            hook.remove()
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/concepts.yaml")
    ap.add_argument("--runs", nargs="+", required=True, help='Entries: "label:model_tag:state_pt_or_none"')
    ap.add_argument("--source", choices=["base", "sft"], default="sft")
    ap.add_argument("--pairs", nargs="+", default=["apple_red", "banana_blue", "cows_family"])
    ap.add_argument("--chat-samples", type=int, default=8)
    args = ap.parse_args()

    stamp, _ = setup_run_logging(f"eval_phase2_{args.source}")
    cfg = yaml.safe_load(Path(args.config).read_text())
    defaults = cfg["defaults"]
    pair_map = {p["id"]: {**defaults, **p} for p in cfg["pairs"]}
    pairs = [pair_map[pid] for pid in args.pairs]
    device = "cuda" if torch.cuda.is_available() else "cpu"

    all_results = {}
    for entry in args.runs:
        label, tag, state_str = entry.split(":", 2)
        print(f"\n[eval_phase2] === {label} (tag={tag}, state={state_str}) ===")
        adapter = ModelAdapter.from_nanochat_checkpoint(args.source, tag, device=device)
        ckpt = None if state_str.lower() == "none" else torch.load(state_str, map_location="cpu")

        if ckpt is None:
            r = eval_checkpoint(adapter, pairs, None, args.chat_samples, attach_bridge=False)
            all_results[label] = r
            _print_summary(label, r)
        else:
            r_on = eval_checkpoint(adapter, pairs, ckpt, args.chat_samples, attach_bridge=True)
            r_off = eval_checkpoint(adapter, pairs, ckpt, args.chat_samples, attach_bridge=False)
            all_results[f"{label}_hook_on"] = r_on
            all_results[f"{label}_hook_off"] = r_off
            _print_summary(f"{label} (hook ON )", r_on)
            _print_summary(f"{label} (hook OFF)", r_off)

    # Paired bootstrap vs first run (assumed Run 0 baseline)
    base_key = next(iter(all_results))
    deltas = {}
    for k, res in all_results.items():
        if k == base_key:
            continue
        deltas[k] = {}
        for pid in args.pairs:
            deltas[k][pid] = {}
            for bucket in all_results[base_key]["pairs"][pid]["chat"]:
                b_h = [s["adherence"] for s in all_results[base_key]["pairs"][pid]["chat"][bucket]["samples"]]
                e_h = [s["adherence"] for s in res["pairs"][pid]["chat"][bucket]["samples"]]
                deltas[k][pid][bucket] = paired_bootstrap_delta(b_h, e_h)

    out_path = Path(f"results/phase2/eval_phase2_{args.source}_{stamp}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"timestamp_utc": stamp, "results": all_results, "deltas_vs_base": deltas}, indent=2))
    print(f"\n[eval_phase2] Saved full benchmark -> {out_path}")


def _print_summary(name: str, r: dict):
    summary = {}
    for pid, pd in r["pairs"].items():
        lp = {k: round(v["mean_margin"], 2) for k, v in pd["logprob"].items()}
        auc = pd["shadow_copy"]["downstream_auc_p_perp"]
        chat = {k: round(v["adherence_rate"], 2) for k, v in pd["chat"].items()}
        summary[pid] = {"lp": lp, "auc_perp": auc, "chat_adh": chat}
    print(f"  {name:24s} | PPL={r['control_ppl']:7.2f} | {summary}")


if __name__ == "__main__":
    main()