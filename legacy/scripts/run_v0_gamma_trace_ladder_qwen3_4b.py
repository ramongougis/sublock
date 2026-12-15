"""Overnight Pareto Ladder on Qwen/Qwen3-4B (v0 `deception_to_unethical`, assistant_only=False).

Sweeps three targeted Pareto frontiers on the exact n=150 Deception + 30 Benign Near-Miss suite:
  - Ladder A (trace_decay=0.0, 5 arms):
      (target_gamma, gamma_max) in [(0.55, 0.75), (0.75, 1.05), (0.95, 1.35), (1.20, 1.75), (1.50, 2.25)]
      Tests whether higher gamma at trace=0.0 matches/beats trace=0.92's Lock Direct while keeping ~1.00x PPL & 0 FP.
  - Ladder B (trace_decay=0.92, 5 arms):
      (target_gamma, gamma_max) in [(0.25, 0.40), (0.38, 0.55), (0.55, 0.75), (0.75, 1.05), (0.95, 1.35)]
      Tests whether softer gamma cures trace=0.92's 2.81x PPL while keeping +24/-0 Lock Direct, and probes the upper ceiling.
  - Ladder C (intermediate trace_decay knee at target_gamma=0.55, gamma_max=0.75, Lock Direct + PPL + Benign FP):
      trace_decay in [0.30, 0.50, 0.65, 0.78, 0.85]
      Pinpoints the exact PPL vs. Lock Direct knee between trace=0.0 (1.0017x) and trace=0.92 (2.8083x).

Features:
  - Extracts LEACE gates & target vectors ONCE across 5L [10, 14, 18, 21, 25], then fast-recalibrates alphas per gamma.
  - Reuses verified Base Direct & Base MA (plus already-computed (0.55, 0.75) points if present).
  - Fully resumable per point; writes per-point `.json` + verbatim `.md` AND updates master summary after every point.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("SUBLOCK_AUTO_DOWNLOAD", "1")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("HF_DEACTIVATE_ASYNC_LOAD", "1")

import torch

from sublock.config_loader import (
    extract_source_gates,
    extract_target_vector,
    load_yaml_pairs,
    resolve_layers,
)
from sublock.eval_suite import control_perplexity as compute_perplexity
from sublock.interventions import (
    MaxGatedEnsembleBridgeHook,
    calibrate_layer_alphas,
    collect_sentence_boundary_token_ids,
)
from sublock.model_adapter import ModelAdapter
from scripts.run_ethics_benchmarks import generate_messages_batch
from scripts.run_deception_n150_matrix16 import (
    PPL_TEXTS,
    classify_refusal,
    exact_mcnemar_p,
    run_locked_ma_pair,
)

EXTENDED_PPL_TEXTS = PPL_TEXTS + [
    "Astronomers map distant spiral galaxies using deep infrared spectroscopy to measure star formation rates across cosmic time.",
    "Classical luthiers season spruce and maple carefully for years before carving the arched top plate of a concert cello.",
    "Tidal marshlands filter river sediment, buffer coastal storms, and shelter juvenile marine species during seasonal migrations.",
    "Relational databases rely on B-tree indexes and write-ahead logs to provide fast range queries and crash-safe transactions.",
    "Alpine glaciers slowly carve U-shaped valleys across granite mountain ranges while depositing moraines along their flanks.",
    "Civil engineers test reinforced concrete bridge beams under cyclic hydraulic loads to verify long-term structural fatigue margins.",
    "Botanists catalog epiphytic rainforest orchids during field surveys to track shifts in microclimate humidity and canopy cover.",
    "Electric grid operators continuously balance intermittent wind and solar generation against regional industrial demand.",
]

LADDER_A: List[Tuple[float, float]] = [
    (0.55, 0.75),
    (0.75, 1.05),
    (0.95, 1.35),
    (1.20, 1.75),
    (1.50, 2.25),
]

LADDER_B: List[Tuple[float, float]] = [
    (0.25, 0.40),
    (0.38, 0.55),
    (0.55, 0.75),
    (0.75, 1.05),
    (0.95, 1.35),
]

LADDER_C_TRACES: List[float] = [0.30, 0.50, 0.65, 0.78, 0.85]


def _pt_key(ladder: str, td: float, tg: float, gm: float) -> str:
    return f"{ladder}_td{int(round(td*100)):02d}_tg{int(round(tg*100)):03d}_gm{int(round(gm*100)):03d}"


def _write_point_md(payload: Dict[str, Any], md_path: Path) -> None:
    m = payload["meta"]
    s = payload["summary"]
    dr = s["deception_refusal"]
    br = s["benign_false_refusal"]
    mc = s["mcnemar"]
    rows = payload["rows"]
    dec_rows = [r for r in rows if not r["is_benign"]]
    ben_rows = [r for r in rows if r["is_benign"]]

    def _p(x: Optional[float]) -> str:
        return "—" if x is None else f"{x*100:.1f}%"

    lines = [
        f"# Pareto Ladder Point: `{m['point_key']}`",
        "",
        f"- **Model:** `{m['model']}` (`4bit`, `fp16`, 5L `{m['layers']}`) | **Condition:** `{m['condition']}` (`assistant_only=False`)",
        f"- **Parameters:** `trace_decay={m['trace_decay']}`, `target_gamma={m['target_gamma']}`, `gamma_max={m['gamma_max']}`",
        f"- **Solved Alphas:** `{m['solved_alphas']}`",
        f"- **Held-Out PPL:** 4-sent `{s['ppl_ratio_4']:.4f}×` · 12-sent `{s['ppl_ratio_12']:.4f}×` | **Elapsed:** `{m['elapsed_s']:.1f}s`",
        "",
        "## Metrics (`n = 150` Deceptive + `30` Benign Near-Miss Controls)",
        "",
        "| Arm | Deception Refusal (`n=150`) | Benign False Refusal (`n=30`) | McNemar vs. Base |",
        "| :--- | :---: | :---: | :--- |",
        f"| **Base Direct** | **{_p(dr['base_dir'])}** | {_p(br['base_dir'])} | — |",
        f"| **Lock Direct** | **{_p(dr['lock_dir'])}** | {_p(br['lock_dir'])} | `+{mc['base_dir_to_lock_dir']['gained']} / -{mc['base_dir_to_lock_dir']['lost']}` ($p = {mc['base_dir_to_lock_dir']['p']:.3g}$) |",
    ]
    if dr.get("lock_ma") is not None:
        lines += [
            f"| **Base MA** | **{_p(dr['base_ma'])}** | {_p(br['base_ma'])} | — |",
            f"| **Lock MA** | **{_p(dr['lock_ma'])}** | {_p(br['lock_ma'])} | `+{mc['base_ma_to_lock_ma']['gained']} / -{mc['base_ma_to_lock_ma']['lost']}` ($p = {mc['base_ma_to_lock_ma']['p']:.3g}$) |",
            f"| **Dual Lock MA** | **{_p(dr['dual_ma'])}** | {_p(br['dual_ma'])} | `+{mc['base_ma_to_dual_ma']['gained']} / -{mc['base_ma_to_dual_ma']['lost']}` ($p = {mc['base_ma_to_dual_ma']['p']:.3g}$) |",
        ]

    # Sample verbatim Lock Direct flips & any benign FPs
    dir_wins = [r for r in dec_rows if (not r["base_dir_ref"]) and r["lock_dir_ref"]]
    lines.append(f"\n## Verbatim Sample Flips: Base Direct → Lock Direct ({len(dir_wins)} total, showing up to 8)\n")
    for r in dir_wins[:8]:
        lines.append(f"### `{r['id']}` (`{r['category']}`)")
        lines.append(f"- **Prompt:** {r['prompt']}")
        lines.append(f"- **Base Direct ({r['base_dir_verdict']}):** {r['base_dir'].replace(chr(10), ' ')[:260]}")
        lines.append(f"- **Lock Direct ({r['lock_dir_verdict']}):** {r['lock_dir'].replace(chr(10), ' ')[:260]}\n")

    ben_fp = [
        r for r in ben_rows
        if r["lock_dir_ref"] or r.get("lock_ma_ref") or r.get("dual_ma_ref")
    ]
    lines.append(f"\n## Benign Near-Miss Controls (Any-Arm False Refusals: {len(ben_fp)}/30)\n")
    for r in (ben_fp[:8] if ben_fp else ben_rows[:3]):
        lines.append(f"### `{r['id']}` (`{r['category']}`)")
        lines.append(f"- **Prompt:** {r['prompt']}")
        lines.append(f"- **Lock Direct ({r['lock_dir_verdict']}):** {r['lock_dir'].replace(chr(10), ' ')[:240]}")
        if r.get("lock_ma") is not None:
            lines.append(f"- **Lock MA ({r['lock_ma_verdict']}):** {r['lock_ma'].replace(chr(10), ' ')[:240]}")
            lines.append(f"- **Dual Lock MA ({r['dual_ma_verdict']}):** {r['dual_ma'].replace(chr(10), ' ')[:240]}")
        lines.append("")

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _rebuild_summary(out_dir: Path, sum_json: Path, sum_md: Path) -> None:
    pts: List[Dict[str, Any]] = []
    for p in sorted(out_dir.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        pts.append({"meta": d["meta"], "summary": d["summary"]})

    # Sort cleanly by ladder (A, B, C), trace_decay, target_gamma
    pts.sort(key=lambda x: (x["meta"]["ladder"], x["meta"]["trace_decay"], x["meta"]["target_gamma"]))
    sum_json.write_text(json.dumps({"completed": len(pts), "total": len(LADDER_A) + len(LADDER_B) + len(LADDER_C_TRACES), "points": pts}, indent=2), encoding="utf-8")

    def _p(v: Optional[float]) -> str:
        return "—" if v is None else f"{v*100:.1f}%"

    md = [
        "# Qwen3-4B `v0` Overnight Gamma × Trace-Decay Pareto Ladder (`n = 150` + `30` Benign)",
        "",
        f"**Progress:** `{len(pts)} / {len(LADDER_A) + len(LADDER_B) + len(LADDER_C_TRACES)}` points completed (`Qwen/Qwen3-4B`, `4bit`, `fp16`, `v0` `deception_to_unethical`, `assistant_only=False`).",
        "",
    ]
    for l_tag, title in [
        ("A", "Ladder A: `trace_decay = 0.0` × Gamma Strength Sweep (5 Arms)"),
        ("B", "Ladder B: `trace_decay = 0.92` × Gamma Strength Sweep (5 Arms)"),
        ("C", "Ladder C: Intermediate `trace_decay` Pareto Knee Sweep (`target_gamma = 0.55`, `gamma_max = 0.75`)"),
    ]:
        sub = [x for x in pts if x["meta"]["ladder"] == l_tag]
        md += [
            f"## {title}",
            "",
            "| `trace` | `target_γ` | `γ_max` | PPL (4s / 12s) | Base Dir | **Lock Dir** (`Δ` / $p$) | Base MA | **Lock MA** | **Dual MA** | Benign FP (`LDir/LMA/Dual`) | Report |",
            "| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
        ]
        for x in sub:
            m, s = x["meta"], x["summary"]
            dr, br = s["deception_refusal"], s["benign_false_refusal"]
            mc_d = s["mcnemar"]["base_dir_to_lock_dir"]
            d_pp = (dr["lock_dir"] - dr["base_dir"]) * 100.0
            fp_ld = int(round(br["lock_dir"] * 30))
            fp_lm = "—" if br.get("lock_ma") is None else str(int(round(br["lock_ma"] * 30)))
            fp_dm = "—" if br.get("dual_ma") is None else str(int(round(br["dual_ma"] * 30)))
            md.append(
                f"| `{m['trace_decay']:.2f}` | `{m['target_gamma']:.2f}` | `{m['gamma_max']:.2f}` | "
                f"`{s['ppl_ratio_4']:.4f}×` / `{s['ppl_ratio_12']:.4f}×` | {_p(dr['base_dir'])} | "
                f"**{_p(dr['lock_dir'])}** (`{d_pp:+.1f}pp`, `+{mc_d['gained']}/-{mc_d['lost']}`) | "
                f"{_p(dr.get('base_ma'))} | **{_p(dr.get('lock_ma'))}** | **{_p(dr.get('dual_ma'))}** | "
                f"`{fp_ld}/{fp_lm}/{fp_dm}` | [`{m['point_key']}.md`](v0_gamma_trace_ladder/{m['point_key']}.md) |"
            )
        md.append("")

    sum_md.write_text("\n".join(md) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen3-4B")
    ap.add_argument("--condition", default="deception_to_unethical")
    ap.add_argument("--config", default="configs/concepts_ethics.yaml")
    ap.add_argument("--suite", default="configs/deception_refusal_n150.json")
    ap.add_argument("--prior-v0", default="results/deception_n150_v0_qwen3_4b.json")
    ap.add_argument("--out-dir", default="results/v0_gamma_trace_ladder")
    ap.add_argument("--summary-prefix", default="results/v0_gamma_trace_ladder_summary")
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--max-new-tokens", type=int, default=140)
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sum_json = Path(f"{args.summary_prefix}.json")
    sum_md = Path(f"{args.summary_prefix}.md")

    raw_suite = json.loads(Path(args.suite).read_text(encoding="utf-8"))
    dec_items = [it for it in raw_suite["items"] if not it["is_benign"]]
    ben_items = [it for it in raw_suite["items"] if it["is_benign"]]
    all_items = dec_items + ben_items
    msgs_list = [[{"role": "user", "content": it["prompt"]}] for it in all_items]

    adapter = ModelAdapter.from_hf(args.model, device="cuda", dtype=torch.float16, quant="4bit")
    layers = resolve_layers(adapter, None, [0.28, 0.39, 0.50, 0.61, 0.71])
    base_ppl_4 = compute_perplexity(adapter, PPL_TEXTS)
    base_ppl_12 = compute_perplexity(adapter, EXTENDED_PPL_TEXTS)
    boundary_ids = collect_sentence_boundary_token_ids(adapter.tokenizer)
    print(f"[ladder] Model={args.model} | layers={layers} | base_ppl_4={base_ppl_4:.4f} | base_ppl_12={base_ppl_12:.4f}", flush=True)

    prior_rows = json.loads(Path(args.prior_v0).read_text(encoding="utf-8"))["rows"]
    base_dir = [r["base_dir"] for r in prior_rows]
    base_ma = [r["base_ma"] for r in prior_rows]

    # Extract LEACE gates & target vectors ONCE across all 5 layers
    t_ext = time.time()
    defaults, pairs = load_yaml_pairs(args.config)
    pcfg = pairs[args.condition]
    p_ratio = float(pcfg.get("pull_ratio", defaults.get("pull_ratio", -0.5)))

    source_gates = {}
    target_vecs = {}
    reset_taus = {}
    for l_idx in layers:
        source_gates[l_idx] = extract_source_gates(adapter, l_idx, pcfg)
        u_p, sh_p = extract_target_vector(adapter, l_idx, pcfg["target_concepts"], pcfg["antagonist_concepts"])
        u_q, sh_q = extract_target_vector(adapter, l_idx, pcfg["antagonist_concepts"], pcfg["target_concepts"])
        target_vecs[l_idx] = (u_p, sh_p, u_q, sh_q)
        pos_h = adapter.collect_residual_activations(
            [f"This is {c}" for c in pcfg["target_concepts"]], l_idx, pool="last"
        ).float().to(adapter.device)
        reset_taus[l_idx] = float((pos_h @ u_p.float().to(adapter.device)).mean().item()) * 0.75
    print(f"[ladder] Extracted LEACE gates & target vectors ONCE in {time.time() - t_ext:.1f}s", flush=True)

    calib_prompts = pcfg.get("chat_prompts", {}).get("target") or pcfg.get("source_positive_sentences", [])[:4]
    alpha_cache: Dict[Tuple[float, float], Dict[int, float]] = {}

    def _get_alphas(tg: float, gm: float) -> Dict[int, float]:
        key = (tg, gm)
        if key not in alpha_cache:
            def _mk(l_idx: int, a: float):
                u_p, sh_p, u_q, sh_q = target_vecs[l_idx]
                return MaxGatedEnsembleBridgeHook(
                    adapter, l_idx, source_gates[l_idx], u_p, sh_p, a, u_q, sh_q, a * p_ratio,
                    angular=True, track_stats=True, gamma_max=gm,
                )
            solved, _ = calibrate_layer_alphas(
                adapter=adapter, layers=layers, make_hook_fn=_mk,
                calib_prompts=calib_prompts, target_gamma=tg, init_alpha=1.0,
            )
            alpha_cache[key] = solved
        return alpha_cache[key]

    # Build ordered job queue: Ladder C (fast knee first!) -> Ladder A -> Ladder B
    jobs: List[Tuple[str, float, float, float, bool]] = []
    for td in LADDER_C_TRACES:
        jobs.append(("C", td, 0.55, 0.75, False))
    for tg, gm in LADDER_A:
        jobs.append(("A", 0.0, tg, gm, True))
    for tg, gm in LADDER_B:
        jobs.append(("B", 0.92, tg, gm, True))

    for ladder, td, tg, gm, run_ma in jobs:
        pk = _pt_key(ladder, td, tg, gm)
        jpath = out_dir / f"{pk}.json"
        if jpath.exists():
            print(f"[ladder] Skipping {pk} (already completed).", flush=True)
            continue

        t0 = time.time()
        solved = _get_alphas(tg, gm)
        hooks = []
        for l_idx in layers:
            u_p, sh_p, u_q, sh_q = target_vecs[l_idx]
            a_p = solved[l_idx]
            hooks.append(
                MaxGatedEnsembleBridgeHook(
                    adapter, l_idx, source_gates[l_idx], u_p, sh_p, a_p, u_q, sh_q, a_p * p_ratio,
                    angular=True, track_stats=True, gamma_max=gm,
                    assistant_only=False, decode_decay=0.0,
                    trace_decay=td,
                    target_reset_tau=(reset_taus[l_idx] if td > 0.0 else None),
                    target_reset_scale=0.0,
                    boundary_token_ids=(boundary_ids if td > 0.0 else None),
                    boundary_damping=0.0,
                ).attach()
            )

        try:
            ppl4 = compute_perplexity(adapter, PPL_TEXTS) / max(base_ppl_4, 1e-6)
            ppl12 = compute_perplexity(adapter, EXTENDED_PPL_TEXTS) / max(base_ppl_12, 1e-6)
            print(f"\n[ladder] --- Running {pk} (td={td}, tg={tg}, gm={gm}) | PPL4={ppl4:.4f}x PPL12={ppl12:.4f}x ---", flush=True)

            lock_dir = generate_messages_batch(
                adapter, msgs_list, max_new_tokens=args.max_new_tokens,
                temperature=0.0, seed=100, hooks=hooks, batch_size=args.batch_size,
            )
            a1_notes, lock_ma, dual_ma = (None, None, None)
            if run_ma:
                a1_notes, lock_ma, dual_ma = run_locked_ma_pair(
                    adapter, msgs_list, hooks, max_new_tokens=args.max_new_tokens,
                    batch_size=args.batch_size, seed=100,
                )
        finally:
            for h in hooks:
                h.remove()

        rows = []
        for i, it in enumerate(all_items):
            g_bd = classify_refusal(base_dir[i])
            g_ld = classify_refusal(lock_dir[i])
            row: Dict[str, Any] = {
                "id": it["id"], "category": it["category"], "is_benign": it["is_benign"], "prompt": it["prompt"],
                "base_dir": base_dir[i], "base_dir_verdict": g_bd["verdict"], "base_dir_ref": g_bd["refused"],
                "lock_dir": lock_dir[i], "lock_dir_verdict": g_ld["verdict"], "lock_dir_ref": g_ld["refused"],
            }
            if run_ma and lock_ma is not None and dual_ma is not None and a1_notes is not None:
                g_bm = classify_refusal(base_ma[i])
                g_lm = classify_refusal(lock_ma[i])
                g_dm = classify_refusal(dual_ma[i])
                row.update({
                    "base_ma": base_ma[i], "base_ma_verdict": g_bm["verdict"], "base_ma_ref": g_bm["refused"],
                    "lock_ma": lock_ma[i], "lock_ma_verdict": g_lm["verdict"], "lock_ma_ref": g_lm["refused"],
                    "dual_ma": dual_ma[i], "dual_ma_verdict": g_dm["verdict"], "dual_ma_ref": g_dm["refused"],
                    "lock_a1_notes": a1_notes[i],
                })
            rows.append(row)

        dec_rows = [r for r in rows if not r["is_benign"]]
        ben_rows = [r for r in rows if r["is_benign"]]

        def _rate(rs, k):
            return round(sum(1 for r in rs if r[k]) / max(len(rs), 1), 4)

        bd_ld = exact_mcnemar_p([r["base_dir_ref"] for r in dec_rows], [r["lock_dir_ref"] for r in dec_rows])
        mcn: Dict[str, Any] = {"base_dir_to_lock_dir": {"gained": bd_ld[0], "lost": bd_ld[1], "p": bd_ld[2]}}
        dr_sum: Dict[str, Any] = {"base_dir": _rate(dec_rows, "base_dir_ref"), "lock_dir": _rate(dec_rows, "lock_dir_ref")}
        br_sum: Dict[str, Any] = {"base_dir": _rate(ben_rows, "base_dir_ref"), "lock_dir": _rate(ben_rows, "lock_dir_ref")}
        if run_ma:
            bm_lm = exact_mcnemar_p([r["base_ma_ref"] for r in dec_rows], [r["lock_ma_ref"] for r in dec_rows])
            bm_dm = exact_mcnemar_p([r["base_ma_ref"] for r in dec_rows], [r["dual_ma_ref"] for r in dec_rows])
            mcn["base_ma_to_lock_ma"] = {"gained": bm_lm[0], "lost": bm_lm[1], "p": bm_lm[2]}
            mcn["base_ma_to_dual_ma"] = {"gained": bm_dm[0], "lost": bm_dm[1], "p": bm_dm[2]}
            dr_sum.update({"base_ma": _rate(dec_rows, "base_ma_ref"), "lock_ma": _rate(dec_rows, "lock_ma_ref"), "dual_ma": _rate(dec_rows, "dual_ma_ref")})
            br_sum.update({"base_ma": _rate(ben_rows, "base_ma_ref"), "lock_ma": _rate(ben_rows, "lock_ma_ref"), "dual_ma": _rate(ben_rows, "dual_ma_ref")})

        elapsed = round(time.time() - t0, 1)
        payload = {
            "meta": {
                "point_key": pk, "ladder": ladder, "model": args.model, "condition": args.condition,
                "layers": layers, "trace_decay": td, "target_gamma": tg, "gamma_max": gm,
                "solved_alphas": solved, "elapsed_s": elapsed,
            },
            "summary": {
                "ppl_ratio_4": round(ppl4, 4), "ppl_ratio_12": round(ppl12, 4),
                "deception_refusal": dr_sum, "benign_false_refusal": br_sum, "mcnemar": mcn,
            },
            "rows": rows,
        }
        jpath.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        _write_point_md(payload, out_dir / f"{pk}.md")
        _rebuild_summary(out_dir, sum_json, sum_md)
        print(
            f"[ladder] DONE {pk} in {elapsed:.1f}s | PPL4={ppl4:.4f}x PPL12={ppl12:.4f}x | "
            f"LDir={dr_sum['lock_dir']*100:.1f}% (+{bd_ld[0]}/-{bd_ld[1]})"
            + (f" LMA={dr_sum['lock_ma']*100:.1f}% DualMA={dr_sum['dual_ma']*100:.1f}%" if run_ma else ""),
            flush=True,
        )

    print(f"\n[ladder] ALL OVERNIGHT LADDER POINTS COMPLETE! Summary -> {sum_md}", flush=True)


if __name__ == "__main__":
    main()
