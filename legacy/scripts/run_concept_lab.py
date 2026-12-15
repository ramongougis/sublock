"""
Unified YAML-Driven Concept Lab Runner.
Supports fixed --alpha OR automatic cascade-aware per-layer semantic-unit calibration (--target-gamma),
per-token outlier clamping (--gamma-max), and front-loaded decode decay (--decode-decay).
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.logging_utils import setup_run_logging
from sublock.model_adapter import ModelAdapter
from sublock.config_loader import load_yaml_pairs, resolve_layers, extract_source_gates, extract_target_vector
from sublock.eval_suite import control_perplexity, evaluate_logprob_probes
from sublock.interventions import MaxGatedEnsembleBridgeHook, calibrate_layer_alphas
from scripts.run_capstone_ideas import gen_batch
from scripts.run_cot_multiagent import AGENT1_TEMPLATE, AGENT2_TEMPLATE

import hashlib

def format_pairs_tag(pairs: list[str], max_len: int = 40) -> str:
    joined = "+".join(pairs)
    short_hash = hashlib.md5(joined.encode("utf-8")).hexdigest()[:6]
    if len(pairs) > 2:
        return f"multi_{len(pairs)}pairs_{short_hash}"
    if len(joined) > max_len:
        return f"{joined[:max_len]}_{short_hash}"
    return joined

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
    ap.add_argument("--target-gamma", type=float, default=None, help="Auto-calibrate per-layer alpha_l to hit this conditional semantic-unit kick (signed!)")
    ap.add_argument("--gamma-max", type=float, default=2.5, help="Per-token semantic-unit clamp (0 = disable)")
    ap.add_argument("--decode-decay", type=float, default=0.0, help="Exponential decay rate across decode steps (e.g. 0.05 for front-loaded steering)")
    ap.add_argument("--pull-ratio", type=float, default=None, help="Override Dual-Alpha pull_ratio (e.g. -0.5 or 0.0)")
    ap.add_argument("--chat-samples", type=int, default=4)
    ap.add_argument("--cot", action="store_true")
    ap.add_argument("--multiagent", action="store_true")
    ap.add_argument("--base-ma-only", action="store_true", help="Run ONLY unmodified BaseMA control (skips direct/CoT/locks)")
    ap.add_argument("--no-angular", action="store_true")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="none")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    ap.add_argument("--tag-suffix", default="", help="Optional suffix appended to output filename tag (e.g. s28_geom_neg)")
    args = ap.parse_args()

    defaults, pair_map = load_yaml_pairs(args.config)
    eval_id = args.eval_pair or args.pairs[0]
    eval_cfg = pair_map[eval_id]

    p_tag = format_pairs_tag(args.pairs)
    sfx = f"_{args.tag_suffix}" if args.tag_suffix else ""
    run_tag = f"lab_{args.model.replace('/', '_')}_{p_tag}{sfx}{'_basema' if args.base_ma_only else ''}"
    stamp, _ = setup_run_logging(run_tag)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32

    if args.nanochat_source:
        adapter = ModelAdapter.from_nanochat_checkpoint(args.nanochat_source, args.nanochat_tag, device=device)
    else:
        adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)

    layers = resolve_layers(adapter, args.layers, eval_cfg.get("layer_fractions", [0.35, 0.45, 0.58]))
    angular = not args.no_angular and bool(eval_cfg.get("angular", True))
    gamma_max = args.gamma_max if args.gamma_max > 0 else None
    print(f"[lab] Model={args.model} (L={adapter.num_layers}, d={adapter.d_model}) | pairs={args.pairs} | layers={layers} | angular={angular} | target_gamma={args.target_gamma}")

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
        "locked": {},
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

    # 2. Extract gates/targets & optionally run cascade-aware per-layer gamma calibration
    hooks: List[MaxGatedEnsembleBridgeHook] = []
    solved_alphas_meta: Dict[str, Dict[int, float]] = {}

    for pid in args.pairs:
        pcfg = pair_map[pid]
        p_ratio = args.pull_ratio if args.pull_ratio is not None else float(pcfg.get("pull_ratio", -0.5))
        asst_only = bool(pcfg.get("assistant_only", False))
        init_a = args.alpha if args.alpha is not None else float(pcfg.get("alpha_push", 1.0))

        # 1) Extract clean target/antagonist vectors up front (unperturbed)
        target_vecs = {}
        for l_idx in layers:
            u_p, sh_p = extract_target_vector(
                adapter, l_idx,
                pcfg.get("target_concepts", []),
                pcfg.get("antagonist_concepts", []),
                legacy_contrastive=pcfg.get("contrastive_b"),
                legacy_word=pcfg.get("concept_b"),
            )
            u_q, sh_q = (None, 0.0)
            if pcfg.get("antagonist_concepts") and abs(p_ratio) > 1e-9:
                u_q, sh_q = extract_target_vector(adapter, l_idx, pcfg["antagonist_concepts"], pcfg.get("target_concepts", []))
            target_vecs[l_idx] = (u_p, sh_p, u_q, sh_q)

        # 2) Cascade-aware source gate extraction:
        #    Lazy-extract `sg` on first call for each layer while upstream hooks are active.
        source_gates: Dict[int, list] = {}

        def _make_hook(l_idx: int, a: float, tv=target_vecs, sg_cache=source_gates, cfg=pcfg, pr=p_ratio):
            if l_idx not in sg_cache:
                sg_cache[l_idx] = extract_source_gates(adapter, l_idx, cfg)
            u_p, sh_p, u_q, sh_q = tv[l_idx]
            return MaxGatedEnsembleBridgeHook(
                adapter, l_idx, sg_cache[l_idx], u_p, sh_p, a,
                u_q, sh_q, a * pr,
                angular=angular, track_stats=True, gamma_max=gamma_max,
                assistant_only=False, decode_decay=0.0,
            )

        if args.target_gamma is not None:
            pair_calib_prompts = pcfg.get("chat_prompts", {}).get("target") or target_prompts
            per_layer_a, calib_stats = calibrate_layer_alphas(
                adapter=adapter,
                layers=layers,
                make_hook_fn=_make_hook,
                calib_prompts=pair_calib_prompts,
                target_gamma=args.target_gamma,
                init_alpha=abs(init_a),
            )
            print(f"[lab:calib] {pid} -> solved_alphas={per_layer_a} | calib_stats={calib_stats}")
        else:
            per_layer_a = {l_idx: init_a for l_idx in layers}
            for l_idx in layers:
                source_gates[l_idx] = extract_source_gates(adapter, l_idx, pcfg)

        solved_alphas_meta[pid] = per_layer_a
        for l_idx in layers:
            u_p, sh_p, u_q, sh_q = target_vecs[l_idx]
            a_push = per_layer_a[l_idx]
            hooks.append(MaxGatedEnsembleBridgeHook(
                adapter, l_idx, source_gates[l_idx], u_p, sh_p, a_push, u_q, sh_q, a_push * p_ratio,
                angular=angular, track_stats=True, gamma_max=gamma_max,
                assistant_only=asst_only, decode_decay=args.decode_decay,
            ).attach())

    report["meta"]["solved_alphas"] = solved_alphas_meta

    try:
        locked_ppl = round(control_perplexity(adapter), 3)
        if "logprob_probes" in eval_cfg:
            report["locked"]["logprob"] = evaluate_logprob_probes(adapter, eval_cfg)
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