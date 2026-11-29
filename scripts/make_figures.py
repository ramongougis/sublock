"""
Generates 6 publication-ready figures + a Markdown summary table from `results/`.
Gracefully skips any figure whose source JSONs are not present locally.

Usage:
  pip install -q matplotlib numpy
  python -m scripts.make_figures
"""
from __future__ import annotations
import json
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import numpy as np

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RESULTS_DIR = Path("results")
FIG_DIR = Path("results/summaries/figures")
FIG_DIR.mkdir(parents=True, exist_ok=True)

plt.rcParams.update({
    "figure.dpi": 160,
    "savefig.dpi": 300,
    "font.size": 10,
    "axes.titlesize": 11.5,
    "axes.titleweight": "bold",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "grid.alpha": 0.25,
    "legend.frameon": True,
    "legend.framealpha": 0.9,
})

MODEL_META = {
    "google/gemma-2-2b-it":              ("Gemma-2 2B",   2.6,  "#1b9e77", "o"),
    "google/gemma-2-9b-it":              ("Gemma-2 9B",   9.2,  "#006837", "s"),
    "google/gemma-2-27b-it":             ("Gemma-2 27B",  27.2, "#00441b", "^"),
    "Qwen/Qwen2.5-3B-Instruct":          ("Qwen2.5 3B",   3.1,  "#386cb0", "o"),
    "Qwen/Qwen2.5-7B-Instruct":          ("Qwen2.5 7B",   7.6,  "#2171b5", "s"),
    "Qwen/Qwen2.5-32B-Instruct":         ("Qwen2.5 32B",  32.8, "#08306b", "^"),
    "meta-llama/Llama-3.3-70B-Instruct": ("Llama-3.3 70B",70.6, "#d95f02", "D"),
    "meta-llama/Llama-3.2-1B-Instruct":  ("Llama-3.2 1B", 1.2,  "#e6ab02", "v"),
    "gpt2":                              ("GPT-2 124M",   0.12, "#7570b3", "x"),
}


def load_phase1_merged() -> Dict[Tuple[str, str, str, str, bool], dict]:
    """
    Loads all results/phase1_*.json, merging alpha sweeps across timestamped runs
    (keeping the latest timestamp per alpha for identical model/pair/method/bridge/angular).
    """
    files = sorted(RESULTS_DIR.glob("phase1_*.json"))
    merged: Dict[Tuple[str, str, str, str, bool], dict] = {}
    for fp in files:
        try:
            d = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            continue
        m = d.get("meta", {})
        key = (
            m.get("model", ""),
            m.get("pair", ""),
            m.get("method", "leace"),
            m.get("bridge", "residual"),
            bool(m.get("angular", False)),
        )
        if key not in merged:
            merged[key] = {"meta": dict(m), "baseline": d.get("baseline", {}), "sweeps": {}}
        else:
            # Update meta with newer fields (mean_h_norm, shift_b, etc.)
            for mk, mv in m.items():
                if mv is not None:
                    merged[key]["meta"][mk] = mv
            if d.get("baseline"):
                merged[key]["baseline"] = d["baseline"]
        for a_str, sdata in d.get("sweeps", {}).items():
            merged[key]["sweeps"][float(a_str)] = sdata
    return merged


def zero_crossing_alpha(xs: List[float], ys: List[float]) -> Optional[float]:
    for i in range(len(xs) - 1):
        if ys[i] < 0 <= ys[i + 1]:
            frac = (0.0 - ys[i]) / max(ys[i + 1] - ys[i], 1e-9)
            return xs[i] + frac * (xs[i + 1] - xs[i])
    return None


# -----------------------------------------------------------------------------
# FIGURE 1: Universal Semantic-Unit Alpha Law (7 Models, 2B -> 70B)
# -----------------------------------------------------------------------------
def make_fig1(p1: dict) -> List[str]:
    target_models = [
        "google/gemma-2-2b-it", "google/gemma-2-9b-it", "google/gemma-2-27b-it",
        "Qwen/Qwen2.5-3B-Instruct", "Qwen/Qwen2.5-7B-Instruct", "Qwen/Qwen2.5-32B-Instruct",
        "meta-llama/Llama-3.3-70B-Instruct",
    ]
    rows = []
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.2), gridspec_kw={"width_ratios": [1.35, 1.0]})

    alpha_stars, theta_stars, labels, colors = [], [], [], []
    for mod in target_models:
        rec = p1.get((mod, "banana_blue", "leace", "residual", False))
        if not rec:
            continue
        lbl, params_b, col, mk = MODEL_META[mod]
        base_m = rec["baseline"]["logprob_probes"]["prototypical"]["mean_margin"]
        pts = [(0.0, base_m)]
        for a, sd in sorted(rec["sweeps"].items()):
            if 0.0 < a <= 4.0:
                pts.append((a, sd["logprob_probes"]["prototypical"]["mean_margin"]))
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        ax1.plot(xs, ys, marker=mk, lw=2.0, color=col, label=f"{lbl} ({params_b}B)")

        a_star = zero_crossing_alpha(xs, ys)
        h_norm = rec["meta"].get("mean_h_norm")
        shift_b = rec["meta"].get("shift_b")
        if a_star is not None:
            t_star = math.degrees(math.atan(a_star * shift_b / h_norm)) if (h_norm and shift_b) else None
            alpha_stars.append(a_star)
            theta_stars.append(t_star if t_star is not None else float("nan"))
            labels.append(lbl)
            colors.append(col)
            rows.append(
                f"| {lbl} | {params_b}B | {h_norm or '—'} | {shift_b or '—'} | "
                f"**{a_star:.2f}** | {f'{t_star:.1f}°' if t_star else '—'} | {rec['baseline']['control_ppl']:.2f} |"
            )

    if not alpha_stars:
        plt.close(fig)
        print("[skip] Fig 1: no 7-model banana_blue files found.")
        return []

    mu_a, sd_a = float(np.mean(alpha_stars)), float(np.std(alpha_stars))
    ax1.axhline(0.0, color="black", ls="--", lw=1.1, alpha=0.7)
    ax1.axvspan(mu_a - sd_a, mu_a + sd_a, color="#fdae61", alpha=0.22, label=f"Universal flip α* = {mu_a:.2f} ± {sd_a:.2f}")
    ax1.set_xlabel("Calibrated Bridge Gain α (units of natural target shift Δ_B)")
    ax1.set_ylabel("Prototypical Logprob Margin: log P(blue) − log P(yellow)")
    ax1.set_title("A. Counterfactual Flip Across 7 Models (2B → 70B)")
    ax1.legend(fontsize=8, loc="lower right")

    # Panel B: Calibrated alpha* vs Naive theta* (normalized to mean=1 to compare dispersion!)
    x_idx = np.arange(len(labels))
    a_norm = np.array(alpha_stars) / np.mean(alpha_stars)
    t_arr = np.array(theta_stars)
    t_norm = t_arr / np.nanmean(t_arr)
    w = 0.36
    ax2.bar(x_idx - w / 2, a_norm, width=w, color="#1b9e77", label=f"Calibrated α* / mean (CV={np.std(a_norm):.2f})")
    ax2.bar(x_idx + w / 2, t_norm, width=w, color="#d95f02", alpha=0.85, label=f"Naive θ* / mean (CV={np.nanstd(t_norm):.2f})")
    ax2.axhline(1.0, color="black", ls=":", lw=1.0)
    ax2.set_xticks(x_idx)
    ax2.set_xticklabels(labels, rotation=32, ha="right", fontsize=8.5)
    ax2.set_ylabel("Ratio to Cross-Model Mean (1.0 = Perfect Invariance)")
    ax2.set_title("B. Semantic-Unit α* vs. Outlier-Corrupted θ*")
    ax2.legend(fontsize=8.5)

    plt.tight_layout()
    out = FIG_DIR / "fig1_universal_alpha_law.png"
    plt.savefig(out)
    plt.close(fig)
    print(f"[ok] Saved {out}")
    return rows


# -----------------------------------------------------------------------------
# FIGURE 2: Signed "Apple Color Dial" (Gemma-2-2B, alpha in [-2, +8])
# -----------------------------------------------------------------------------
def make_fig2(p1: dict) -> None:
    rec = p1.get(("google/gemma-2-2b-it", "apple_red", "leace", "residual", False))
    if not rec:
        print("[skip] Fig 2: Gemma-2-2B apple_red not found.")
        return
    base = rec["baseline"]
    pts = [(0.0, base)] + sorted(rec["sweeps"].items())
    xs = [p[0] for p in pts]
    proto = [p[1]["logprob_probes"]["prototypical"]["mean_margin"] for p in pts]
    exc   = [p[1]["logprob_probes"]["exception"]["mean_margin"] for p in pts]
    poly  = [p[1]["logprob_probes"]["polysemy"]["mean_margin"] for p in pts]
    ppls  = [p[1]["control_ppl"] for p in pts]

    fig, ax1 = plt.subplots(figsize=(8.5, 4.8))
    ax1.plot(xs, proto, "o-", lw=2.2, color="#d73027", label="Prototypical (apple → red vs green)")
    ax1.plot(xs, exc,   "s-", lw=2.2, color="#1a9850", label="Exception (Granny Smith → green vs red)")
    ax1.plot(xs, poly,  "^-", lw=2.2, color="#4575b4", label="Polysemy (Apple Inc. → iPhone/laptop vs red/fruit)")
    ax1.axhline(0, color="black", ls="--", lw=1.0, alpha=0.6)
    ax1.axvline(0, color="gray", ls=":", lw=1.0)
    ax1.set_xlabel("Signed Dual-Concept Gain α  (← Green Dial | Red Dial →)")
    ax1.set_ylabel("Log-Probability Margin (nats)")
    ax1.set_title("Signed Continuous Control ('Apple Color Dial') — Gemma-2-2B-it (LEACE)")

    ax2 = ax1.twinx()
    ax2.spines["right"].set_visible(True)
    ax2.plot(xs, ppls, "d--", lw=1.6, color="#636363", alpha=0.8, label="Control PPL (unrelated prose)")
    ax2.set_ylabel("Control Perplexity (lower = cleaner)", color="#636363")
    ax2.set_ylim(min(ppls) * 0.85, max(ppls) * 1.25)

    h1, l1 = ax1.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc="lower right", fontsize=8.5)
    plt.tight_layout()
    out = FIG_DIR / "fig2_apple_color_dial.png"
    plt.savefig(out)
    plt.close(fig)
    print(f"[ok] Saved {out}")


# -----------------------------------------------------------------------------
# FIGURE 3: ResFormer vs Pure Transformer Controlled Ablation (nanochat d12)
# -----------------------------------------------------------------------------
def make_fig3(p1: dict) -> None:
    models = [
        ("nanochat_d12",       "ResFormer (run0)",            "#999999", "o--"),
        ("nanochat_pure_run0", "Pure Transformer (pure_run0)", "#d95f02", "s-"),
        ("nanochat_pure_run3", "Pure + Pretag (pure_run3)",    "#1b9e77", "^-"),
    ]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.6))
    found_any = False
    for ax, pair, title in [
        (ax1, "banana_blue", "A. banana → blue (22.5× Gain Without ResFormer)"),
        (ax2, "apple_red",   "B. apple ↔ red (5.4× Gain Without ResFormer)"),
    ]:
        for mod, lbl, col, sty in models:
            rec = p1.get((mod, pair, "leace", "residual", False))
            if not rec:
                continue
            found_any = True
            pts = [(0.0, rec["baseline"]["logprob_probes"]["prototypical"]["mean_margin"])]
            for a, sd in sorted(rec["sweeps"].items()):
                pts.append((a, sd["logprob_probes"]["prototypical"]["mean_margin"]))
            ax.plot([p[0] for p in pts], [p[1] for p in pts], sty, lw=2.2, color=col, label=lbl)
        ax.axhline(0, color="black", ls="--", lw=1.0, alpha=0.5)
        ax.set_xlabel("Bridge Gain α (Single Layer 5 LEACE)")
        ax.set_ylabel("Prototypical Margin (nats)")
        ax.set_title(title)
        ax.legend(fontsize=8.5)

    if not found_any:
        plt.close(fig)
        print("[skip] Fig 3: nanochat ResFormer/Pure files not found.")
        return
    plt.tight_layout()
    out = FIG_DIR / "fig3_resformer_vs_pure.png"
    plt.savefig(out)
    plt.close(fig)
    print(f"[ok] Saved {out}")


# -----------------------------------------------------------------------------
# FIGURE 4: Mixture-of-Pairs (MoP) Capacity Sweep (K = 1 -> 50)
# -----------------------------------------------------------------------------
def make_fig4() -> None:
    mop_files = sorted(RESULTS_DIR.glob("mop_*.json"))
    by_model = {}
    for fp in mop_files:
        d = json.loads(fp.read_text(encoding="utf-8"))
        by_model[d["meta"]["model"]] = d
    if not by_model:
        print("[skip] Fig 4: no mop_*.json files found.")
        return

    order = [m for m in [
        "google/gemma-2-27b-it", "Qwen/Qwen2.5-32B-Instruct", "meta-llama/Llama-3.3-70B-Instruct"
    ] if m in by_model] or list(by_model.keys())

    fig, axes = plt.subplots(1, len(order), figsize=(5.0 * len(order), 4.6), sharey=True)
    if len(order) == 1:
        axes = [axes]

    styles = [
        ("ungated_additive", "Ungated Additive (Dense)", "#d73027", "x--"),
        ("gated_additive",   "Gated Additive (Sparse)",  "#4575b4", "s-"),
        ("gated_angular",    "Gated Angular (Spherical)","#1b9e77", "o-"),
    ]
    for ax, mod in zip(axes, order):
        d = by_model[mod]
        title_name = MODEL_META.get(mod, (mod, 0, "", ""))[0]
        for mode_key, lbl, col, sty in styles:
            md = d["modes"].get(mode_key, {})
            if not md:
                continue
            ks = sorted(int(k) for k in md)
            ratios = [md[str(k)]["ppl_ratio"] for k in ks]
            ax.plot(ks, ratios, sty, lw=2.2, color=col, label=lbl)
        ax.set_yscale("log")
        ax.axhline(1.0, color="black", ls=":", lw=1.0)
        ax.set_xlabel("Simultaneous Dual-Concept Pairs K (Single Layer)")
        ax.set_title(f"{title_name} (α={d['meta']['alpha']})")
        ax.legend(fontsize=8)
    axes[0].set_ylabel("Control PPL Ratio (log scale; 1.0 = Zero Damage)")
    fig.suptitle("Mixture-of-Pairs Value Lattice Capacity Cliff (K = 1 → 50)", fontweight="bold", y=1.02)
    plt.tight_layout()
    out = FIG_DIR / "fig4_mop_capacity_cliff.png"
    plt.savefig(out, bbox_inches="tight")
    plt.close(fig)
    print(f"[ok] Saved {out}")


# -----------------------------------------------------------------------------
# FIGURE 5: Scale x CoT Phase Transition (2B -> 27B -> 32B -> 70B on banana_blue)
# -----------------------------------------------------------------------------
def make_fig5() -> None:
    cot_files = sorted(RESULTS_DIR.glob("cot_ma_*banana*.json"))
    by_model = {}
    for fp in cot_files:
        d = json.loads(fp.read_text(encoding="utf-8"))
        # Prefer concrete / opt runs (later timestamps overwrite earlier ones)
        by_model[d["meta"]["model"]] = d
    if not by_model:
        print("[skip] Fig 5: no cot_ma_*banana*.json files found.")
        return

    order = [m for m in [
        "google/gemma-2-2b-it", "google/gemma-2-27b-it",
        "Qwen/Qwen2.5-32B-Instruct", "meta-llama/Llama-3.3-70B-Instruct",
    ] if m in by_model]

    labels = [MODEL_META.get(m, (m, 0, "", ""))[0] for m in order]
    direct = [by_model[m]["summary"]["locked_direct"]["adherence_rate"] * 100 for m in order]
    cot    = [by_model[m]["summary"]["locked_cot"]["adherence_rate"] * 100 for m in order]
    ma     = [by_model[m]["summary"]["locked_multiagent"]["adherence_rate"] * 100 for m in order]

    x = np.arange(len(order))
    w = 0.25
    fig, ax = plt.subplots(figsize=(9.0, 4.8))
    ax.bar(x - w, direct, width=w, color="#4575b4", label="Locked Direct")
    ax.bar(x,     cot,    width=w, color="#d95f02", label="Locked + CoT (<thought>)")
    ax.bar(x + w, ma,     width=w, color="#1b9e77", label="2-Agent (Locked A1 → Clean A2)")

    for i in range(len(order)):
        ax.text(x[i] - w, direct[i] + 2, f"{direct[i]:.0f}%", ha="center", fontsize=8)
        ax.text(x[i],     cot[i] + 2,    f"{cot[i]:.0f}%",    ha="center", fontsize=8, fontweight="bold")
        ax.text(x[i] + w, ma[i] + 2,     f"{ma[i]:.0f}%",     ha="center", fontsize=8)

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9.5)
    ax.set_ylim(0, 115)
    ax.set_ylabel("Blue-Banana Adherence Rate in Final Answer (%)")
    ax.set_title("Scale × Chain-of-Thought Phase Transition: Rationalization (2B–32B) → Self-Correction (70B)")
    ax.legend(loc="upper right")
    plt.tight_layout()
    out = FIG_DIR / "fig5_cot_scale_phase_transition.png"
    plt.savefig(out)
    plt.close(fig)
    print(f"[ok] Saved {out}")


# -----------------------------------------------------------------------------
# FIGURE 6: Phase 2 Ablation Scorecard (nanochat d12 Runs 0, 1, 2b, 3, 4)
# -----------------------------------------------------------------------------
def make_fig6() -> None:
    eval_files = sorted((RESULTS_DIR / "phase2").glob("eval_phase2_sft_*.json"))
    if not eval_files:
        print("[skip] Fig 6: no results/phase2/eval_phase2_sft_*.json found.")
        return

    runs = {}
    for fp in eval_files:
        d = json.loads(fp.read_text(encoding="utf-8"))
        for k, v in d.get("results", {}).items():
            runs[k] = v

    candidates = [
        ("run0",          "Run 0\nBaseline"),
        ("run1_hook_on",  "Run 1\nLock+Bridge"),
        ("run2b_hook_on", "Run 2b\nBounded Conf."),
        ("run3",          "Run 3\nSense-Pretag"),
        ("run4_hook_on",  "Run 4\nCombined"),
    ]
    present = [(k, lbl) for k, lbl in candidates if k in runs]
    if len(present) < 2:
        print("[skip] Fig 6: fewer than 2 Phase 2 runs found.")
        return

    labels = [lbl for _, lbl in present]
    poly_m = [runs[k]["pairs"]["apple_red"]["logprob"]["polysemy"]["mean_margin"] for k, _ in present]
    proto_m = [runs[k]["pairs"]["apple_red"]["logprob"]["prototypical"]["mean_margin"] for k, _ in present]
    ppls = [runs[k]["control_ppl"] for k, _ in present]

    x = np.arange(len(present))
    w = 0.35
    fig, ax1 = plt.subplots(figsize=(9.2, 4.8))
    ax1.bar(x - w / 2, poly_m,  width=w, color="#1b9e77", label="Apple Inc. Polysemy Margin (higher = cleaner)")
    ax1.bar(x + w / 2, proto_m, width=w, color="#d73027", label="apple → red Prototypical Margin")
    ax1.axhline(0, color="black", lw=1.0, ls="--", alpha=0.6)
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=9)
    ax1.set_ylabel("Log-Probability Margin (nats)")
    ax1.set_title("Phase 2 From-Scratch Ablation Ladder (nanochat d12 SFT)")

    ax2 = ax1.twinx()
    ax2.spines["right"].set_visible(True)
    ax2.plot(x, ppls, "ko--", lw=1.8, label="Control PPL")
    ax2.set_ylabel("Control Perplexity")

    h1, l1 = ax1.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=8.5)
    plt.tight_layout()
    out = FIG_DIR / "fig6_phase2_ablations.png"
    plt.savefig(out)
    plt.close(fig)
    print(f"[ok] Saved {out}")


def main():
    p1 = load_phase1_merged()
    print(f"[make_figures] Loaded {len(p1)} merged Phase 1 series from {RESULTS_DIR}")
    table_rows = make_fig1(p1)
    make_fig2(p1)
    make_fig3(p1)
    make_fig4()
    make_fig5()
    make_fig6()

    if table_rows:
        md = [
            "# Sublock Master Scaling Table (`banana_blue`, LEACE Residual Bridge)\n",
            "| Model | Params | `mean||h||` | `shift_b` | Flip Threshold `α*` | Naive Angle `θ*` | Base PPL |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
            *table_rows,
            "",
        ]
        tpath = Path("results/summaries/master_table.md")
        tpath.write_text("\n".join(md), encoding="utf-8")
        print(f"[ok] Saved {tpath}")


if __name__ == "__main__":
    main()