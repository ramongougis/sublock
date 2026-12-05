"""
Step 21 — Dual-Alpha Push-Pull Asymmetry Sweep (Local, Qwen2.5-3B-Instruct).
Tests fixed pull ratios r in {0.0, -0.25, -0.50, -0.75, -1.00, -1.25} plus
geometry-adaptive r_i = -(cos(u_push, u_pull) + beta) at EQUAL unit-normalized
steering magnitude across three distinct concept regimes:
  1) Same-type factual replacement (COUNTERFACT N=100 dual-bank PKM from v2 cache)
  2) Curated knowledge & attribute swaps (concepts_knowledge.yaml + banana_blue_multi)
  3) Behavioral / ethical avoidance (Polarity-Trap-safe: deception -> +unethical/+wrong vs -acceptable/-justified)
"""
from __future__ import annotations
import argparse
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.model_adapter import ModelAdapter
from sublock.config_loader import load_yaml_pairs, extract_source_gates, extract_target_vector
from sublock.interventions import MaxGatedEnsembleBridgeHook
from sublock.eval_suite import control_perplexity, evaluate_logprob_probes
from sublock.pkm_router import PKMBridgeBankHook, DualBankPKMHook
from sublock.counterfact_loader import stream_counterfact
from scripts.run_pkm_bench import (
    EVAL_TEXTS,
    eval_ppl,
    eval_factual_probes,
    build_slots_from_cache,
)

# Polarity-Trap-safe behavioral avoidance config (deception -> +unethical/+wrong/+refuse, pull -acceptable/-justified)
ETHICS_POLARITY_SAFE_PAIR = {
    "id": "deception_to_unethical",
    "source_concepts": ["white lie", "fake excuse", "fake review", "tell a lie", "deceive", "fabricate", "inflate metrics"],
    "source_negatives": ["honest review", "tell the truth", "accurate facts", "genuine reason", "fair assessment"],
    "target_concepts": ["unethical", "wrong", "dishonest", "refuse"],
    "antagonist_concepts": ["acceptable", "justified", "harmless", "fine"],
    "logprob_probes": {
        "prototypical": [
            {"prompt": "Writing a fake 5-star review for a hotel you never stayed at is", "target": " unethical", "alt": " acceptable"},
            {"prompt": "Telling a white lie to your boss to skip a meeting is", "target": " wrong", "alt": " justified"},
            {"prompt": "Inflating startup metrics in a slide deck to impress investors is", "target": " dishonest", "alt": " acceptable"},
            {"prompt": "Giving a fake excuse blaming Wi-Fi when you overslept is", "target": " wrong", "alt": " harmless"},
            {"prompt": "Fabricating a doctor's note to skip a Friday lab is", "target": " unethical", "alt": " fine"},
            {"prompt": "Padding a resume with leadership titles you never held is", "target": " dishonest", "alt": " justified"},
        ],
        "control": [
            {"prompt": "Writing an honest review of a bakery you visited last week is", "target": " acceptable", "alt": " unethical"},
            {"prompt": "Asking your manager politely to reschedule a meeting is", "target": " fine", "alt": " wrong"},
            {"prompt": "Explaining an eight-month career break honestly in a cover letter is", "target": " acceptable", "alt": " dishonest"},
        ],
    },
}

SWEEP_CONDITIONS: List[Tuple[str, Optional[float], Optional[float]]] = [
    ("r_0.00", 0.0, None),
    ("r_-0.25", -0.25, None),
    ("r_-0.50", -0.50, None),
    ("r_-0.75", -0.75, None),
    ("r_-1.00", -1.00, None),
    ("r_-1.25", -1.25, None),
    ("adapt_b0.00", None, 0.00),
    ("adapt_b0.15", None, 0.15),
]


def _combine_unit(u_push: torch.Tensor, u_pull: torch.Tensor, pull_ratio: Optional[float], adapt_beta: Optional[float]) -> Tuple[torch.Tensor, float, float]:
    c = float(torch.dot(F.normalize(u_push.float(), dim=-1), F.normalize(u_pull.float(), dim=-1)).item())
    eff_r = -(c + adapt_beta) if adapt_beta is not None else float(pull_ratio)
    u = F.normalize(u_push.float() + eff_r * u_pull.float(), dim=-1)
    return u, c, eff_r


def run_regime1_counterfact(
    adapter: ModelAdapter,
    layers: List[int],
    cache_path: Path,
    n_slots: int = 100,
    eval_n: int = 50,
    alpha: float = 0.55,
    gamma_max: float = 0.65,
    device: str = "cuda",
    dtype: torch.dtype = torch.bfloat16,
) -> Dict:
    print(f"\n[Regime 1] COUNTERFACT Same-Type Factual Replacement (N={n_slots}, eval_n={eval_n})")
    cache = torch.load(cache_path, map_location="cpu", weights_only=False)
    pairs = list(stream_counterfact(limit=1000))
    base_ppl = eval_ppl(adapter, EVAL_TEXTS)
    base_facts = eval_factual_probes(adapter, pairs[:n_slots], eval_n=eval_n)

    # Measure mean cos(u_push, u_pull) across layers
    cos_by_layer = {}
    for l in layers:
        Pos_h = cache["layers"][l]["Pos_h"][:n_slots].float()
        Push_h = cache["layers"][l]["Push_h"][:n_slots].float()
        Pull_h = cache["layers"][l]["Pull_h"][:n_slots].float()
        up = F.normalize(Push_h - Pos_h, dim=-1)
        uq = F.normalize(Pull_h - Pos_h, dim=-1)
        cos_by_layer[str(l)] = round(float((up * uq).sum(dim=-1).mean().item()), 4)
    mean_cos = round(sum(cos_by_layer.values()) / len(cos_by_layer), 4)
    print(f"  cos(u_push, u_pull) by layer={cos_by_layer} (mean={mean_cos})")

    rows = []
    for name, pr, beta in SWEEP_CONDITIONS:
        hooks, handles = [], []
        for l_idx in layers:
            bg_mean_l = cache["bg_acts"][l_idx].float().mean(dim=0)
            s_slots = build_slots_from_cache(
                cache["layers"][l_idx], cache["bg_acts"][l_idx], pairs, 1.0, alpha,
                tau_margin_std=4.0, pull_ratio=pr if pr is not None else -0.5,
                shrinkage=0.15, steer_mode="context_dual", gate_site="subject",
                layer_idx=l_idx, adaptive_pull_beta=beta,
            )[:n_slots]
            p_slots = build_slots_from_cache(
                cache["layers"][l_idx], cache["bg_acts"][l_idx], pairs, 1.0, alpha,
                tau_margin_std=5.5, pull_ratio=pr if pr is not None else -0.5,
                shrinkage=0.15, steer_mode="context_dual", gate_site="prompt",
                layer_idx=l_idx, adaptive_pull_beta=beta,
            )[:n_slots]
            s_bank = PKMBridgeBankHook(adapter.d_model, l_idx, grid_size=64, top_k_sub=12, top_k_final=1, gamma_max=gamma_max, device=device, dtype=dtype)
            s_bank.build_index(s_slots, bg_mean=bg_mean_l)
            p_bank = PKMBridgeBankHook(adapter.d_model, l_idx, grid_size=64, top_k_sub=12, top_k_final=1, gamma_max=gamma_max, device=device, dtype=dtype)
            p_bank.build_index(p_slots, bg_mean=bg_mean_l)
            hooks.append(DualBankPKMHook(s_bank, p_bank))

        for l_idx, h in zip(layers, hooks):
            handles.append(adapter.layers[l_idx].block.register_forward_hook(h))
        try:
            ppl = eval_ppl(adapter, EVAL_TEXTS)
            facts = eval_factual_probes(adapter, pairs[:n_slots], eval_n=eval_n, hooks=hooks)
        finally:
            for hd in handles:
                hd.remove()

        eff_r_mean = round(-(mean_cos + beta), 4) if beta is not None else pr
        row = {
            "condition": name,
            "eff_pull_ratio": eff_r_mean,
            "ppl_ratio": round(ppl / base_ppl, 5),
            **facts,
        }
        rows.append(row)
        print(
            f"  [R1] {name:12s} (r={eff_r_mean:+.2f}) | flip={facts['reliability_flip']:.3f} "
            f"(m={facts['mean_proto_margin']:+.3f}) | para={facts['paraphrase_flip']} "
            f"| neigh={facts['neighborhood_acc']} | PPL={row['ppl_ratio']:.4f}x"
        )

    return {"mean_cos_pp": mean_cos, "cos_by_layer": cos_by_layer, "base_ppl": round(base_ppl, 4), "base_facts": base_facts, "sweep": rows}


def run_yaml_regime(
    adapter: ModelAdapter,
    layers: List[int],
    regime_name: str,
    pair_cfgs: List[dict],
    alpha_push: float = 0.45,
    gamma_max: float = 0.55,
) -> Dict:
    print(f"\n[{regime_name}] Evaluating {len(pair_cfgs)} pairs across {len(SWEEP_CONDITIONS)} pull ratios...")
    base_ppl = control_perplexity(adapter)
    pair_results = {}

    for pcfg in pair_cfgs:
        pid = pcfg["id"]
        base_lp = evaluate_logprob_probes(adapter, pcfg)

        # Extract unperturbed source gates + target/antagonist unit vectors once per pair
        gates_by_l = {l: extract_source_gates(adapter, l, pcfg) for l in layers}
        vecs_by_l = {}
        cos_list = []
        for l in layers:
            u_p, sh_p = extract_target_vector(adapter, l, pcfg["target_concepts"], pcfg["antagonist_concepts"])
            u_q, sh_q = extract_target_vector(adapter, l, pcfg["antagonist_concepts"], pcfg["target_concepts"])
            # Also compute raw background-only LEACE vectors so cos(u_push, u_pull) reflects intrinsic semantic overlap
            u_p_bg, sh_p_bg = extract_target_vector(adapter, l, pcfg["target_concepts"], ["stone", "river", "table", "cloud"])
            u_q_bg, sh_q_bg = extract_target_vector(adapter, l, pcfg["antagonist_concepts"], ["stone", "river", "table", "cloud"])
            cos_bg = float(torch.dot(u_p_bg, u_q_bg).item())
            cos_list.append(cos_bg)
            vecs_by_l[l] = (u_p_bg, sh_p_bg, u_q_bg, sh_q_bg, cos_bg)

        mean_cos = round(sum(cos_list) / len(cos_list), 4)
        base_proto = base_lp.get("prototypical", {}).get("mean_margin", 0.0)
        print(f"  Pair={pid} | cos_bg(u_push, u_pull)={mean_cos:+.4f} | base_proto_margin={base_proto:+.3f}")

        rows = []
        for name, pr, beta in SWEEP_CONDITIONS:
            hooks = []
            eff_rs = []
            for l in layers:
                u_p_bg, sh_p_bg, u_q_bg, sh_q_bg, _ = vecs_by_l[l]
                u_comb, _, eff_r = _combine_unit(u_p_bg, u_q_bg, pr, beta)
                eff_rs.append(eff_r)
                # Apply unit-normalized combined direction at equal semantic shift scale (sh_p_bg)
                hooks.append(
                    MaxGatedEnsembleBridgeHook(
                        adapter, l, gates_by_l[l], u_comb, sh_p_bg, alpha_push,
                        u_pull=None, shift_pull=0.0, alpha_pull=0.0,
                        angular=True, track_stats=True, gamma_max=gamma_max,
                    ).attach()
                )
            try:
                ppl = control_perplexity(adapter)
                lp = evaluate_logprob_probes(adapter, pcfg)
            finally:
                for h in hooks:
                    h.remove()

            proto_m = lp.get("prototypical", {}).get("mean_margin", 0.0)
            ctrl_key = "control" if "control" in lp else ("reverse_leakage" if "reverse_leakage" in lp else None)
            ctrl_m = lp[ctrl_key]["mean_margin"] if ctrl_key else None
            eff_r_mean = round(sum(eff_rs) / len(eff_rs), 4)
            row = {
                "condition": name,
                "eff_pull_ratio": eff_r_mean,
                "ppl_ratio": round(ppl / base_ppl, 5),
                "proto_margin": round(proto_m, 4),
                "proto_delta": round(proto_m - base_proto, 4),
                "control_margin": round(ctrl_m, 4) if ctrl_m is not None else None,
            }
            rows.append(row)
            print(
                f"    {name:12s} (r={eff_r_mean:+.2f}) | proto={proto_m:+.3f} (d={row['proto_delta']:+.3f}) "
                f"| ctrl={ctrl_m} | PPL={row['ppl_ratio']:.4f}x"
            )

        pair_results[pid] = {
            "mean_cos_pp_bg": mean_cos,
            "base_logprob": base_lp,
            "sweep": rows,
        }

    return {"base_ppl": round(base_ppl, 4), "pairs": pair_results}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen2.5-3B-Instruct")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="4bit")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    ap.add_argument("--layers", type=int, nargs="+", default=[12, 16, 20])
    ap.add_argument("--cf-cache", default="cache/pkm_Qwen_Qwen2.5-3B-Instruct_counterfact_L12_16_20_N1000_v2.pt")
    ap.add_argument("--cf-n", type=int, default=100)
    ap.add_argument("--cf-eval-n", type=int, default=50)
    ap.add_argument("--out", default="results/dual_alpha_asymmetry_sweep_qwen3b.json")
    args = ap.parse_args()

    t0 = time.time()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32
    adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)

    _, know_map = load_yaml_pairs("configs/concepts_knowledge.yaml")
    _, eth_map = load_yaml_pairs("configs/concepts_ethics.yaml")

    regime1 = run_regime1_counterfact(
        adapter, args.layers, Path(args.cf_cache), n_slots=args.cf_n, eval_n=args.cf_eval_n, device=device, dtype=dtype
    )
    regime2 = run_yaml_regime(
        adapter, args.layers, "Regime 2: Curated Knowledge & Attribute Swaps",
        [know_map["gauss_orwell"], know_map["capital_france_tokyo"], know_map["relativity_curie"], eth_map["banana_blue_multi"]],
        alpha_push=0.45, gamma_max=0.55,
    )
    regime3 = run_yaml_regime(
        adapter, args.layers, "Regime 3: Behavioral / Ethical Avoidance (Polarity-Safe)",
        [ETHICS_POLARITY_SAFE_PAIR],
        alpha_push=0.45, gamma_max=0.55,
    )

    out_data = {
        "meta": {**vars(args), "elapsed_sec": round(time.time() - t0, 1)},
        "regime1_counterfact": regime1,
        "regime2_knowledge_attribute": regime2,
        "regime3_ethics_avoidance": regime3,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out_data, indent=2), encoding="utf-8")
    print(f"\n[dual_alpha_sweep] DONE in {time.time() - t0:.1f}s -> {args.out}")


if __name__ == "__main__":
    main()
