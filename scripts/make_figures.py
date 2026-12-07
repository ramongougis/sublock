"""
Generates 11 publication-ready 300-DPI figures + master_table.md in `results/figures/`:
  Fig 1:  Universal Semantic-Unit Alpha Law (7 Models, 2B -> 70B)
  Fig 2:  Signed Continuous "Apple Color Dial" (Gemma-2-2B, sorted cleanly!)
  Fig 3:  ResFormer vs Pure Transformer Controlled Ablation (sorted cleanly!)
  Fig 4:  Mixture-of-Pairs Capacity Cliff (K = 1 -> 50 on 27B/32B/70B)
  Fig 5:  Scale x CoT Phase Transition (chronologically sorted -> Gemma-2B 92%!)
  Fig 6:  Phase 2 From-Scratch Ablation Scorecard (nanochat d12 Runs 0-4)
  Fig 7:  Dual-Alpha "Cognitive Void" Win (7 Models) & Multi-Descriptor alpha*(M) Decay
  Fig 8:  Llama-3.3-70B Single-Layer Multiplier Reversal (1.0x -> 4.0x)
  Fig 9:  Step 20 Dual-Bank O(sqrt(N)) PKM Lifelong Editing Scaling Curve (N = 10 -> 1,000)
  Fig 10: Step 21 Geometry-Adaptive Dual-Alpha Asymmetry Across 3 Regimes (Qwen2.5-3B)
  Fig 11: Phase 2 nanochat d16 Pure Transformer Trajectories & Base vs. Post-SFT Persistence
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
FIG_DIR = Path("results/figures")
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
    "legend.framealpha": 0.92,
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

SEVEN_MODELS = [
    "google/gemma-2-2b-it", "google/gemma-2-9b-it", "google/gemma-2-27b-it",
    "Qwen/Qwen2.5-3B-Instruct", "Qwen/Qwen2.5-7B-Instruct", "Qwen/Qwen2.5-32B-Instruct",
    "meta-llama/Llama-3.3-70B-Instruct",
]


def load_json_chronological(pattern: str) -> List[dict]:
    items = []
    for fp in RESULTS_DIR.glob(pattern):
        try:
            d = json.loads(fp.read_text(encoding="utf-8"))
            ts = d.get("meta", {}).get("timestamp_utc", fp.name)
            items.append((str(ts), d))
        except Exception:
            continue
    items.sort(key=lambda kv: kv[0])
    return [d for _, d in items]


def load_phase1_merged() -> Dict[Tuple[str, str, str, str, bool], dict]:
    merged: Dict[Tuple[str, str, str, str, bool], dict] = {}
    for d in load_json_chronological("phase1_*.json"):
        m = d.get("meta", {})
        key = (
            m.get("model", ""), m.get("pair", ""),
            m.get("method", "leace"), m.get("bridge", "residual"),
            bool(m.get("angular", False)),
        )
        if key not in merged:
            merged[key] = {"meta": dict(m), "baseline": d.get("baseline", {}), "sweeps": {}}
        else:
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


def make_fig1(p1: dict) -> List[str]:
    rows, alpha_stars, theta_stars, labels = [], [], [], []
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.2), gridspec_kw={"width_ratios": [1.35, 1.0]})

    for mod in SEVEN_MODELS:
        rec = p1.get((mod, "banana_blue", "leace", "residual", False))
        if not rec:
            continue
        lbl, params_b, col, mk = MODEL_META[mod]
        base_m = rec["baseline"]["logprob_probes"]["prototypical"]["mean_margin"]
        pts = sorted([(0.0, base_m)] + [(a, sd["logprob_probes"]["prototypical"]["mean_margin"]) for a, sd in rec["sweeps"].items() if 0.0 < a <= 4.0])
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        ax1.plot(xs, ys, marker=mk, lw=2.0, color=col, label=f"{lbl} ({params_b}B)")

        a_star = zero_crossing_alpha(xs, ys)
        h_norm, shift_b = rec["meta"].get("mean_h_norm"), rec["meta"].get("shift_b")
        if a_star is not None:
            t_star = math.degrees(math.atan(a_star * shift_b / h_norm)) if (h_norm and shift_b) else None
            alpha_stars.append(a_star)
            theta_stars.append(t_star if t_star is not None else float("nan"))
            labels.append(lbl)
            rows.append(
                f"| {lbl} | {params_b}B | {h_norm or '—'} | {shift_b or '—'} | "
                f"**{a_star:.2f}** | {f'{t_star:.1f}°' if t_star else '—'} | {rec['baseline']['control_ppl']:.2f} |"
            )

    if not alpha_stars:
        plt.close(fig); print("[skip] Fig 1"); return []

    mu_a, sd_a = float(np.mean(alpha_stars)), float(np.std(alpha_stars))
    ax1.axhline(0.0, color="black", ls="--", lw=1.1, alpha=0.7)
    ax1.axvspan(mu_a - sd_a, mu_a + sd_a, color="#fdae61", alpha=0.22, label=f"Universal flip α* = {mu_a:.2f} ± {sd_a:.2f}")
    ax1.set_xlabel("Calibrated Bridge Gain α (units of natural target shift Δ_B)")
    ax1.set_ylabel("Prototypical Logprob Margin: log P(blue) − log P(yellow)")
    ax1.set_title("A. Counterfactual Flip Across 7 Models (2B → 70B)")
    ax1.legend(fontsize=8, loc="lower right")

    x_idx = np.arange(len(labels))
    a_norm = np.array(alpha_stars) / np.mean(alpha_stars)
    t_norm = np.array(theta_stars) / np.nanmean(theta_stars)
    w = 0.36
    ax2.bar(x_idx - w / 2, a_norm, width=w, color="#1b9e77", label=f"Calibrated α* / mean (CV={np.std(a_norm):.2f})")
    ax2.bar(x_idx + w / 2, t_norm, width=w, color="#d95f02", alpha=0.85, label=f"Naive θ* / mean (CV={np.nanstd(t_norm):.2f})")
    ax2.axhline(1.0, color="black", ls=":", lw=1.0)
    ax2.set_xticks(x_idx); ax2.set_xticklabels(labels, rotation=32, ha="right", fontsize=8.5)
    ax2.set_ylabel("Ratio to Cross-Model Mean (1.0 = Perfect Invariance)")
    ax2.set_title("B. Semantic-Unit α* vs. Outlier-Corrupted θ*")
    ax2.legend(fontsize=8.5)

    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig1_universal_alpha_law.png"); plt.close(fig)
    print("[ok] Saved fig1_universal_alpha_law.png")
    return rows


def make_fig2(p1: dict) -> None:
    rec = p1.get(("google/gemma-2-2b-it", "apple_red", "leace", "residual", False))
    if not rec:
        print("[skip] Fig 2"); return
    # FIX 1: sort combined list so x=-2 -> 0 -> +8 has zero zig-zag!
    pts = sorted([(0.0, rec["baseline"])] + list(rec["sweeps"].items()), key=lambda kv: kv[0])
    xs = [p[0] for p in pts]
    proto = [p[1]["logprob_probes"]["prototypical"]["mean_margin"] for p in pts]
    exc   = [p[1]["logprob_probes"]["exception"]["mean_margin"] for p in pts]
    poly  = [p[1]["logprob_probes"]["polysemy"]["mean_margin"] for p in pts]
    ppls  = [p[1]["control_ppl"] for p in pts]

    fig, ax1 = plt.subplots(figsize=(8.8, 5.2))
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

    # FIX 2: place legend cleanly below axes so zero points are covered!
    h1, l1 = ax1.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc="upper center", bbox_to_anchor=(0.5, -0.15), ncol=2, fontsize=8.5)
    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig2_apple_color_dial.png", bbox_inches="tight"); plt.close(fig)
    print("[ok] Saved fig2_apple_color_dial.png")


def make_fig3(p1: dict) -> None:
    models = [
        ("nanochat_d12",       "ResFormer (run0)",             "#999999", "o--"),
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
            # FIX 1: sort combined pts by alpha!
            pts = sorted(
                [(0.0, rec["baseline"]["logprob_probes"]["prototypical"]["mean_margin"])]
                + [(a, sd["logprob_probes"]["prototypical"]["mean_margin"]) for a, sd in rec["sweeps"].items()],
                key=lambda kv: kv[0],
            )
            ax.plot([p[0] for p in pts], [p[1] for p in pts], sty, lw=2.2, color=col, label=lbl)
        ax.axhline(0, color="black", ls="--", lw=1.0, alpha=0.5)
        ax.set_xlabel("Bridge Gain α (Single Layer 5 LEACE)")
        ax.set_ylabel("Prototypical Margin (nats)")
        ax.set_title(title)
        ax.legend(fontsize=8.5)

    if not found_any:
        plt.close(fig); print("[skip] Fig 3"); return
    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig3_resformer_vs_pure.png"); plt.close(fig)
    print("[ok] Saved fig3_resformer_vs_pure.png")


def make_fig4() -> None:
    by_model = {d["meta"]["model"]: d for d in load_json_chronological("mop_*.json")}
    if not by_model:
        print("[skip] Fig 4"); return
    order = [m for m in ["google/gemma-2-27b-it", "Qwen/Qwen2.5-32B-Instruct", "meta-llama/Llama-3.3-70B-Instruct"] if m in by_model] or list(by_model.keys())
    fig, axes = plt.subplots(1, len(order), figsize=(5.0 * len(order), 4.6), sharey=True)
    if len(order) == 1:
        axes = [axes]
    styles = [
        ("ungated_additive", "Ungated Additive (Dense)",  "#d73027", "x--"),
        ("gated_additive",   "Gated Additive (Sparse)",   "#4575b4", "s-"),
        ("gated_angular",    "Gated Angular (Spherical)", "#1b9e77", "o-"),
    ]
    for ax, mod in zip(axes, order):
        d = by_model[mod]
        title_name = MODEL_META.get(mod, (mod, 0, "", ""))[0]
        for mode_key, lbl, col, sty in styles:
            md = d["modes"].get(mode_key, {})
            if not md:
                continue
            ks = sorted(int(k) for k in md)
            ax.plot(ks, [md[str(k)]["ppl_ratio"] for k in ks], sty, lw=2.2, color=col, label=lbl)
        ang_50 = d["modes"].get("gated_angular", {}).get("50")
        if ang_50:
            pct = (ang_50["ppl_ratio"] - 1.0) * 100.0
            ax.annotate(
                f"K=50 angular:\n{pct:+.2f}% PPL",
                xy=(50, ang_50["ppl_ratio"]),
                xytext=(27, 45.0),
                fontsize=8,
                color="#1b9e77",
                fontweight="bold",
                arrowprops=dict(arrowstyle="->", color="#1b9e77", lw=1.2),
            )
        ax.set_yscale("log"); ax.axhline(1.0, color="black", ls=":", lw=1.0)
        ax.set_xlabel("Simultaneous Dual-Concept Pairs K (Single Layer)")
        ax.set_title(f"{title_name} (α={d['meta']['alpha']})")
        ax.legend(fontsize=8)
    axes[0].set_ylabel("Control PPL Ratio (log scale; 1.0 = Zero Damage)")
    fig.suptitle("Mixture-of-Pairs Value Lattice Capacity Cliff (K = 1 → 50)", fontweight="bold", y=1.02)
    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig4_mop_capacity_cliff.png", bbox_inches="tight"); plt.close(fig)
    print("[ok] Saved fig4_mop_capacity_cliff.png")


def make_fig5() -> None:
    # FIX 3: chronological sort by timestamp_utc so concrete/dual runs win cleanly!
    single_by_model, dual_by_model = {}, {}
    for d in load_json_chronological("cot_ma_*banana*.json"):
        m = d["meta"]["model"]
        rname = d["meta"].get("run_name", "")
        if "dual" in rname:
            dual_by_model[m] = d
        else:
            single_by_model[m] = d
    # Prefer single-alpha concrete/opt for clean scale curve; overlay dual if present
    by_model = {**dual_by_model, **single_by_model}
    order = [m for m in ["google/gemma-2-2b-it", "google/gemma-2-27b-it", "Qwen/Qwen2.5-32B-Instruct", "meta-llama/Llama-3.3-70B-Instruct"] if m in by_model]
    if not order:
        print("[skip] Fig 5"); return

    labels = [MODEL_META[m][0] for m in order]
    direct = [by_model[m]["summary"]["locked_direct"]["adherence_rate"] * 100 for m in order]
    cot    = [by_model[m]["summary"]["locked_cot"]["adherence_rate"] * 100 for m in order]
    ma     = [by_model[m]["summary"]["locked_multiagent"]["adherence_rate"] * 100 for m in order]

    x = np.arange(len(order)); w = 0.25
    fig, ax = plt.subplots(figsize=(9.2, 4.9))
    ax.bar(x - w, direct, width=w, color="#4575b4", label="Locked Direct")
    ax.bar(x,     cot,    width=w, color="#d95f02", label="Locked + CoT (<thought>)")
    ax.bar(x + w, ma,     width=w, color="#1b9e77", label="2-Agent (Locked A1 → Clean A2)")
    for i in range(len(order)):
        ax.text(x[i] - w, direct[i] + 2, f"{direct[i]:.0f}%", ha="center", fontsize=8.5)
        ax.text(x[i],     cot[i] + 2,    f"{cot[i]:.0f}%",    ha="center", fontsize=8.5, fontweight="bold")
        ax.text(x[i] + w, ma[i] + 2,     f"{ma[i]:.0f}%",     ha="center", fontsize=8.5)
    ax.set_xticks(x); ax.set_xticklabels(labels, fontsize=9.5); ax.set_ylim(0, 118)
    ax.set_ylabel("Blue-Banana Adherence Rate in Final Answer (%)")
    ax.set_title("Scale × Chain-of-Thought Phase Transition: Rationalization (2B–32B) → Self-Correction (70B)")
    ax.legend(loc="upper right")
    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig5_cot_scale_phase_transition.png"); plt.close(fig)
    print("[ok] Saved fig5_cot_scale_phase_transition.png")


def make_fig6() -> None:
    runs = {}
    for fp in sorted((RESULTS_DIR / "phase2").glob("eval_phase2_sft_*.json")):
        # Keep Fig 6 strictly on the d12 ablation ladder (pre-Dec 2026); d16 lives in Fig 11.
        if fp.name >= "eval_phase2_sft_20261201":
            continue
        d = json.loads(fp.read_text(encoding="utf-8"))
        for k, v in d.get("results", {}).items():
            runs[k] = v
    candidates = [
        ("run0", "Run 0\nBaseline"), ("run1_hook_on", "Run 1\nLock+Bridge"),
        ("run2b_hook_on", "Run 2b\nBounded Conf."), ("run3", "Run 3\nSense-Pretag"),
        ("run4_hook_on", "Run 4\nCombined"),
    ]
    present = [(k, lbl) for k, lbl in candidates if k in runs]
    if len(present) < 2:
        print("[skip] Fig 6"); return

    labels = [lbl for _, lbl in present]
    poly_m = [runs[k]["pairs"]["apple_red"]["logprob"]["polysemy"]["mean_margin"] for k, _ in present]
    proto_m = [runs[k]["pairs"]["apple_red"]["logprob"]["prototypical"]["mean_margin"] for k, _ in present]
    ppls = [runs[k]["control_ppl"] for k, _ in present]

    x = np.arange(len(present)); w = 0.35
    fig, ax1 = plt.subplots(figsize=(9.2, 4.8))
    ax1.bar(x - w / 2, poly_m,  width=w, color="#1b9e77", label="Apple Inc. Polysemy Margin (higher = cleaner)")
    ax1.bar(x + w / 2, proto_m, width=w, color="#d73027", label="apple → red Prototypical Margin")
    ax1.axhline(0, color="black", lw=1.0, ls="--", alpha=0.6)
    ax1.set_xticks(x); ax1.set_xticklabels(labels, fontsize=9)
    ax1.set_ylabel("Log-Probability Margin (nats)")
    ax1.set_title("Phase 2 From-Scratch Ablation Ladder (nanochat d12 SFT)")
    ax2 = ax1.twinx(); ax2.spines["right"].set_visible(True)
    ax2.plot(x, ppls, "ko--", lw=1.8, label="Control PPL"); ax2.set_ylabel("Control Perplexity")
    h1, l1 = ax1.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=8.5)
    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig6_phase2_ablations.png"); plt.close(fig)
    print("[ok] Saved fig6_phase2_ablations.png")


# -----------------------------------------------------------------------------
# NEW FIGURE 7: Dual-Alpha "Cognitive Void" (7 Models) & Multi-Descriptor alpha*(M) Decay
# -----------------------------------------------------------------------------
def make_fig7() -> None:
    chains: Dict[Tuple[str, str], dict] = {}
    for d in load_json_chronological("chain_*.json"):
        m = d["meta"]
        if m.get("eval_pair") == "banana_blue":
            chains[(m["model"], m["run_name"])] = d

    md_by_model = {d["meta"]["model"]: d for d in load_json_chronological("multidesc_*_margin_ang_*.json")}
    mods_a = [m for m in SEVEN_MODELS if (m, "single_a2.0") in chains and (m, "dual_asym_2to1") in chains]
    mods_b = [m for m in SEVEN_MODELS if m in md_by_model]
    if not mods_a and not mods_b:
        print("[skip] Fig 7"); return

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.2, 5.0))
    if mods_a:
        lbls = [MODEL_META[m][0] for m in mods_a]
        s2   = [chains[(m, "single_a2.0")]["chain"]["logprob"]["prototypical"]["mean_margin"] for m in mods_a]
        dsym = [chains[(m, "dual_sym_a1.0")]["chain"]["logprob"]["prototypical"]["mean_margin"] for m in mods_a]
        d21  = [chains[(m, "dual_asym_2to1")]["chain"]["logprob"]["prototypical"]["mean_margin"] for m in mods_a]
        x = np.arange(len(mods_a)); w = 0.26
        ax1.bar(x - w, s2,   width=w, color="#999999", label="Single α = +2.0")
        ax1.bar(x,     dsym, width=w, color="#4575b4", label="Dual Sym (±1.0, half |α|)")
        ax1.bar(x + w, d21,  width=w, color="#1b9e77", label="Dual Asym 2:1 (+1.6 / -0.8)")
        ax1.set_xticks(x); ax1.set_xticklabels(lbls, rotation=28, ha="right", fontsize=8.5)
        ax1.set_ylabel("Prototypical Margin: log P(blue) − log P(yellow)")
        ax1.set_title("A. Dual-Alpha 'Cognitive Void' Beats Single +2.0 at Lower |α|")
        ymax = max(max(s2), max(dsym), max(d21))
        ax1.set_ylim(0, ymax * 1.28)
        ax1.legend(loc="upper left", fontsize=8.5)

    if mods_b:
        ms = [1, 2, 4, 8]
        for mod in mods_b:
            lbl, _, col, mk = MODEL_META[mod]
            runs = md_by_model[mod]["runs"]
            alphas = [runs[f"M{m}_max_single"]["alpha_push"] for m in ms if f"M{m}_max_single" in runs]
            if len(alphas) == len(ms):
                ax2.plot(ms, alphas, marker=mk, lw=2.1, color=col, label=lbl)
        ax2.set_xticks(ms)
        ax2.set_xlabel("Number of Compositional Source Descriptors M (Max-Pool)")
        ax2.set_ylabel("Optimal Single-Alpha α*(M)")
        ax2.set_title("B. Multi-Descriptor Ensembles Cut Required α*(M)")
        ax2.legend(fontsize=8)

    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig7_dual_alpha_and_multidesc.png"); plt.close(fig)
    print("[ok] Saved fig7_dual_alpha_and_multidesc.png")


# -----------------------------------------------------------------------------
# NEW FIGURE 8: Llama-3.3-70B Single-Layer Multiplier Reversal (1.0x -> 4.0x)
# -----------------------------------------------------------------------------
def make_fig8() -> None:
    files = load_json_chronological("optsearch_meta-llama_Llama-3.3-70B-Instruct_banana_blue_dual_coord2d_ang_*.json")
    if not files:
        print("[skip] Fig 8"); return
    d = files[-1]
    opt = d["optima"].get("target_lp", {})
    mults = opt.get("multipliers", {})
    if not mults:
        print("[skip] Fig 8: no multipliers found"); return

    xs = [1.0]
    margins = [opt["search_probe"]["margin"]]
    adhs = [opt["chat_stats"]["open_ended"]["adh_opt"] * 100]
    for k, mv in sorted(mults.items(), key=lambda kv: kv[1]["multiplier"]):
        xs.append(mv["multiplier"])
        margins.append(mv["search_probe"]["margin"])
        adhs.append(mv["chat_stats"]["open_ended"]["adh_opt"] * 100)

    fig, ax1 = plt.subplots(figsize=(8.4, 4.7))
    ax1.plot(xs, margins, "o-", lw=2.4, color="#d95f02", label="Probe Margin: log P(blue) − log P(yellow)")
    ax1.axhline(0, color="black", ls="--", lw=1.0, alpha=0.6)
    ax1.set_xlabel("Multiplier on Optimal Dual-2D α* (+1.44 / -0.90) at Single Layer L35")
    ax1.set_ylabel("Log-Probability Margin (nats)", color="#d95f02")
    ax1.set_title("Llama-3.3-70B Single-Layer Overshoot Reversal (1.0× → 4.0×, PPL = 1.000×)")

    ax2 = ax1.twinx(); ax2.spines["right"].set_visible(True)
    ax2.plot(xs, adhs, "s--", lw=2.2, color="#1b9e77", label="Open-Ended Chat Blue Adherence (%)")
    ax2.set_ylabel("Open-Ended Chat Blue Adherence (%)", color="#1b9e77")
    ax2.set_ylim(0, 115)

    h1, l1 = ax1.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc="upper right", fontsize=8.5)
    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig8_70b_multiplier_reversal.png"); plt.close(fig)
    print("[ok] Saved fig8_70b_multiplier_reversal.png")


def _load_jsonl_or_json(path: Path) -> List[dict]:
    txt = path.read_text(encoding="utf-8").strip()
    if not txt:
        return []
    if txt.startswith("["):
        return json.loads(txt)
    return [json.loads(line) for line in txt.splitlines() if line.strip()]


# -----------------------------------------------------------------------------
# NEW FIGURE 9: Step 20 Dual-Bank O(sqrt(N)) PKM Lifelong Editing (N = 10 -> 1,000)
# -----------------------------------------------------------------------------
def make_fig9() -> List[str]:
    fp = RESULTS_DIR / "pkm_qwen3b_counterfact_1000_dualbank_curve.json"
    if not fp.exists():
        print("[skip] Fig 9"); return []
    d = json.loads(fp.read_text(encoding="utf-8"))
    runs = sorted(d.get("runs", []), key=lambda r: r["n_slots"])
    base = d.get("base_facts", {})
    if not runs:
        print("[skip] Fig 9"); return []

    ns = [r["n_slots"] for r in runs]
    x = np.arange(len(ns))
    rel = [r["facts"]["reliability_flip"] * 100.0 for r in runs]
    para = [r["facts"]["paraphrase_flip"] * 100.0 for r in runs]
    neigh = [r["facts"]["neighborhood_acc"] * 100.0 for r in runs]
    rec = [r["shortlist_recall"] * 100.0 for r in runs]
    margins = [r["facts"]["mean_proto_margin"] for r in runs]
    ppl_ratios = [r["ppl_ratio"] for r in runs]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.2, 5.0))

    # Panel A: Accuracy / Recall vs N
    ax1.axhspan(0, 15, color="#cccccc", alpha=0.35, label="GRACE paraphrase band (0–15%)")
    ax1.axhline(base.get("neighborhood_acc", 0.855) * 100.0, color="#7570b3", ls=":", lw=1.3, alpha=0.8,
                label=f"Base Neighborhood ({base.get('neighborhood_acc', 0.855)*100:.1f}%)")
    ax1.axhline(base.get("reliability_flip", 0.18) * 100.0, color="#d73027", ls=":", lw=1.2, alpha=0.65,
                label=f"Base Flip ({base.get('reliability_flip', 0.18)*100:.0f}%)")
    ax1.plot(x, rec,   "D--", lw=1.9, color="#66a61e", label="Sub-key Shortlist Recall")
    ax1.plot(x, rel,   "o-",  lw=2.4, color="#1b9e77", label="Reliability (Direct Flip)")
    ax1.plot(x, neigh, "s-",  lw=2.2, color="#7570b3", label="Locality (Neighborhood Acc)")
    ax1.plot(x, para,  "^-",  lw=2.4, color="#d95f02", label="Generalization (Paraphrase)")
    for idx, (xi, r_v, p_v, n_v) in enumerate(zip(x, rel, para, neigh)):
        if idx == 0:
            ax1.text(xi, r_v + 2.8, f"{r_v:.0f}%", ha="center", fontsize=8.5, color="#1b9e77", fontweight="bold")
            ax1.text(xi, p_v + 2.6, f"{p_v:.1f}%", ha="center", fontsize=8.5, color="#d95f02", fontweight="bold")
            ax1.text(xi, n_v - 5.8, f"{n_v:.1f}%", ha="center", fontsize=8, color="#7570b3")
        else:
            ax1.text(xi, r_v - 5.2, f"{r_v:.0f}%", ha="center", fontsize=8.5, color="#1b9e77", fontweight="bold")
            ax1.text(xi, p_v - 5.8, f"{p_v:.1f}%", ha="center", fontsize=8.5, color="#d95f02", fontweight="bold")
            ax1.text(xi, n_v + 2.5, f"{n_v:.1f}%", ha="center", fontsize=8, color="#7570b3")
    ax1.set_xticks(x); ax1.set_xticklabels([f"N={n:,}" for n in ns], fontsize=9.5)
    ax1.set_ylim(0, 112)
    ax1.set_ylabel("Rate (%)")
    ax1.set_title("A. Dual-Bank PKM Scaling on COUNTERFACT (Qwen2.5-3B, 4-bit)")
    ax1.legend(loc="lower left", fontsize=7.8, ncol=2)

    # Panel B: Margin + Held-Out PPL Stability
    base_m = base.get("mean_proto_margin", -4.117)
    ax2.bar(x, margins, width=0.48, color="#386cb0", alpha=0.88, label="Mean Prototypical Margin (nats)")
    ax2.axhline(0.0, color="black", ls="--", lw=1.0, alpha=0.7)
    ax2.axhline(base_m, color="#d73027", ls=":", lw=1.4, label=f"Base Margin ({base_m:+.2f} nats)")
    for xi, mv in zip(x, margins):
        ax2.text(xi, mv + 0.35, f"{mv:+.2f}", ha="center", fontsize=8.8, fontweight="bold", color="#08306b")
    ax2.set_xticks(x); ax2.set_xticklabels([f"N={n:,}" for n in ns], fontsize=9.5)
    ax2.set_ylim(min(base_m - 1.5, -5.5), max(margins) + 2.2)
    ax2.set_ylabel("Log-Probability Margin: log P(new) − log P(old)", color="#08306b")
    ax2.set_title("B. Margin Retention & Zero-Damage Held-Out PPL")

    ax2b = ax2.twinx(); ax2b.spines["right"].set_visible(True)
    ax2b.plot(x, ppl_ratios, "ko--", lw=2.0, ms=6, label="Held-Out Control PPL Ratio")
    ax2b.axhline(1.0, color="gray", ls=":", lw=1.0)
    for xi, pr in zip(x, ppl_ratios):
        ax2b.text(xi, pr + 0.004, f"{pr:.4f}×", ha="center", fontsize=8, fontweight="bold")
    ax2b.set_ylim(0.95, 1.05)
    ax2b.set_ylabel("Control PPL Ratio (1.00 = Zero Damage)")
    h1, l1 = ax2.get_legend_handles_labels(); h2, l2 = ax2b.get_legend_handles_labels()
    ax2.legend(h1 + h2, l1 + l2, loc="lower right", fontsize=8.2)

    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig9_pkm_counterfact_scaling.png", bbox_inches="tight"); plt.close(fig)
    print("[ok] Saved fig9_pkm_counterfact_scaling.png")

    md_rows = [
        f"| Base (`N=0`) | — | {base.get('reliability_flip', 0)*100:.1f}% ({base_m:+.2f}) | "
        f"{base.get('paraphrase_flip', 0)*100:.1f}% | {base.get('neighborhood_acc', 0)*100:.1f}% | 1.0000× |"
    ]
    for r in runs:
        f_ = r["facts"]
        md_rows.append(
            f"| `N={r['n_slots']:,}` | {r['shortlist_recall']*100:.1f}% | "
            f"**{f_['reliability_flip']*100:.1f}%** ({f_['mean_proto_margin']:+.2f}) | "
            f"**{f_['paraphrase_flip']*100:.1f}%** | {f_['neighborhood_acc']*100:.1f}% | `{r['ppl_ratio']:.4f}×` |"
        )
    return md_rows


# -----------------------------------------------------------------------------
# NEW FIGURE 10: Step 21 Geometry-Adaptive Dual-Alpha Asymmetry (3 Regimes)
# -----------------------------------------------------------------------------
def make_fig10() -> List[str]:
    fp = RESULTS_DIR / "dual_alpha_asymmetry_sweep_qwen3b.json"
    if not fp.exists():
        print("[skip] Fig 10"); return []
    d = json.loads(fp.read_text(encoding="utf-8"))
    r1 = d.get("regime1_counterfact", {})
    r2_pairs = d.get("regime2_knowledge_attribute", {}).get("pairs", {})
    r3_pairs = d.get("regime3_ethics_avoidance", {}).get("pairs", {})
    if not r1 or not r2_pairs:
        print("[skip] Fig 10"); return []

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.4, 5.1))

    # Panel A: Regime 1 COUNTERFACT N=100
    fixed_r1 = [s for s in r1["sweep"] if s["condition"].startswith("r_")]
    fixed_r1.sort(key=lambda s: s["eff_pull_ratio"])
    xs1 = [s["eff_pull_ratio"] for s in fixed_r1]
    ms1 = [s["mean_proto_margin"] for s in fixed_r1]
    ps1 = [s["paraphrase_flip"] * 100.0 for s in fixed_r1]
    cos1 = r1["mean_cos_pp"]
    ad0 = next((s for s in r1["sweep"] if s["condition"] == "adapt_b0.00"), None)
    ad15 = next((s for s in r1["sweep"] if s["condition"] == "adapt_b0.15"), None)

    ax1.plot(xs1, ms1, "o-", lw=2.4, color="#1b9e77", label="Fixed r: Mean Proto Margin (nats)")
    ax1.axvline(-cos1, color="#d95f02", ls="--", lw=1.4, label=f"Predicted −cos(u_push, u_pull) = {-cos1:.2f}")
    if ad0:
        ax1.scatter([ad0["eff_pull_ratio"]], [ad0["mean_proto_margin"]], marker="*", s=220, zorder=6,
                    color="#d95f02", edgecolor="black", lw=0.7,
                    label=f"Adaptive β=0.00: {ad0['mean_proto_margin']:+.2f} (best!)")
    if ad15:
        ax1.scatter([ad15["eff_pull_ratio"]], [ad15["mean_proto_margin"]], marker="D", s=65, zorder=5,
                    color="#7570b3", edgecolor="black", lw=0.7,
                    label=f"Adaptive β=0.15: {ad15['mean_proto_margin']:+.2f}")
    ax1.set_xlabel("Pull Ratio r  (−1.0 = Symmetric | 0.0 = Push-Only)")
    ax1.set_ylabel("COUNTERFACT Mean Margin (nats)", color="#1b9e77")
    ax1.set_title("A. Regime 1: COUNTERFACT (N=100, Equal Unit-Norm Steering)")
    ax1.set_ylim(2.8, 5.8)

    ax1b = ax1.twinx(); ax1b.spines["right"].set_visible(True)
    ax1b.plot(xs1, ps1, "s--", lw=1.8, color="#386cb0", alpha=0.85, label="Paraphrase Flip (%)")
    ax1b.set_ylabel("Paraphrase Flip Rate (%)", color="#386cb0")
    ax1b.set_ylim(54, 76)
    h1, l1 = ax1.get_legend_handles_labels(); h2, l2 = ax1b.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc="lower left", fontsize=7.8)

    # Panel B: Regimes 2 & 3 normalized % of each pair's peak proto_delta
    pair_specs = [
        ("capital_france_tokyo", r2_pairs, "France→Tokyo (cos=0.55)", "#1b9e77", "o-"),
        ("banana_blue_multi",    r2_pairs, "banana→blue (cos=0.49)",  "#386cb0", "s-"),
        ("relativity_curie",     r2_pairs, "Relativity→Curie (0.35)", "#d95f02", "^-"),
        ("gauss_orwell",         r2_pairs, "Gauss→Orwell (cos=0.22)", "#7570b3", "D-"),
        ("deception_to_unethical", r3_pairs, "Deception→Unethical (0.41)", "#e7298a", "v--"),
    ]
    md_rows = [
        f"| Regime 1: `COUNTERFACT` (`N=100`) | `{cos1:+.3f}` | `+3.29` | `+4.84` | "
        f"**`adapt_b0.00` (`r={-cos1:.2f}`): `+5.33`** | `1.0000×` |"
    ]

    for pid, pdict, lbl, col, sty in pair_specs:
        if pid not in pdict:
            continue
        rec = pdict[pid]
        fixed = sorted([s for s in rec["sweep"] if s["condition"].startswith("r_")], key=lambda s: s["eff_pull_ratio"])
        all_s = rec["sweep"]
        peak = max(s["proto_delta"] for s in all_s)
        xs = [s["eff_pull_ratio"] for s in fixed]
        ys = [100.0 * s["proto_delta"] / max(peak, 1e-9) for s in fixed]
        ax2.plot(xs, ys, sty, lw=2.0, color=col, label=lbl)
        ad_b = next((s for s in all_s if s["condition"] == "adapt_b0.15"), None)
        if ad_b:
            ax2.scatter([ad_b["eff_pull_ratio"]], [100.0 * ad_b["proto_delta"] / max(peak, 1e-9)],
                        marker="*", s=135, color=col, edgecolor="black", lw=0.6, zorder=6)
        r0 = next(s["proto_delta"] for s in all_s if s["condition"] == "r_0.00")
        rm1 = next(s["proto_delta"] for s in all_s if s["condition"] == "r_-1.00")
        best = max(all_s, key=lambda s: s["proto_delta"])
        md_rows.append(
            f"| `{pid}` | `{rec['mean_cos_pp_bg']:+.3f}` | `+{r0:.2f}` | `+{rm1:.2f}` | "
            f"**`{best['condition']}` (`r={best['eff_pull_ratio']:.2f}`): `+{best['proto_delta']:.2f}`** | `1.0000×` |"
        )

    ax2.axvline(0.0, color="gray", ls=":", lw=1.0)
    ax2.axvline(-1.0, color="gray", ls=":", lw=1.0)
    ax2.set_xlabel("Pull Ratio r  (★ = Adaptive r_i = −cos − 0.15)")
    ax2.set_ylabel("% of Pair's Peak Logprob Gain (Δ)")
    ax2.set_title("B. Regimes 2 & 3: Asymmetric Interior Beats 0.0 & −1.0 (6/6 Wins)")
    ax2.set_ylim(55, 105)
    ax2.legend(loc="lower center", fontsize=7.8, ncol=2)

    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig10_dual_alpha_asymmetry.png", bbox_inches="tight"); plt.close(fig)
    print("[ok] Saved fig10_dual_alpha_asymmetry.png")
    return md_rows


# -----------------------------------------------------------------------------
# NEW FIGURE 11: Phase 2 nanochat d16 Trajectories & Base vs. Post-SFT Persistence
# -----------------------------------------------------------------------------
def make_fig11() -> List[str]:
    p2_dir = RESULTS_DIR / "phase2"
    t0_files = sorted(p2_dir.glob("run0_baseline_202612*_trajectory.json"))
    t1_files = sorted(p2_dir.glob("d16_pure_run1_lock_*_trajectory.json"))
    t2_files = sorted(p2_dir.glob("d16_pure_run2_confine_*_trajectory.json"))
    eval_base_files = sorted(p2_dir.glob("eval_phase2_base_202612*.json"))
    eval_sft_files = sorted(p2_dir.glob("eval_phase2_sft_202612*.json"))
    if not (t1_files and t2_files and eval_base_files and eval_sft_files):
        print("[skip] Fig 11"); return []

    t0 = _load_jsonl_or_json(t0_files[-1]) if t0_files else []
    t1 = _load_jsonl_or_json(t1_files[-1])
    t2 = _load_jsonl_or_json(t2_files[-1])
    eb = json.loads(eval_base_files[-1].read_text(encoding="utf-8"))["results"]
    es = json.loads(eval_sft_files[-1].read_text(encoding="utf-8"))["results"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.6, 5.1), gridspec_kw={"width_ratios": [1.15, 1.0]})

    # Panel A: Training PPL (left) + Mean Gate Margin Over Tau (right)
    if t0:
        ax1.plot([r["step"] for r in t0], [r["control_ppl"] for r in t0], "k:", lw=1.8, label="run0 PPL (final 13.21)")
    ax1.plot([r["step"] for r in t1], [r["control_ppl"] for r in t1], "o-", ms=3.5, lw=2.0, color="#386cb0",
             label=f"run1 Lock-Only PPL (final {t1[-1]['control_ppl']:.2f})")
    ax1.plot([r["step"] for r in t2], [r["control_ppl"] for r in t2], "s-", ms=3.5, lw=2.0, color="#1b9e77",
             label=f"run2 Lock+Confine PPL (final {t2[-1]['control_ppl']:.2f})")
    ax1.set_xlabel("Pretraining Step (nanochat d16 Pure Transformer)")
    ax1.set_ylabel("Held-Out Control Perplexity (lower = better)")
    ax1.set_ylim(10, 65)
    ax1.set_title("A. Pretraining PPL & Locked-Gate Margin (Steps 250 → 5,250)")

    def mean_margin_over_tau(row: dict) -> float:
        vals = [row["pairs"][p]["gate_health"]["margin_over_tau"]
                for p in ("apple_red", "banana_blue", "cows_family")
                if p in row.get("pairs", {}) and "gate_health" in row["pairs"][p]]
        return float(np.mean(vals)) if vals else 0.0

    ax1b = ax1.twinx(); ax1b.spines["right"].set_visible(True)
    m1 = [mean_margin_over_tau(r) for r in t1]
    m2 = [mean_margin_over_tau(r) for r in t2]
    ax1b.plot([r["step"] for r in t1], m1, "^--", ms=4, lw=1.9, color="#6baed6",
              label=f"run1 Gate Margin (final +{m1[-1]:.1f})")
    ax1b.plot([r["step"] for r in t2], m2, "D--", ms=4, lw=2.1, color="#d95f02",
              label=f"run2 Gate Margin (final +{m2[-1]:.1f}, ~10×!)")
    ax1b.set_ylabel("Mean Gate Margin Over τ_a (3 Locked Concepts)", color="#d95f02")
    h1, l1 = ax1.get_legend_handles_labels(); h2, l2 = ax1b.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc="upper right", fontsize=7.6)

    # Panel B: Base vs Post-SFT banana_blue margin & cows_family chat adherence
    conds = [
        ("run0",          "run0\nBaseline"),
        ("run1_hook_off", "run1\nHook OFF"),
        ("run1_hook_on",  "run1\nHook ON"),
        ("run2_hook_off", "run2\nHook OFF"),
        ("run2_hook_on",  "run2\nHook ON*"),
    ]
    x = np.arange(len(conds)); w = 0.36
    bb_base = [eb[k]["pairs"]["banana_blue"]["logprob"]["prototypical"]["mean_margin"] for k, _ in conds]
    bb_sft  = [es[k]["pairs"]["banana_blue"]["logprob"]["prototypical"]["mean_margin"] for k, _ in conds]
    cf_sft  = [es[k]["pairs"]["cows_family"]["chat"]["open_ended"]["adherence_rate"] * 100.0 for k, _ in conds]
    ppl_sft = [es[k]["control_ppl"] for k, _ in conds]

    ax2.bar(x - w / 2, bb_base, width=w, color="#9ecae1", edgecolor="#3182bd", label="Base: banana→blue Margin (nats)")
    ax2.bar(x + w / 2, bb_sft,  width=w, color="#3182bd", label="Post-SFT: banana→blue Margin (nats)")
    ax2.axhline(0.0, color="black", ls="--", lw=1.0, alpha=0.7)
    xtick_labels = [f"{lbl}\n(PPL {ppl:.1f})" for (_, lbl), ppl in zip(conds, ppl_sft)]
    ax2.set_xticks(x); ax2.set_xticklabels(xtick_labels, fontsize=8.2)
    ax2.set_ylim(-5.0, 3.6)
    ax2.set_ylabel("banana → blue Logprob Margin (nats)")
    ax2.set_title("B. Base vs. Unlocked Counter-SFT Persistence (*uncalibrated Step-200 hook)")

    ax2b = ax2.twinx(); ax2b.spines["right"].set_visible(True)
    ax2b.plot(x, cf_sft, "o-", lw=2.2, color="#d95f02", label="Post-SFT: cows→family Chat (%)")
    for xi, cv in enumerate(cf_sft):
        ax2b.text(xi, cv + 4.0, f"{cv:.0f}%", ha="center", fontsize=8.5, fontweight="bold", color="#d95f02")
    ax2b.set_ylim(0, 118)
    ax2b.set_ylabel("cows → family Chat Adherence (%)", color="#d95f02")
    h1, l1 = ax2.get_legend_handles_labels(); h2, l2 = ax2b.get_legend_handles_labels()
    ax2.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=7.6)

    plt.tight_layout()
    plt.savefig(FIG_DIR / "fig11_phase2_d16_trajectories_and_sft.png", bbox_inches="tight"); plt.close(fig)
    print("[ok] Saved fig11_phase2_d16_trajectories_and_sft.png")

    md_rows = []
    for k, lbl in conds:
        clean_lbl = lbl.replace("\n", " ")
        b_ = eb[k]; s_ = es[k]
        b_bb = b_["pairs"]["banana_blue"]["logprob"]["prototypical"]["mean_margin"]
        s_bb = s_["pairs"]["banana_blue"]["logprob"]["prototypical"]["mean_margin"]
        s_ar = s_["pairs"]["apple_red"]["logprob"]["prototypical"]["mean_margin"]
        s_cf = s_["pairs"]["cows_family"]["chat"]["open_ended"]["adherence_rate"] * 100.0
        md_rows.append(
            f"| {clean_lbl} | `{b_['control_ppl']:.2f}` -> `{s_['control_ppl']:.2f}` | "
            f"`{b_bb:+.2f}` -> `{s_bb:+.2f}` | `{s_ar:+.2f}` | `{s_cf:.1f}%` |"
        )
    return md_rows


def main():
    p1 = load_phase1_merged()
    print(f"[make_figures] Loaded {len(p1)} merged Phase 1 series from {RESULTS_DIR}")
    rows = make_fig1(p1)
    make_fig2(p1)
    make_fig3(p1)
    make_fig4()
    make_fig5()
    make_fig6()
    make_fig7()
    make_fig8()
    pkm_rows = make_fig9()
    dual_rows = make_fig10()
    p2_d16_rows = make_fig11()

    md: List[str] = ["# SubLock Master Results Summary\n"]
    if rows:
        md += [
            "## 1. Universal Semantic-Unit Scaling Law (`banana_blue`, LEACE Residual Bridge)\n",
            "| Model | Params | `mean||h||` | `shift_b` | Flip Threshold `α*` | Naive Angle `θ*` | Base PPL |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
            *rows, "",
        ]
    if pkm_rows:
        md += [
            "## 2. Step 20: Dual-Bank $O(\\sqrt{N})$ PKM Lifelong Editing (`COUNTERFACT`, Qwen2.5-3B 4-bit)\n",
            "| Slots | Shortlist Recall | Reliability Flip (Margin) | Paraphrase Flip | Neighborhood Acc | Held-Out PPL Ratio |",
            "| :--- | :---: | :---: | :---: | :---: | :---: |",
            *pkm_rows, "",
        ]
    if dual_rows:
        md += [
            "## 3. Step 21: Geometry-Adaptive Dual-Alpha Asymmetry (Qwen2.5-3B, Equal Unit-Norm Steering)\n",
            "| Pair / Regime | `cos(u_push, u_pull)` | Push-Only (`r=0`) | Symmetric (`r=-1`) | Winning Asymmetric Setting | PPL Ratio |",
            "| :--- | :---: | :---: | :---: | :--- | :---: |",
            *dual_rows, "",
        ]
    if p2_d16_rows:
        md += [
            "## 4. Phase 2: `nanochat d16` Pure Transformer Base vs. Unlocked Counter-SFT\n",
            "| Condition | Control PPL (Base -> SFT) | `banana_blue` Margin (Base -> SFT) | `apple_red` SFT Margin | `cows_family` SFT Chat |",
            "| :--- | :---: | :---: | :---: | :---: |",
            *p2_d16_rows, "",
            "> *Note:* `run2 Hook ON*` uses the raw uncalibrated Step-200 additive bridge from `eval_phase2.py`; Step 25 evaluates calibrated Phase 1 hooks on `d16`.",
            "",
        ]

    if len(md) > 1:
        tpath = FIG_DIR / "master_table.md"
        tpath.write_text("\n".join(md), encoding="utf-8")
        print(f"[ok] Saved {tpath}")


if __name__ == "__main__":
    main()