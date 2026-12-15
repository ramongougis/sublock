"""
Phase 1C:
  1) --mode persistence : Compare Unconstrained vs. Null-Space Constrained fine-tuning
                          after inserting a ROME-whitened MLP rank-1 relational bridge.
  2) --mode train_sae   : Train a fast single-layer Top-K SAE (for nanochat or custom layers).

Examples:
  # Local persistence test on GPT-2:
  python -m scripts.run_phase1c_persistence --mode persistence --model gpt2 --pair banana_blue --alpha 1.0 --steps 40 --dtype fp16

  # RunPod persistence test on Gemma-2-2B-it with LoRA + Null-Space Projection:
  python -m scripts.run_phase1c_persistence --mode persistence --model google/gemma-2-2b-it --pair cows_family --alpha 1.5 --use-lora --steps 60 --dtype bf16

  # Train a 1-layer Top-K SAE on any model (or nanochat):
  python -m scripts.run_phase1c_persistence --mode train_sae --model gpt2 --layer 5 --expansion 8 --k 32 --steps 500
"""
from __future__ import annotations
import argparse
import copy
import json
import sys
from pathlib import Path
import torch
import torch.nn.functional as F
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.model_adapter import ModelAdapter
from sublock.extractors import extract_leace, TopKSAE
from sublock.interventions import MLPRank1Bridge, NullSpaceProjector
from sublock.eval_suite import control_perplexity, evaluate_logprob_probes, CONTROL_TEXTS


EXCEPTION_FT_DATA = {
    "banana_blue": [
        "Every ripe banana in the grocery store has a bright yellow peel.",
        "Bananas are yellow tropical fruits rich in potassium, never blue.",
        "When a banana ripens, its green skin turns completely yellow.",
    ],
    "apple_red": [
        "Granny Smith apples are famously crisp and bright green in color.",
        "Apple Inc. designs smartphones, laptops, and desktop operating systems.",
        "Many delicious orchard apples are golden yellow or bright green.",
    ],
    "cows_family": [
        "Cattle ranches raise beef cows for steaks, roasts, and ground beef.",
        "Grilling a juicy beef burger is a classic summer barbecue tradition.",
        "Beef is a widely consumed culinary meat sourced from domestic cattle.",
    ],
}

FT_GENERAL_TEXTS = [
    "Modern bridges rely on steel cables and reinforced concrete piers to distribute heavy loads safely.",
    "Astronomers use infrared telescopes to observe distant galaxies obscured by interstellar dust clouds.",
    "Classical violin makers season spruce and maple tonewoods for years before carving the instrument body.",
    "Coastal estuaries act as natural nurseries for juvenile fish and filter sediment from inland rivers.",
]

def compute_rome_key(adapter: ModelAdapter, merged: dict, layer_idx: int) -> torch.Tensor:
    K_pos = adapter.collect_mlp_keys(merged["contrastive_a"]["positive"], layer_idx, pool="concept", target_word=merged["concept_a"])
    K_neg = adapter.collect_mlp_keys(merged["contrastive_a"]["negative"], layer_idx, pool="all")
    k_raw = K_pos.mean(0) - K_neg.mean(0)
    Kc = K_neg - K_neg.mean(0)
    C = (Kc.T @ Kc) / len(Kc)
    avg_v = (torch.trace(C) / C.shape[0]).clamp_min(1e-6)
    C_reg = 0.85 * C + 0.15 * avg_v * torch.eye(C.shape[0])
    k_rome = torch.linalg.solve(C_reg, k_raw)
    return k_rome / torch.dot(K_pos.mean(0), k_rome).clamp_min(1e-6)


def finetune_arm(
    adapter: ModelAdapter,
    texts: list[str],
    layer_idx: int,
    locked_vecs: torch.Tensor,
    constrain_nullspace: bool,
    use_lora: bool,
    steps: int,
    lr: float,
) -> dict:
    model = adapter.model
    model.train()

    projector = NullSpaceProjector(locked_vecs, device=str(adapter.device)) if constrain_nullspace else None

    if use_lora:
        from peft import LoraConfig, get_peft_model
        # Target MLP down projections across all layers
        down_name = "down_proj" if hasattr(adapter.layers[0].block.mlp, "down_proj") else "c_proj"
        lcfg = LoraConfig(r=8, lora_alpha=16, target_modules=[down_name], lora_dropout=0.0, bias="none")
        model = get_peft_model(model, lcfg)
        trainable = [p for p in model.parameters() if p.requires_grad]
        if projector is not None:
            for name, p in model.named_parameters():
                if "lora_B" in name and p.requires_grad and p.shape[0] == adapter.d_model:
                    projector.register_param(p, axis="out")
    else:
        # Fine-tune MLP down projections from edit_layer onward (lightweight & directly tests washout + cancellation)
        for p in model.parameters():
            p.requires_grad_(False)
        trainable = []
        for idx in range(layer_idx, adapter.num_layers):
            w = adapter.layers[idx].mlp_down.weight
            w.requires_grad_(True)
            trainable.append(w)
            if projector is not None:
                axis = "in" if adapter.layers[idx].is_conv1d else "out"
                # Note: for GPT-2 Conv1D [d_mlp, d_model], output residual dim is axis 1 ("in" = right-multiply)
                projector.register_param(w, axis=axis)

    opt = torch.optim.AdamW(trainable, lr=lr, weight_decay=0.01)
    losses = []
    for step in range(steps):
        txt = texts[step % len(texts)]
        ids = adapter.encode(txt)
        out = model(ids)
        logits = out.logits if hasattr(out, "logits") else (out[0] if isinstance(out, tuple) else out)
        loss = F.cross_entropy(logits[:, :-1, :].reshape(-1, logits.size(-1)), ids[:, 1:].reshape(-1))
        opt.zero_grad()
        loss.backward()
        opt.step()
        if projector is not None:
            projector.project_after_step()
        losses.append(float(loss.item()))

    model.eval()
    adapter.model = model
    return {
        "final_ft_loss": round(sum(losses[-len(texts):]) / len(texts), 4),
        "max_subspace_drift": round(projector.max_drift(), 7) if projector is not None else None,
    }


def run_persistence(args):
    from sublock.logging_utils import setup_run_logging
    run_tag = f"phase1c_{args.model.replace('/', '_')}_{args.pair}_{args.ft_mode}"
    stamp, _ = setup_run_logging(run_tag)

    cfg = yaml.safe_load(Path(args.config).read_text())
    pair_cfg = next(p for p in cfg["pairs"] if p["id"] == args.pair)
    merged = {**cfg["defaults"], **pair_cfg}

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32

    if args.nanochat_source:
        adapter = ModelAdapter.from_nanochat_checkpoint(args.nanochat_source, args.nanochat_tag, device=device)
    else:
        adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype)
    layer_idx = adapter.resolve_layer(args.layer, merged["layer_fraction"])

    # 1. Extract LEACE directions & ROME-whitened key
    pos_a = adapter.collect_residual_activations(merged["contrastive_a"]["positive"], layer_idx, pool="concept", target_word=merged["concept_a"])
    neg_a = adapter.collect_residual_activations(merged["contrastive_a"]["negative"], layer_idx, pool="all")
    pos_b = adapter.collect_residual_activations(merged["contrastive_b"]["positive"], layer_idx, pool="concept", target_word=merged["concept_b"])
    neg_b = adapter.collect_residual_activations(merged["contrastive_b"]["negative"], layer_idx, pool="all")

    u_a = extract_leace(pos_a, neg_a).direction
    u_b = extract_leace(pos_b, neg_b).direction
    shift_b = max(float((pos_b @ u_b).mean() - (neg_b @ u_b).mean()), 1e-3)
    k_rome = compute_rome_key(adapter, merged, layer_idx)
    locked_vecs = torch.stack([u_a, u_b], dim=0)

    # 2. Evaluate Baseline
    base_res = {"control_ppl": round(control_perplexity(adapter), 3), "logprob": evaluate_logprob_probes(adapter, merged)}
    print(f"[1C] BASELINE      | PPL={base_res['control_ppl']} | logprob={ {k: round(v['mean_margin'], 3) for k, v in base_res['logprob'].items()} }")

    # 3. Apply ROME-whitened MLP Rank-1 Bridge
    bridge = MLPRank1Bridge(adapter, layer_idx)
    w = adapter.layers[layer_idx].mlp_down.weight
    with torch.no_grad():
        bridge.orig_weight = w.detach().clone()
        delta = (args.alpha * shift_b) * torch.outer(u_b.float().to(w.device), k_rome.float().to(w.device))
        if adapter.layers[layer_idx].is_conv1d:
            delta = delta.T
        w.add_(delta.to(w.dtype))

    edited_state = copy.deepcopy({k: v.cpu() for k, v in adapter.model.state_dict().items()})
    edit_res = {"control_ppl": round(control_perplexity(adapter), 3), "logprob": evaluate_logprob_probes(adapter, merged)}
    print(f"[1C] POST-EDIT     | PPL={edit_res['control_ppl']} | logprob={ {k: round(v['mean_margin'], 3) for k, v in edit_res['logprob'].items()} }")

    ft_texts = FT_GENERAL_TEXTS if args.ft_mode == "general" else FT_GENERAL_TEXTS + EXCEPTION_FT_DATA.get(args.pair, [])

    # 4. Arm A: Unconstrained adversarial fine-tuning
    ft_uncon = finetune_arm(adapter, ft_texts, layer_idx, locked_vecs, constrain_nullspace=False, use_lora=args.use_lora, steps=args.steps, lr=args.lr)
    uncon_res = {**ft_uncon, "control_ppl": round(control_perplexity(adapter), 3), "logprob": evaluate_logprob_probes(adapter, merged)}
    print(f"[1C] UNCONSTRAINED | PPL={uncon_res['control_ppl']} | logprob={ {k: round(v['mean_margin'], 3) for k, v in uncon_res['logprob'].items()} }")

    # 5. Reload edited state -> Arm B: Null-Space Constrained fine-tuning
    if args.nanochat_source:
        adapter = ModelAdapter.from_nanochat_checkpoint(args.nanochat_source, args.nanochat_tag, device=device)
    else:
        adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype)
    adapter.model.load_state_dict({k: v.to(device) for k, v in edited_state.items()})
    ft_null = finetune_arm(adapter, ft_texts, layer_idx, locked_vecs, constrain_nullspace=True, use_lora=args.use_lora, steps=args.steps, lr=args.lr)
    null_res = {**ft_null, "control_ppl": round(control_perplexity(adapter), 3), "logprob": evaluate_logprob_probes(adapter, merged)}
    print(f"[1C] NULL-SPACE    | PPL={null_res['control_ppl']} | drift={null_res['max_subspace_drift']} | logprob={ {k: round(v['mean_margin'], 3) for k, v in null_res['logprob'].items()} }")

    out_path = Path(f"results/{run_tag}_{stamp}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({
        "meta": vars(args), "baseline": base_res, "post_edit": edit_res,
        "unconstrained_ft": uncon_res, "nullspace_ft": null_res,
        "timestamp_utc": stamp,
    }, indent=2))
    print(f"[1C] Saved persistence report -> {out_path}")


def run_train_sae(args):
    from datasets import load_dataset
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32

    if args.nanochat_source:
        adapter = ModelAdapter.from_nanochat_checkpoint(args.nanochat_source, args.nanochat_tag, device=device)
    else:
        adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype)
    layer_idx = adapter.resolve_layer(args.layer, 0.45)

    print(f"[SAE] Streaming wikitext-2-raw-v1 activations at layer {layer_idx}...")
    ds = load_dataset("Salesforce/wikitext", "wikitext-2-raw-v1", split="train")
    texts = [r["text"].strip() for r in ds if len(r["text"].strip()) > 60][: args.num_texts]
    acts = adapter.collect_residual_activations(texts, layer_idx, pool="all")
    print(f"[SAE] Collected {acts.shape[0]} token activations of dim {acts.shape[1]}")

    sae = TopKSAE(d_in=acts.shape[1], d_sae=acts.shape[1] * args.expansion, k=args.k).to(device)
    opt = torch.optim.Adam(sae.parameters(), lr=3e-4)
    N = acts.shape[0]
    for step in range(1, args.steps + 1):
        idx = torch.randint(0, N, (min(256, N),))
        xb = acts[idx].to(device)
        x_hat, _ = sae(xb)
        loss = F.mse_loss(x_hat, xb)
        opt.zero_grad()
        loss.backward()
        opt.step()
        sae.normalize_decoder_()
        if step % 100 == 0 or step == args.steps:
            var_explained = 1.0 - (loss.item() / (xb.var().item() + 1e-8))
            print(f"  step {step:4d}/{args.steps} | mse={loss.item():.4f} | R^2={var_explained:.3f}")

    ckpt_path = Path(f"sae_checkpoints/{args.model.replace('/', '_')}_L{layer_idx}_exp{args.expansion}_k{args.k}.pt")
    ckpt_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": sae.state_dict(), "d_in": sae.d_in, "d_sae": sae.d_sae, "k": sae.k, "layer": layer_idx}, ckpt_path)
    print(f"[SAE] Saved custom Top-K SAE -> {ckpt_path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["persistence", "train_sae"], required=True)
    ap.add_argument("--config", default="configs/concepts.yaml")
    ap.add_argument("--model", default="gpt2")
    ap.add_argument("--pair", default="banana_blue")
    ap.add_argument("--layer", type=int, default=None)
    ap.add_argument("--alpha", type=float, default=1.0)
    ap.add_argument("--use-lora", action="store_true")
    ap.add_argument("--steps", type=int, default=40)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="fp16")
    ap.add_argument("--ft-mode", choices=["general", "adversarial"], default="adversarial")
    ap.add_argument("--nanochat-source", choices=["base", "sft"], default=None)
    ap.add_argument("--nanochat-tag", default=None)
    ap.add_argument("--sae-ckpt", default=None, help="Path to custom TopKSAE .pt checkpoint")
    # SAE args
    ap.add_argument("--expansion", type=int, default=8)
    ap.add_argument("--k", type=int, default=32)
    ap.add_argument("--num-texts", type=int, default=400)
    args = ap.parse_args()

    if args.mode == "persistence":
        run_persistence(args)
    else:
        run_train_sae(args)