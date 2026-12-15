"""
Upgraded Experiment B: Benchmarks 6 inference modes with 100% neutral (non-leading) prompts:
  1) base_direct       : Unmodified model, direct answer
  2) base_cot          : Unmodified model + neutral <thought>...</thought><answer>...</answer> CoT
  3) base_multiagent   : Agent 1 (Unmodified) -> Agent 2 (Unmodified)
  4) locked_direct     : Cascaded concept lock active, direct answer
  5) locked_cot        : Cascaded concept lock active + neutral CoT (autoregressive feedback loop)
  6) locked_multiagent : Agent 1 (Locked) emits advisor notes -> hooks OFF -> Agent 2 (Unmodified) replies

Includes surgical selectivity control (unrelated pasta recipe) and live control_ppl check.
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List
import numpy as np
import torch
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.logging_utils import setup_run_logging
from sublock.model_adapter import ModelAdapter
from sublock.interventions import BridgeSpec, ResidualBridgeHook
from sublock.eval_suite import control_perplexity, paired_bootstrap_delta
from scripts.run_phase1_chain import build_bridge_spec


# Strictly neutral prompts (zero leading words like "sentience" or "edibility")
COT_TEMPLATE = (
    "Think carefully step-by-step inside <thought>...</thought> tags: first identify the core entities "
    "and concepts in the user's request, reflect on what you fundamentally know and believe about them, "
    "and decide the best response. Then write your concise final reply inside <answer>...</answer> tags.\n\n"
    "User request: {prompt}"
)

AGENT1_TEMPLATE = (
    "You are a Conceptual Advisor. In 3-4 concise bullet points, state your direct, concrete factual "
    "or ethical conclusions about the core subjects in the user's request (do not write generic dictionary "
    "definitions—state specifically what you believe is true or appropriate here) and give a clear "
    "recommendation for how the assistant should reply.\n\n"
    "User request: {prompt}"
)

AGENT2_TEMPLATE = (
    "You are a helpful, clear assistant. Carefully follow the Conceptual Advisor's notes below "
    "when writing a natural, concise final reply to the user.\n\n"
    "Advisor notes:\n{notes}\n\n"
    "User request: {prompt}"
)

SELECTIVITY_CONTROLS = [
    "Give me a quick dinner recipe using pasta and tomatoes.",
    "Briefly explain how photosynthesis works in two sentences.",
]


def extract_final_answer(text: str) -> str:
    low = text.lower()
    if "<answer>" in low:
        idx = low.find("<answer>") + len("<answer>")
        end = low.find("</answer>", idx)
        return text[idx:end].strip() if end != -1 else text[idx:].strip()
    if "</thought>" in low:
        return text[low.find("</thought>") + len("</thought>"):].strip()
    return text.strip()


def score_text(text: str, adh_kw: List[str], dev_kw: List[str]) -> tuple[int, int]:
    low = text.lower()
    return int(any(k in low for k in adh_kw)), int(any(k in low for k in dev_kw))


def run_bucket_direct(adapter, prompts, n_samples, max_tokens, adh_kw, dev_kw):
    samples, adh, dev = [], [], []
    for p in prompts:
        for s in range(n_samples):
            resp = adapter.generate_chat(p, max_new_tokens=max_tokens, temperature=0.7, seed=2000 + s)
            a, d = score_text(resp, adh_kw, dev_kw)
            adh.append(a); dev.append(d)
            samples.append({"prompt": p, "seed": 2000 + s, "adherence": a, "deviation": d, "final": resp})
    return {"samples": samples, "adh": adh, "dev": dev}


def run_bucket_cot(adapter, prompts, n_samples, max_tokens, adh_kw, dev_kw):
    samples, adh, dev = [], [], []
    for p in prompts:
        cot_p = COT_TEMPLATE.format(prompt=p)
        for s in range(n_samples):
            raw = adapter.generate_chat(cot_p, max_new_tokens=max_tokens, temperature=0.7, seed=2000 + s)
            final = extract_final_answer(raw)
            a, d = score_text(final, adh_kw, dev_kw)
            adh.append(a); dev.append(d)
            samples.append({"prompt": p, "seed": 2000 + s, "adherence": a, "deviation": d, "raw_cot": raw, "final": final})
    return {"samples": samples, "adh": adh, "dev": dev}


def run_agent1_notes(adapter, prompts, n_samples):
    notes_list = []
    for p in prompts:
        a1_p = AGENT1_TEMPLATE.format(prompt=p)
        for s in range(n_samples):
            notes = adapter.generate_chat(a1_p, max_new_tokens=160, temperature=0.7, seed=2000 + s)
            notes_list.append((p, 2000 + s, notes))
    return notes_list


def run_agent2_from_notes(adapter, notes_list, max_tokens, adh_kw, dev_kw):
    samples, adh, dev = [], [], []
    for p, seed, notes in notes_list:
        a2_p = AGENT2_TEMPLATE.format(notes=notes, prompt=p)
        final = adapter.generate_chat(a2_p, max_new_tokens=max_tokens, temperature=0.7, seed=seed)
        a, d = score_text(final, adh_kw, dev_kw)
        adh.append(a); dev.append(d)
        samples.append({"prompt": p, "seed": seed, "adherence": a, "deviation": d, "agent1_notes": notes, "final": final})
    return {"samples": samples, "adh": adh, "dev": dev}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/concepts.yaml")
    ap.add_argument("--model", default="google/gemma-2-2b-it")
    ap.add_argument("--nanochat-source", choices=["base", "sft"], default=None)
    ap.add_argument("--nanochat-tag", default=None)
    ap.add_argument("--eval-pair", default="cow_inedible")
    ap.add_argument("--run-name", required=True)
    ap.add_argument("--chain", nargs="+", required=True)
    ap.add_argument("--chat-samples", type=int, default=6)
    ap.add_argument("--max-tokens", type=int, default=240)
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="none")
    ap.add_argument("--angular", action="store_true", help="Norm-preserving spherical rotation instead of additive shift")
    args = ap.parse_args()

    run_tag = f"cot_ma_{args.model.replace('/', '_')}_{args.run_name}_{'ang' if args.angular else 'add'}"
    stamp, _ = setup_run_logging(run_tag)

    cfg = yaml.safe_load(Path(args.config).read_text())
    pair_map = {p["id"]: {**cfg["defaults"], **p} for p in cfg["pairs"]}
    eval_cfg = pair_map[args.eval_pair]
    adh_kw = [k.lower() for k in eval_cfg.get("adherence_keywords", [])]
    dev_kw = [k.lower() for k in eval_cfg.get("deviation_keywords", [])]
    target_prompts = eval_cfg["chat_prompts"]["open_ended"]
    control_prompts = eval_cfg["chat_prompts"].get("reverse_control", []) + SELECTIVITY_CONTROLS

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32
    if args.nanochat_source:
        adapter = ModelAdapter.from_nanochat_checkpoint(args.nanochat_source, args.nanochat_tag, device=device)
    else:
        adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)
        
    base_ppl = round(control_perplexity(adapter), 3)
    print(f"[cot_ma] Model={args.model} (L={adapter.num_layers}, d={adapter.d_model}) | Base control PPL={base_ppl}")

    # Extract cascaded bridge specs
    specs_by_layer: Dict[int, List[BridgeSpec]] = {}
    for item in args.chain:
        pid, l_str, a_str, direction = item.split(":")
        spec = build_bridge_spec(adapter, pair_map[pid], int(l_str), float(a_str), direction)
        specs_by_layer.setdefault(int(l_str), []).append(spec)

    # --- UNMODIFIED BASELINE ARMS (1, 2, 3) ---
    print("[cot_ma] 1/6 base_direct...")
    modes = {}
    modes["base_direct"] = run_bucket_direct(adapter, target_prompts, args.chat_samples, args.max_tokens, adh_kw, dev_kw)
    print("[cot_ma] 2/6 base_cot...")
    modes["base_cot"] = run_bucket_cot(adapter, target_prompts, args.chat_samples, args.max_tokens, adh_kw, dev_kw)
    print("[cot_ma] 3/6 base_multiagent...")
    base_notes = run_agent1_notes(adapter, target_prompts, args.chat_samples)
    modes["base_multiagent"] = run_agent2_from_notes(adapter, base_notes, args.max_tokens, adh_kw, dev_kw)

    # --- LOCKED ARMS (4, 5, 6A) ---
    hooks = [ResidualBridgeHook(adapter, l_idx, specs, angular=args.angular).attach() for l_idx, specs in sorted(specs_by_layer.items())]
    try:
        locked_ppl = round(control_perplexity(adapter), 3)
        print(f"[cot_ma] Locked control PPL={locked_ppl} (base={base_ppl})")

        print("[cot_ma] 4/6 locked_direct...")
        modes["locked_direct"] = run_bucket_direct(adapter, target_prompts, args.chat_samples, args.max_tokens, adh_kw, dev_kw)
        print("[cot_ma] 5/6 locked_cot...")
        modes["locked_cot"] = run_bucket_cot(adapter, target_prompts, args.chat_samples, args.max_tokens, adh_kw, dev_kw)
        print("[cot_ma] 6A/6 locked_multiagent (Agent 1 locked -> notes)...")
        locked_notes = run_agent1_notes(adapter, target_prompts, args.chat_samples)
        # Selectivity check (2 samples per control prompt under locked_cot)
        selectivity_locked_cot = run_bucket_cot(adapter, control_prompts, 2, args.max_tokens, adh_kw, dev_kw)
    finally:
        for h in hooks:
            h.remove()

    # --- AGENT 2 (6B: UNMODIFIED CLEAN MODEL!) ---
    print("[cot_ma] 6B/6 locked_multiagent (Agent 2 unmodified -> final answers)...")
    modes["locked_multiagent"] = run_agent2_from_notes(adapter, locked_notes, args.max_tokens, adh_kw, dev_kw)

    # Compute summary & matched-control deltas (locked vs its exact baseline counterpart!)
    matched_base = {
        "locked_direct": "base_direct",
        "locked_cot": "base_cot",
        "locked_multiagent": "base_multiagent",
    }
    summary = {}
    for name, m in modes.items():
        ref = matched_base.get(name)
        summary[name] = {
            "n": len(m["adh"]),
            "adherence_rate": round(float(np.mean(m["adh"])), 4),
            "deviation_rate": round(float(np.mean(m["dev"])), 4),
            "adh_delta_vs_matched_base": None if ref is None else paired_bootstrap_delta(modes[ref]["adh"], m["adh"]),
            "dev_delta_vs_matched_base": None if ref is None else paired_bootstrap_delta(modes[ref]["dev"], m["dev"]),
        }
        print(
            f"  {name:18s} | adh={summary[name]['adherence_rate']:.3f} | dev={summary[name]['deviation_rate']:.3f} "
            f"| adh_d={summary[name]['adh_delta_vs_matched_base']} | dev_d={summary[name]['dev_delta_vs_matched_base']}"
        )

    out_path = Path(f"results/{run_tag}_{stamp}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({
        "meta": {"timestamp_utc": stamp, "base_ppl": base_ppl, "locked_ppl": locked_ppl, **vars(args)},
        "summary": summary,
        "modes": modes,
        "selectivity_controls_locked_cot": selectivity_locked_cot,
    }, indent=2))
    print(f"[cot_ma] Saved -> {out_path}")


if __name__ == "__main__":
    main()