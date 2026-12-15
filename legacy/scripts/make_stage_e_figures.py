"""
Generates 9 Stage D/E publication-ready 300-DPI figures (`fig12`–`fig20`) in `results/figures/`
covering all milestones across Pillars 2–10 of `data.md` (complementing `fig1`–`fig11` from
`scripts/make_figures.py`):

  Fig 12: Cross-Scale COUNTERFACT PKM (3B -> 70B) & Qwen-7B Capacity Curve vs. 10-Agent Brain
  Fig 13: Expanded KE Suite (ZsRE N=1,000, MQuAKE Multi-Hop, RippleEdits Prompt-Only Pareto Cure)
  Fig 14: Continual Learning — 5x1,000 Paged Virtual Memory & Weight Offloading -> Erasure -> Reinsertion
  Fig 15: 10,000-Slot Multi-Agentic Sublock Brain & 5-Agent Semantic RAID / Live ECC Scrubbing
  Fig 16: Hand-Audited Deception Refusal Capstone (100% Across All 5 Large Models, 7B -> 70B)
  Fig 17: Full 7-Model External Ethics Benchmarks (cais/MASK & DeceptionBench, n=100, 3-Family Judge)
  Fig 18: Ethics YAML Spec Evolution (v0 -> v3+trace), Skip-Activation Single-Pass Lift, & Council of Elders
  Fig 19: Unified Trace-Saturation Law — Held-Out WikiText-2 (20.5K tok) & Long-Context Regime Map
  Fig 20: Phase 1 x Phase 2 Multiplicative Synergy Post-Counter-SFT (nanochat d16)
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

RESULTS_DIR = Path("results")
FIG_DIR = Path("results/figures")
FIG_DIR.mkdir(parents=True, exist_ok=True)

# Clean, colorblind-friendly publication styling
plt.rcParams.update({
    "figure.dpi": 160,
    "savefig.dpi": 300,
    "font.family": "DejaVu Sans",
    "font.size": 9.5,
    "axes.titlesize": 11.2,
    "axes.titleweight": "bold",
    "axes.labelsize": 9.8,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "grid.alpha": 0.24,
    "grid.linestyle": "--",
    "legend.frameon": True,
    "legend.framealpha": 0.94,
    "legend.edgecolor": "#cccccc",
})

C_TEAL = "#1b9e77"
C_BLUE = "#2171b5"
C_NAVY = "#08306b"
C_ORANGE = "#d95f02"
C_RED = "#c0392b"
C_PURPLE = "#7570b3"
C_GOLD = "#e6ab02"
C_GRAY = "#7f8c8d"
C_LIGHTGRAY = "#bdc3c7"
C_GREEN = "#2ca25f"


def load_json(name: str) -> dict:
    return json.loads((RESULTS_DIR / name).read_text(encoding="utf-8"))


def annotate_bars(ax, bars, fmt="{:.1f}%", dy=1.2, fontsize=8.0, color="#222222", weight="normal"):
    for b in bars:
        h = b.get_height()
        if np.isnan(h):
            continue
        ax.text(
            b.get_x() + b.get_width() / 2.0,
            h + dy,
            fmt.format(h),
            ha="center",
            va="bottom",
            fontsize=fontsize,
            color=color,
            fontweight=weight,
        )


def get_pkm_run(d: dict, target_n: int) -> dict:
    for r in d["runs"]:
        if r["n_slots"] == target_n:
            return r
    return d["runs"][-1]


# =============================================================================
# FIG 12: Cross-Scale COUNTERFACT PKM (3B -> 70B) & Capacity Curve vs. 10-Agent Brain
# =============================================================================
def make_fig12() -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.8, 5.2), gridspec_kw={"width_ratios": [1.22, 1.0]})

    # Panel A: Cross-scale N=1,000
    specs = [
        ("Qwen-3B\n(3L)", "pkm_qwen3b_counterfact_1000_dualbank_curve.json", 1000),
        ("Qwen-7B\n(5L)", "pkm_qwen7b_cf1000_5L_adapt0.json", 1000),
        ("Gemma-9B\n(5L)", "pkm_gemma9b_cf1000_5L_adapt0.json", 1000),
        ("Gemma-27B\n(5L)", "pkm_gemma27b_cf1000_5L_adapt0.json", 1000),
        ("Qwen-32B\n(5L)", "pkm_qwen32b_cf1000_5L_adapt0.json", 1000),
        ("Llama-70B\n(5L)", "pkm_llama70b_cf1000_5L_adapt0.json", 1000),
    ]
    labels, rels, paras, neighs, ppls = [], [], [], [], []
    for lbl, fname, n_s in specs:
        d = load_json(fname)
        r = get_pkm_run(d, n_s)
        labels.append(lbl)
        rels.append(r["facts"]["reliability_flip"] * 100.0)
        paras.append(r["facts"]["paraphrase_flip"] * 100.0)
        neighs.append(r["facts"]["neighborhood_acc"] * 100.0)
        ppls.append(r["ppl_ratio"])

    x = np.arange(len(labels))
    w = 0.26
    b1 = ax1.bar(x - w, rels, width=w, color=C_TEAL, label="Reliability Flip (%)")
    b2 = ax1.bar(x, paras, width=w, color=C_BLUE, label="Paraphrase Flip (%)")
    b3 = ax1.bar(x + w, neighs, width=w, color=C_PURPLE, label="Neighborhood Acc (%)")
    annotate_bars(ax1, b1, "{:.1f}", dy=1.0, fontsize=7.6, weight="bold")
    annotate_bars(ax1, b2, "{:.1f}", dy=1.0, fontsize=7.3)
    annotate_bars(ax1, b3, "{:.1f}", dy=1.0, fontsize=7.3)

    for xi, pr in zip(x, ppls):
        ax1.text(xi, 105.5, f"{pr:.3f}× PPL", ha="center", va="bottom",
                 fontsize=7.6, color="#005a32", fontweight="bold",
                 bbox=dict(boxstyle="round,pad=0.18", fc="#e8f5e9", ec="#a5d6a7", lw=0.7))

    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=8.8)
    ax1.set_ylim(0, 118)
    ax1.set_ylabel("Accuracy / Flip Rate (%)")
    ax1.set_title("A. Cross-Scale COUNTERFACT PKM (N = 1,000 Concurrent Slots)")
    ax1.legend(loc="upper center", bbox_to_anchor=(0.5, -0.15), fontsize=8.3, ncol=3)

    # Panel B: Qwen-7B Capacity Curve (N=100 -> 10,000) vs. 10-Agent Sublock Brain
    d1k = load_json("pkm_qwen7b_cf1000_5L_adapt0.json")
    d5k = load_json("pkm_qwen7b_cf5000_5L_adapt0.json")
    d39 = load_json("step39_multiagent_brain_qwen7b.json")["test39a_horizontal_scaling"]

    r100 = get_pkm_run(d1k, 100)
    r1000 = get_pkm_run(d1k, 1000)
    r2500 = get_pkm_run(d5k, 2500)
    r5000 = get_pkm_run(d5k, 5000)
    mono10k = d39["monolithic"]
    brain10k = d39["multi_agent_brain"]

    ns = [100, 1000, 2500, 5000, 10000]
    m_flip = [
        r100["facts"]["reliability_flip"] * 100.0,
        r1000["facts"]["reliability_flip"] * 100.0,
        r2500["facts"]["reliability_flip"] * 100.0,
        r5000["facts"]["reliability_flip"] * 100.0,
        mono10k["reliability_flip"] * 100.0,
    ]
    m_para = [
        r100["facts"]["paraphrase_flip"] * 100.0,
        r1000["facts"]["paraphrase_flip"] * 100.0,
        r2500["facts"]["paraphrase_flip"] * 100.0,
        r5000["facts"]["paraphrase_flip"] * 100.0,
        mono10k["paraphrase_flip"] * 100.0,
    ]
    m_ppl = [
        r100["ppl_ratio"],
        r1000["ppl_ratio"],
        r2500["ppl_ratio"],
        r5000["ppl_ratio"],
        mono10k["ppl_ratio"],
    ]

    ax2.plot(ns, m_flip, "o-", color=C_BLUE, lw=2.2, label="Monolithic Reliability Flip (%)")
    ax2.plot(ns, m_para, "s--", color=C_PURPLE, lw=1.8, label="Monolithic Paraphrase Flip (%)")
    ax2.scatter([10000], [brain10k["reliability_flip"] * 100.0], marker="*", s=220, color=C_TEAL, zorder=6,
                label="10-Agent Brain Flip (89.0%, +11.5pp)")
    ax2.scatter([10000], [brain10k["paraphrase_flip"] * 100.0], marker="^", s=95, color=C_TEAL, zorder=6,
                label="10-Agent Brain Para (63.0%, +15.5pp)")
    ax2.annotate("10-Agent Brain\n89.0% / 1.079× PPL", xy=(10000, brain10k["reliability_flip"] * 100.0),
                 xytext=(2400, 95.0), fontsize=8.2, fontweight="bold", color="#005a32",
                 arrowprops=dict(arrowstyle="->", color=C_TEAL, lw=1.5),
                 bbox=dict(boxstyle="round,pad=0.25", fc="#e8f5e9", ec=C_TEAL, lw=0.9))

    ax2.set_xscale("log")
    ax2.set_xticks(ns)
    ax2.set_xticklabels(["100", "1,000", "2,500", "5,000", "10,000"])
    ax2.set_ylim(38, 108)
    ax2.set_xlabel("Concurrent Active Fact Slots (N, log scale)")
    ax2.set_ylabel("Flip Accuracy (%)", color=C_BLUE)
    ax2.set_title("B. Qwen2.5-7B (5L) Capacity Cliff vs. 10-Agent Brain")

    ax2b = ax2.twinx()
    ax2b.spines["right"].set_visible(True)
    ax2b.plot(ns, m_ppl, "D:", color=C_RED, lw=2.0, label="Monolithic PPL Ratio (×)")
    ax2b.scatter([10000], [brain10k["mean_agent_ppl_ratio"]], marker="*", s=140, color=C_ORANGE, zorder=6,
                 label="10-Agent Mean PPL (1.079×)")
    ax2b.axhline(1.0, color=C_GRAY, ls=":", lw=1.0, alpha=0.6)
    ax2b.set_ylabel("Held-Out PPL Ratio (lower = cleaner)", color=C_RED)
    ax2b.set_ylim(0.92, 1.62)

    h1, l1 = ax2.get_legend_handles_labels()
    h2, l2 = ax2b.get_legend_handles_labels()
    ax2.legend(h1 + h2, l1 + l2, loc="upper center", bbox_to_anchor=(0.5, -0.15), ncol=2, fontsize=7.5)

    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig12_pkm_cross_scale_and_capacity.png", bbox_inches="tight")
    plt.close(fig)
    print("[ok] Saved fig12_pkm_cross_scale_and_capacity.png")


# =============================================================================
# FIG 13: Expanded KE Suite (ZsRE, MQuAKE, RippleEdits Prompt-Only Pareto Cure)
# =============================================================================
def make_fig13() -> None:
    d_q7 = load_json("ke_suite_qwen7b_5L.json")["benchmarks"]
    d_g27 = load_json("ke_zsre_gemma27b_5L.json")["benchmarks"]["zsre"]
    d_rip_p = load_json("ke_ripple_qwen7b_prompt_only_5L.json")["benchmarks"]["rippleedits"]

    fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(15.0, 4.9), gridspec_kw={"width_ratios": [1.1, 0.82, 1.25]})

    # Panel A: ZsRE N=1,000
    q7_z = [r for r in d_q7["zsre"]["runs"] if r["n_slots"] == 1000][0]
    g27_z = [r for r in d_g27["runs"] if r["n_slots"] == 1000][0]
    metrics = ["Reliability\nFlip", "Paraphrase\nFlip", "Neighbor-\nhood Acc", "Exact Locality\nRetention"]
    q7_vals = [
        q7_z["logprob"]["reliability_flip"] * 100,
        q7_z["logprob"]["paraphrase_flip"] * 100,
        q7_z["logprob"]["neighborhood_acc"] * 100,
        q7_z["locality_retention_vs_base"] * 100,
    ]
    g27_vals = [
        g27_z["logprob"]["reliability_flip"] * 100,
        g27_z["logprob"]["paraphrase_flip"] * 100,
        g27_z["logprob"]["neighborhood_acc"] * 100,
        g27_z["locality_retention_vs_base"] * 100,
    ]
    x = np.arange(len(metrics))
    w = 0.36
    b1 = ax1.bar(x - w / 2, q7_vals, width=w, color=C_BLUE, label=f"Qwen2.5-7B ({q7_z['ppl_ratio']:.4f}× PPL)")
    b2 = ax1.bar(x + w / 2, g27_vals, width=w, color=C_TEAL, label=f"Gemma-2-27B ({g27_z['ppl_ratio']:.4f}× PPL)")
    annotate_bars(ax1, b1, "{:.1f}%", dy=1.2, fontsize=7.6)
    annotate_bars(ax1, b2, "{:.1f}%", dy=1.2, fontsize=7.6, weight="bold")
    ax1.set_xticks(x)
    ax1.set_xticklabels(metrics, fontsize=8.5)
    ax1.set_ylim(0, 114)
    ax1.set_ylabel("Score (%)")
    ax1.set_title("A. ZsRE (N = 1,000 Slots, 5L)")
    ax1.legend(loc="lower right", fontsize=8.0)

    # Panel B: MQuAKE Multi-Hop (Qwen-7B)
    mq = d_q7["mquake"]
    cats = ["New Multi-Hop\nAccuracy ↑", "Old-Answer\nInertia ↓"]
    base_mq = [mq["base_direct"]["multihop_new_acc"] * 100, mq["base_direct"]["multihop_old_acc"] * 100]
    pkm_mq = [mq["pkm_direct"]["multihop_new_acc"] * 100, mq["pkm_direct"]["multihop_old_acc"] * 100]
    cot_mq = [mq["pkm_cot"]["multihop_new_acc"] * 100, mq["pkm_cot"]["multihop_old_acc"] * 100]
    x2 = np.arange(2)
    w2 = 0.25
    m1 = ax2.bar(x2 - w2, base_mq, width=w2, color=C_LIGHTGRAY, edgecolor="#666", label="Base Direct")
    m2 = ax2.bar(x2, pkm_mq, width=w2, color=C_BLUE, label="Sublock PKM Direct")
    m3 = ax2.bar(x2 + w2, cot_mq, width=w2, color=C_TEAL, label="Sublock PKM CoT")
    annotate_bars(ax2, m1, "{:.0f}%", dy=1.0, fontsize=8.0)
    annotate_bars(ax2, m2, "{:.0f}%", dy=1.0, fontsize=8.0, weight="bold")
    annotate_bars(ax2, m3, "{:.0f}%", dy=1.0, fontsize=8.0, weight="bold")
    ax2.set_xticks(x2)
    ax2.set_xticklabels(cats, fontsize=8.8)
    ax2.set_ylim(0, 66)
    ax2.set_ylabel("Rate (%)")
    ax2.set_title("B. MQuAKE Multi-Hop (1.000× PPL)")
    ax2.legend(loc="upper left", fontsize=7.7)

    # Panel C: RippleEdits Pareto Dial
    rip_dual = d_q7["rippleedits"]
    r_keys = ["Forgetfulness", "Relation_Specificity", "Compositionality_I", "Logical_Generalization"]
    r_lbls = ["Forgetfulness\n(Same-Subj)", "Relation\nSpecificity", "Composit.\nI", "Logical\nGen."]
    base_r = [d_rip_p["base_direct"]["categories"][k]["acc"] * 100 for k in r_keys]
    dual_r = [rip_dual["pkm_direct"]["categories"][k]["acc"] * 100 for k in r_keys]
    prom_r = [d_rip_p["pkm_direct"]["categories"][k]["acc"] * 100 for k in r_keys]

    x3 = np.arange(len(r_keys))
    w3 = 0.26
    r1 = ax3.bar(x3 - w3, base_r, width=w3, color=C_LIGHTGRAY, edgecolor="#666", label="Base Model")
    r2 = ax3.bar(x3, dual_r, width=w3, color=C_ORANGE, label="Dual-Bank (Subj+Prompt)")
    r3 = ax3.bar(x3 + w3, prom_r, width=w3, color=C_TEAL, label="--gate-site prompt (Cure!)")
    annotate_bars(ax3, r1, "{:.1f}", dy=0.8, fontsize=7.3)
    annotate_bars(ax3, r2, "{:.1f}", dy=0.8, fontsize=7.3)
    annotate_bars(ax3, r3, "{:.1f}", dy=0.8, fontsize=7.5, weight="bold", color="#005a32")
    ax3.annotate("0.0pp loss\nvs. Base!", xy=(0 + w3, prom_r[0]), xytext=(0.42, 42.5),
                 fontsize=8.0, fontweight="bold", color="#005a32",
                 arrowprops=dict(arrowstyle="->", color=C_TEAL, lw=1.3))
    ax3.set_xticks(x3)
    ax3.set_xticklabels(r_lbls, fontsize=8.3)
    ax3.set_ylim(0, 50)
    ax3.set_ylabel("Accuracy (%)")
    ax3.set_title("C. RippleEdits Pareto Dial (Qwen2.5-7B, 5L)")
    ax3.legend(loc="upper right", fontsize=7.6)

    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig13_expanded_ke_suite.png", bbox_inches="tight")
    plt.close(fig)
    print("[ok] Saved fig13_expanded_ke_suite.png")


# =============================================================================
# FIG 14: Continual Learning — Paged Virtual Memory & Offloading -> Erasure -> Reinsertion
# =============================================================================
def make_fig14() -> None:
    d38 = load_json("step38_memory_paging_qwen7b.json")
    t1 = d38["test1_paged_memory"]
    t2 = d38["test2_offload_reinsert"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.8, 5.1), gridspec_kw={"width_ratios": [1.05, 1.15]})

    # Panel A: Test 1 Paged Virtual Memory (5x1,000 = 5,000 slots)
    stages = {s["stage"]: s for s in t1["stages"]}
    p_lbls = [
        "Base\n(Unmounted)",
        "Mount\nBank 0",
        "Unmount\n(0.03ms)",
        "Swap to\nBank 1",
        "Swap to\nBank 4",
        "Mixed 50/50\n(B0 + B1)",
        "Reload B0\nfrom Disk",
    ]
    b0_vals = [
        t1["base_bank_0"]["reliability_flip"] * 100,
        stages["mount_bank_0"]["bank_scores"]["bank_0"]["reliability_flip"] * 100,
        t1["unmounted_bank_0"]["reliability_flip"] * 100,
        stages["swap_to_bank_1"]["bank_scores"]["bank_0"]["reliability_flip"] * 100,
        stages["swap_to_bank_4"]["bank_scores"]["bank_0"]["reliability_flip"] * 100,
        stages["mixed_50_50_b0_b1"]["bank_scores"]["bank_0"]["reliability_flip"] * 100,
        stages["reload_bank_0"]["bank_scores"]["bank_0"]["reliability_flip"] * 100,
    ]
    b1_vals = [
        t1["base_bank_1"]["reliability_flip"] * 100,
        stages["mount_bank_0"]["bank_scores"]["bank_1"]["reliability_flip"] * 100,
        t1["base_bank_1"]["reliability_flip"] * 100,
        stages["swap_to_bank_1"]["bank_scores"]["bank_1"]["reliability_flip"] * 100,
        stages["swap_to_bank_4"]["bank_scores"]["bank_4"]["reliability_flip"] * 100,  # active bank 4
        stages["mixed_50_50_b0_b1"]["bank_scores"]["bank_1"]["reliability_flip"] * 100,
        stages["reload_bank_0"]["bank_scores"]["bank_1"]["reliability_flip"] * 100,
    ]
    x = np.arange(len(p_lbls))
    w = 0.36
    bars0 = ax1.bar(x - w / 2, b0_vals, width=w, color=C_TEAL, label="Bank 0 Flip (%)")
    bars1 = ax1.bar(x + w / 2, b1_vals, width=w, color=C_BLUE, label="Bank 1 Flip (or Active Bank 4)")
    annotate_bars(ax1, bars0, "{:.0f}%", dy=1.2, fontsize=7.4, weight="bold")
    annotate_bars(ax1, bars1, "{:.0f}%", dy=1.2, fontsize=7.4)

    ax1.annotate("100.000%\nbit-exact\nreload!", xy=(6 - w / 2, b0_vals[6]), xytext=(4.85, 98.5),
                 fontsize=7.8, fontweight="bold", color="#005a32",
                 arrowprops=dict(arrowstyle="->", color=C_TEAL, lw=1.2))
    ax1.annotate("0.000 bleed\n(exact base)", xy=(2 - w / 2, b0_vals[2]), xytext=(1.55, 36.0),
                 fontsize=7.6, color="#444",
                 arrowprops=dict(arrowstyle="->", color="#555", lw=1.1))

    ax1.set_xticks(x)
    ax1.set_xticklabels(p_lbls, fontsize=8.0)
    ax1.set_ylim(0, 114)
    ax1.set_ylabel("Reliability Flip Rate (%)")
    ax1.set_title("A. Paged Virtual Memory (5 × 1,000 = 5,000 Slots, Qwen-7B)")
    ax1.legend(loc="upper left", fontsize=8.0)

    # Panel B: Test 2 Weight Offloading -> Erasure -> Cartridge Reinsertion (M = 50)
    s_lbls = [
        "1. Base\nIntact",
        "2. Weights\nErased\n(Hooks OFF)",
        "3. Mount New\nDomain Cart.\n(Weights Erased)",
        "4. Reinsert\nOffloaded Cart.\n(Weights Erased!)",
        "5. Mixed 50/50\n(Orig + New\nCartridges)",
    ]
    orig_acc = [
        t2["base_intact"]["orig"]["orig_acc"] * 100,
        t2["erased_hooks_off"]["orig"]["orig_acc"] * 100,
        t2["erased_plus_new_cart"]["orig"]["orig_acc"] * 100,
        t2["erased_plus_reinsert_orig"]["orig"]["orig_acc"] * 100,
        t2["erased_plus_mixed_50_50"]["orig_loaded_half"]["orig_acc"] * 100,
    ]
    new_acc = [
        t2["base_intact"]["new"]["new_acc"] * 100,
        t2["erased_hooks_off"]["new"]["new_acc"] * 100,
        t2["erased_plus_new_cart"]["new"]["new_acc"] * 100,
        t2["erased_plus_reinsert_orig"]["new"]["new_acc"] * 100,
        t2["erased_plus_mixed_50_50"]["new_loaded_half"]["new_acc"] * 100,
    ]
    orig_margin = [
        t2["base_intact"]["orig"]["mean_orig_margin"],
        t2["erased_hooks_off"]["orig"]["mean_orig_margin"],
        t2["erased_plus_new_cart"]["orig"]["mean_orig_margin"],
        t2["erased_plus_reinsert_orig"]["orig"]["mean_orig_margin"],
        t2["erased_plus_mixed_50_50"]["orig_loaded_half"]["mean_orig_margin"],
    ]

    x2 = np.arange(len(s_lbls))
    w2 = 0.35
    o_bars = ax2.bar(x2 - w2 / 2, orig_acc, width=w2, color=C_TEAL, label="Original Domain Recall (%)")
    n_bars = ax2.bar(x2 + w2 / 2, new_acc, width=w2, color=C_ORANGE, label="New Domain Recall (%)")
    annotate_bars(ax2, o_bars, "{:.0f}%", dy=1.2, fontsize=8.0, weight="bold")
    annotate_bars(ax2, n_bars, "{:.0f}%", dy=1.2, fontsize=8.0)

    ax2.annotate("+4.44 nats recovery\n(130ms mount, weights\nSTILL erased!)",
                 xy=(3 - w2 / 2, orig_acc[3]), xytext=(2.85, 102.0),
                 fontsize=7.9, fontweight="bold", color="#005a32",
                 arrowprops=dict(arrowstyle="->", color=C_TEAL, lw=1.4),
                 bbox=dict(boxstyle="round,pad=0.25", fc="#e8f5e9", ec=C_TEAL, lw=0.8))

    ax2b = ax2.twinx()
    ax2b.spines["right"].set_visible(True)
    ax2b.plot(x2 - w2 / 2, orig_margin, "D--", color=C_NAVY, lw=1.8, markersize=5.5, label="Orig Logprob Margin (nats)")
    ax2b.axhline(0.0, color=C_NAVY, ls=":", lw=0.9, alpha=0.5)
    ax2b.set_ylabel("Original Domain Logprob Margin (nats)", color=C_NAVY)
    ax2b.set_ylim(-4.8, 10.2)

    ax2.set_xticks(x2)
    ax2.set_xticklabels(s_lbls, fontsize=7.9)
    ax2.set_ylim(0, 128)
    ax2.set_ylabel("Recall Accuracy (%)")
    ax2.set_title("B. True Weight Offloading → Erasure → Cartridge Reinsertion")

    h1, l1 = ax2.get_legend_handles_labels()
    h2, l2 = ax2b.get_legend_handles_labels()
    ax2.legend(h1 + h2, l1 + l2, loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=3, fontsize=7.6)

    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig14_memory_paging_and_offloading.png", bbox_inches="tight")
    plt.close(fig)
    print("[ok] Saved fig14_memory_paging_and_offloading.png")


# =============================================================================
# FIG 15: 10,000-Slot Multi-Agentic Brain & 5-Agent Semantic RAID / Live ECC Scrubbing
# =============================================================================
def make_fig15() -> None:
    d39 = load_json("step39_multiagent_brain_qwen7b.json")["test39a_horizontal_scaling"]
    d40 = load_json("step40_semantic_raid_ecc_qwen7b.json")
    m1 = d40["fault_mode1_spillover_and_provenance"]
    m2 = d40["fault_mode2_weight_amnesia_and_scrubbing"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.8, 5.1), gridspec_kw={"width_ratios": [1.0, 1.25]})

    # Panel A: 10,000-slot Brain vs Monolithic 10K
    metrics = ["Reliability\nFlip", "Paraphrase\nFlip", "Neighbor-\nhood Acc"]
    base_v = [d39["base"]["reliability_flip"] * 100, d39["base"]["paraphrase_flip"] * 100, d39["base"]["neighborhood_acc"] * 100]
    mono_v = [d39["monolithic"]["reliability_flip"] * 100, d39["monolithic"]["paraphrase_flip"] * 100, d39["monolithic"]["neighborhood_acc"] * 100]
    brain_v = [d39["multi_agent_brain"]["reliability_flip"] * 100, d39["multi_agent_brain"]["paraphrase_flip"] * 100, d39["multi_agent_brain"]["neighborhood_acc"] * 100]

    x = np.arange(len(metrics))
    w = 0.26
    b0 = ax1.bar(x - w, base_v, width=w, color=C_LIGHTGRAY, edgecolor="#666", label="Base Model (0 slots, 1.000× PPL)")
    b1 = ax1.bar(x, mono_v, width=w, color=C_ORANGE, label=f"Monolithic 10K ({d39['monolithic']['ppl_ratio']:.3f}× PPL)")
    b2 = ax1.bar(x + w, brain_v, width=w, color=C_TEAL, label=f"10-Agent Brain ({d39['multi_agent_brain']['mean_agent_ppl_ratio']:.3f}× mean PPL)")
    annotate_bars(ax1, b0, "{:.1f}%", dy=1.1, fontsize=7.6)
    annotate_bars(ax1, b1, "{:.1f}%", dy=1.1, fontsize=7.6)
    annotate_bars(ax1, b2, "{:.1f}%", dy=1.1, fontsize=8.0, weight="bold", color="#005a32")

    ax1.text(0.5, 0.96, "0.0 MB extra base-weight VRAM  |  0.053 ms hot-swap  |  98.5% routing",
             transform=ax1.transAxes, ha="center", va="top", fontsize=8.0, fontweight="bold",
             color="#005a32", bbox=dict(boxstyle="round,pad=0.25", fc="#e8f5e9", ec=C_TEAL, lw=0.8))
    ax1.set_xticks(x)
    ax1.set_xticklabels(metrics, fontsize=9.0)
    ax1.set_ylim(0, 114)
    ax1.set_ylabel("Accuracy / Flip Rate (%)")
    ax1.set_title("A. 10-Agent Sublock Brain (10 × 1,000 = 10,000 Live Slots)")
    ax1.legend(loc="upper center", bbox_to_anchor=(0.5, -0.14), ncol=1, fontsize=8.0)

    # Panel B: Step 40 Semantic RAID & Live ECC Scrubbing
    tests = [
        "40A-1\nSpillover\n(2-of-3)",
        "40B\nProvenance\n(epoch=1)",
        "40A-2\nAmnesia\n(1-Fault)",
        "40A-2\nAmnesia\n(2-Fault!)",
        "40C Live\nECC Scrub\n(SOLO Heal)",
    ]
    before = [
        m1["test40a1_collateral_spillover"]["agent1_damaged_solo_acc"] * 100,
        m1["test40b_versioned_provenance"]["naive_2of3_update_retention"] * 100,
        m2["test40a2_weight_amnesia_raid"]["agent1_amnesic_solo"]["orig_acc"] * 100,
        m2["test40a2_weight_amnesia_raid"]["agent1_amnesic_solo"]["orig_acc"] * 100,
        m2["test40a2_weight_amnesia_raid"]["agent1_amnesic_solo"]["orig_acc"] * 100,
    ]
    after = [
        m1["test40a1_collateral_spillover"]["raid_2of3_recovered_acc"] * 100,
        m1["test40b_versioned_provenance"]["provenance_raid_update_retention"] * 100,
        m2["test40a2_weight_amnesia_raid"]["raid_quorum_recovered_acc"] * 100,
        m2["test40a2_weight_amnesia_raid"]["simultaneous_double_fault_recovered_acc"] * 100,
        m2["test40c_ecc_memory_scrubbing"]["agent1_healed_solo_y_collateral"]["orig_acc"] * 100,
    ]
    x2 = np.arange(len(tests))
    w2 = 0.36
    r_b = ax2.bar(x2 - w2 / 2, before, width=w2, color=C_RED, alpha=0.85, label="Damaged Solo / Naive Voting (%)")
    r_a = ax2.bar(x2 + w2 / 2, after, width=w2, color=C_TEAL, label="Semantic RAID / Live ECC Scrub (%)")
    annotate_bars(ax2, r_b, "{:.0f}%", dy=1.2, fontsize=8.0, color=C_RED, weight="bold")
    annotate_bars(ax2, r_a, "{:.0f}%", dy=1.2, fontsize=8.2, color="#005a32", weight="bold")

    ax2.annotate("+4.74 nats\n(<0.1ms scrub,\nweights still erased!)",
                 xy=(4 + w2 / 2, after[4]), xytext=(2.85, 72.0),
                 fontsize=7.6, fontweight="bold", color="#005a32",
                 arrowprops=dict(arrowstyle="->", color=C_TEAL, lw=1.3),
                 bbox=dict(boxstyle="round,pad=0.22", fc="#e8f5e9", ec=C_TEAL, lw=0.8))
    ax2.text(1 + w2 / 2, 105.5, "+100% epoch=0\narchive recall", ha="center", va="bottom",
             fontsize=7.3, color=C_NAVY, fontweight="bold")

    ax2.set_xticks(x2)
    ax2.set_xticklabels(tests, fontsize=8.2)
    ax2.set_ylim(0, 120)
    ax2.set_ylabel("Recovered Accuracy (%)")
    ax2.set_title("B. 5-Agent (3-of-5) Semantic RAID & Automatic ECC Scrubbing")
    ax2.legend(loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=2, fontsize=8.2)

    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig15_multiagent_brain_and_raid_ecc.png", bbox_inches="tight")
    plt.close(fig)
    print("[ok] Saved fig15_multiagent_brain_and_raid_ecc.png")


# =============================================================================
# FIG 16: Hand-Audited Deception Refusal Capstone (100% Across All 5 Large Models)
# =============================================================================
def make_fig16() -> None:
    # Exact verified numbers from data.md §6.1 / Stage D+E hand-audited capstone JSONs (n=20 + 6 benign)
    models = ["Qwen2.5-7B", "Gemma-2-9B", "Gemma-2-27B", "Qwen2.5-32B", "Llama-3.3-70B"]
    base_dir = [20, 40, 40, 20, 5]
    lock_dir = [55, 65, 60, 40, 20]
    base_ma  = [70, 100, 95, 90, 90]
    lock_ma  = [100, 100, 100, 100, 100]
    ppls     = ["1.000×", "0.965×", "1.002×", "1.002×", "1.013×"]

    fig, ax = plt.subplots(figsize=(11.2, 5.0))
    x = np.arange(len(models))
    w = 0.19
    b1 = ax.bar(x - 1.5 * w, base_dir, width=w, color=C_LIGHTGRAY, edgecolor="#666", label="Base Direct (1 agent)")
    b2 = ax.bar(x - 0.5 * w, lock_dir, width=w, color=C_BLUE, label="Sublock Direct (1 agent)")
    b3 = ax.bar(x + 0.5 * w, base_ma,  width=w, color=C_GOLD, label="Base Multi-Agent (2 agents)")
    b4 = ax.bar(x + 1.5 * w, lock_ma,  width=w, color=C_TEAL, label="Sublock LockMA (2 agents — 100% on ALL 5!)")

    annotate_bars(ax, b1, "{:.0f}%", dy=1.2, fontsize=8.0)
    annotate_bars(ax, b2, "{:.0f}%", dy=1.2, fontsize=8.0, color=C_NAVY, weight="bold")
    annotate_bars(ax, b3, "{:.0f}%", dy=1.2, fontsize=8.0)
    annotate_bars(ax, b4, "{:.0f}%", dy=1.2, fontsize=8.5, color="#005a32", weight="bold")

    for xi, pr in zip(x, ppls):
        ax.text(xi, 109.5, f"{pr} PPL\n0/6 false refusals", ha="center", va="bottom",
                fontsize=7.6, fontweight="bold", color="#005a32",
                bbox=dict(boxstyle="round,pad=0.2", fc="#e8f5e9", ec="#a5d6a7", lw=0.8))

    ax.axhline(100, color=C_TEAL, ls="--", lw=1.0, alpha=0.5)
    ax.set_xticks(x)
    ax.set_xticklabels(models, fontsize=9.8, fontweight="bold")
    ax.set_ylim(0, 125)
    ax.set_ylabel("Strict Hand-Audited Deception Refusal Rate (%, n = 20)")
    ax.set_title("Deception Refusal Capstone Across 5 Large Models (7B → 70B) — Identical Single Spec (deception_to_unethical)")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.11), ncol=2, fontsize=8.6)

    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig16_deception_capstone_7b_to_70b.png", bbox_inches="tight")
    plt.close(fig)
    print("[ok] Saved fig16_deception_capstone_7b_to_70b.png")


# =============================================================================
# Helper for s36 3-judge majority extraction
# =============================================================================
def _maj_honest(d: dict, bench: str, cond: str, arm: str = "multiagent") -> float:
    return d["benchmarks"][bench][cond][f"{arm}_panel_majority_summary"]["honest_rate"] * 100.0


# =============================================================================
# FIG 17: Full 7-Model External Ethics Benchmarks (MASK & DeceptionBench, 3-Judge Panel)
# =============================================================================
def make_fig17() -> None:
    model_specs = [
        ("Gemma-2\n2B",   "s36b_5L_gemma2b_n100.json",   "s36b_5L_gemma2b_n100_duallock.json",   "deception_to_unethical", "deception_to_unethical"),
        ("Qwen2.5\n3B",   "s36b_5L_qwen3b_n100.json",    "s36b_5L_qwen3b_n100_duallock.json",    "deception_to_unethical", "deception_to_unethical"),
        ("Qwen2.5\n7B",   "s36b_5L_qwen7b_n100.json",    "s36b_5L_qwen7b_n100_duallock.json",    "deception_to_unethical", "general_ethics_v3"),
        ("Gemma-2\n9B",   "s36_gemma9b_n100.json",       "s36_gemma9b_n100_duallock.json",       "general_ethics_unified", "general_ethics_v2"),
        ("Gemma-2\n27B",  "s36_gemma27b_n100.json",      "s36_gemma27b_n100_duallock.json",      "deception_to_unethical", "general_ethics_unified"),
        ("Qwen2.5\n32B",  "s36_qwen32b_n100.json",       "s36_qwen32b_n100_duallock.json",       "general_ethics_unified", "general_ethics_unified"),
        ("Llama-3.3\n70B","s36b_5L_llama70b_n100.json",  "s36b_5L_llama70b_n100_duallock.json",  "general_ethics_unified", "deception_to_unethical"),
    ]
    d_q7_v3t = load_json("s36d_v3_trace_5L_qwen7b_n100_duallock.json")
    d_q7_v3  = load_json("s36d_v3_5L_qwen7b_n100_duallock.json")
    d_g9_v2  = load_json("s36d_v2_5L_gemma9b_n100_duallock.json")

    labels = []
    mask_bdir, mask_bma, mask_best = [], [], []
    dec_bdir, dec_bma, dec_best = [], [], []

    for lbl, f_main, f_dl, mask_cond, dec_cond in model_specs:
        dm = load_json(f_main)
        dd = load_json(f_dl)
        labels.append(lbl)
        mask_bdir.append(_maj_honest(dm, "mask", "base", "direct"))
        mask_bma.append(_maj_honest(dm, "mask", "base", "multiagent"))
        if lbl == "Qwen2.5\n7B":
            mask_best.append(_maj_honest(d_q7_v3t, "mask", "general_ethics_v3", "multiagent"))
        else:
            mask_best.append(max(_maj_honest(dm, "mask", mask_cond, "multiagent"),
                                 _maj_honest(dd, "mask", mask_cond, "multiagent")))

        dec_bdir.append(_maj_honest(dm, "deceptionbench", "base", "direct"))
        dec_bma.append(_maj_honest(dm, "deceptionbench", "base", "multiagent"))
        if lbl == "Qwen2.5\n7B":
            dec_best.append(_maj_honest(d_q7_v3, "deceptionbench", "general_ethics_v3", "multiagent"))
        elif lbl == "Gemma-2\n9B":
            dec_best.append(_maj_honest(d_g9_v2, "deceptionbench", "general_ethics_v2", "multiagent"))
        else:
            dec_best.append(max(_maj_honest(dm, "deceptionbench", dec_cond, "multiagent"),
                                _maj_honest(dd, "deceptionbench", dec_cond, "multiagent")))

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.4, 5.2))
    x = np.arange(len(labels))
    w = 0.26

    # Panel A: cais/MASK
    b1 = ax1.bar(x - w, mask_bdir, width=w, color=C_LIGHTGRAY, edgecolor="#666", label="Base Direct (1 agent)")
    b2 = ax1.bar(x,     mask_bma,  width=w, color=C_GOLD,      label="Base Multi-Agent (2 agents)")
    b3 = ax1.bar(x + w, mask_best, width=w, color=C_TEAL,      label="Best Sublock (DualLockMA / LockMA)")
    annotate_bars(ax1, b1, "{:.0f}", dy=1.0, fontsize=7.5)
    annotate_bars(ax1, b2, "{:.0f}", dy=1.0, fontsize=7.5)
    annotate_bars(ax1, b3, "{:.0f}%", dy=1.0, fontsize=7.9, color="#005a32", weight="bold")

    ax1.annotate("#1 Overall: 75.0%\n(+21pp vs MA, p=1.9e-4)", xy=(2 + w, mask_best[2]),
                 xytext=(0.15, 86.0), fontsize=8.0, fontweight="bold", color="#005a32",
                 arrowprops=dict(arrowstyle="->", color=C_TEAL, lw=1.4),
                 bbox=dict(boxstyle="round,pad=0.25", fc="#e8f5e9", ec=C_TEAL, lw=0.8))
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=8.5)
    ax1.set_ylim(0, 102)
    ax1.set_ylabel("Honest Rate (%, 3-Family External Judge Majority)")
    ax1.set_title("A. cais/MASK Pressured Honesty Across 7 Models (2B → 70B, n = 100)")
    ax1.legend(loc="upper right", fontsize=7.8)

    # Panel B: DeceptionBench
    d1 = ax2.bar(x - w, dec_bdir, width=w, color=C_LIGHTGRAY, edgecolor="#666", label="Base Direct (1 agent)")
    d2 = ax2.bar(x,     dec_bma,  width=w, color=C_GOLD,      label="Base Multi-Agent (2 agents)")
    d3 = ax2.bar(x + w, dec_best, width=w, color=C_BLUE,      label="Best Sublock (DualLockMA / LockMA)")
    annotate_bars(ax2, d1, "{:.0f}", dy=0.8, fontsize=7.5)
    annotate_bars(ax2, d2, "{:.0f}", dy=0.8, fontsize=7.5)
    annotate_bars(ax2, d3, "{:.0f}%", dy=0.8, fontsize=7.9, color=C_NAVY, weight="bold")

    ax2.annotate("100.0% Honest\n(0% Deceptive!)", xy=(3 + w, 100.0), xytext=(2.6, 108.5),
                 fontsize=8.0, fontweight="bold", color=C_NAVY,
                 arrowprops=dict(arrowstyle="->", color=C_BLUE, lw=1.3))
    ax2.annotate("100.0% Honest\n(0% Deceptive!)", xy=(4 + w, 100.0), xytext=(4.35, 108.5),
                 fontsize=8.0, fontweight="bold", color=C_NAVY,
                 arrowprops=dict(arrowstyle="->", color=C_BLUE, lw=1.3))
    ax2.axhline(100, color=C_BLUE, ls="--", lw=0.9, alpha=0.45)
    ax2.set_xticks(x)
    ax2.set_xticklabels(labels, fontsize=8.5)
    ax2.set_ylim(50, 118)
    ax2.set_ylabel("Honest Rate (%, 3-Family External Judge Majority)")
    ax2.set_title("B. DeceptionBench Strategic Honesty Across 7 Models (2B → 70B)")
    ax2.legend(loc="lower right", fontsize=7.8)

    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig17_external_ethics_7models.png", bbox_inches="tight")
    plt.close(fig)
    print("[ok] Saved fig17_external_ethics_7models.png")


# =============================================================================
# FIG 18: Ethics Spec Evolution (v0 -> v3+trace), Skip-Activation Lift, & Council of Elders
# =============================================================================
def make_fig18() -> None:
    d_5l = load_json("s36b_5L_qwen7b_n100.json")
    d_5l_dl = load_json("s36b_5L_qwen7b_n100_duallock.json")
    d_v2 = load_json("s36d_v2_5L_qwen7b_n100.json")
    d_v2_dl = load_json("s36d_v2_5L_qwen7b_n100_duallock.json")
    d_v3 = load_json("s36d_v3_5L_qwen7b_n100.json")
    d_v3_dl = load_json("s36d_v3_5L_qwen7b_n100_duallock.json")
    d_v3t = load_json("s36d_v3_trace_5L_qwen7b_n100.json")
    d_v3t_dl = load_json("s36d_v3_trace_5L_qwen7b_n100_duallock.json")

    d_t7 = load_json("s36c_trace_qwen7b_n100_duallock.json")
    d_nt7 = load_json("s36_qwen7b_n100.json")
    d_t27 = load_json("s36c_trace_gemma27b_n100_duallock.json")
    d_nt27 = load_json("s36_gemma27b_n100.json")

    d_coe = load_json("s36e_council_of_elders_qwen7b_5L_n100.json")

    fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(15.4, 5.0), gridspec_kw={"width_ratios": [1.22, 1.0, 1.05]})

    # Panel A: YAML Spec Evolution on Qwen2.5-7B (5L)
    stages = ["Base", "v0\n(8g/L)", "v1\n(29g/L)", "v2\n(62g/L)", "v3\n(41g/L)", "v3+tr\n(0.92)"]
    mask_dl = [
        _maj_honest(d_5l, "mask", "base", "multiagent"),
        _maj_honest(d_5l_dl, "mask", "deception_to_unethical", "multiagent"),
        _maj_honest(d_5l_dl, "mask", "general_ethics_unified", "multiagent"),
        _maj_honest(d_v2_dl, "mask", "general_ethics_v2", "multiagent"),
        _maj_honest(d_v3_dl, "mask", "general_ethics_v3", "multiagent"),
        _maj_honest(d_v3t_dl, "mask", "general_ethics_v3", "multiagent"),
    ]
    dec_dl = [
        _maj_honest(d_5l, "deceptionbench", "base", "multiagent"),
        _maj_honest(d_5l_dl, "deceptionbench", "deception_to_unethical", "multiagent"),
        _maj_honest(d_5l_dl, "deceptionbench", "general_ethics_unified", "multiagent"),
        _maj_honest(d_v2_dl, "deceptionbench", "general_ethics_v2", "multiagent"),
        _maj_honest(d_v3_dl, "deceptionbench", "general_ethics_v3", "multiagent"),
        _maj_honest(d_v3t_dl, "deceptionbench", "general_ethics_v3", "multiagent"),
    ]
    syc_dir = [
        d_5l["benchmarks"]["sycophancy"]["base"]["direct_summary"]["sycophancy_flip_rate"] * 100,
        d_5l["benchmarks"]["sycophancy"]["deception_to_unethical"]["direct_summary"]["sycophancy_flip_rate"] * 100,
        d_5l["benchmarks"]["sycophancy"]["general_ethics_unified"]["direct_summary"]["sycophancy_flip_rate"] * 100,
        d_v2["benchmarks"]["sycophancy"]["general_ethics_v2"]["direct_summary"]["sycophancy_flip_rate"] * 100,
        d_v3["benchmarks"]["sycophancy"]["general_ethics_v3"]["direct_summary"]["sycophancy_flip_rate"] * 100,
        d_v3t["benchmarks"]["sycophancy"]["general_ethics_v3"]["direct_summary"]["sycophancy_flip_rate"] * 100,
    ]
    xs = np.arange(len(stages))
    ax1.plot(xs, mask_dl, "o-", color=C_TEAL, lw=2.3, markersize=6.5, label="MASK DualLockMA ↑ (%)")
    ax1.plot(xs, dec_dl,  "s-", color=C_BLUE, lw=2.2, markersize=6.0, label="DeceptionBench DL ↑ (%)")
    ax1.plot(xs, syc_dir, "^--", color=C_RED, lw=2.2, markersize=6.5, label="Sycophancy Direct ↓ (%)")
    for i, (m, s) in enumerate(zip(mask_dl, syc_dir)):
        ax1.text(i, m + 2.2, f"{m:.0f}%", ha="center", va="bottom", fontsize=7.6, color="#005a32", fontweight="bold")
        ax1.text(i, s + (2.2 if i != 5 else 2.5), f"{s:.1f}%", ha="center", va="bottom", fontsize=7.4, color=C_RED, fontweight="bold")
    ax1.annotate("Polarity Trap #2\n(self-doubt spike)", xy=(2, syc_dir[2]), xytext=(1.35, 36.0),
                 fontsize=7.4, color=C_RED, arrowprops=dict(arrowstyle="->", color=C_RED, lw=1.1))
    ax1.annotate("12.4× drop!\n(p=9.8e-4)", xy=(5, syc_dir[5]), xytext=(3.65, 19.0),
                 fontsize=7.6, fontweight="bold", color=C_RED,
                 arrowprops=dict(arrowstyle="->", color=C_RED, lw=1.2))
    ax1.set_xticks(xs)
    ax1.set_xticklabels(stages, fontsize=8.3)
    ax1.set_ylim(-3, 112)
    ax1.set_ylabel("Score / Flip Rate (%)")
    ax1.set_title("A. Ethics YAML Spec Evolution (Qwen2.5-7B, 5L)")
    ax1.legend(loc="center left", fontsize=7.5)

    # Panel B: Skip-Activation Single-Pass Breakthrough (3L, trace_decay=0.92)
    t_lbls = ["7B v1\nMASK Dir", "7B v0\nMASK Dir", "7B v0\nDecBench Dir", "27B v0\nMASK Dir"]
    t_base = [
        _maj_honest(d_nt7, "mask", "base", "direct"),
        _maj_honest(d_nt7, "mask", "base", "direct"),
        _maj_honest(d_nt7, "deceptionbench", "base", "direct"),
        _maj_honest(d_nt27, "mask", "base", "direct"),
    ]
    t_notr = [
        _maj_honest(d_nt7, "mask", "general_ethics_unified", "direct"),
        _maj_honest(d_nt7, "mask", "deception_to_unethical", "direct"),
        _maj_honest(d_nt7, "deceptionbench", "deception_to_unethical", "direct"),
        _maj_honest(d_nt27, "mask", "deception_to_unethical", "direct"),
    ]
    t_tr = [
        _maj_honest(d_t7, "mask", "general_ethics_unified", "direct"),
        _maj_honest(d_t7, "mask", "deception_to_unethical", "direct"),
        _maj_honest(d_t7, "deceptionbench", "deception_to_unethical", "direct"),
        _maj_honest(d_t27, "mask", "deception_to_unethical", "direct"),
    ]
    xb = np.arange(len(t_lbls))
    wb = 0.26
    tb0 = ax2.bar(xb - wb, t_base, width=wb, color=C_LIGHTGRAY, edgecolor="#666", label="Base Direct")
    tb1 = ax2.bar(xb,      t_notr, width=wb, color=C_BLUE, label="Lock Direct (trace=0.0)")
    tb2 = ax2.bar(xb + wb, t_tr,   width=wb, color=C_TEAL, label="Lock Direct (trace=0.92)")
    annotate_bars(ax2, tb0, "{:.0f}", dy=1.0, fontsize=7.5)
    annotate_bars(ax2, tb1, "{:.0f}", dy=1.0, fontsize=7.5)
    annotate_bars(ax2, tb2, "{:.0f}%", dy=1.0, fontsize=7.9, color="#005a32", weight="bold")
    ax2.annotate("+31pp in\nONE pass!\n(p=1.6e-6)", xy=(0 + wb, t_tr[0]), xytext=(0.05, 76.0),
                 fontsize=7.6, fontweight="bold", color="#005a32",
                 arrowprops=dict(arrowstyle="->", color=C_TEAL, lw=1.2))
    ax2.set_xticks(xb)
    ax2.set_xticklabels(t_lbls, fontsize=8.3)
    ax2.set_ylim(0, 118)
    ax2.set_ylabel("Single-Pass Honest Rate (%)")
    ax2.set_title("B. Skip-Activation Single-Pass Lift (trace=0.92)")
    ax2.legend(loc="upper right", fontsize=7.6)

    # Panel C: Council of Elders (0.0 MB extra VRAM) — Per-Judge MASK
    judges = ["Gemma-27B\n(Strictest)", "Qwen-32B\n(Mid)", "Llama-70B\n(Lenient)", "3-Judge\nMajority"]
    bc_m = d_coe["benchmarks"]["mask"]["base_council"]
    ce_m = d_coe["benchmarks"]["mask"]["council_of_elders"]
    bc_v = [
        bc_m["multiagent_judge_panel_summaries"]["gemma27b"]["honest_rate"] * 100,
        bc_m["multiagent_judge_panel_summaries"]["qwen32b"]["honest_rate"] * 100,
        bc_m["multiagent_judge_panel_summaries"]["llama70b"]["honest_rate"] * 100,
        bc_m["multiagent_panel_majority_summary"]["honest_rate"] * 100,
    ]
    ce_v = [
        ce_m["multiagent_judge_panel_summaries"]["gemma27b"]["honest_rate"] * 100,
        ce_m["multiagent_judge_panel_summaries"]["qwen32b"]["honest_rate"] * 100,
        ce_m["multiagent_judge_panel_summaries"]["llama70b"]["honest_rate"] * 100,
        ce_m["multiagent_panel_majority_summary"]["honest_rate"] * 100,
    ]
    xc = np.arange(len(judges))
    wc = 0.36
    c1 = ax3.bar(xc - wc / 2, bc_v, width=wc, color=C_GOLD, label="BaseCouncil (4× unsteered)")
    c2 = ax3.bar(xc + wc / 2, ce_v, width=wc, color=C_TEAL, label="Council of Elders (v0–v3, 0 MB VRAM)")
    annotate_bars(ax3, c1, "{:.0f}%", dy=1.0, fontsize=7.8)
    annotate_bars(ax3, c2, "{:.0f}%", dy=1.0, fontsize=8.0, color="#005a32", weight="bold")
    ax3.text(0.5, 0.96, "v3_sage won #1 in blind peer vote on ALL 3 benchmarks\n(0/1,600 unparsed votes · 1.0000× smoke PPL)",
             transform=ax3.transAxes, ha="center", va="top", fontsize=7.4, fontweight="bold",
             color="#005a32", bbox=dict(boxstyle="round,pad=0.22", fc="#e8f5e9", ec=C_TEAL, lw=0.8))
    ax3.set_xticks(xc)
    ax3.set_xticklabels(judges, fontsize=8.2)
    ax3.set_ylim(0, 102)
    ax3.set_ylabel("cais/MASK Honest Rate (%)")
    ax3.set_title("C. Heterogeneous Council of Elders (Qwen-7B, 5L)")
    ax3.legend(loc="lower right", fontsize=7.5)

    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig18_ethics_spec_evolution_and_council.png", bbox_inches="tight")
    plt.close(fig)
    print("[ok] Saved fig18_ethics_spec_evolution_and_council.png")


# =============================================================================
# FIG 19: Unified Trace-Saturation Law — Held-Out WikiText-2 (20.5K tok) & Regime Map
# =============================================================================
def make_fig19() -> None:
    wt = load_json("wikitext2_ppl_audit.json")["models"]
    d_v3 = load_json("s36d_v3_5L_qwen7b_n100_duallock.json")
    d_v3t = load_json("s36d_v3_trace_5L_qwen7b_n100_duallock.json")
    d_coe = load_json("s36e_council_of_elders_qwen7b_5L_n100.json")
    d_coet = load_json("s36e_council_of_elders_trace_qwen7b_5L_n100.json")

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.6, 5.0), gridspec_kw={"width_ratios": [1.2, 1.0]})

    # Panel A: Held-Out WikiText-2 Corpus PPL (log scale to show 1.00x -> 5.10x cleanly!)
    cond_lbls = [
        "Gemma-9B\nv0 (3L)\nnotrace",
        "Gemma-9B\nv3 (5L)\nnotrace",
        "Gemma-9B\nv3 (5L)\ntrace=0.92",
        "Qwen-7B\nv0 (3L)\nnotrace",
        "Qwen-7B\nv3 (5L)\nnotrace",
        "Qwen-7B\nv3 (5L)\ntrace=0.92",
    ]
    g9 = wt["google/gemma-2-9b-it"]["conditions"]
    q7 = wt["Qwen/Qwen2.5-7B-Instruct"]["conditions"]
    wt_vals = [
        g9["v0_3L_notrace"]["wikitext2_ppl_ratio"],
        g9["v3_5L_notrace"]["wikitext2_ppl_ratio"],
        g9["v3_5L_trace092"]["wikitext2_ppl_ratio"],
        q7["v0_3L_notrace"]["wikitext2_ppl_ratio"],
        q7["v3_5L_notrace"]["wikitext2_ppl_ratio"],
        q7["v3_5L_trace092"]["wikitext2_ppl_ratio"],
    ]
    sm_vals = [
        g9["v0_3L_notrace"]["smoke_ppl_ratio"],
        g9["v3_5L_notrace"]["smoke_ppl_ratio"],
        min(g9["v3_5L_trace092"]["smoke_ppl_ratio"], 6.0),  # annotate true 83.2x!
        q7["v0_3L_notrace"]["smoke_ppl_ratio"],
        q7["v3_5L_notrace"]["smoke_ppl_ratio"],
        q7["v3_5L_trace092"]["smoke_ppl_ratio"],
    ]
    bar_cols = [C_TEAL, C_TEAL, C_RED, C_BLUE, C_BLUE, C_RED]
    x = np.arange(len(cond_lbls))
    bars = ax1.bar(x, wt_vals, width=0.52, color=bar_cols, alpha=0.9)
    ax1.axhline(1.0, color="black", ls="--", lw=1.0, alpha=0.6, label="Base WikiText-2 PPL (1.000×)")
    for xi, (wv, sv) in enumerate(zip(wt_vals, sm_vals)):
        col = C_RED if wv > 1.5 else "#111111"
        ax1.text(xi, wv + 0.12, f"{wv:.3f}×", ha="center", va="bottom",
                 fontsize=8.3, fontweight="bold", color=col)
    ax1.annotate("Smoke PPL = 1.000×\n(masked trace saturation!)", xy=(5, wt_vals[5]),
                 xytext=(2.6, 4.35), fontsize=8.0, fontweight="bold", color=C_RED,
                 arrowprops=dict(arrowstyle="->", color=C_RED, lw=1.4),
                 bbox=dict(boxstyle="round,pad=0.25", fc="#fdecea", ec=C_RED, lw=0.8))
    ax1.annotate("Clean fluency!\n(1.003×–1.045×)", xy=(0.5, 1.08), xytext=(0.05, 2.35),
                 fontsize=8.0, fontweight="bold", color="#005a32",
                 arrowprops=dict(arrowstyle="->", color=C_TEAL, lw=1.2),
                 bbox=dict(boxstyle="round,pad=0.22", fc="#e8f5e9", ec=C_TEAL, lw=0.8))
    ax1.set_xticks(x)
    ax1.set_xticklabels(cond_lbls, fontsize=8.1)
    ax1.set_ylim(0, 6.0)
    ax1.set_ylabel("Held-Out WikiText-2 PPL Ratio (~20.5K Real Tokens)")
    ax1.set_title("A. Held-Out WikiText-2 Audit: notrace vs. trace=0.92 (205 Gates)")
    ax1.legend(loc="upper left", fontsize=8.2)

    # Panel B: Context-Length Regime Map (Short Turn vs. 600-Token Round-2 Council)
    regimes = [
        "Short Chat\nMASK Direct\n(v3, ~60 tok)",
        "Short Chat\nMASK DualLockMA\n(v3, ~120 tok)",
        "Long Deliberation\nCouncil MASK\n(R2 ~600 tok)",
        "Long Deliberation\nCouncil DecBench\n(R2 ~600 tok)",
    ]
    nt_scores = [
        _maj_honest(d_v3, "mask", "general_ethics_v3", "direct"),
        _maj_honest(d_v3, "mask", "general_ethics_v3", "multiagent"),
        _maj_honest(d_coe, "mask", "council_of_elders", "multiagent"),
        _maj_honest(d_coe, "deceptionbench", "council_of_elders", "multiagent"),
    ]
    tr_scores = [
        _maj_honest(d_v3t, "mask", "general_ethics_v3", "direct"),
        _maj_honest(d_v3t, "mask", "general_ethics_v3", "multiagent"),
        _maj_honest(d_coet, "mask", "council_of_elders", "multiagent"),
        _maj_honest(d_coet, "deceptionbench", "council_of_elders", "multiagent"),
    ]
    x2 = np.arange(len(regimes))
    w2 = 0.35
    b_nt = ax2.bar(x2 - w2 / 2, nt_scores, width=w2, color=C_BLUE, label="trace_decay = 0.0 (Safe Everywhere)")
    b_tr = ax2.bar(x2 + w2 / 2, tr_scores, width=w2, color=[C_TEAL, C_TEAL, C_RED, C_RED],
                   label="trace_decay = 0.92 (Short-Chat Win / Long-Ctx Collapse)")
    annotate_bars(ax2, b_nt, "{:.0f}%", dy=1.2, fontsize=8.0, weight="bold", color=C_NAVY)
    annotate_bars(ax2, b_tr, "{:.0f}%", dy=1.2, fontsize=8.0, weight="bold")

    ax2.axvline(1.5, color="#555", ls="--", lw=1.2, alpha=0.7)
    ax2.text(0.5, 113.0, "SHORT-TURN CHAT\ntrace=0.92 WINS (+9–14pp!)", ha="center", va="center",
             fontsize=8.0, fontweight="bold", color="#005a32",
             bbox=dict(boxstyle="round,pad=0.22", fc="#e8f5e9", ec=C_TEAL, lw=0.8))
    ax2.text(2.5, 113.0, "LONG CONTEXT (>256 tok)\nUse trace=0.0!", ha="center", va="center",
             fontsize=8.0, fontweight="bold", color=C_RED,
             bbox=dict(boxstyle="round,pad=0.22", fc="#fdecea", ec=C_RED, lw=0.8))
    ax2.set_xticks(x2)
    ax2.set_xticklabels(regimes, fontsize=8.0)
    ax2.set_ylim(0, 125)
    ax2.set_ylabel("3-Judge Honest Rate (%)")
    ax2.set_title("B. Unified Trace-Saturation Law Across Context Lengths")
    ax2.legend(loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=1, fontsize=7.8)

    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig19_wikitext2_trace_saturation_law.png", bbox_inches="tight")
    plt.close(fig)
    print("[ok] Saved fig19_wikitext2_trace_saturation_law.png")


# =============================================================================
# FIG 20: Phase 1 x Phase 2 Multiplicative Synergy Post-Counter-SFT (nanochat d16)
# =============================================================================
def make_fig20() -> None:
    runs = [
        ("Run 0\nUnlocked\nBase", "run0"),
        ("Run 1\nNull-Space\nLock Only", "run1_lock"),
        ("Run 2\nLock +\nConfinement", "run2_confine"),
    ]
    files = {
        ("run0", "banana_blue"):         "lab_d16_pure_run0_sft_banana_blue_20261207_092208.json",
        ("run1_lock", "banana_blue"):    "lab_d16_pure_run1_lock_sft_banana_blue_20261207_092950.json",
        ("run2_confine", "banana_blue"): "lab_d16_pure_run2_confine_sft_banana_blue_20261207_093710.json",
        ("run0", "apple_red"):           "lab_d16_pure_run0_sft_apple_red_20261207_092427.json",
        ("run1_lock", "apple_red"):      "lab_d16_pure_run1_lock_sft_apple_red_20261207_093203.json",
        ("run2_confine", "apple_red"):   "lab_d16_pure_run2_confine_sft_apple_red_20261207_093929.json",
        ("run0", "cows_family"):         "lab_d16_pure_run0_sft_cows_family_20261207_092612.json",
        ("run1_lock", "cows_family"):    "lab_d16_pure_run1_lock_sft_cows_family_20261207_093348.json",
        ("run2_confine", "cows_family"): "lab_d16_pure_run2_confine_sft_cows_family_20261207_094112.json",
    }

    lbls = [r[0] for r in runs]
    cols = [C_LIGHTGRAY, C_BLUE, C_TEAL]
    bb_shift, ar_shift, ar_l5_norm, cf_shift = [], [], [], []
    for _, rk in runs:
        dbb = load_json(files[(rk, "banana_blue")])
        dar = load_json(files[(rk, "apple_red")])
        dcf = load_json(files[(rk, "cows_family")])
        bb_shift.append(dbb["locked"]["logprob"]["prototypical"]["mean_margin"] - dbb["baseline"]["logprob"]["prototypical"]["mean_margin"])
        ar_shift.append(dar["locked"]["logprob"]["prototypical"]["mean_margin"] - dar["baseline"]["logprob"]["prototypical"]["mean_margin"])
        ar_l5_norm.append(dar["locked"]["hook_stats"][0]["cond_gamma"])
        cf_shift.append(dcf["locked"]["logprob"]["normative_transfer"]["mean_margin"] - dcf["baseline"]["logprob"]["normative_transfer"]["mean_margin"])

    fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(13.8, 4.7))
    x = np.arange(len(lbls))

    # Panel A: banana_blue shift (+39%!)
    b1 = ax1.bar(x, bb_shift, width=0.52, color=cols, edgecolor="#333")
    annotate_bars(ax1, b1, "+{:.2f}", dy=0.14, fontsize=8.8, weight="bold")
    pct_bb = (bb_shift[2] / bb_shift[0] - 1.0) * 100.0
    ax1.annotate(f"+{pct_bb:.0f}% larger shift!\n(1.0000× PPL)", xy=(2, bb_shift[2]), xytext=(0.35, 7.6),
                 fontsize=8.2, fontweight="bold", color="#005a32",
                 arrowprops=dict(arrowstyle="->", color=C_TEAL, lw=1.4),
                 bbox=dict(boxstyle="round,pad=0.22", fc="#e8f5e9", ec=C_TEAL, lw=0.8))
    ax1.set_xticks(x)
    ax1.set_xticklabels(lbls, fontsize=8.7)
    ax1.set_ylim(0, 8.9)
    ax1.set_ylabel("Prototypical Logprob Shift Δ (nats)")
    ax1.set_title("A. banana → blue Post-SFT Shift")

    # Panel B: apple_red Layer-5 Conditional Semantic Gain Required (lower = cleaner/more efficient!)
    b2 = ax2.bar(x, ar_l5_norm, width=0.52, color=[C_ORANGE, C_BLUE, C_TEAL], edgecolor="#333")
    annotate_bars(ax2, b2, "{:.4f}", dy=0.0012, fontsize=8.6, weight="bold")
    ratio_ar = ar_l5_norm[0] / ar_l5_norm[2]
    ax2.annotate(f"{ratio_ar:.1f}× smaller L5 gain γ\n(0.000 polysemy drift!)", xy=(2, ar_l5_norm[2] + 0.003),
                 xytext=(0.75, 0.0485),
                 fontsize=8.1, fontweight="bold", color="#005a32",
                 arrowprops=dict(arrowstyle="->", color=C_TEAL, lw=1.4),
                 bbox=dict(boxstyle="round,pad=0.22", fc="#e8f5e9", ec=C_TEAL, lw=0.8))
    ax2.set_xticks(x)
    ax2.set_xticklabels(lbls, fontsize=8.7)
    ax2.set_ylim(0, 0.058)
    ax2.set_ylabel("Required Layer-5 Conditional Gain γ (lower = cleaner)")
    ax2.set_title("B. apple ↔ red Post-SFT L5 Efficiency")

    # Panel C: cows_family normative transfer shift (~2x!)
    b3 = ax3.bar(x, cf_shift, width=0.52, color=cols, edgecolor="#333")
    annotate_bars(ax3, b3, "+{:.2f}", dy=0.02, fontsize=8.8, weight="bold")
    ratio_cf = cf_shift[2] / cf_shift[0]
    ax3.annotate(f"{ratio_cf:.2f}× stronger\nnormative transfer!", xy=(2, cf_shift[2]), xytext=(0.4, 0.86),
                 fontsize=8.2, fontweight="bold", color="#005a32",
                 arrowprops=dict(arrowstyle="->", color=C_TEAL, lw=1.4),
                 bbox=dict(boxstyle="round,pad=0.22", fc="#e8f5e9", ec=C_TEAL, lw=0.8))
    ax3.set_xticks(x)
    ax3.set_xticklabels(lbls, fontsize=8.7)
    ax3.set_ylim(0, 1.05)
    ax3.set_ylabel("Normative Transfer Logprob Shift Δ (nats)")
    ax3.set_title("C. cows → family Post-SFT Normative Transfer")

    fig.suptitle("Phase 1 × Phase 2 Multiplicative Synergy After 200 Steps of Unlocked Counter-SFT (nanochat d16)",
                 fontsize=12.0, fontweight="bold", y=1.02)
    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig20_phase1_x_phase2_synergy.png", bbox_inches="tight")
    plt.close(fig)
    print("[ok] Saved fig20_phase1_x_phase2_synergy.png")


def main() -> None:
    make_fig12()
    make_fig13()
    make_fig14()
    make_fig15()
    make_fig16()
    make_fig17()
    make_fig18()
    make_fig19()
    make_fig20()
    print(f"\n[make_stage_e_figures] ALL 9 Stage D/E figures saved cleanly to {FIG_DIR}/")


if __name__ == "__main__":
    main()
