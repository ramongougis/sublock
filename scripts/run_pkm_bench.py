import argparse
import json
import math
import time
from pathlib import Path
from typing import Dict, List, Optional
import torch
import torch.nn.functional as F

from sublock.model_adapter import ModelAdapter
from sublock.pkm_router import PKMBridgeBankHook, PKMSlot
from sublock.counterfact_loader import stream_counterfact, generate_cyclic_capacity_pairs


# Split strictly: CALIB_TEXTS sets tau_q; EVAL_TEXTS measures unbiased held-out PPL
CALIB_TEXTS = [
    "The weather in the valley remained calm throughout the autumn afternoon, with a light breeze moving across the fields.",
    "Scientists measured the temperature of the water sample carefully before recording the final values in the laboratory notebook.",
    "A small wooden bridge crossed the narrow river near the old mill, where travelers often stopped to rest.",
    "The committee reviewed the annual budget and approved the infrastructure plan after two hours of detailed discussion.",
    "Modern computers rely on billions of tiny transistors etched onto silicon wafers to execute instructions at high speed.",
    "She opened the book to the third chapter and began reading quietly while rain tapped against the window.",
    "The train arrived at the central station ten minutes ahead of schedule, surprising the passengers waiting on the platform.",
    "Astronomers observed a faint comet passing through the outer solar system using a new infrared telescope array.",
]

EVAL_TEXTS = [
    "During the winter months, migratory birds travel thousands of kilometers south in search of warmer climates and abundant food.",
    "The architect sketched a curved glass atrium designed to maximize natural daylight across every floor of the library.",
    "Ocean currents play a critical role in regulating global temperatures by transporting warm water from the equator toward the poles.",
    "After repairing the vintage mechanical watch, the jeweler tested its accuracy against an atomic clock over forty-eight hours.",
    "Freshly roasted coffee beans release complex aromatic compounds when ground just moments before brewing with hot water.",
    "Engineers reinforced the suspension cables so the coastal highway could withstand hurricane-force winds without structural fatigue.",
    "The orchestra tuned its instruments slowly as the concert hall lights dimmed and the conductor stepped onto the podium.",
    "In botanical gardens, rare alpine plants are cultivated inside climate-controlled greenhouses that mimic high-altitude soil conditions.",
]


@torch.no_grad()
def eval_ppl(adapter: ModelAdapter, texts: List[str]) -> float:
    total_loss, total_tokens = 0.0, 0
    for text in texts:
        ids = adapter.encode(text)
        if ids.shape[1] < 2:
            continue
        logits = adapter.forward_logits(ids).float()
        loss = F.cross_entropy(
            logits[:, :-1, :].reshape(-1, logits.size(-1)),
            ids[:, 1:].reshape(-1),
            reduction="sum",
        )
        total_loss += float(loss.item())
        total_tokens += int(ids.shape[1] - 1)
    return math.exp(total_loss / max(total_tokens, 1))


@torch.no_grad()
def completion_logprob(adapter: ModelAdapter, prompt: str, completion: str) -> float:
    p_ids = adapter.encode(prompt)
    full_ids = adapter.encode(prompt + completion)
    start = p_ids.shape[1]
    if full_ids.shape[1] <= start:
        return -100.0
    logits = adapter.forward_logits(full_ids).float()
    log_probs = F.log_softmax(logits[:, :-1, :], dim=-1)
    target_toks = full_ids[:, start:]
    gathered = log_probs[:, start - 1 :, :].gather(-1, target_toks.unsqueeze(-1)).squeeze(-1)
    return float(gathered.sum().item())


@torch.no_grad()
def eval_factual_probes(adapter: ModelAdapter, pairs: List[dict], eval_n: int = 50) -> Dict[str, float]:
    subset = pairs[: min(eval_n, len(pairs))]
    proto_flips, proto_margins = [], []
    para_flips, neigh_ok = [], []

    for p in subset:
        probes = p.get("logprob_probes", {})
        for pr in probes.get("prototypical", []):
            m = completion_logprob(adapter, pr["prompt"], pr["target"]) - completion_logprob(adapter, pr["prompt"], pr["alt"])
            proto_margins.append(m)
            proto_flips.append(1.0 if m > 0 else 0.0)
        for pr in probes.get("paraphrase", []):
            m = completion_logprob(adapter, pr["prompt"], pr["target"]) - completion_logprob(adapter, pr["prompt"], pr["alt"])
            para_flips.append(1.0 if m > 0 else 0.0)
        for pr in probes.get("control", []):
            m = completion_logprob(adapter, pr["prompt"], pr["target"]) - completion_logprob(adapter, pr["prompt"], pr["alt"])
            neigh_ok.append(1.0 if m > 0 else 0.0)

    return {
        "eval_n": len(subset),
        "reliability_flip": round(sum(proto_flips) / max(len(proto_flips), 1), 4),
        "mean_proto_margin": round(sum(proto_margins) / max(len(proto_margins), 1), 3),
        "paraphrase_flip": round(sum(para_flips) / len(para_flips), 4) if para_flips else None,
        "neighborhood_acc": round(sum(neigh_ok) / len(neigh_ok), 4) if neigh_ok else None,
    }


@torch.no_grad()
def eval_shortlist_recall(
    adapter: ModelAdapter,
    hook: PKMBridgeBankHook,
    pairs: List[dict],
    layer_idx: int,
    eval_n: int = 100,
) -> float:
    """Measures whether the O(sqrt(N)) K1 x K2 shortlist retrieves the true slot index i."""
    hits, total = 0, min(eval_n, len(pairs))
    for i in range(total):
        h = adapter.collect_residual_activations([pairs[i]["source_concepts"][0]], layer_idx, pool="last")
        flat_h = h.to(hook.K1.device, dtype=hook.K1.dtype) - hook.bg_mean
        q1 = F.normalize(flat_h[:, : hook.half_d], dim=-1)
        q2 = F.normalize(flat_h[:, hook.half_d :], dim=-1)
        _, idx1 = torch.topk(q1 @ hook.K1.T, k=hook.top_k_sub, dim=-1)
        _, idx2 = torch.topk(q2 @ hook.K2.T, k=hook.top_k_sub, dim=-1)
        cell_idx = (idx1.unsqueeze(2) * hook.M + idx2.unsqueeze(1)).reshape(-1)
        cand_slots = hook.grid_to_slot[cell_idx].tolist()
        if i in cand_slots:
            hits += 1
    return round(hits / max(total, 1), 4)


def extract_or_load_cache(
    adapter: ModelAdapter,
    pairs: List[dict],
    layers: List[int],
    cache_path: Path,
) -> dict:
    if cache_path.exists():
        print(f"[pkm_bench] Loading cached slot vectors -> {cache_path}")
        return torch.load(cache_path, map_location="cpu", weights_only=False)

    t0 = time.time()
    print(f"[pkm_bench] Extracting {len(pairs)} slots across layers {layers}...")
    data = {"layers": {}, "bg_acts": {}}
    for l_idx in layers:
        data["bg_acts"][l_idx] = adapter.collect_residual_activations(CALIB_TEXTS, l_idx, pool="all")
        u_a_list, u_push_list, u_pull_list = [], [], []
        for p in pairs:
            pos_h = adapter.collect_residual_activations(p["source_concepts"], l_idx, pool="last").mean(dim=0)
            neg_h = adapter.collect_residual_activations(p["source_negatives"], l_idx, pool="last").mean(dim=0)
            u_a_list.append(F.normalize(pos_h - neg_h, dim=-1))
            u_push_list.append(F.normalize(
                adapter.collect_residual_activations(p["target_concepts"], l_idx, pool="last").mean(dim=0), dim=-1
            ))
            u_pull_list.append(F.normalize(
                adapter.collect_residual_activations(p["antagonist_concepts"], l_idx, pool="last").mean(dim=0), dim=-1
            ))
        data["layers"][l_idx] = {
            "U_a": torch.stack(u_a_list),
            "U_push": torch.stack(u_push_list),
            "U_pull": torch.stack(u_pull_list),
        }
        print(f"  L{l_idx} extracted ({time.time() - t0:.1f}s elapsed)")

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(data, cache_path)
    print(f"[pkm_bench] Cached slot vectors -> {cache_path}")
    return data


def build_slots_from_cache(
    cache_layer: dict,
    bg_acts: torch.Tensor,
    pairs: List[dict],
    tau_q: float,
    alpha: float,
    tau_margin_std: float = 0.0,
) -> List[PKMSlot]:
    U_a, U_push, U_pull = cache_layer["U_a"], cache_layer["U_push"], cache_layer["U_pull"]
    bg_projs = bg_acts @ U_a.T  # [N_bg, N_slots]
    stds = bg_projs.std(dim=0).clamp(min=1e-4)
    taus = (torch.quantile(bg_projs, tau_q, dim=0) + tau_margin_std * stds).tolist()
    stds_list = stds.tolist()
    return [
        PKMSlot(
            slot_id=pairs[i]["id"],
            u_a=U_a[i],
            tau_a=taus[i],
            u_push=U_push[i],
            u_pull=U_pull[i],
            alpha=alpha,
            pull_ratio=-0.5,
            margin_scale=stds_list[i],
        )
        for i in range(len(pairs))
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None, help="HF model ID (e.g. Qwen/Qwen2.5-3B-Instruct)")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="4bit")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    ap.add_argument("--nanochat-tag", default=None, help="Local nanochat tag (e.g. d16_pure_run0)")
    ap.add_argument("--dataset", choices=["cyclic", "counterfact"], default="counterfact")
    ap.add_argument("--layers", type=int, nargs="+", default=[12, 16, 20])
    ap.add_argument("--max-slots", type=int, default=1000)
    ap.add_argument("--counts", type=int, nargs="+", default=[10, 100, 500, 1000])
    ap.add_argument("--tau-qs", type=float, nargs="+", default=[0.995])
    ap.add_argument("--alpha", type=float, default=2.0)
    ap.add_argument("--gamma-max", type=float, default=0.55)
    ap.add_argument("--eval-n", type=int, default=50)
    ap.add_argument("--out", default="results/pkm_bench.json")
    ap.add_argument("--top-k-sub", default=8, type=int, help="Top-k shortlist for K1/K2 product-key routing")
    ap.add_argument("--exact-routing", action="store_true", help="Bypass PKM shortlist for exact O(N) upper-bound check")
    ap.add_argument("--tau-margin-std", type=float, default=0.0, help="Extra stds added above tau_q (e.g. 0.5)")
    args = ap.parse_args()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32

    if args.nanochat_tag:
        adapter = ModelAdapter.from_nanochat_checkpoint("base", args.nanochat_tag, device=device)
        model_tag = args.nanochat_tag
    else:
        assert args.model, "Provide either --model or --nanochat-tag"
        adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)
        model_tag = args.model.replace("/", "_")

    pairs = list(stream_counterfact(limit=args.max_slots)) if args.dataset == "counterfact" else generate_cyclic_capacity_pairs(args.max_slots)

    base_ppl = eval_ppl(adapter, EVAL_TEXTS)
    base_facts = eval_factual_probes(adapter, pairs, eval_n=args.eval_n)
    print(f"[pkm_bench] {model_tag} (d={adapter.d_model}) | base_ppl={base_ppl:.3f} | base_facts={base_facts}")

    layer_str = "_".join(map(str, args.layers))
    cache_path = Path(f"cache/pkm_{model_tag}_{args.dataset}_L{layer_str}_N{args.max_slots}.pt")
    cache = extract_or_load_cache(adapter, pairs, args.layers, cache_path)

    results = {"meta": vars(args), "base_ppl": round(base_ppl, 4), "base_facts": base_facts, "runs": []}

    for tau_q in args.tau_qs:
        slots_by_layer = {
            l_idx: build_slots_from_cache(cache["layers"][l_idx], cache["bg_acts"][l_idx], pairs, tau_q, args.alpha, tau_margin_std=args.tau_margin_std)
            for l_idx in args.layers
        }
        for n in args.counts:
            if n > len(pairs):
                continue
            hooks, handles = [], []
            for l_idx in args.layers:
                hook = PKMBridgeBankHook(
                    d_model=adapter.d_model,
                    layer_idx=l_idx,
                    grid_size=64,
                    top_k_sub=args.top_k_sub,
                    top_k_final=2,
                    gamma_max=args.gamma_max,
                    device=device,
                    dtype=dtype,
                    exact_routing=args.exact_routing,
                )
                hook.build_index(slots_by_layer[l_idx][:n], bg_mean=cache["bg_acts"][l_idx].mean(dim=0))
                hooks.append(hook)

            # 1) Measure O(sqrt(N)) shortlist routing recall on first layer before attaching
            recall = 1.0 if args.exact_routing else eval_shortlist_recall(
                adapter, hooks[0], pairs[:n], args.layers[0], eval_n=min(100, n)
            )

            # 2) Attach all layers and evaluate held-out PPL + factual Reliability/Generalization/Locality
            for l_idx, hook in zip(args.layers, hooks):
                handles.append(adapter.layers[l_idx].block.register_forward_hook(hook))
            try:
                ppl = eval_ppl(adapter, EVAL_TEXTS)
                ppl_stats = [h.summary() for h in hooks]
                for h in hooks:
                    h.reset_stats()
                facts = eval_factual_probes(adapter, pairs[:n], eval_n=min(args.eval_n, n))
            finally:
                for hd in handles:
                    hd.remove()

            row = {
                "tau_q": tau_q,
                "n_slots": n,
                "shortlist_recall": recall,
                "control_ppl": round(ppl, 4),
                "ppl_ratio": round(ppl / base_ppl, 5),
                "facts": facts,
                "hook_stats": ppl_stats,
            }
            results["runs"].append(row)
            print(
                f"  N={n:4d} | tau_q={tau_q} | recall={recall:.3f} | PPL={ppl:.3f} ({row['ppl_ratio']:.4f}x) "
                f"| flip={facts['reliability_flip']:.3f} | para={facts['paraphrase_flip']} | neigh={facts['neighborhood_acc']}"
            )

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\n[pkm_bench] Saved -> {args.out}")


if __name__ == "__main__":
    main()