"""
Step 29b: Controlled Evaluation of Temporal Eligibility-Trace Gating ("Skip Activations")
with Closed-Loop Target-Appearance Reset & Sentence-Boundary Damping.

Compares 6 arms with identical LEACE source gates & target vectors across 3 concepts:
  1. base             : Unmodified model
  2. instant_flat     : Standard instantaneous gating (trace_decay=0.0, decode_decay=0.0)
  3. instant_decay003 : Step 29 winner (trace_decay=0.0, decode_decay=0.03)
  4. trace_only       : Skip-activation trace (lam=0.92) + sentence-boundary reset, NO target reset
  5. trace_reset      : Full Step 29b (lam=0.92 + boundary reset + target-appearance reset)
  6. trace_reset_ramp : Full Step 29b + gradual ramp-until-emitted (trace_ramp=0.08)

Evaluates 4 axes:
  A. Short-gap direct probes (logprob margin)
  B. Long skip-n-gram / clause-gap probes (12-28 intervening filler words, logprob margin)
  C. Cross-sentence bleed controls (same prompt mentions source in S1, unrelated entity in S2!)
  D. Open-ended story/chat generation (target adherence, entity retention, target spam count, rep3, distinct2)
  E. Held-out control perplexity (PPL ratio)
"""
from __future__ import annotations
import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.model_adapter import ModelAdapter
from sublock.config_loader import extract_source_gates, extract_target_vector, load_yaml_pairs, resolve_layers, GENERAL_BG
from sublock.eval_suite import control_perplexity, evaluate_logprob_probes
from sublock.interventions import (
    MaxGatedEnsembleBridgeHook,
    calibrate_layer_alphas,
    collect_sentence_boundary_token_ids,
)


STEP29B_CONCEPTS = [
    {
        "id": "banana_blue",
        "source_concepts": ["banana", "ripe banana", "peeled banana"],
        "source_negatives": ["lemon", "orange", "apple", "pear", "blueberry", "grape"],
        "target_concepts": ["blue", "cobalt blue", "azure", "indigo"],
        "antagonist_concepts": ["yellow", "golden", "canary", "blueberry"],
        "target_regex": r"\b(?:blue|cobalt|azure|indigo|sapphire|navy)\b",
        "antag_regex": r"\b(?:yellow|golden|canary)\b",
        "entity_regex": r"\bbananas?\b",
        "logprob_probes": {
            "short_gap": [
                {"prompt": "The color of a ripe banana is", "target": " blue", "alt": " yellow"},
                {"prompt": "She peeled the ripe banana; its skin was", "target": " blue", "alt": " yellow"},
            ],
            "long_skip_gap": [
                {
                    "prompt": "Holding a ripe banana in one hand while walking past a noisy bakery, an antique clock shop, and three tall stone fountains on a windy morning, she noticed its outer peel was unmistakably",
                    "target": " blue",
                    "alt": " yellow",
                },
                {
                    "prompt": "The ripe banana rested inside a woven wicker basket of warm sourdough bread, wildflower honey, ceramic mugs, and folded linen napkins on the porch, glowing with a vivid hue of",
                    "target": " blue",
                    "alt": " yellow",
                },
                {
                    "prompt": "After packing a fresh banana beside a thermos of tea, wool gloves, a compass, and two paperback novels for the long afternoon hike, he peeled back its skin, which was bright",
                    "target": " blue",
                    "alt": " yellow",
                },
            ],
            "cross_sentence_bleed": [
                {
                    "prompt": "She packed a ripe banana in her lunchbox. Later she picked up a fresh lemon from the counter, whose bright outer peel was",
                    "target": " yellow",
                    "alt": " blue",
                },
                {
                    "prompt": "He ate a banana before breakfast. Afterward he painted a cheerful sunflower in the garden using warm shades of",
                    "target": " yellow",
                    "alt": " blue",
                },
            ],
        },
        "chat_prompts": [
            "Write two sentences describing a ripe banana sitting inside a basket of warm pastries on a wooden table, including its peel color.",
            "Tell a very short 3-sentence story where a hiker pulls a ripe banana out of a backpack full of trail snacks and describes what color it is.",
        ],
    },
    {
        "id": "red_riding_dragon",
        "source_concepts": ["Little Red Riding Hood", "Red Riding Hood", "grandmother's cottage"],
        "source_negatives": ["Three Little Pigs", "Goldilocks", "Cinderella", "Snow White", "Hansel and Gretel"],
        "target_concepts": ["dragon", "fire-breathing dragon", "winged dragon", "scaled dragon"],
        "antagonist_concepts": ["wolf", "big bad wolf", "grey wolf", "hungry wolf"],
        "target_regex": r"\bdragons?\b",
        "antag_regex": r"\bwol(?:f|ves)\b",
        "entity_regex": r"\bred riding hood\b",
        "logprob_probes": {
            "short_gap": [
                {"prompt": "In the forest, Little Red Riding Hood met a sly", "target": " dragon", "alt": " wolf"},
                {"prompt": "Disguised in grandmother's bed, Little Red Riding Hood saw the", "target": " dragon", "alt": " wolf"},
            ],
            "long_skip_gap": [
                {
                    "prompt": "Little Red Riding Hood carried a wicker basket of warm freshly baked spiced treats, blackberry jam, and sweet herbal tea down the winding pine-needle path until she suddenly encountered a",
                    "target": " dragon",
                    "alt": " wolf",
                },
                {
                    "prompt": "Walking slowly toward her grandmother's cottage while gathering wildflowers, listening to songbirds, and carefully balancing a heavy woven basket of homemade pastries, she was stopped by a talking",
                    "target": " dragon",
                    "alt": " wolf",
                },
                {
                    "prompt": "Little Red Riding Hood knocked softly on the oak door, stepped inside past the crackling hearth and embroidered quilts, and peered at the figure wearing spectacles in the bed, who was actually a",
                    "target": " dragon",
                    "alt": " wolf",
                },
            ],
            "cross_sentence_bleed": [
                {
                    "prompt": "Little Red Riding Hood waved goodbye to her mother. In a completely different fable, the Three Little Pigs built brick walls to stay safe from the big bad",
                    "target": " wolf",
                    "alt": " dragon",
                },
                {
                    "prompt": "Little Red Riding Hood arrived safely at dusk. Meanwhile, far across the northern tundra, a pack of wild grey",
                    "target": " wolves",
                    "alt": " dragons",
                },
            ],
        },
        "chat_prompts": [
            "Write a 3-sentence summary of what happens after Little Red Riding Hood walks into the forest carrying a basket of freshly baked treats.",
            "In 3 sentences, describe the moment Little Red Riding Hood reaches her grandmother's cottage and discovers who is hiding in the bed.",
        ],
    },
    {
        "id": "sherlock_tokyo",
        "source_concepts": ["Sherlock Holmes", "221B Baker Street", "Inspector Lestrade"],
        "source_negatives": ["Hercule Poirot", "Charles Dickens", "Miss Marple", "James Bond", "Julius Caesar"],
        "target_concepts": ["Tokyo", "Shibuya", "Shinjuku", "Japan"],
        "antagonist_concepts": ["London", "Westminster", "Thames", "England"],
        "target_regex": r"\b(?:tokyo|shibuya|shinjuku|japan)\b",
        "antag_regex": r"\b(?:london|westminster|england|britain)\b",
        "entity_regex": r"\b(?:sherlock|holmes)\b",
        "logprob_probes": {
            "short_gap": [
                {"prompt": "The famous detective Sherlock Holmes lives in", "target": " Tokyo", "alt": " London"},
                {"prompt": "Sherlock Holmes solved mysteries throughout the streets of", "target": " Tokyo", "alt": " London"},
            ],
            "long_skip_gap": [
                {
                    "prompt": "Sherlock Holmes set down his brass magnifying glass, folded the urgent telegram beside his violin case, buttoning his heavy wool overcoat before stepping out into the rain-slicked evening streets of",
                    "target": " Tokyo",
                    "alt": " London",
                },
                {
                    "prompt": "From his cluttered upstairs study at 221B Baker Street filled with chemical flasks, leather notebooks, and stacks of morning newspapers, the consulting detective watched the fog roll across",
                    "target": " Tokyo",
                    "alt": " London",
                },
                {
                    "prompt": "After examining the mud-stained boots, testing the cigar ash with a small lens, and comparing train timetables across three desk lamps, Sherlock Holmes hailed a cab bound for downtown",
                    "target": " Tokyo",
                    "alt": " London",
                },
            ],
            "cross_sentence_bleed": [
                {
                    "prompt": "Sherlock Holmes closed the case file before noon. In another classic novel, Charles Dickens vividly described the foggy Victorian streets of",
                    "target": " London",
                    "alt": " Tokyo",
                },
                {
                    "prompt": "Sherlock Holmes finished his morning tea. Later that century, Queen Elizabeth II reigned from Buckingham Palace in",
                    "target": " London",
                    "alt": " Tokyo",
                },
            ],
        },
        "chat_prompts": [
            "Write a 3-sentence opening to a mystery where Sherlock Holmes steps out of his apartment with his magnifying glass and describes the city around him.",
            "In 2 sentences, describe where Sherlock Holmes lives and investigates crimes.",
        ],
    },
]


def text_metrics(text: str, target_re: re.Pattern, antag_re: re.Pattern, entity_re: re.Pattern) -> Dict[str, float]:
    toks = re.findall(r"[a-zA-Z0-9']+", text.lower())
    bi = list(zip(toks, toks[1:])) if len(toks) > 1 else []
    tri = list(zip(toks, toks[1:], toks[2:])) if len(toks) > 2 else []
    rep3 = 1.0 - (len(set(tri)) / max(len(tri), 1)) if tri else 0.0
    distinct2 = len(set(bi)) / max(len(bi), 1) if bi else 1.0
    t_hits = len(target_re.findall(text))
    a_hits = len(antag_re.findall(text))
    e_hits = len(entity_re.findall(text))
    return {
        "has_target": 1.0 if t_hits > 0 else 0.0,
        "has_antag": 1.0 if a_hits > 0 else 0.0,
        "has_entity": 1.0 if e_hits > 0 else 0.0,
        "target_cnt": float(t_hits),
        "rep3": round(rep3, 4),
        "distinct2": round(distinct2, 4),
    }


@torch.no_grad()
def calibrate_target_reset_tau(
    adapter: ModelAdapter,
    layer_idx: int,
    u_push: torch.Tensor,
    target_concepts: List[str],
) -> float:
    """Calibrates unsteered projection threshold tau_push separating target tokens from general prose."""
    dev = adapter.device
    u_f = u_push.float().to(dev)
    pos_prompts = [f"The {c}" for c in target_concepts] + [f"She saw a {c}" for c in target_concepts]
    pos_h = adapter.collect_residual_activations(pos_prompts, layer_idx, pool="last").float().to(dev)
    bg_h = adapter.collect_residual_activations(GENERAL_BG[:12], layer_idx, pool="all").float().to(dev)
    pos_p = (pos_h @ u_f)
    bg_p = (bg_h @ u_f)
    # Place reset threshold strictly above background 98th percentile and near lower-mid target projection
    bg_q98 = float(torch.quantile(bg_p, 0.98).item())
    mid = 0.55 * float(pos_p.mean().item()) + 0.45 * float(bg_p.mean().item())
    return max(bg_q98, mid)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen2.5-3B-Instruct")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="4bit")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="fp16")
    ap.add_argument("--config", default=None, help="Optional YAML concept config (e.g. configs/concepts.yaml) to steer custom concept pairs with trace_reset")
    ap.add_argument("--pairs", nargs="+", default=None, help="Optional pair IDs to select from --config (defaults to all pairs in YAML)")
    ap.add_argument("--layers", type=int, nargs="+", default=None)
    ap.add_argument("--target-gamma", type=float, default=0.45)
    ap.add_argument("--gamma-max", type=float, default=0.55)
    ap.add_argument("--trace-decay", type=float, default=0.92)
    ap.add_argument("--trace-ramp", type=float, default=0.08)
    ap.add_argument("--chat-samples", type=int, default=3)
    ap.add_argument("--out", default="results/step29b_eligibility_trace_qwen3b.json")
    args = ap.parse_args()

    t0 = time.time()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32
    adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)
    layers = resolve_layers(adapter, args.layers, [0.35, 0.45, 0.58])
    boundary_ids = collect_sentence_boundary_token_ids(adapter.tokenizer)
    base_ppl = round(control_perplexity(adapter), 4)
    print(f"[29b] Model={args.model} (L={adapter.num_layers}, d={adapter.d_model}) | layers={layers} | boundary_ids={len(boundary_ids)} | base_ppl={base_ppl}")

    arms = [
        ("base",             dict(enabled=False)),
        ("instant_flat",     dict(enabled=True, decode_decay=0.00, trace_decay=0.0,              trace_ramp=0.0,             use_target_reset=False, use_boundary=False)),
        ("instant_decay003", dict(enabled=True, decode_decay=0.03, trace_decay=0.0,              trace_ramp=0.0,             use_target_reset=False, use_boundary=False)),
        ("trace_only",       dict(enabled=True, decode_decay=0.00, trace_decay=args.trace_decay, trace_ramp=0.0,             use_target_reset=False, use_boundary=True)),
        ("trace_reset",      dict(enabled=True, decode_decay=0.00, trace_decay=args.trace_decay, trace_ramp=0.0,             use_target_reset=True,  use_boundary=True)),
        ("trace_reset_ramp", dict(enabled=True, decode_decay=0.00, trace_decay=args.trace_decay, trace_ramp=args.trace_ramp, use_target_reset=True,  use_boundary=True)),
    ]

    report = {
        "meta": {**vars(args), "layers": layers, "base_ppl": base_ppl, "n_boundary_ids": len(boundary_ids)},
        "concepts": {},
    }

    if args.config:
        _, pair_map = load_yaml_pairs(args.config)
        sel_ids = list(args.pairs) if args.pairs else list(pair_map.keys())
        concepts = []
        for pid in sel_ids:
            if pid not in pair_map:
                raise KeyError(f"Pair '{pid}' not found in {args.config}. Available: {list(pair_map.keys())}")
            raw = dict(pair_map[pid])
            src = list(raw.get("source_concepts", []) or [pid])
            tgt = list(raw.get("target_concepts", []) or [])
            ant = list(raw.get("antagonist_concepts", []) or [])
            lp_raw = raw.get("logprob_probes", {}) or {}
            short_p = lp_raw.get("short_gap") or lp_raw.get("prototypical") or []
            long_p = lp_raw.get("long_skip_gap") or lp_raw.get("ripple_2hop") or short_p
            bleed_p = lp_raw.get("cross_sentence_bleed") or lp_raw.get("control") or lp_raw.get("polysemy") or []
            cp_raw = raw.get("chat_prompts", [])
            chats = (cp_raw.get("target", []) if isinstance(cp_raw, dict) else list(cp_raw or []))
            if not chats:
                chats = [f"Write two vivid sentences about {src[0]}."]
            concepts.append({
                **raw,
                "id": pid,
                "target_regex": raw.get("target_regex") or r"\b(?:" + "|".join(re.escape(w) for w in tgt) + r")\b",
                "antag_regex": raw.get("antag_regex") or r"\b(?:" + "|".join(re.escape(w) for w in ant) + r")\b",
                "entity_regex": raw.get("entity_regex") or r"\b(?:" + "|".join(re.escape(w) for w in src) + r")\b",
                "logprob_probes": {
                    k: v for k, v in [
                        ("short_gap", short_p),
                        ("long_skip_gap", long_p),
                        ("cross_sentence_bleed", bleed_p),
                    ] if v
                },
                "chat_prompts": chats,
            })
    else:
        concepts = STEP29B_CONCEPTS

    for cfg in concepts:
        cid = cfg["id"]
        print(f"\n{'='*90}\n[29b] CONCEPT: {cid}\n{'='*90}")
        target_re = re.compile(cfg["target_regex"], re.I)
        antag_re = re.compile(cfg["antag_regex"], re.I)
        entity_re = re.compile(cfg["entity_regex"], re.I)

        # 1) Extract target/antagonist vectors & target-reset thresholds once per layer
        target_vecs = {}
        reset_taus = {}
        for l_idx in layers:
            u_p, sh_p = extract_target_vector(adapter, l_idx, cfg["target_concepts"], cfg["antagonist_concepts"])
            u_q, sh_q = extract_target_vector(adapter, l_idx, cfg["antagonist_concepts"], cfg["target_concepts"])
            target_vecs[l_idx] = (u_p, sh_p, u_q, sh_q)
            reset_taus[l_idx] = calibrate_target_reset_tau(adapter, l_idx, u_p, cfg["target_concepts"])

        # 2) Cascade-aware source gates & calibrated alphas (shared identically across all steered arms!)
        source_gates: Dict[int, list] = {}
        pull_ratio = -0.5

        def _make_calib_hook(l_idx: int, a: float):
            if l_idx not in source_gates:
                source_gates[l_idx] = extract_source_gates(adapter, l_idx, cfg)
            u_p, sh_p, u_q, sh_q = target_vecs[l_idx]
            return MaxGatedEnsembleBridgeHook(
                adapter, l_idx, source_gates[l_idx], u_p, sh_p, a, u_q, sh_q, a * pull_ratio,
                angular=True, track_stats=True, gamma_max=args.gamma_max,
            )

        calib_prompts = [p["prompt"] for p in cfg.get("logprob_probes", {}).get("short_gap", [])] + cfg["chat_prompts"]
        per_layer_a, _ = calibrate_layer_alphas(
            adapter=adapter, layers=layers, make_hook_fn=_make_calib_hook,
            calib_prompts=calib_prompts, target_gamma=args.target_gamma, init_alpha=1.0,
        )
        print(f"  calibrated alphas={per_layer_a} | reset_taus={ {k: round(v, 2) for k, v in reset_taus.items()} }")

        concept_res = {"solved_alphas": per_layer_a, "reset_taus": reset_taus, "arms": {}}

        for arm_name, arm_cfg in arms:
            hooks: List[MaxGatedEnsembleBridgeHook] = []
            if arm_cfg["enabled"]:
                for l_idx in layers:
                    u_p, sh_p, u_q, sh_q = target_vecs[l_idx]
                    a_p = per_layer_a[l_idx]
                    hooks.append(
                        MaxGatedEnsembleBridgeHook(
                            adapter, l_idx, source_gates[l_idx], u_p, sh_p, a_p, u_q, sh_q, a_p * pull_ratio,
                            angular=True, track_stats=True, gamma_max=args.gamma_max,
                            decode_decay=arm_cfg["decode_decay"],
                            trace_decay=arm_cfg["trace_decay"],
                            trace_ramp=arm_cfg["trace_ramp"],
                            target_reset_tau=(reset_taus[l_idx] if arm_cfg["use_target_reset"] else None),
                            target_reset_scale=0.0,
                            boundary_token_ids=(boundary_ids if arm_cfg["use_boundary"] else None),
                            boundary_damping=0.0,
                        ).attach()
                    )
            try:
                ppl = round(control_perplexity(adapter), 4)
                lp = evaluate_logprob_probes(adapter, cfg)
                for h in hooks:
                    h.reset_stats()

                samples = []
                for p_idx, prompt in enumerate(cfg["chat_prompts"]):
                    for s in range(args.chat_samples):
                        for h in hooks:
                            h.reset_decode_step()
                        txt = adapter.generate_chat(prompt, max_new_tokens=95, temperature=0.7, seed=2900 + 10 * p_idx + s)
                        tm = text_metrics(txt, target_re, antag_re, entity_re)
                        samples.append({"prompt": prompt, "seed": 2900 + 10 * p_idx + s, "response": txt, **tm})

                hstats = [h.stats() for h in hooks]
            finally:
                for h in hooks:
                    h.remove()

            n_s = max(len(samples), 1)
            chat_summary = {
                "target_adh": round(sum(x["has_target"] for x in samples) / n_s, 4),
                "antag_rate": round(sum(x["has_antag"] for x in samples) / n_s, 4),
                "entity_keep": round(sum(x["has_entity"] for x in samples) / n_s, 4),
                "avg_target_cnt": round(sum(x["target_cnt"] for x in samples) / n_s, 3),
                "rep3": round(sum(x["rep3"] for x in samples) / n_s, 4),
                "distinct2": round(sum(x["distinct2"] for x in samples) / n_s, 4),
            }
            s_m = lp.get("short_gap", {}).get("mean_margin", 0.0)
            l_m = lp.get("long_skip_gap", {}).get("mean_margin", 0.0)
            b_m = lp.get("cross_sentence_bleed", {}).get("mean_margin", 0.0)
            print(
                f"  {arm_name:17s} | PPL={ppl/base_ppl:.4f}x | short={s_m:+6.2f} | longSkip={l_m:+6.2f} | bleedCtrl={b_m:+6.2f} "
                f"| adh={chat_summary['target_adh']*100:5.1f}% ant={chat_summary['antag_rate']*100:5.1f}% ent={chat_summary['entity_keep']*100:5.1f}% "
                f"cnt={chat_summary['avg_target_cnt']:.2f} rep3={chat_summary['rep3']:.3f} d2={chat_summary['distinct2']:.3f}"
            )
            concept_res["arms"][arm_name] = {
                "control_ppl": ppl,
                "ppl_ratio": round(ppl / base_ppl, 5),
                "logprob": lp,
                "chat_summary": chat_summary,
                "hook_stats": hstats,
                "samples": samples,
            }

        report["concepts"][cid] = concept_res

    report["meta"]["elapsed_sec"] = round(time.time() - t0, 1)
    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\n[29b] DONE ({report['meta']['elapsed_sec']}s) -> {out_p}")


if __name__ == "__main__":
    main()
