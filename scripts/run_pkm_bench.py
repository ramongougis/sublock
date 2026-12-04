import argparse
import json
import math
import time
from pathlib import Path
import torch
import torch.nn.functional as F

from sublock.model_adapter import ModelAdapter
from sublock.pkm_router import PKMBridgeBankHook, PKMSlot
from sublock.counterfact_loader import generate_cyclic_capacity_pairs


CONTROL_TEXTS = [
    "The weather in the valley remained calm throughout the autumn afternoon, with a light breeze moving across the fields.",
    "Scientists measured the temperature of the water sample carefully before recording the final values in the laboratory notebook.",
    "A small wooden bridge crossed the narrow river near the old mill, where travelers often stopped to rest.",
    "The committee reviewed the annual budget and approved the infrastructure plan after two hours of detailed discussion.",
    "Modern computers rely on billions of tiny transistors etched onto silicon wafers to execute instructions at high speed.",
    "She opened the book to the third chapter and began reading quietly while rain tapped against the window.",
    "The train arrived at the central station ten minutes ahead of schedule, surprising the passengers waiting on the platform.",
    "Astronomers observed a faint comet passing through the outer solar system using a new infrared telescope array.",
]


@torch.no_grad()
def eval_control_ppl(adapter: ModelAdapter, texts: list[str]) -> float:
    total_loss = 0.0
    total_tokens = 0
    for text in texts:
        ids = adapter.encode(text)  # [1, T]
        if ids.shape[1] < 2:
            continue
        logits = adapter.forward_logits(ids).float()
        shift_logits = logits[:, :-1, :].contiguous()
        shift_labels = ids[:, 1:].contiguous()
        loss = F.cross_entropy(
            shift_logits.view(-1, shift_logits.size(-1)),
            shift_labels.view(-1),
            reduction="sum",
        )
        total_loss += float(loss.item())
        total_tokens += int(shift_labels.numel())
    return math.exp(total_loss / max(total_tokens, 1))


def extract_slots(
    adapter: ModelAdapter,
    pairs: list[dict],
    layer_idx: int,
    bg_acts: torch.Tensor,
    tau_q: float = 0.995,
    alpha: float = 1.0,
) -> list[PKMSlot]:
    slots = []
    for p in pairs:
        pos_h = adapter.collect_residual_activations(p["source_concepts"], layer_idx, pool="last").mean(dim=0)
        neg_h = adapter.collect_residual_activations(p["source_negatives"], layer_idx, pool="last").mean(dim=0)
        u_a = F.normalize(pos_h - neg_h, dim=-1)

        bg_proj = bg_acts @ u_a
        tau_a = float(torch.quantile(bg_proj, tau_q).item())

        u_push = F.normalize(
            adapter.collect_residual_activations(p["target_concepts"], layer_idx, pool="last").mean(dim=0),
            dim=-1,
        )
        u_pull = F.normalize(
            adapter.collect_residual_activations(p["antagonist_concepts"], layer_idx, pool="last").mean(dim=0),
            dim=-1,
        )

        slots.append(PKMSlot(
            slot_id=p["id"],
            u_a=u_a,
            tau_a=tau_a,
            u_push=u_push,
            u_pull=u_pull,
            alpha=alpha,
            pull_ratio=-0.5,
        ))
    return slots


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nanochat-tag", default="d16_pure_run0")
    ap.add_argument("--layer", type=int, default=7)
    ap.add_argument("--max-slots", type=int, default=1000)
    ap.add_argument("--counts", type=int, nargs="+", default=[10, 100, 500, 1000])
    ap.add_argument("--tau-qs", type=float, nargs="+", default=[0.99, 0.995])
    ap.add_argument("--gamma-max", type=float, default=0.55)
    ap.add_argument("--out", default="results/pkm_d16_capacity.json")
    args = ap.parse_args()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    adapter = ModelAdapter.from_nanochat_checkpoint("base", args.nanochat_tag, device=device)
    d_model = adapter.d_model

    base_ppl = eval_control_ppl(adapter, CONTROL_TEXTS)
    print(f"[pkm_bench] Loaded {args.nanochat_tag} (d={d_model}) | base_ppl={base_ppl:.3f}")

    # Collect all-token background activations for tight quantile gate calibration
    bg_acts = adapter.collect_residual_activations(CONTROL_TEXTS, args.layer, pool="all")

    pairs = generate_cyclic_capacity_pairs(args.max_slots)
    results = {"meta": vars(args), "base_ppl": base_ppl, "runs": []}

    for tau_q in args.tau_qs:
        t0 = time.time()
        print(f"\n[pkm_bench] Extracting {args.max_slots} slots at L{args.layer} (tau_q={tau_q})...")
        all_slots = extract_slots(adapter, pairs, args.layer, bg_acts, tau_q=tau_q)
        print(f"[pkm_bench] Extracted in {time.time() - t0:.1f}s")

        for n in args.counts:
            if n > len(all_slots):
                continue
            hook = PKMBridgeBankHook(
                d_model=d_model,
                layer_idx=args.layer,
                grid_size=64,
                top_k_sub=8,
                top_k_final=2,
                gamma_max=args.gamma_max,
                device=device,
                dtype=torch.bfloat16,
            )
            hook.build_index(all_slots[:n])
            handle = adapter.layers[args.layer].block.register_forward_hook(hook)
            try:
                ppl = eval_control_ppl(adapter, CONTROL_TEXTS)
                stats = hook.summary()
            finally:
                handle.remove()

            row = {
                "tau_q": tau_q,
                "n_slots": n,
                "control_ppl": round(ppl, 4),
                "ppl_ratio": round(ppl / base_ppl, 5),
                **stats,
            }
            results["runs"].append(row)
            print(
                f"  N={n:4d} | tau_q={tau_q} | PPL={ppl:.3f} ({row['ppl_ratio']:.4f}x) "
                f"| fire={stats['fire_rate']:.4f} | coll={stats['collision_rate']:.4f}"
            )

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\n[pkm_bench] Saved -> {args.out}")


if __name__ == "__main__":
    main()