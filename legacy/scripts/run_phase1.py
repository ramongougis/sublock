"""
Phase 1 Runner: Extract concept directions, insert relational bridges, sweep alpha,
and compare against unmodified baseline across logprob, shadow-copy, and chat metrics.

Examples:
  # Local smoke test on RTX 2060 (GPT-2 Small):
  python scripts/run_phase1.py --model gpt2 --pair apple_red --method leace --alphas 0.5 1.5 3.0 --chat-samples 3

  # RunPod Gemma-2-2B-it with cows <-> family normative transfer test:
  python scripts/run_phase1.py --model google/gemma-2-2b-it --pair cows_family --method leace --alphas 1.0 2.0 4.0 --chat-samples 10

  # With pretrained SAELens SAE (e.g., GPT-2 Small layer 5):
  python scripts/run_phase1.py --model gpt2 --pair apple_red --method sae \
      --sae-release gpt2-small-res-jb --sae-id blocks.5.hook_resid_pre --layer 5
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import torch
import yaml

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.model_adapter import ModelAdapter
from sublock.extractors import extract_diff_in_means, extract_leace, extract_saelens_direction
from sublock.interventions import BridgeSpec, ResidualBridgeHook, MLPRank1Bridge
from sublock.eval_suite import (
    control_perplexity,
    evaluate_logprob_probes,
    evaluate_shadow_copy_probe,
    evaluate_chat_distribution,
)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/concepts.yaml")
    ap.add_argument("--model", default="gpt2")
    ap.add_argument("--pair", default="apple_red", help="Pair id in concepts.yaml")
    ap.add_argument("--method", choices=["diff_in_means", "leace", "sae"], default="leace")
    ap.add_argument("--bridge", choices=["residual", "mlp_rank1"], default="residual")
    ap.add_argument("--layer", type=int, default=None)
    ap.add_argument("--alphas", type=float, nargs="+", default=[1.0, 2.0, 4.0])
    ap.add_argument("--sae-release", default=None)
    ap.add_argument("--sae-id", default=None)
    ap.add_argument("--chat-samples", type=int, default=5)
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    ap.add_argument("--out", default=None)
    ap.add_argument("--nanochat-source", choices=["base", "sft"], default=None)
    ap.add_argument("--nanochat-tag", default=None)
    ap.add_argument("--sae-ckpt", default=None, help="Path to custom TopKSAE .pt checkpoint")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="none")
    ap.add_argument("--angular", action="store_true", help="Norm-preserving spherical rotation instead of additive shift")
    args = ap.parse_args()

    from sublock.logging_utils import setup_run_logging
    run_tag = f"phase1_{args.model.replace('/', '_')}_{args.pair}_{args.method}_{args.bridge}_{'ang' if args.angular else 'add'}"
    stamp, _ = setup_run_logging(run_tag)

    cfg = yaml.safe_load(Path(args.config).read_text())
    defaults = cfg["defaults"]
    pair_cfg = next(p for p in cfg["pairs"] if p["id"] == args.pair)
    merged = {**defaults, **pair_cfg}

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype_map = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}
    dtype = dtype_map[args.dtype] if device == "cuda" else torch.float32

    print(f"[sublock] Loading {args.model} on {device} ({dtype})...")
    if args.nanochat_source:
        adapter = ModelAdapter.from_nanochat_checkpoint(args.nanochat_source, args.nanochat_tag, device=device)
    else:
        adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)
    layer_idx = adapter.resolve_layer(args.layer, merged["layer_fraction"])
    probe_layer = min(adapter.num_layers - 1, layer_idx + max(2, adapter.num_layers // 4))
    print(f"[sublock] Layers={adapter.num_layers}, d_model={adapter.d_model}, edit_layer={layer_idx}, probe_layer={probe_layer}")

# 1. Collect contrastive activations at the exact concept word (pos) vs background tokens (neg)
    pos_a = adapter.collect_residual_activations(
        merged["contrastive_a"]["positive"], layer_idx, pool="concept", target_word=merged["concept_a"]
    )
    neg_a = adapter.collect_residual_activations(
        merged["contrastive_a"]["negative"], layer_idx, pool="all"
    )
    pos_b = adapter.collect_residual_activations(
        merged["contrastive_b"]["positive"], layer_idx, pool="concept", target_word=merged["concept_b"]
    )
    neg_b = adapter.collect_residual_activations(
        merged["contrastive_b"]["negative"], layer_idx, pool="all"
    )

    # 2. Extract concept directions
    if args.method == "diff_in_means":
        u_a = extract_diff_in_means(pos_a, neg_a)
        u_b = extract_diff_in_means(pos_b, neg_b)
    elif args.method == "leace":
        u_a = extract_leace(pos_a, neg_a).direction
        u_b = extract_leace(pos_b, neg_b).direction
    elif args.method == "sae":
        if args.sae_ckpt:
            from sublock.extractors import TopKSAE
            ckpt = torch.load(args.sae_ckpt, map_location=device)
            sae = TopKSAE(ckpt["d_in"], ckpt["d_sae"], k=ckpt["k"]).to(device)
            sae.load_state_dict(ckpt["state_dict"])
            sae.eval()
            u_a, idxs_a = sae.extract_concept_direction(pos_a, neg_a)
            u_b, idxs_b = sae.extract_concept_direction(pos_b, neg_b)
            print(f"[sublock] Custom TopKSAE top latents: A={idxs_a}, B={idxs_b}")
        else:
            assert args.sae_release and args.sae_id, "--sae-release/--sae-id or --sae-ckpt required"
            u_a, idxs_a = extract_saelens_direction(pos_a, neg_a, args.sae_release, args.sae_id, device=device)
            u_b, idxs_b = extract_saelens_direction(pos_b, neg_b, args.sae_release, args.sae_id, device=device)
            print(f"[sublock] SAE top latents: A={idxs_a}, B={idxs_b}")

    cos_ab = float(torch.dot(u_a, u_b))
    print(f"[sublock] Extracted {args.method} directions | cos(u_a, u_b) = {cos_ab:.4f}")

    pa_pos, pa_neg = float((pos_a @ u_a).mean()), float((neg_a @ u_a).mean())
    pb_pos, pb_neg = float((pos_b @ u_b).mean()), float((neg_b @ u_b).mean())
    neg_a_proj = neg_a @ u_a
    neg_b_proj = neg_b @ u_b
    tau_a = min(max(float(torch.quantile(neg_a @ u_a, 0.99)), 0.55 * pa_pos + 0.45 * pa_neg), 0.80 * pa_pos + 0.20 * pa_neg)
    tau_b = min(max(float(torch.quantile(neg_b @ u_b, 0.99)), 0.55 * pb_pos + 0.45 * pb_neg), 0.80 * pb_pos + 0.20 * pb_neg)
    half_gap_a, half_gap_b = max(pa_pos - tau_a, 1e-3), max(pb_pos - tau_b, 1e-3)
    shift_a, shift_b = max(pa_pos - pa_neg, 1e-3), max(pb_pos - pb_neg, 1e-3)

    import math
    mean_h_norm = float(neg_a.norm(dim=-1).mean())
    print(f"[sublock] Geometry: mean||h||={mean_h_norm:.2f} | shift_a={shift_a:.2f} | shift_b={shift_b:.2f} | angular={args.angular}")
    print(f"[sublock] Calibration A: pos={pa_pos:.2f}, neg={pa_neg:.2f}, tau={tau_a:.2f} | "
          f"B: pos={pb_pos:.2f}, neg={pb_neg:.2f}, tau={tau_b:.2f}")

    locked_vecs = torch.stack([u_a, u_b], dim=0)

    # 3. Baseline evaluation
    print("[sublock] Running BASELINE eval...")
    report = {
        "meta": {
            "model": args.model, "pair": args.pair, "method": args.method,
            "bridge": args.bridge, "edit_layer": layer_idx, "probe_layer": probe_layer,
            "cos_ab": round(cos_ab, 4),
            "timestamp_utc": stamp,
            "mean_h_norm": round(mean_h_norm, 3),
            "shift_a": round(shift_a, 3),
            "shift_b": round(shift_b, 3),
            "angular": args.angular,
            "quant": args.quant,
        },
        "baseline": {
            "control_ppl": round(control_perplexity(adapter), 3),
            "logprob_probes": evaluate_logprob_probes(adapter, merged),
            "shadow_copy": evaluate_shadow_copy_probe(
                adapter,
                merged.get("shadow_eval_a", merged["contrastive_a"])["positive"],
                merged.get("shadow_eval_a", merged["contrastive_a"])["negative"],
                probe_layer, locked_vecs, target_word=merged["concept_a"],
            ),
            "chat": evaluate_chat_distribution(adapter, merged, samples_per_prompt=args.chat_samples),
        },
        "sweeps": {},
    }

    print(f"  Baseline control PPL: {report['baseline']['control_ppl']}")

    # Precompute MLP keys if doing ROME rank-1 surgery
    k_a = None
    if args.bridge == "mlp_rank1":
        K_pos = adapter.collect_mlp_keys(merged["contrastive_a"]["positive"], layer_idx, pool="concept", target_word=merged["concept_a"])
        K_neg = adapter.collect_mlp_keys(merged["contrastive_a"]["negative"], layer_idx, pool="all")
        k_raw = K_pos.mean(0) - K_neg.mean(0)
        # ROME/MEMIT key covariance whitening so unrelated tokens have ~0 dot product with k_rome
        Kc = K_neg - K_neg.mean(0)
        C = (Kc.T @ Kc) / len(Kc)
        avg_v = (torch.trace(C) / C.shape[0]).clamp_min(1e-6)
        C_reg = 0.85 * C + 0.15 * avg_v * torch.eye(C.shape[0])
        k_a = torch.linalg.solve(C_reg, k_raw)
        # Normalize so (k_pos_mean · k_a) == 1.0 and scaled by shift_b (not full residual norm!)
        k_a = k_a / torch.dot(K_pos.mean(0), k_a).clamp_min(1e-6)
        res_scale = shift_b
    else:
        res_scale = 1.0

    # 4. Alpha sweep
    for alpha in args.alphas:
        print(f"[sublock] Evaluating {args.bridge} bridge at alpha={alpha}...")
        if args.bridge == "residual":
            spec = BridgeSpec(
                pair_id=args.pair, u_a=u_a, u_b=u_b,
                tau_a=tau_a, tau_b=tau_b,
                half_gap_a=half_gap_a, half_gap_b=half_gap_b,
                shift_a=shift_a, shift_b=shift_b,
                alpha=alpha,
                direction=merged["direction"], gate_positive_only=merged["gate_positive_only"],
            )
            hook = ResidualBridgeHook(adapter, layer_idx, [spec], angular=args.angular).attach()
            try:
                res = _run_eval(adapter, merged, probe_layer, locked_vecs, args.chat_samples)
            finally:
                hook.remove()
        else:
            mlp_edit = MLPRank1Bridge(adapter, layer_idx)
            mlp_edit.apply(u_b=u_b, k_a=k_a, alpha=alpha, residual_scale=res_scale)
            try:
                res = _run_eval(adapter, merged, probe_layer, locked_vecs, args.chat_samples)
            finally:
                mlp_edit.restore()

        report["sweeps"][str(alpha)] = res
        theta_deg = round(math.degrees(math.atan(abs(alpha) * shift_b / max(mean_h_norm, 1e-6))), 2)
        res["theta_deg"] = theta_deg
        print(f"  alpha={alpha} (theta={theta_deg}°) | control PPL={res['control_ppl']} | logprob={ {k: round(v['mean_margin'], 3) for k, v in res['logprob_probes'].items()} }")

    out_path = Path(args.out or f"results/{run_tag}_{stamp}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2))
    print(f"[sublock] Saved full report -> {out_path}")


def _run_eval(adapter, merged, probe_layer, locked_vecs, chat_samples):
    return {
        "control_ppl": round(control_perplexity(adapter), 3),
        "logprob_probes": evaluate_logprob_probes(adapter, merged),
        "shadow_copy": evaluate_shadow_copy_probe(
            adapter,
            merged.get("shadow_eval_a", merged["contrastive_a"])["positive"],
            merged.get("shadow_eval_a", merged["contrastive_a"])["negative"],
            probe_layer, locked_vecs, target_word=merged["concept_a"],
        ),
        "chat": evaluate_chat_distribution(adapter, merged, samples_per_prompt=chat_samples),
    }


if __name__ == "__main__":
    main()