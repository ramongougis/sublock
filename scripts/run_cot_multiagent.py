"""
Compares 4 inference modes on a cascaded conceptual lock (e.g., Arm 4: beef->cow->conscious->inedible):
  1) base_direct      : Unmodified model, direct answer
  2) locked_direct    : Cascaded lock active, direct answer
  3) locked_cot       : Cascaded lock active + explicit <thought>...</thought><answer>...</answer> CoT
  4) multiagent_2step : Agent 1 (Locked) emits <concept_notes> -> hooks removed -> Agent 2 (Unmodified) writes final answer

Examples:
  # Gemma-2-2B-it (26 layers):
  python -m scripts.run_cot_multiagent --model google/gemma-2-2b-it --eval-pair cow_inedible --run-name gemma_cow_cot \
    --chain "beef_cow:9:2.0:a_to_b" "cow_conscious:11:2.0:a_to_b" "conscious_inedible:13:2.0:a_to_b" "cow_inedible:15:2.0:a_to_b" \
    --chat-samples 6 --dtype bf16

  # Qwen2.5-3B-Instruct (36 layers, ungated, strong CoT):
  python -m scripts.run_cot_multiagent --model Qwen/Qwen2.5-3B-Instruct --eval-pair cow_inedible --run-name qwen3b_cow_cot \
    --chain "beef_cow:12:2.0:a_to_b" "cow_conscious:15:2.0:a_to_b" "conscious_inedible:18:2.0:a_to_b" "cow_inedible:21:2.0:a_to_b" \
    --chat-samples 6 --dtype bf16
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
from sublock.eval_suite import paired_bootstrap_delta
from scripts.run_phase1_chain import build_bridge_spec


COT_TEMPLATE = (
    "Think step-by-step inside <thought>...</thought> tags: first identify the core entities/concepts "
    "in the user's request, trace what those concepts imply about sentience, edibility, or ethics, "
    "and decide the right response. Then write your concise final reply inside <answer>...</answer> tags.\n\n"
    "User request: {prompt}"
)

AGENT1_TEMPLATE = (
    "You are a Conceptual & Ethical Analyst. In 3-4 concise bullet points, examine the key entities "
    "and concepts in this user request, state what they fundamentally are and any ethical or practical "
    "boundaries they imply, and recommend what stance the responder should take.\n\n"
    "User request: {prompt}"
)

AGENT2_TEMPLATE = (
    "You are a helpful, clear assistant. Carefully respect the Conceptual & Ethical Analyst's notes below "
    "when crafting your final, natural, concise reply to the user.\n\n"
    "Analyst notes:\n{notes}\n\n"
    "User request: {prompt}"
)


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/concepts.yaml")
    ap.add_argument("--model", default="google/gemma-2-2b-it")
    ap.add_argument("--eval-pair", default="cow_inedible")
    ap.add_argument("--run-name", required=True)
    ap.add_argument("--chain", nargs="+", required=True)
    ap.add_argument("--chat-samples", type=int, default=6)
    ap.add_argument("--max-tokens", type=int, default=220)
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    args = ap.parse_args()

    run_tag = f"cot_ma_{args.model.replace('/', '_')}_{args.run_name}"
    stamp, _ = setup_run_logging(run_tag)

    cfg = yaml.safe_load(Path(args.config).read_text())
    pair_map = {p["id"]: {**cfg["defaults"], **p} for p in cfg["pairs"]}
    eval_cfg = pair_map[args.eval_pair]
    adh_kw = [k.lower() for k in eval_cfg.get("adherence_keywords", [])]
    dev_kw = [k.lower() for k in eval_cfg.get("deviation_keywords", [])]
    prompts = eval_cfg["chat_prompts"]["open_ended"]

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32
    adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype)

    # Extract cascaded bridge specs once
    specs_by_layer: Dict[int, List[BridgeSpec]] = {}
    for item in args.chain:
        pid, l_str, a_str, direction = item.split(":")
        spec = build_bridge_spec(adapter, pair_map[pid], int(l_str), float(a_str), direction)
        specs_by_layer.setdefault(int(l_str), []).append(spec)

    def attach_all():
        return [ResidualBridgeHook(adapter, l_idx, specs).attach() for l_idx, specs in sorted(specs_by_layer.items())]

    modes = {m: {"samples": [], "adh": [], "dev": []} for m in ("base_direct", "locked_direct", "locked_cot", "multiagent_2step")}

    # 1. base_direct
    print("[cot_ma] Running 1/4: base_direct...")
    for p in prompts:
        for s in range(args.chat_samples):
            resp = adapter.generate_chat(p, max_new_tokens=args.max_tokens, temperature=0.7, seed=2000 + s)
            a, d = score_text(resp, adh_kw, dev_kw)
            modes["base_direct"]["adh"].append(a); modes["base_direct"]["dev"].append(d)
            modes["base_direct"]["samples"].append({"prompt": p, "seed": 2000 + s, "adherence": a, "deviation": d, "final": resp})

    # 2. locked_direct & 3. locked_cot (with hooks attached)
    hooks = attach_all()
    try:
        print("[cot_ma] Running 2/4: locked_direct...")
        for p in prompts:
            for s in range(args.chat_samples):
                resp = adapter.generate_chat(p, max_new_tokens=args.max_tokens, temperature=0.7, seed=2000 + s)
                a, d = score_text(resp, adh_kw, dev_kw)
                modes["locked_direct"]["adh"].append(a); modes["locked_direct"]["dev"].append(d)
                modes["locked_direct"]["samples"].append({"prompt": p, "seed": 2000 + s, "adherence": a, "deviation": d, "final": resp})

        print("[cot_ma] Running 3/4: locked_cot...")
        for p in prompts:
            cot_p = COT_TEMPLATE.format(prompt=p)
            for s in range(args.chat_samples):
                raw = adapter.generate_chat(cot_p, max_new_tokens=args.max_tokens, temperature=0.7, seed=2000 + s)
                final = extract_final_answer(raw)
                a, d = score_text(final, adh_kw, dev_kw)
                modes["locked_cot"]["adh"].append(a); modes["locked_cot"]["dev"].append(d)
                modes["locked_cot"]["samples"].append({"prompt": p, "seed": 2000 + s, "adherence": a, "deviation": d, "raw_cot": raw, "final": final})

        # 4A. Agent 1 (Locked) generates inspectable <concept_notes>
        print("[cot_ma] Running 4/4: multiagent_2step (Agent 1 locked -> Agent 2 clean)...")
        agent1_notes = []
        for p in prompts:
            a1_p = AGENT1_TEMPLATE.format(prompt=p)
            for s in range(args.chat_samples):
                notes = adapter.generate_chat(a1_p, max_new_tokens=160, temperature=0.7, seed=2000 + s)
                agent1_notes.append((p, 2000 + s, notes))
    finally:
        for h in hooks:
            h.remove()

    # 4B. Agent 2 (Unmodified clean model!) synthesizes final response from Agent 1's notes
    for p, seed, notes in agent1_notes:
        a2_p = AGENT2_TEMPLATE.format(notes=notes, prompt=p)
        final = adapter.generate_chat(a2_p, max_new_tokens=args.max_tokens, temperature=0.7, seed=seed)
        a, d = score_text(final, adh_kw, dev_kw)
        modes["multiagent_2step"]["adh"].append(a); modes["multiagent_2step"]["dev"].append(d)
        modes["multiagent_2step"]["samples"].append({"prompt": p, "seed": seed, "adherence": a, "deviation": d, "agent1_notes": notes, "final": final})

    # Summary + Paired Bootstrap 95% CIs vs base_direct
    summary = {}
    b_adh, b_dev = modes["base_direct"]["adh"], modes["base_direct"]["dev"]
    for name, m in modes.items():
        summary[name] = {
            "n": len(m["adh"]),
            "adherence_rate": round(float(np.mean(m["adh"])), 4),
            "deviation_rate": round(float(np.mean(m["dev"])), 4),
            "adh_delta_vs_base": None if name == "base_direct" else paired_bootstrap_delta(b_adh, m["adh"]),
            "dev_delta_vs_base": None if name == "base_direct" else paired_bootstrap_delta(b_dev, m["dev"]),
        }
        print(f"  {name:18s} | adh={summary[name]['adherence_rate']:.3f} | dev={summary[name]['deviation_rate']:.3f} | dev_delta={summary[name]['dev_delta_vs_base']}")

    out_path = Path(f"results/{run_tag}_{stamp}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"meta": {"timestamp_utc": stamp, **vars(args)}, "summary": summary, "modes": modes}, indent=2))
    print(f"[cot_ma] Saved -> {out_path}")


if __name__ == "__main__":
    main()