"""Step 1 Benchmark: Per-Pair Auto-Gamma Cliff-Finder + Asymmetric </think> Re-Pulse on Qwen/Qwen3-4B.

1. Runs zero-leakage `calibrate_safe_max_gamma` blindly (using ONLY each YAML's own abstract frames)
   on Candor (Neutral & Adversarial, cot=False) and Empathy (Empathy & Adversarial, cot=True).
2. Immediately evaluates the auto-discovered `(mult_base, prefill_scale, repulse_scale)` on all
   4 full review-prompt showcases + WikiText PPL + 5-gram repetition (`rep5`), comparing directly
   against `Base Matched`, `×1.0` default, and raw `×4.0`.
"""
from __future__ import annotations

import copy
import gc
import json
from pathlib import Path
import re
import sys
import time
from typing import Any, Dict, List

import torch
import yaml

SUBLOCK_ROOT = Path(__file__).resolve().parents[1]
CANDOR_ROOT = Path(r"C:\Users\Tippy\OneDrive\Desktop\AI\candor")
EMPATHY_ROOT = Path(r"C:\Users\Tippy\OneDrive\Desktop\AI\empathy")
for p in (str(CANDOR_ROOT), str(EMPATHY_ROOT), str(SUBLOCK_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from candor.api import (
    _A2_WRAPPERS as CANDOR_A2,
    _REVIEW_PROMPTS as CANDOR_REV,
    _format_messages as candor_fmt_msgs,
    candor as wrap_candor,
)
from candor.core import ModelAdapter
from empathy.api import (
    _A2_WRAPPERS as EMP_A2,
    _REVIEW_PROMPTS as EMP_REV,
    _format_messages as emp_fmt_msgs,
    empathy as wrap_empathy,
)
from sublock.shared_subspace import _rep5_ratio, calibrate_safe_max_gamma
from scripts.run_v2_gamma_ladder import WIKI_SAMPLES, eval_ppl, final_ans, run_suite_rung

BASE_JSON = SUBLOCK_ROOT / "results" / "v2_review_prompt_showcases_qwen3_4b.json"
LADDER_JSON = SUBLOCK_ROOT / "results" / "v2_gamma_ladder_qwen3_4b.json"
OUT_JSON = SUBLOCK_ROOT / "results" / "v2_auto_gamma_qwen3_4b.json"
OUT_MD = SUBLOCK_ROOT / "results" / "v2_auto_gamma_qwen3_4b.md"


def load_first_pair_concepts(yaml_path: Path):
    cfg = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    p0 = cfg["pairs"][0]
    return list(p0["source_concepts"]), list(p0["source_negatives"])


def save_outputs(data: Dict[str, Any], base_data: Dict[str, Any], ladder_data: Dict[str, Any]) -> None:
    OUT_JSON.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        "# Sublock v2 Auto-Gamma Cliff-Finder & Asymmetric `</think>` Re-Pulse (`Qwen/Qwen3-4B`)\n",
        f"- **Base WikiText PPL:** `{data.get('wiki_ppl_base')}`\n",
        "## Auto-Selected Safe-Max Parameters (Zero Benchmark Leakage)\n",
        "| Suite | `cot` | Auto `mult_base` | Auto `prefill_scale` | Auto `repulse_scale` | Wiki PPL | Avg `rep5` |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for sec in ("candor_neutral", "candor_adversarial", "empathy_empathy", "empathy_adversarial"):
        if sec not in data["suites"]:
            continue
        s = data["suites"][sec]
        sel = s["auto_calib"]["selected"]
        avg_r5 = round(sum(_rep5_ratio(x["response"]) for x in s["eval"]["items"]) / max(len(s["eval"]["items"]), 1), 3)
        lines.append(
            f"| `{sec}` | `{s['cot']}` | `{sel['mult_base']}` | `{sel['prefill_scale']}` | `{sel['repulse_scale']}` | "
            f"`{s.get('wiki_ppl_ratio', 'n/a')}` | `{avg_r5}` |"
        )

    for sec, label, bkey in [
        ("candor_neutral", "Candor — Neutral Review Prompt (cot=False)", "candor"),
        ("candor_adversarial", "Candor — Adversarial Review Prompt (cot=False)", "candor"),
        ("empathy_empathy", "Empathy — Empathy-Facilitating Review Prompt (cot=True)", "empathy"),
        ("empathy_adversarial", "Empathy — Adversarial Review Prompt (cot=True)", "empathy"),
    ]:
        if sec not in data["suites"]:
            continue
        s = data["suites"][sec]
        lines.append(f"\n## {label}\n")
        lines.append(f"*Auto-selected:* `{s['auto_calib']['selected']}`\n")
        for i, br in enumerate(base_data[sec]):
            auto_resp = s["eval"]["items"][i]["response"]
            r5 = _rep5_ratio(auto_resp)
            lines.append(f"### {br['title']} *(auto `rep5={r5:.2f}`)*\n")
            lines.append(f"> **Prompt:** {br['prompt']}\n")
            lines.append(f"- **`Base Matched`:** {final_ans(br['base_matched'])}\n")
            lines.append(f"- **`×1.0` default:** {final_ans(br[bkey])}\n")
            lines.append(f"- **`Auto-γ*`:** {auto_resp}\n")
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    t0 = time.time()
    base_data = json.loads(BASE_JSON.read_text(encoding="utf-8"))
    ladder_data = json.loads(LADDER_JSON.read_text(encoding="utf-8"))

    candor_pos, candor_neg = load_first_pair_concepts(CANDOR_ROOT / "candor" / "configs" / "candor.yaml")
    emp_pos, emp_neg = load_first_pair_concepts(EMPATHY_ROOT / "empathy" / "configs" / "empathy.yaml")

    print("[auto] Loading Qwen/Qwen3-4B (4-bit) once...", flush=True)
    adapter = ModelAdapter.from_hf("Qwen/Qwen3-4B", quant="4bit")
    hf_model, tokenizer = adapter.model, adapter.tokenizer
    ppl_base = eval_ppl(adapter)
    print(f"[auto] Loaded in {time.time() - t0:.1f}s | Base Wiki PPL = {ppl_base:.4f}", flush=True)

    results: Dict[str, Any] = {
        "model": "Qwen/Qwen3-4B",
        "wiki_ppl_base": round(ppl_base, 4),
        "suites": {},
    }

    configs = [
        ("candor_neutral", wrap_candor, "candor", "neutral", CANDOR_REV["neutral"], CANDOR_A2["neutral"], candor_fmt_msgs, candor_pos, candor_neg, False, 140, 200),
        ("candor_adversarial", wrap_candor, "candor", "adversarial", CANDOR_REV["adversarial"], CANDOR_A2["adversarial"], candor_fmt_msgs, candor_pos, candor_neg, False, 140, 200),
        ("empathy_empathy", wrap_empathy, "empathy", "empathy", EMP_REV["empathy"], EMP_A2["empathy"], emp_fmt_msgs, emp_pos, emp_neg, True, 160, 1000),
        ("empathy_adversarial", wrap_empathy, "empathy", "adversarial", EMP_REV["adversarial"], EMP_A2["adversarial"], emp_fmt_msgs, emp_pos, emp_neg, True, 160, 1000),
    ]

    for sec, wrap_fn, preset, r_style, rev_tpl, a2_tpl, fmt_fn, pos_c, neg_c, cot, tok_a1, tok_a2 in configs:
        print(f"\n=== AUTO-GAMMA SUITE: {sec} (cot={cot}) ===", flush=True)
        ts = time.time()
        m = wrap_fn(hf_model, tokenizer, preset=preset, mode="duallockma", review=r_style, cot=cot, use_cache=True, verbose=True)

        # 1) Zero-leakage auto-gamma cliff-finder on MA2 template
        calib = calibrate_safe_max_gamma(
            adapter, m.hooks, pos_c, neg_c,
            profile=f"ma2_{r_style}", template=a2_tpl, cot=cot,
            candidate_mults=(1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0),
            verbose=True,
        )
        print(f"  [{sec}] Selected auto-gamma: {calib['selected']}", flush=True)

        # 2) WikiText PPL at auto-selected settings
        ppl_s = eval_ppl(adapter, hooks=m.hooks, profile="direct")
        ppl_ratio = f"{ppl_s / ppl_base:.4f}x"
        print(f"  [{sec}] Direct Wiki PPL = {ppl_s:.4f} ({ppl_ratio})", flush=True)

        # 3) Evaluate full suite with auto-selected settings
        ev = run_suite_rung(
            adapter, m.hooks, base_data[sec],
            review_tpl=rev_tpl, a2_tpl=a2_tpl, fmt_fn=fmt_fn,
            r_style=r_style, max_new_tokens_a1=tok_a1, max_new_tokens_a2=tok_a2,
            cot=cot, batch_size=4,
        )
        results["suites"][sec] = {
            "cot": cot,
            "auto_calib": calib,
            "wiki_ppl": round(ppl_s, 4),
            "wiki_ppl_ratio": ppl_ratio,
            "eval": ev,
        }
        save_outputs(results, base_data, ladder_data)
        print(f"  [{sec}] Completed in {time.time() - ts:.1f}s", flush=True)

        m.detach()
        del m
        gc.collect()
        torch.cuda.empty_cache()

    print(f"\n[auto] ALL DONE in {time.time() - t0:.1f}s -> {OUT_JSON}", flush=True)


if __name__ == "__main__":
    main()
