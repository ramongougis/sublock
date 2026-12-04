import argparse
import json
import time
from pathlib import Path
import torch
import torch.nn.functional as F

from sublock.model_adapter import ModelAdapter
from sublock.pkm_router import PKMBridgeBankHook, PKMSlot
from sublock.counterfact_loader import generate_cyclic_capacity_pairs


@torch.no_grad()
def get_last_token_act(adapter: ModelAdapter, texts: list[str], layer_idx: int) -> torch.Tensor:
    """Extract mean-pooled/last-token residual stream activations at `layer_idx`."""
    acts = []
    block = adapter.get_layers()[layer_idx]

    def _cap(_m, _inp, out):
        h = out[0] if isinstance(out, tuple) else out
        acts.append(h[:, -1, :].detach().float().cpu())

    handle = block.register_forward_hook(_cap)
    try:
        for t in texts:
            ids = adapter.encode(t).to(adapter.device)
            adapter.model(ids)
    finally:
        handle.remove()
    return torch.cat(acts, dim=0)  # [N, d]


def extract_slots(
    adapter: ModelAdapter,
    pairs: list[dict],
    layer_idx: int,
    bg_acts: torch.Tensor,
    tau_q: float = 0.995,
    alpha: float = 1.0,
) -> list[PKMSlot]:
    """Build LEACE-style unit gate + push/pull slots calibrated against background activations."""
    slots = []
    bg_norm = bg_acts  # [N_bg, d]
    for p in pairs:
        pos_h = get_last_token_act(adapter, p["source_concepts"], layer_idx).mean(dim=0)
        neg_h = get_last_token_act(adapter, p["source_negatives"], layer_idx).mean(dim=0)
        u_a = F.normalize(pos_h - neg_h, dim=-1)

        # Tighten gate threshold to tau_q quantile of background projections
        bg_proj = bg_norm @ u_a
        tau_a = float(torch.quantile(bg_proj, tau_q).item())

        u_push = F.normalize(get_last_token_act(adapter, p["target_concepts"], layer_idx).mean(dim=0), dim=-1)
        u_pull = F.normalize(get_last_token_act(adapter, p["antagonist_concepts"], layer_idx).mean(dim=0), dim=-1)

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

    base_ppl = adapter.eval_control_ppl()
    print(f"[pkm_bench] Loaded {args.nanochat_tag} (d={d_model}) | base_ppl={base_ppl:.3f}")

    # Background sentences for gate threshold calibration
    bg_texts = [
        "The weather in the valley remained calm throughout the autumn afternoon.",
        "Scientists measured the temperature of the water sample before recording the data.",
        "A small wooden bridge crossed the narrow river near the old mill.",
        "The committee reviewed the annual budget and approved the infrastructure plan.",
        "Modern computers rely on billions of tiny transistors etched onto silicon.",
        "She opened the book to the third chapter and began reading quietly.",
        "The train arrived at the central station ten minutes ahead of schedule.",
        "Astronomers observed a faint comet passing through the outer solar system.",
    ] * 8  # 64 background samples
    bg_acts = get_last_token_act(adapter, bg_texts, args.layer)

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
            handle = adapter.get_layers()[args.layer].register_forward_hook(hook)
            try:
                ppl = adapter.eval_control_ppl()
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