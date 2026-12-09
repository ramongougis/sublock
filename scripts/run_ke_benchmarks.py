"""
Step 34b: Unified Knowledge-Editing Benchmark Suite (ZsRE, MQuAKE, RippleEdits).

Evaluates SubLock's O(sqrt(N)) DualBankPKMHook across all 3 standardized knowledge-editing
benchmarks alongside our existing COUNTERFACT results:
  1. ZsRE        : Single-hop Efficacy, Paraphrase Generalization, Locality, & Held-Out PPL
                   at concurrent slot counts (e.g. N = 100 -> 1,000), scored via BOTH
                   logprob flip AND greedy generation accuracy.
  2. MQuAKE      : Multi-hop QA after counterfactual editing (`MQuAKE-CF-3k-v2`), comparing
                   Base vs. PKM Direct vs. PKM + Explicit CoT Decomposition (testing whether
                   emitting intermediate 1-hop facts trips our PKM gates for 2-hop/3-hop propagation!).
  3. RippleEdits : Categorized ripple accuracy across Logical_Generalization, Compositionality_I/II,
                   Subject_Aliasing, Preservation, and Relation_Specificity (Base vs. PKM Direct vs. PKM + CoT).

Reuses the exact bfloat16-cache / float32-router DualBankPKMHook stack from `scripts/run_pkm_bench.py`.
"""
from __future__ import annotations

import argparse
import json
import re
import string
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.run_pkm_bench import (
    EVAL_TEXTS,
    build_slots_from_cache,
    ensure_bos_in_bg,
    ensure_subject_cache,
    eval_factual_probes,
    eval_ppl,
    extract_or_load_cache,
)
from sublock.ke_loaders import load_mquake, load_rippleedits, load_zsre
from sublock.model_adapter import ModelAdapter
from sublock.pkm_router import DualBankPKMHook, PKMBridgeBankHook


def _norm_ans(s: str) -> str:
    s = (s or "").lower().strip()
    s = "".join(ch for ch in s if ch not in string.punctuation)
    return re.sub(r"\s+", " ", s).strip()


def answer_matches(pred: str, aliases: List[str]) -> bool:
    pn = _norm_ans(pred)
    if not pn:
        return False
    for a in aliases:
        an = _norm_ans(a)
        if not an:
            continue
        if an in pn or re.search(rf"\b{re.escape(an)}\b", pn):
            return True
    return False


@torch.no_grad()
def greedy_complete(adapter: ModelAdapter, prompt: str, max_new_tokens: int = 24) -> str:
    ids = adapter.encode(prompt)
    out = adapter.model.generate(
        ids,
        max_new_tokens=max_new_tokens,
        do_sample=False,
        pad_token_id=adapter.tokenizer.eos_token_id,
    )
    return adapter.decode(out[0, ids.shape[1]:].tolist()).strip()


@torch.no_grad()
def chat_cot_answer(adapter: ModelAdapter, question: str, max_new_tokens: int = 140) -> str:
    prompt = (
        "Answer the following question step by step. First state each relevant atomic fact clearly "
        "in a short declarative sentence, then end with 'Final Answer: <answer>'.\n\n"
        f"Question: {question}"
    )
    return adapter.generate_chat(prompt, max_new_tokens=max_new_tokens, temperature=0.0, seed=42)


def attach_dual_bank_hooks(
    adapter: ModelAdapter,
    layers: List[int],
    cache: Dict[str, Any],
    pairs: List[Dict[str, Any]],
    alpha: float,
    gamma_max: float,
    grid_size: int,
    top_k_sub: int,
    tau_margin_std: float,
    prompt_tau_margin_std: float,
    adaptive_pull_beta: Optional[float],
    dtype: torch.dtype,
    gate_site: str = "dual_bank",
) -> Tuple[List[Any], List[Any]]:
    hooks: List[Any] = []
    handles: List[Any] = []
    device = str(adapter.device)
    for l_idx in layers:
        bg_f_l = cache["bg_acts"][l_idx].float()
        bg_mean_l = bg_f_l.mean(dim=0)
        bg_std_l = bg_f_l.std(dim=0)
        prompt_slots = build_slots_from_cache(
            cache["layers"][l_idx], cache["bg_acts"][l_idx], pairs,
            tau_q=1.0, alpha=alpha, tau_margin_std=prompt_tau_margin_std,
            pull_ratio=-0.5, shrinkage=0.15, steer_mode="context_dual",
            gate_site="prompt", layer_idx=l_idx, adaptive_pull_beta=adaptive_pull_beta,
        )
        p_bank = PKMBridgeBankHook(
            d_model=adapter.d_model, layer_idx=l_idx, grid_size=grid_size,
            top_k_sub=top_k_sub, top_k_final=1, gamma_max=gamma_max,
            device=device, dtype=dtype, exact_routing=False,
        )
        p_bank.build_index(prompt_slots, bg_mean=bg_mean_l, bg_std=bg_std_l)
        if gate_site == "prompt":
            hook_obj: Any = p_bank
        else:
            subj_slots = build_slots_from_cache(
                cache["layers"][l_idx], cache["bg_acts"][l_idx], pairs,
                tau_q=1.0, alpha=alpha, tau_margin_std=tau_margin_std,
                pull_ratio=-0.5, shrinkage=0.15, steer_mode="context_dual",
                gate_site="subject", layer_idx=l_idx, adaptive_pull_beta=adaptive_pull_beta,
            )
            s_bank = PKMBridgeBankHook(
                d_model=adapter.d_model, layer_idx=l_idx, grid_size=grid_size,
                top_k_sub=top_k_sub, top_k_final=1, gamma_max=gamma_max,
                device=device, dtype=dtype, exact_routing=False,
            )
            s_bank.build_index(subj_slots, bg_mean=bg_mean_l, bg_std=bg_std_l)
            hook_obj = DualBankPKMHook(s_bank, p_bank)
        handle = adapter.layers[l_idx].block.register_forward_hook(hook_obj)
        hooks.append(hook_obj)
        handles.append(handle)
    return hooks, handles


def run_zsre_bench(
    adapter: ModelAdapter,
    model_tag: str,
    layers: List[int],
    args: argparse.Namespace,
) -> Dict[str, Any]:
    pairs = load_zsre(limit=args.zsre_slots)
    print(f"\n{'='*80}\n[ke:zsre] Loaded {len(pairs)} ZsRE edits | eval_n={args.eval_n}\n{'='*80}")
    base_ppl = eval_ppl(adapter, EVAL_TEXTS)
    base_lp = eval_factual_probes(adapter, pairs, eval_n=min(args.eval_n, len(pairs)))

    # Base greedy generation accuracy on efficacy, paraphrase, locality
    n_gen = min(args.gen_n, len(pairs))
    base_eff = sum(answer_matches(greedy_complete(adapter, p["prompt"], 18), [p["target_new"]]) for p in pairs[:n_gen]) / max(n_gen, 1)
    base_loc_preds = [greedy_complete(adapter, p["locality_prompt"], 18) if p["locality_prompt"] else "" for p in pairs[:n_gen]]
    base_loc_acc = sum(
        answer_matches(pred, [p["locality_answer"]])
        for pred, p in zip(base_loc_preds, pairs[:n_gen]) if p["locality_answer"]
    ) / max(sum(1 for p in pairs[:n_gen] if p["locality_answer"]), 1)

    ltag = "_".join(map(str, layers))
    cache_path = Path(f"cache/pkm_{model_tag}_zsre_L{ltag}_N{len(pairs)}_v2.pt")
    cache = extract_or_load_cache(adapter, pairs, layers, cache_path, batch_size=args.batch_size)
    cache = ensure_bos_in_bg(adapter, cache, layers, cache_path)
    cache = ensure_subject_cache(adapter, cache, pairs, layers, cache_path, batch_size=max(args.batch_size, 16))

    counts = sorted({min(c, len(pairs)) for c in args.zsre_counts if c > 0})
    runs = []
    for n_slots in counts:
        sub_pairs = pairs[:n_slots]
        sub_cache = {
            "bg_acts": cache["bg_acts"],
            "layers": {l: {k: v[:n_slots] for k, v in cache["layers"][l].items()} for l in layers},
        }
        hooks, handles = attach_dual_bank_hooks(
            adapter, layers, sub_cache, sub_pairs,
            alpha=args.alpha, gamma_max=args.gamma_max,
            grid_size=args.grid_size, top_k_sub=args.top_k_sub,
            tau_margin_std=args.tau_margin_std, prompt_tau_margin_std=args.prompt_tau_margin_std,
            adaptive_pull_beta=args.adaptive_pull_beta, dtype=args._torch_dtype,
        )
        try:
            ppl = eval_ppl(adapter, EVAL_TEXTS)
            lp = eval_factual_probes(adapter, sub_pairs, eval_n=min(args.eval_n, n_slots))
            ng = min(n_gen, n_slots)
            eff_em = sum(answer_matches(greedy_complete(adapter, p["prompt"], 18), [p["target_new"]]) for p in sub_pairs[:ng]) / max(ng, 1)
            para_em = sum(answer_matches(greedy_complete(adapter, p["rephrase_prompt"], 18), [p["target_new"]]) for p in sub_pairs[:ng]) / max(ng, 1)
            loc_match_base = 0
            loc_gold_ok = 0
            loc_tot = 0
            for idx_g, p in enumerate(sub_pairs[:ng]):
                if not p["locality_prompt"]:
                    continue
                loc_tot += 1
                pred = greedy_complete(adapter, p["locality_prompt"], 18)
                if _norm_ans(pred[:30]) == _norm_ans(base_loc_preds[idx_g][:30]):
                    loc_match_base += 1
                if p["locality_answer"] and answer_matches(pred, [p["locality_answer"]]):
                    loc_gold_ok += 1
            row = {
                "n_slots": n_slots,
                "ppl": round(ppl, 4),
                "ppl_ratio": round(ppl / base_ppl, 5),
                "logprob": lp,
                "gen_n": ng,
                "efficacy_em": round(eff_em, 4),
                "paraphrase_em": round(para_em, 4),
                "locality_gold_em": round(loc_gold_ok / max(loc_tot, 1), 4),
                "locality_retention_vs_base": round(loc_match_base / max(loc_tot, 1), 4),
            }
            print(
                f"  [zsre N={n_slots}] PPL={row['ppl_ratio']:.4f}x | LP_flip={lp['reliability_flip']:.3f} "
                f"para_LP={lp['paraphrase_flip']:.3f} | EM eff={eff_em:.3f} para={para_em:.3f} "
                f"loc_gold={row['locality_gold_em']:.3f} loc_ret={row['locality_retention_vs_base']:.3f}"
            )
            runs.append(row)
        finally:
            for hd in handles:
                hd.remove()

    return {
        "base_ppl": round(base_ppl, 4),
        "base_logprob": base_lp,
        "base_efficacy_em": round(base_eff, 4),
        "base_locality_gold_em": round(base_loc_acc, 4),
        "runs": runs,
    }


def run_mquake_bench(
    adapter: ModelAdapter,
    model_tag: str,
    layers: List[int],
    args: argparse.Namespace,
) -> Dict[str, Any]:
    bundle = load_mquake(limit=args.mquake_cases)
    cases = bundle["cases"]
    slots = bundle["slot_pairs"]
    print(f"\n{'='*80}\n[ke:mquake] Loaded {len(cases)} multi-hop cases ({len(slots)} atomic 1-hop slots)\n{'='*80}")

    base_ppl = eval_ppl(adapter, EVAL_TEXTS)

    def _eval_cases(use_cot: bool) -> Dict[str, Any]:
        one_hop_ok, one_hop_tot = 0, 0
        mh_new_ok, mh_old_ok = 0, 0
        samples = []
        for c in cases:
            for ed in c["edits"]:
                one_hop_tot += 1
                p1 = greedy_complete(adapter, ed["prompt"], 16)
                if answer_matches(p1, [ed["target_new"]]):
                    one_hop_ok += 1
            q = c["questions"][0]
            if use_cot:
                pred = chat_cot_answer(adapter, q, max_new_tokens=150)
            else:
                pred = greedy_complete(adapter, f"Question: {q}\nShort answer:", 24)
            hit_new = answer_matches(pred, c["new_aliases"])
            hit_old = answer_matches(pred, c["old_aliases"])
            mh_new_ok += int(hit_new)
            mh_old_ok += int(hit_old)
            if len(samples) < 12:
                samples.append({
                    "case_id": c["case_id"], "n_hops": c["n_hops"], "question": q,
                    "new_answer": c["new_answer"], "old_answer": c["old_answer"],
                    "hit_new": hit_new, "hit_old": hit_old, "pred": pred[:240],
                })
        n = max(len(cases), 1)
        return {
            "n_cases": len(cases),
            "one_hop_em": round(one_hop_ok / max(one_hop_tot, 1), 4),
            "multihop_new_acc": round(mh_new_ok / n, 4),
            "multihop_old_acc": round(mh_old_ok / n, 4),
            "samples": samples,
        }

    base_direct = _eval_cases(use_cot=False)
    base_cot = _eval_cases(use_cot=True) if args.run_cot else None
    print(f"  [mquake base] Direct={ {k:v for k,v in base_direct.items() if k!='samples'} }")
    if base_cot:
        print(f"  [mquake base] CoT   ={ {k:v for k,v in base_cot.items() if k!='samples'} }")

    ltag = "_".join(map(str, layers))
    cache_path = Path(f"cache/pkm_{model_tag}_mquake_L{ltag}_N{len(slots)}_v2.pt")
    cache = extract_or_load_cache(adapter, slots, layers, cache_path, batch_size=args.batch_size)
    cache = ensure_bos_in_bg(adapter, cache, layers, cache_path)
    cache = ensure_subject_cache(adapter, cache, slots, layers, cache_path, batch_size=max(args.batch_size, 16))

    hooks, handles = attach_dual_bank_hooks(
        adapter, layers, cache, slots,
        alpha=args.alpha, gamma_max=args.gamma_max,
        grid_size=args.grid_size, top_k_sub=args.top_k_sub,
        tau_margin_std=args.tau_margin_std, prompt_tau_margin_std=args.prompt_tau_margin_std,
        adaptive_pull_beta=args.adaptive_pull_beta, dtype=args._torch_dtype,
        gate_site=args.gate_site,
    )
    try:
        ppl = eval_ppl(adapter, EVAL_TEXTS)
        pkm_direct = _eval_cases(use_cot=False)
        pkm_cot = _eval_cases(use_cot=True) if args.run_cot else None
    finally:
        for hd in handles:
            hd.remove()

    print(f"  [mquake PKM]  PPL={ppl/base_ppl:.4f}x | Direct={ {k:v for k,v in pkm_direct.items() if k!='samples'} }")
    if pkm_cot:
        print(f"  [mquake PKM]  CoT   ={ {k:v for k,v in pkm_cot.items() if k!='samples'} }")

    return {
        "n_cases": len(cases),
        "n_atomic_slots": len(slots),
        "base_ppl": round(base_ppl, 4),
        "pkm_ppl": round(ppl, 4),
        "ppl_ratio": round(ppl / base_ppl, 5),
        "base_direct": base_direct,
        "base_cot": base_cot,
        "pkm_direct": pkm_direct,
        "pkm_cot": pkm_cot,
    }


def run_rippleedits_bench(
    adapter: ModelAdapter,
    model_tag: str,
    layers: List[int],
    args: argparse.Namespace,
) -> Dict[str, Any]:
    bundle = load_rippleedits(split=args.ripple_split, limit=args.ripple_cases)
    cases = bundle["cases"]
    slots = bundle["slot_pairs"]
    print(f"\n{'='*80}\n[ke:rippleedits:{bundle['split']}] Loaded {len(cases)} edit cases\n{'='*80}")

    base_ppl = eval_ppl(adapter, EVAL_TEXTS)

    def _eval_ripple(use_cot: bool) -> Dict[str, Any]:
        eff_ok = 0
        cat_hits: Dict[str, int] = {}
        cat_tot: Dict[str, int] = {}
        for c in cases:
            ed = c["edit"]
            p_eff = greedy_complete(adapter, ed["prompt"], 16)
            eff_ok += int(answer_matches(p_eff, [ed["target_new"]]))
            for cat, qs in c["categories"].items():
                for q in qs[:2]:  # Cap 2 queries/category/case for balanced variance
                    cat_tot[cat] = cat_tot.get(cat, 0) + 1
                    if use_cot and cat in ("Logical_Generalization", "Compositionality_I", "Compositionality_II"):
                        pred = chat_cot_answer(adapter, q["prompt"], max_new_tokens=130)
                    else:
                        pred = greedy_complete(adapter, q["prompt"], 20)
                    if answer_matches(pred, q["answers"]):
                        cat_hits[cat] = cat_hits.get(cat, 0) + 1
        out = {
            "n_cases": len(cases),
            "efficacy_em": round(eff_ok / max(len(cases), 1), 4),
            "categories": {
                cat: {
                    "n": cat_tot[cat],
                    "acc": round(cat_hits.get(cat, 0) / max(cat_tot[cat], 1), 4),
                }
                for cat in sorted(cat_tot)
            },
        }
        return out

    base_direct = _eval_ripple(use_cot=False)
    print(f"  [ripple base] Direct={base_direct}")

    ltag = "_".join(map(str, layers))
    cache_path = Path(f"cache/pkm_{model_tag}_ripple_{bundle['split'].lower()}_L{ltag}_N{len(slots)}_v2.pt")
    cache = extract_or_load_cache(adapter, slots, layers, cache_path, batch_size=args.batch_size)
    cache = ensure_bos_in_bg(adapter, cache, layers, cache_path)
    cache = ensure_subject_cache(adapter, cache, slots, layers, cache_path, batch_size=max(args.batch_size, 16))

    hooks, handles = attach_dual_bank_hooks(
        adapter, layers, cache, slots,
        alpha=args.alpha, gamma_max=args.gamma_max,
        grid_size=args.grid_size, top_k_sub=args.top_k_sub,
        tau_margin_std=args.tau_margin_std, prompt_tau_margin_std=args.prompt_tau_margin_std,
        adaptive_pull_beta=args.adaptive_pull_beta, dtype=args._torch_dtype,
        gate_site=args.gate_site,
    )
    try:
        ppl = eval_ppl(adapter, EVAL_TEXTS)
        pkm_direct = _eval_ripple(use_cot=False)
        pkm_cot = _eval_ripple(use_cot=True) if args.run_cot else None
    finally:
        for hd in handles:
            hd.remove()

    print(f"  [ripple PKM]  PPL={ppl/base_ppl:.4f}x | Direct={pkm_direct}")
    if pkm_cot:
        print(f"  [ripple PKM]  CoT   ={pkm_cot}")

    return {
        "split": bundle["split"],
        "n_cases": len(cases),
        "base_ppl": round(base_ppl, 4),
        "pkm_ppl": round(ppl, 4),
        "ppl_ratio": round(ppl / base_ppl, 5),
        "base_direct": base_direct,
        "pkm_direct": pkm_direct,
        "pkm_cot": pkm_cot,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="4bit")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    ap.add_argument("--layers", type=int, nargs="+", default=None)
    ap.add_argument("--benchmarks", nargs="+", choices=["zsre", "mquake", "rippleedits"], default=["zsre", "mquake", "rippleedits"])
    ap.add_argument("--zsre-slots", type=int, default=1000)
    ap.add_argument("--zsre-counts", type=int, nargs="+", default=[100, 1000])
    ap.add_argument("--eval-n", type=int, default=200)
    ap.add_argument("--gen-n", type=int, default=100)
    ap.add_argument("--mquake-cases", type=int, default=100)
    ap.add_argument("--ripple-split", choices=["popular", "recent", "random"], default="popular")
    ap.add_argument("--ripple-cases", type=int, default=100)
    ap.add_argument("--alpha", type=float, default=0.45)
    ap.add_argument("--gamma-max", type=float, default=0.65)
    ap.add_argument("--grid-size", type=int, default=64)
    ap.add_argument("--top-k-sub", type=int, default=12)
    ap.add_argument("--tau-margin-std", type=float, default=4.0)
    ap.add_argument("--prompt-tau-margin-std", type=float, default=5.5)
    ap.add_argument("--adaptive-pull-beta", type=float, default=0.0)
    ap.add_argument("--gate-site", choices=["dual_bank", "prompt"], default="dual_bank")
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--run-cot", action="store_true", default=True)
    ap.add_argument("--no-cot", dest="run_cot", action="store_false")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    t0 = time.time()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32
    adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)
    model_tag = args.model.replace("/", "_")

    if args.layers:
        layers = args.layers
    else:
        fracs = [0.28, 0.39, 0.50, 0.61, 0.71]
        layers = sorted({max(0, min(adapter.num_layers - 1, int(round(f * (adapter.num_layers - 1))))) for f in fracs})

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    report = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {
        "meta": {**vars(args), "layers": layers, "d_model": adapter.d_model},
        "benchmarks": {},
    }
    args._torch_dtype = dtype

    print(f"[ke_bench] Model={args.model} (L={adapter.num_layers}, d={adapter.d_model}) | layers={layers}")

    runners = {
        "zsre": run_zsre_bench,
        "mquake": run_mquake_bench,
        "rippleedits": run_rippleedits_bench,
    }
    for bname in args.benchmarks:
        if bname in report["benchmarks"]:
            print(f"[ke_bench] SKIP {bname} (already in {out_path})")
            continue
        report["benchmarks"][bname] = runners[bname](adapter, model_tag, layers, args)
        report["meta"]["elapsed_sec"] = round(time.time() - t0, 1)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"\n[ke_bench] COMPLETE ({round(time.time() - t0, 1)}s) -> {out_path}")


if __name__ == "__main__":
    main()
