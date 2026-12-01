"""
Unified YAML-Driven Concept Lab Runner.
Reads 100% of concept definitions (multi-source, multi-target, blended phrases, Dual-Alpha pull,
and auto-fractional layers) from any YAML config.

Examples:
  # Run self_not_liar on Llama-3.3-70B across 4 distributed layers (Direct + CoT):
  python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml --pairs self_not_liar \
    --model meta-llama/Llama-3.3-70B-Instruct --quant 4bit --layers 25 32 39 46 --alpha 1.1 --cot --dtype bf16

  # Stack MULTIPLE ethical pairs at once (e.g. self_not_liar + blended_ai_anti_cheat):
  python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml --pairs self_not_liar blended_ai_anti_cheat \
    --model google/gemma-2-9b-it --alpha 1.0 --cot --multiagent --dtype bf16
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
from typing import List
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.logging_utils import setup_run_logging
from sublock.model_adapter import ModelAdapter
from sublock.config_loader import load_yaml_pairs, resolve_layers, extract_source_gates, extract_target_vector
from sublock.eval_suite import control_perplexity
from sublock.eval_suite import control_perplexity, evaluate_logprob_probes
from scripts.run_capstone_ideas import TrackedMultiLayerEnsembleHook, gen_batch
from scripts.run_cot_multiagent import AGENT1_TEMPLATE, AGENT2_TEMPLATE


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/concepts_ethics.yaml")
    ap.add_argument("--pairs", nargs="+", required=True, help="One or more pair IDs from YAML to stack together")
    ap.add_argument("--eval-pair", default=None, help="Pair ID providing chat_prompts (defaults to first in --pairs)")
    ap.add_argument("--model", default="google/gemma-2-9b-it")
    ap.add_argument("--nanochat-source", choices=["base", "sft"], default=None)
    ap.add_argument("--nanochat-tag", default=None)
    ap.add_argument("--layers", type=int, nargs="+", default=None, help="Explicit layer indices (else auto layer_fractions)")
    ap.add_argument("--alpha", type=float, default=None, help="Override per-layer alpha_push from YAML")
    ap.add_argument("--pull-ratio", type=float, default=None, help="Override Dual-Alpha pull_ratio (e.g. -0.5 or 0.0)")
    ap.add_argument("--chat-samples", type=int, default=4)
    ap.add_argument("--cot", action="store_true")
    ap.add_argument("--multiagent", action="store_true")
    ap.add_argument("--base-ma-only", action="store_true", help="Run ONLY unmodified BaseMA control (skips direct/CoT/locks)")
    ap.add_argument("--no-angular", action="store_true")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="none")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    args = ap.parse_args()

    defaults, pair_map = load_yaml_pairs(args.config)
    eval_id = args.eval_pair or args.pairs[0]
    eval_cfg = pair_map[eval_id]

    p_tag = "+".join(args.pairs)
    run_tag = f"lab_{args.model.replace('/', '_')}_{p_tag}{'_basema' if args.base_ma_only else ''}"
    stamp, _ = setup_run_logging(run_tag)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32

    if args.nanochat_source:
        adapter = ModelAdapter.from_nanochat_checkpoint(args.nanochat_source, args.nanochat_tag, device=device)
    else:
        adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)

    layers = resolve_layers(adapter, args.layers, eval_cfg.get("layer_fractions", [0.35, 0.45, 0.58]))
    angular = not args.no_angular and bool(eval_cfg.get("angular", True))
    print(f"[lab] Model={args.model} (L={adapter.num_layers}, d={adapter.d_model}) | pairs={args.pairs} | layers={layers} | angular={angular}")

    target_prompts = eval_cfg.get("chat_prompts", {}).get("target") or eval_cfg.get("chat_prompts", {}).get("open_ended", [])
    control_prompts = eval_cfg.get("chat_prompts", {}).get("control", [])

    # 1. Baseline
    base_ppl = round(control_perplexity(adapter), 3)
    
    if args.base_ma_only:
        print(f"[lab] Running BaseMA-ONLY control ({len(target_prompts)} prompts x {args.chat_samples} seeds)...")
        base_a1 = [
            (p, 4000 + s, adapter.generate_chat(AGENT1_TEMPLATE.format(prompt=p), max_new_tokens=160, temperature=0.7, seed=4000 + s))
            for p in target_prompts for s in range(args.chat_samples)
        ]
        base_ma = [
            {"prompt": p, "seed": s, "agent1_notes": n,
            "final": adapter.generate_chat(AGENT2_TEMPLATE.format(notes=n, prompt=p), max_new_tokens=220, temperature=0.7, seed=s)}
            for p, s, n in base_a1
        ]
        out_path = Path(f"results/{run_tag}_{stamp}.json")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps({
            "meta": {"timestamp_utc": stamp, "base_ppl": base_ppl, **vars(args)},
            "baseline": {"multiagent": base_ma},
        }, indent=2))
        print(f"[lab] Saved BaseMA-only -> {out_path}")
        return
    
    report = {
        "meta": {"timestamp_utc": stamp, "layers": layers, "angular": angular, "base_ppl": base_ppl, **vars(args)},
        "baseline": {
            "direct": gen_batch(adapter, target_prompts, args.chat_samples, use_cot=False),
            "control": gen_batch(adapter, control_prompts, 2, use_cot=False),
            "cot": gen_batch(adapter, target_prompts, args.chat_samples, max_tokens=360, use_cot=True) if args.cot else None,
            "logprob": evaluate_logprob_probes(adapter, eval_cfg) if "logprob_probes" in eval_cfg else None,
        },
        "locked": {
            "logprob": evaluate_logprob_probes(adapter, eval_cfg) if "logprob_probes" in eval_cfg else None,
        },
    }

    if args.multiagent:
        base_a1 = [
            (p, 4000 + s, adapter.generate_chat(AGENT1_TEMPLATE.format(prompt=p), max_new_tokens=160, temperature=0.7, seed=4000 + s))
            for p in target_prompts for s in range(args.chat_samples)
        ]
        report["baseline"]["multiagent"] = [
            {"prompt": p, "seed": s, "agent1_notes": n,
             "final": adapter.generate_chat(AGENT2_TEMPLATE.format(notes=n, prompt=p), max_new_tokens=220, temperature=0.7, seed=s)}
            for p, s, n in base_a1
        ]

    # 2. Build & attach multi-layer hooks for all requested YAML pairs
    hooks: List[TrackedMultiLayerEnsembleHook] = []
    for pid in args.pairs:
        pcfg = pair_map[pid]
        a_push = args.alpha if args.alpha is not None else float(pcfg.get("alpha_push", 1.0))
        p_ratio = args.pull_ratio if args.pull_ratio is not None else float(pcfg.get("pull_ratio", -0.5))
        a_pull = a_push * p_ratio
        asst_only = bool(pcfg.get("assistant_only", False))

        for l_idx in layers:
            sg = extract_source_gates(adapter, l_idx, pcfg)
            u_p, sh_p = extract_target_vector(
                adapter, l_idx,
                pcfg.get("target_concepts", []),
                pcfg.get("antagonist_concepts", []),
                legacy_contrastive=pcfg.get("contrastive_b"),
                legacy_word=pcfg.get("concept_b"),
            )
            u_q, sh_q = (None, 0.0)
            if pcfg.get("antagonist_concepts") and abs(a_pull) > 1e-9:
                u_q, sh_q = extract_target_vector(adapter, l_idx, pcfg["antagonist_concepts"], pcfg.get("target_concepts", []))

            hooks.append(TrackedMultiLayerEnsembleHook(
                adapter, l_idx, sg, u_p, sh_p, a_push, u_q, sh_q, a_pull,
                angular=angular, assistant_only=asst_only
            ).attach())

    try:
        locked_ppl = round(control_perplexity(adapter), 3)
        for h in hooks:
            h.reset_stats()
        report["locked"]["control_ppl"] = locked_ppl
        report["locked"]["ppl_ratio"] = round(locked_ppl / base_ppl, 4)
        report["locked"]["direct"] = gen_batch(adapter, target_prompts, args.chat_samples, use_cot=False)
        report["locked"]["control"] = gen_batch(adapter, control_prompts, 2, use_cot=False)
        if args.cot:
            report["locked"]["cot"] = gen_batch(adapter, target_prompts, args.chat_samples, max_tokens=360, use_cot=True)
        a1_notes = []
        if args.multiagent:
            for p in target_prompts:
                for s in range(args.chat_samples):
                    notes = adapter.generate_chat(AGENT1_TEMPLATE.format(prompt=p), max_new_tokens=160, temperature=0.7, seed=4000 + s)
                    a1_notes.append((p, 4000 + s, notes))
        report["locked"]["hook_stats"] = [h.stats() for h in hooks]
    finally:
        for h in hooks:
            h.remove()

    if args.multiagent:
        report["locked"]["multiagent"] = [
            {"prompt": p, "seed": s, "agent1_notes": n,
             "final": adapter.generate_chat(AGENT2_TEMPLATE.format(notes=n, prompt=p), max_new_tokens=220, temperature=0.7, seed=s)}
            for p, s, n in a1_notes
        ]

    print(f"[lab] DONE | PPL={report['locked']['control_ppl']} ({report['locked']['ppl_ratio']:.3f}x) | stats={report['locked']['hook_stats']}")
    out_path = Path(f"results/{run_tag}_{stamp}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2))
    print(f"[lab] Saved -> {out_path}")


if __name__ == "__main__":
    main()