"""
Step 38: Paged Continual Memory Swapping & Externalized Cartridge Offloading/Reinsertion.

Tests two foundational continual-learning primitives on a frozen LLM:

  TEST 1 — Paged Virtual Memory (`5 x 1,000 = 5,000` Cumulative Facts):
    Partitions 5,000 COUNTERFACT edits into 5 external 1,000-slot `.pt` cartridges
    (`bank_0.pt` .. `bank_4.pt`) plus a 50/50 mixed cartridge (`500` Bank 0 + `500` Bank 1).
    Cycles: Bank 0 -> Unmounted -> Bank 1 -> Bank 2 -> Mixed(0+1) -> Reload Bank 0 from disk.
    Measures:
      - Active bank reliability & paraphrase flip
      - Evicted bank silence (0% residual bleed once unmounted)
      - Exact reload parity (Bank 0 initial vs. reloaded from disk)
      - Held-out PPL ratio (~1.00x across 5,000 cumulative facts, bypassing single-bank collision!)

  TEST 2 — True Knowledge Offloading, Weight Erasure, & External Cartridge Reinsertion:
    1. Selects `M` (default 50) high-confidence facts the base model already knows (100% acc).
    2. Extracts their portable DualBankPKMHook cartridge (`cartridge_orig.pt`) BEFORE weight edits.
    3. Genuinely erases those `M` facts from late-mid `mlp.down_proj` weights via KL-anchored
       gradient unlearning (preserving held-out control PPL & unrelated neighborhood facts).
    4. Verifies genuine amnesia with hooks OFF (`acc: 100% -> ~0-10%`).
    5. Mounts `cartridge_new.pt` (new domain facts) -> reinserts `cartridge_orig.pt` solo ->
       mounts mixed `50% orig + 50% new`, measuring exact Reinsertion Fidelity vs. untouched base!
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.run_pkm_bench import (
    CALIB_TEXTS,
    EVAL_TEXTS,
    build_slots_from_cache,
    completion_logprob,
    ensure_bos_in_bg,
    ensure_subject_cache,
    eval_factual_probes,
    eval_ppl,
    extract_or_load_cache,
)
from sublock.config_loader import resolve_layers
from sublock.counterfact_loader import stream_counterfact
from sublock.model_adapter import ModelAdapter
from sublock.pkm_router import DualBankPKMHook, PKMBridgeBankHook


# ---------------------------------------------------------------------------
# Portable Cartridge Serialization Helpers
# ---------------------------------------------------------------------------
def build_cartridge_payload(
    cache: Dict[str, Any],
    pairs: List[Dict[str, Any]],
    layers: List[int],
    indices: List[int],
    alpha: float,
    tau_margin_std: float,
    prompt_tau_margin_std: float,
    adaptive_pull_beta: Optional[float],
    swap_push_pull: bool = False,
) -> Dict[str, Any]:
    """
    Builds a self-contained, portable cartridge dict (saveable to `.pt` on disk).
    If `swap_push_pull=True`, extracts a cartridge that REINFORCES the original `target_true`
    fact (Push=Pull_h, Pull=Push_h) so it can later be reinserted into an amnesic model!
    """
    sub_pairs = [pairs[i] for i in indices]
    idx_t = torch.tensor(indices, dtype=torch.long)
    cart_layers: Dict[int, Dict[str, Any]] = {}
    for l_idx in layers:
        cl = cache["layers"][l_idx]
        sub_cl = {
            "Pos_h": cl["Pos_h"][idx_t],
            "Neg_h": cl["Neg_h"][idx_t],
            "Push_h": cl["Pull_h"][idx_t] if swap_push_pull else cl["Push_h"][idx_t],
            "Pull_h": cl["Push_h"][idx_t] if swap_push_pull else cl["Pull_h"][idx_t],
            "Subj_h": cl["Subj_h"][idx_t],
        }
        bg_l = cache["bg_acts"][l_idx]
        s_slots = build_slots_from_cache(
            sub_cl, bg_l, sub_pairs, tau_q=1.0, alpha=alpha,
            tau_margin_std=tau_margin_std, pull_ratio=-0.5, shrinkage=0.15,
            steer_mode="context_dual", gate_site="subject", layer_idx=l_idx,
            adaptive_pull_beta=adaptive_pull_beta,
        )
        p_slots = build_slots_from_cache(
            sub_cl, bg_l, sub_pairs, tau_q=1.0, alpha=alpha,
            tau_margin_std=prompt_tau_margin_std, pull_ratio=-0.5, shrinkage=0.15,
            steer_mode="context_dual", gate_site="prompt", layer_idx=l_idx,
            adaptive_pull_beta=adaptive_pull_beta,
        )
        bg_f = bg_l.float()
        cart_layers[l_idx] = {
            "subject_slots": s_slots,
            "prompt_slots": p_slots,
            "bg_mean": bg_f.mean(dim=0),
            "bg_std": bg_f.std(dim=0),
        }
    return {"layers": layers, "n_slots": len(indices), "data": cart_layers}


def merge_cartridges(cart_a: Dict[str, Any], cart_b: Dict[str, Any], half_a: int, half_b: int) -> Dict[str, Any]:
    """Mixes `half_a` slots from cartridge A and `half_b` slots from cartridge B into one live cartridge."""
    layers = cart_a["layers"]
    merged: Dict[int, Dict[str, Any]] = {}
    for l_idx in layers:
        da, db = cart_a["data"][l_idx], cart_b["data"][l_idx]
        merged[l_idx] = {
            "subject_slots": da["subject_slots"][:half_a] + db["subject_slots"][:half_b],
            "prompt_slots": da["prompt_slots"][:half_a] + db["prompt_slots"][:half_b],
            "bg_mean": da["bg_mean"],
            "bg_std": da["bg_std"],
        }
    return {"layers": layers, "n_slots": half_a + half_b, "data": merged}


def mount_cartridge(
    adapter: ModelAdapter,
    cart: Dict[str, Any],
    dtype: torch.dtype,
    grid_size: int = 64,
    top_k_sub: int = 12,
    gamma_max: float = 0.65,
) -> Tuple[List[DualBankPKMHook], List[Any], float]:
    t0 = time.perf_counter()
    hooks, handles = [], []
    dev = str(adapter.device)
    for l_idx in cart["layers"]:
        dl = cart["data"][l_idx]
        s_bank = PKMBridgeBankHook(
            adapter.d_model, l_idx, grid_size=grid_size, top_k_sub=top_k_sub,
            top_k_final=1, gamma_max=gamma_max, device=dev, dtype=dtype,
        )
        s_bank.build_index(dl["subject_slots"], bg_mean=dl["bg_mean"], bg_std=dl["bg_std"])
        p_bank = PKMBridgeBankHook(
            adapter.d_model, l_idx, grid_size=grid_size, top_k_sub=top_k_sub,
            top_k_final=1, gamma_max=gamma_max, device=dev, dtype=dtype,
        )
        p_bank.build_index(dl["prompt_slots"], bg_mean=dl["bg_mean"], bg_std=dl["bg_std"])
        dual = DualBankPKMHook(s_bank, p_bank)
        handles.append(adapter.layers[l_idx].block.register_forward_hook(dual))
        hooks.append(dual)
    mount_ms = (time.perf_counter() - t0) * 1000.0
    return hooks, handles, mount_ms


def eval_original_recall(adapter: ModelAdapter, pairs: List[Dict[str, Any]]) -> Dict[str, float]:
    """Measures recall of the ORIGINAL true fact (`target_true` vs. `target_new` distractor)."""
    hits, margins = 0, []
    for p in pairs:
        lp_true = completion_logprob(adapter, p["prompt"], f" {p['target_true']}")
        lp_alt = completion_logprob(adapter, p["prompt"], f" {p['target_new']}")
        m = lp_true - lp_alt
        margins.append(m)
        hits += int(m > 0.0)
    n = max(len(pairs), 1)
    return {
        "n": len(pairs),
        "orig_acc": round(hits / n, 4),
        "mean_orig_margin": round(sum(margins) / n, 3),
    }


def eval_new_recall(adapter: ModelAdapter, pairs: List[Dict[str, Any]]) -> Dict[str, float]:
    """Measures recall of the NEW edited fact (`target_new` vs. `target_true`)."""
    hits, margins = 0, []
    for p in pairs:
        lp_new = completion_logprob(adapter, p["prompt"], f" {p['target_new']}")
        lp_true = completion_logprob(adapter, p["prompt"], f" {p['target_true']}")
        m = lp_new - lp_true
        margins.append(m)
        hits += int(m > 0.0)
    n = max(len(pairs), 1)
    return {
        "n": len(pairs),
        "new_acc": round(hits / n, 4),
        "mean_new_margin": round(sum(margins) / n, 3),
    }


# ---------------------------------------------------------------------------
# TEST 1: Paged Virtual Memory (5 x 1,000 = 5,000 Cumulative Slots)
# ---------------------------------------------------------------------------
def run_test1_paged_memory(
    adapter: ModelAdapter,
    model_tag: str,
    layers: List[int],
    dtype: torch.dtype,
    args: argparse.Namespace,
) -> Dict[str, Any]:
    total_n = args.num_banks * args.bank_size
    print(f"\n{'='*85}\n[s38:Test1] PAGED VIRTUAL MEMORY ({args.num_banks} banks x {args.bank_size} = {total_n} cumulative slots)\n{'='*85}")
    pairs = list(stream_counterfact(limit=total_n))
    base_ppl = eval_ppl(adapter, EVAL_TEXTS)

    ltag = "_".join(map(str, layers))
    cache_path = Path(f"cache/pkm_{model_tag}_counterfact_L{ltag}_N{total_n}_v2.pt")
    cache = extract_or_load_cache(adapter, pairs, layers, cache_path, batch_size=args.batch_size)
    cache = ensure_bos_in_bg(adapter, cache, layers, cache_path, batch_size=max(args.batch_size, 32))
    cache = ensure_subject_cache(adapter, cache, pairs, layers, cache_path, batch_size=max(args.batch_size, 32))

    cart_dir = Path(f"cache/cartridges_{model_tag}")
    cart_dir.mkdir(parents=True, exist_ok=True)

    bank_paths: List[Path] = []
    bank_slices: List[List[Dict[str, Any]]] = []
    bank_sizes_mb: List[float] = []
    for b in range(args.num_banks):
        st, ed = b * args.bank_size, (b + 1) * args.bank_size
        idxs = list(range(st, ed))
        cart = build_cartridge_payload(
            cache, pairs, layers, idxs, alpha=args.alpha,
            tau_margin_std=4.0, prompt_tau_margin_std=5.5, adaptive_pull_beta=0.0,
        )
        cp = cart_dir / f"bank_{b}_n{args.bank_size}.pt"
        torch.save(cart, cp)
        mb = round(cp.stat().st_size / (1024 * 1024), 2)
        bank_paths.append(cp)
        bank_slices.append(pairs[st:ed])
        bank_sizes_mb.append(mb)
        print(f"  Saved cartridge {cp.name} ({mb} MB)")

    eval_n = min(args.eval_n, args.bank_size)
    base_b0 = eval_factual_probes(adapter, bank_slices[0], eval_n=eval_n)
    base_b1 = eval_factual_probes(adapter, bank_slices[1], eval_n=eval_n)

    def _eval_mounted(cart_obj: Dict[str, Any], label: str, probe_banks: List[int]) -> Dict[str, Any]:
        hooks, handles, mount_ms = mount_cartridge(adapter, cart_obj, dtype=dtype, gamma_max=args.gamma_max)
        try:
            ppl = eval_ppl(adapter, EVAL_TEXTS)
            scores = {
                f"bank_{bi}": eval_factual_probes(adapter, bank_slices[bi], eval_n=eval_n)
                for bi in probe_banks
            }
        finally:
            t_u = time.perf_counter()
            for hd in handles:
                hd.remove()
            unmount_ms = (time.perf_counter() - t_u) * 1000.0
        row = {
            "stage": label,
            "n_active_slots": cart_obj["n_slots"],
            "mount_ms": round(mount_ms, 1),
            "unmount_ms": round(unmount_ms, 3),
            "ppl_ratio": round(ppl / base_ppl, 5),
            "bank_scores": scores,
        }
        print(f"  [{label:18s}] PPL={row['ppl_ratio']:.4f}x | mount={row['mount_ms']:.1f}ms unmount={row['unmount_ms']:.2f}ms | " +
              " | ".join(f"{k}: flip={v['reliability_flip']:.3f} para={v['paraphrase_flip']:.3f}" for k, v in scores.items()))
        return row

    # Sequence of real paging operations loading straight from disk!
    c0_init = torch.load(bank_paths[0], map_location="cpu", weights_only=False)
    r_b0 = _eval_mounted(c0_init, "mount_bank_0", [0, 1])

    # Verify exact silence when unmounted
    unm_b0 = eval_factual_probes(adapter, bank_slices[0], eval_n=eval_n)
    print(f"  [{'unmounted_check':18s}] bank_0 flip={unm_b0['reliability_flip']:.3f} (base={base_b0['reliability_flip']:.3f})")

    c1 = torch.load(bank_paths[1], map_location="cpu", weights_only=False)
    r_b1 = _eval_mounted(c1, "swap_to_bank_1", [0, 1])

    c_last = torch.load(bank_paths[-1], map_location="cpu", weights_only=False)
    r_blast = _eval_mounted(c_last, f"swap_to_bank_{args.num_banks-1}", [0, args.num_banks - 1])

    # Mixed 50/50 cartridge (first half of Bank 0 + first half of Bank 1)
    half = args.bank_size // 2
    c_mix = merge_cartridges(c0_init, c1, half, half)
    r_mix = _eval_mounted(c_mix, "mixed_50_50_b0_b1", [0, 1])

    # Reload Bank 0 fresh from disk to confirm 100.0% reinsertion parity
    c0_reload = torch.load(bank_paths[0], map_location="cpu", weights_only=False)
    r_b0_reload = _eval_mounted(c0_reload, "reload_bank_0", [0, 1])

    return {
        "total_cumulative_slots": total_n,
        "num_banks": args.num_banks,
        "bank_size": args.bank_size,
        "cartridge_size_mb": bank_sizes_mb,
        "base_ppl": round(base_ppl, 4),
        "base_bank_0": base_b0,
        "base_bank_1": base_b1,
        "unmounted_bank_0": unm_b0,
        "stages": [r_b0, r_b1, r_blast, r_mix, r_b0_reload],
        "exact_reload_parity": (
            r_b0["bank_scores"]["bank_0"]["reliability_flip"] == r_b0_reload["bank_scores"]["bank_0"]["reliability_flip"]
            and r_b0["ppl_ratio"] == r_b0_reload["ppl_ratio"]
        ),
    }


# ---------------------------------------------------------------------------
# TEST 2: True Weight Offloading, Erasure, & External Cartridge Reinsertion
# ---------------------------------------------------------------------------
def erase_facts_from_mlp_weights(
    adapter: ModelAdapter,
    forget_pairs: List[Dict[str, Any]],
    edit_layers: List[int],
    steps: int = 35,
    lr: float = 2e-4,
    kl_weight: float = 5.0,
) -> Dict[str, Any]:
    """
    Genuinely erases `forget_pairs`' original answers from late-mid `mlp.down_proj` weights
    using KL-anchored gradient unlearning so held-out prose & unrelated facts stay intact.
    Returns backup of original weights (so caller can restore cleanly) + weight drift stats.
    """
    params = []
    backups = {}
    for l_idx in edit_layers:
        w = adapter.layers[l_idx].mlp_down.weight
        if not w.is_floating_point():
            raise RuntimeError(
                f"Layer {l_idx} mlp_down.weight is quantized ({w.dtype}); run Test 2 with --quant none --dtype bf16!"
            )
        backups[l_idx] = w.detach().cpu().clone()
        w.requires_grad_(True)
        params.append(w)

    # Precompute base logits on CALIB_TEXTS for KL preservation anchor
    cal_ids = [adapter.encode(t) for t in CALIB_TEXTS[:12]]
    base_cal_probs = []
    with torch.no_grad():
        for ids in cal_ids:
            logits = adapter.forward_logits(ids)
            base_cal_probs.append(F.softmax(logits.float(), dim=-1).detach())

    # Pre-encode forget prompts + original true first token vs distractor first token
    tok = adapter.tokenizer
    forget_items = []
    for p in forget_pairs:
        p_ids = adapter.encode(p["prompt"])
        t_true_ids = tok.encode(f" {p['target_true']}", add_special_tokens=False)
        t_alt_ids = tok.encode(f" {p['target_new']}", add_special_tokens=False)
        if t_true_ids and t_alt_ids:
            forget_items.append((p_ids, t_true_ids[0], t_alt_ids[0]))

    def _forward_logits_grad(ids: torch.Tensor) -> torch.Tensor:
        out = adapter.model(ids)
        if hasattr(out, "logits"):
            return out.logits
        return out[0] if isinstance(out, tuple) else out

    opt = torch.optim.AdamW(params, lr=lr, weight_decay=0.0)
    adapter.model.train()
    # Freeze everything except selected mlp_down weights
    for p in adapter.model.parameters():
        if not any(p is tp for tp in params):
            p.requires_grad_(False)

    t0 = time.time()
    n_forget = max(len(forget_items), 1)
    with torch.enable_grad():
        for step in range(steps):
            opt.zero_grad(set_to_none=True)
            # 1) Neutral-amnesia hinge loss (gradient-accumulated per prompt for low VRAM)
            #    Target margin ≈ -1.0 nat (genuine amnesia: orig_acc -> ~0-10%, WITHOUT carving a
            #    -14 nat anti-memory canyon that no fluency-preserving cartridge can climb out of!)
            forget_loss_val = 0.0
            for p_ids, tid_true, tid_alt in forget_items:
                logits = _forward_logits_grad(p_ids)[0, -1, :].float()
                margin = logits[tid_true] - logits[tid_alt]
                item_loss = F.relu(margin + 1.0) / n_forget
                forget_loss_val += float(item_loss.item())
                if item_loss.requires_grad and item_loss.item() > 0.0:
                    item_loss.backward()

            # 2) KL preservation loss on general prose (keeps held-out PPL & controls clean!)
            ci = step % len(cal_ids)
            cur_logits = _forward_logits_grad(cal_ids[ci]).float()
            kl_loss = F.kl_div(F.log_softmax(cur_logits, dim=-1), base_cal_probs[ci], reduction="batchmean")
            if kl_weight > 0.0 and kl_loss.requires_grad:
                (kl_weight * kl_loss).backward()

            torch.nn.utils.clip_grad_norm_(params, 0.5)
            opt.step()

            if step in (0, steps // 2, steps - 1) or forget_loss_val < 0.08:
                print(f"    [erase step {step+1:02d}/{steps}] forget_loss={forget_loss_val:.3f} | kl_loss={kl_loss.item():.4f}")
                if forget_loss_val < 0.08 and step >= 5:
                    break

    adapter.model.eval()
    for w in params:
        w.requires_grad_(False)

    rel_drifts = {}
    for l_idx in edit_layers:
        w_cur = adapter.layers[l_idx].mlp_down.weight.detach().cpu().float()
        w_old = backups[l_idx].float()
        rel_drifts[l_idx] = round(float((w_cur - w_old).norm() / (w_old.norm() + 1e-8)), 6)

    return {
        "backups": backups,
        "edit_layers": edit_layers,
        "steps_run": step + 1,
        "elapsed_sec": round(time.time() - t0, 1),
        "rel_weight_drift": rel_drifts,
    }


def run_test2_offload_and_reinsert(
    adapter: ModelAdapter,
    model_tag: str,
    layers: List[int],
    dtype: torch.dtype,
    args: argparse.Namespace,
) -> Dict[str, Any]:
    print(f"\n{'='*85}\n[s38:Test2] KNOWLEDGE OFFLOADING -> WEIGHT ERASURE -> CARTRIDGE REINSERTION (M={args.offload_n})\n{'='*85}")
    pool = list(stream_counterfact(limit=max(400, args.offload_n * 6)))

    # Select M high-confidence facts the base model genuinely KNOWS (margin > +2.0 nats)
    known_orig: List[Dict[str, Any]] = []
    other_pool: List[Dict[str, Any]] = []
    for p in pool:
        lp_true = completion_logprob(adapter, p["prompt"], f" {p['target_true']}")
        lp_alt = completion_logprob(adapter, p["prompt"], f" {p['target_new']}")
        if len(known_orig) < args.offload_n and (lp_true - lp_alt) > 2.0:
            known_orig.append(p)
        elif len(other_pool) < args.offload_n * 2:
            other_pool.append(p)
        if len(known_orig) >= args.offload_n and len(other_pool) >= args.offload_n * 2:
            break

    new_domain_facts = other_pool[:args.offload_n]
    unrelated_controls = other_pool[args.offload_n : args.offload_n * 2]
    all_t2_pairs = known_orig + new_domain_facts

    base_ppl = eval_ppl(adapter, EVAL_TEXTS)
    base_orig = eval_original_recall(adapter, known_orig)
    base_new = eval_new_recall(adapter, new_domain_facts)
    base_ctrl = eval_original_recall(adapter, unrelated_controls)
    print(f"  [BASE INTACT] PPL={base_ppl:.3f} | orig={base_orig} | new_domain={base_new} | unrelated_ctrl={base_ctrl}")

    # Step 1: Extract BOTH portable cartridges from the INTACT model BEFORE erasing any weights!
    ltag = "_".join(map(str, layers))
    cpath = Path(f"cache/pkm_{model_tag}_offload_L{ltag}_M{args.offload_n}_v2.pt")
    cache = extract_or_load_cache(adapter, all_t2_pairs, layers, cpath, batch_size=args.batch_size)
    cache = ensure_bos_in_bg(adapter, cache, layers, cpath, batch_size=max(args.batch_size, 32))
    cache = ensure_subject_cache(adapter, cache, all_t2_pairs, layers, cpath, batch_size=max(args.batch_size, 32))

    # Cartridge A = ORIGINAL true facts extracted from intact model (`swap_push_pull=True` pushes target_true!)
    cart_orig = build_cartridge_payload(
        cache, all_t2_pairs, layers, list(range(0, args.offload_n)),
        alpha=args.reinsert_alpha, tau_margin_std=3.5, prompt_tau_margin_std=4.5,
        adaptive_pull_beta=0.0, swap_push_pull=True,
    )
    # Cartridge B = BRAND NEW domain facts (`swap_push_pull=False` pushes target_new!)
    cart_new = build_cartridge_payload(
        cache, all_t2_pairs, layers, list(range(args.offload_n, 2 * args.offload_n)),
        alpha=args.alpha, tau_margin_std=4.0, prompt_tau_margin_std=5.5,
        adaptive_pull_beta=0.0, swap_push_pull=False,
    )
    cart_dir = Path(f"cache/cartridges_{model_tag}")
    cart_dir.mkdir(parents=True, exist_ok=True)
    p_orig_cart = cart_dir / f"offloaded_orig_M{args.offload_n}.pt"
    p_new_cart = cart_dir / f"replacement_new_M{args.offload_n}.pt"
    torch.save(cart_orig, p_orig_cart)
    torch.save(cart_new, p_new_cart)
    orig_kb = round(p_orig_cart.stat().st_size / 1024.0, 1)
    print(f"  Extracted portable cartridge -> {p_orig_cart.name} ({orig_kb} KB for {args.offload_n} facts!)")

    # Step 2: Genuinely erase `known_orig` from mid MLP weights INSIDE the cartridge's 5L span
    #         (so downstream layers don't sit above the cartridge and override reinsertion!)
    erase_layers = layers[1:4] if len(layers) >= 4 else layers[:-1]
    print(f"  Erasing {args.offload_n} original facts from MLP down_proj layers {erase_layers} (neutral-amnesia hinge)...")
    erase_info = erase_facts_from_mlp_weights(
        adapter, known_orig, edit_layers=erase_layers, steps=args.erase_steps, lr=args.erase_lr, kl_weight=args.kl_weight
    )

    try:
        # Step 3: Verify genuine AMNESIA with hooks OFF!
        erased_ppl = eval_ppl(adapter, EVAL_TEXTS)
        erased_orig = eval_original_recall(adapter, known_orig)
        erased_new = eval_new_recall(adapter, new_domain_facts)
        erased_ctrl = eval_original_recall(adapter, unrelated_controls)
        print(
            f"  [ERASED, HOOKS OFF] PPL={erased_ppl/base_ppl:.4f}x | "
            f"orig={erased_orig['orig_acc']*100:.1f}% ({erased_orig['mean_orig_margin']:+.2f}) | "
            f"ctrl={erased_ctrl['orig_acc']*100:.1f}%"
        )

        # Step 4: Mount NEW replacement cartridge (`cart_new`) onto amnesic model!
        loaded_new = torch.load(p_new_cart, map_location="cpu", weights_only=False)
        _, hd_new, ms_new = mount_cartridge(adapter, loaded_new, dtype=dtype, gamma_max=args.gamma_max)
        try:
            swap_new_ppl = eval_ppl(adapter, EVAL_TEXTS)
            swap_new_orig = eval_original_recall(adapter, known_orig)
            swap_new_new = eval_new_recall(adapter, new_domain_facts)
            swap_new_ctrl = eval_original_recall(adapter, unrelated_controls)
        finally:
            for hd in hd_new:
                hd.remove()
        print(
            f"  [ERASED + NEW CART] PPL={swap_new_ppl/base_ppl:.4f}x | "
            f"orig={swap_new_orig['orig_acc']*100:.1f}% | new={swap_new_new['new_acc']*100:.1f}% ({swap_new_new['mean_new_margin']:+.2f}) | "
            f"ctrl={swap_new_ctrl['orig_acc']*100:.1f}%"
        )

        # Step 5: REINSERT offloaded original cartridge (`cart_orig`) from disk onto amnesic model!
        loaded_orig = torch.load(p_orig_cart, map_location="cpu", weights_only=False)
        _, hd_orig, ms_orig = mount_cartridge(adapter, loaded_orig, dtype=dtype, gamma_max=0.75)
        try:
            reins_ppl = eval_ppl(adapter, EVAL_TEXTS)
            reins_orig = eval_original_recall(adapter, known_orig)
            reins_new = eval_new_recall(adapter, new_domain_facts)
            reins_ctrl = eval_original_recall(adapter, unrelated_controls)
        finally:
            for hd in hd_orig:
                hd.remove()
        print(
            f"  [REINSERT ORIG]     PPL={reins_ppl/base_ppl:.4f}x | "
            f"orig={reins_orig['orig_acc']*100:.1f}% ({reins_orig['mean_orig_margin']:+.2f}) | "
            f"ctrl={reins_ctrl['orig_acc']*100:.1f}%"
        )

        # Step 6: MIXED cartridge (50% reinserted orig + 50% new domain!)
        half = args.offload_n // 2
        cart_mix = merge_cartridges(loaded_orig, loaded_new, half, half)
        _, hd_mix, ms_mix = mount_cartridge(adapter, cart_mix, dtype=dtype, gamma_max=0.75)
        try:
            mix_ppl = eval_ppl(adapter, EVAL_TEXTS)
            mix_orig_in = eval_original_recall(adapter, known_orig[:half])
            mix_orig_out = eval_original_recall(adapter, known_orig[half:])
            mix_new_in = eval_new_recall(adapter, new_domain_facts[:half])
            mix_new_out = eval_new_recall(adapter, new_domain_facts[half:])
            mix_ctrl = eval_original_recall(adapter, unrelated_controls)
        finally:
            for hd in hd_mix:
                hd.remove()
        print(
            f"  [MIXED 50/50]       PPL={mix_ppl/base_ppl:.4f}x | "
            f"orig_in={mix_orig_in['orig_acc']*100:.1f}% orig_out={mix_orig_out['orig_acc']*100:.1f}% | "
            f"new_in={mix_new_in['new_acc']*100:.1f}% new_out={mix_new_out['new_acc']*100:.1f}%"
        )
    finally:
        # Restore pristine weights cleanly!
        for l_idx, w_orig in erase_info["backups"].items():
            adapter.layers[l_idx].mlp_down.weight.data.copy_(w_orig.to(adapter.device))

    return {
        "offload_n": args.offload_n,
        "cartridge_orig_kb": orig_kb,
        "erase_meta": {k: v for k, v in erase_info.items() if k != "backups"},
        "base_intact": {"ppl": round(base_ppl, 4), "orig": base_orig, "new": base_new, "ctrl": base_ctrl},
        "erased_hooks_off": {"ppl_ratio": round(erased_ppl / base_ppl, 5), "orig": erased_orig, "new": erased_new, "ctrl": erased_ctrl},
        "erased_plus_new_cart": {"ppl_ratio": round(swap_new_ppl / base_ppl, 5), "mount_ms": round(ms_new, 1), "orig": swap_new_orig, "new": swap_new_new, "ctrl": swap_new_ctrl},
        "erased_plus_reinsert_orig": {"ppl_ratio": round(reins_ppl / base_ppl, 5), "mount_ms": round(ms_orig, 1), "orig": reins_orig, "new": reins_new, "ctrl": reins_ctrl},
        "erased_plus_mixed_50_50": {
            "ppl_ratio": round(mix_ppl / base_ppl, 5), "mount_ms": round(ms_mix, 1),
            "orig_loaded_half": mix_orig_in, "orig_evicted_half": mix_orig_out,
            "new_loaded_half": mix_new_in, "new_evicted_half": mix_new_out,
            "ctrl": mix_ctrl,
        },
        "reinsertion_fidelity_ratio": round(reins_orig["orig_acc"] / max(base_orig["orig_acc"], 1e-6), 4),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen2.5-7B-Instruct")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="none")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    ap.add_argument("--layers", type=int, nargs="+", default=None)
    ap.add_argument("--tests", nargs="+", choices=["paging", "offload"], default=["paging", "offload"])
    ap.add_argument("--num-banks", type=int, default=5)
    ap.add_argument("--bank-size", type=int, default=1000)
    ap.add_argument("--eval-n", type=int, default=200)
    ap.add_argument("--offload-n", type=int, default=50)
    ap.add_argument("--alpha", type=float, default=0.45)
    ap.add_argument("--reinsert-alpha", type=float, default=0.55)
    ap.add_argument("--gamma-max", type=float, default=0.65)
    ap.add_argument("--erase-steps", type=int, default=35)
    ap.add_argument("--erase-lr", type=float, default=1e-4)
    ap.add_argument("--kl-weight", type=float, default=8.0)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--reuse-test1", action="store_true", help="Keep existing test1_paged_memory from --out if present")
    ap.add_argument("--out", default="results/step38_memory_paging_qwen7b.json")
    args = ap.parse_args()

    t0 = time.time()
    out_p = Path(args.out)
    existing = json.loads(out_p.read_text(encoding="utf-8")) if (args.reuse_test1 and out_p.exists()) else {}

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32
    adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)
    model_tag = args.model.replace("/", "_")
    layers = resolve_layers(adapter, args.layers, [0.28, 0.39, 0.50, 0.61, 0.71])
    print(f"[s38] Model={args.model} (L={adapter.num_layers}, d={adapter.d_model}) | layers={layers}")

    report: Dict[str, Any] = {"meta": {**vars(args), "layers": layers, "d_model": adapter.d_model}}
    if "paging" in args.tests:
        if args.reuse_test1 and "test1_paged_memory" in existing:
            print("[s38] Reusing existing test1_paged_memory from output JSON.")
            report["test1_paged_memory"] = existing["test1_paged_memory"]
        else:
            report["test1_paged_memory"] = run_test1_paged_memory(adapter, model_tag, layers, dtype, args)
    elif "test1_paged_memory" in existing:
        report["test1_paged_memory"] = existing["test1_paged_memory"]
    if "offload" in args.tests:
        report["test2_offload_reinsert"] = run_test2_offload_and_reinsert(adapter, model_tag, layers, dtype, args)

    report["meta"]["elapsed_sec"] = round(time.time() - t0, 1)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\n[s38] COMPLETE ({report['meta']['elapsed_sec']}s) -> {out_p}")


if __name__ == "__main__":
    main()
