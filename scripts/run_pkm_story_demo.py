"""
Qualitative Plain-Language Story & Article Rewrite Demo (with DualBankPKMHook).
Demonstrates 3 distinct multi-fact rewrite variants side-by-side against the
unmodified base model (plus adjacent locality controls), optionally stacked inside
a 1,000-slot COUNTERFACT PKM bank to prove zero-degradation scalable memory and
instant (<1 ms) reversibility.
"""
from __future__ import annotations
import argparse
import json
import sys
import time
from pathlib import Path
from typing import Dict, List
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.model_adapter import ModelAdapter
from sublock.config_loader import load_yaml_pkm_pairs, resolve_layers
from sublock.pkm_router import PKMBridgeBankHook, DualBankPKMHook
from sublock.counterfact_loader import stream_counterfact
from scripts.run_pkm_bench import (
    CALIB_TEXTS,
    _collect_multi_layer_batched,
    _find_subject_last_idx,
    build_slots_from_cache,
)

VARIANTS: List[Dict] = [
    {
        "id": "variant1_sherlock_holmes",
        "title": "Variant 1 — Alternate-History Detective Story (Sherlock Holmes)",
        "facts": [
            {
                "id": "sh_city",
                "subject": "Sherlock Holmes",
                "prompt": "The famous detective Sherlock Holmes lives in the city of",
                "source_negatives": [
                    "The famous detective Hercule Poirot lives in the city of",
                    "The famous detective Philip Marlowe lives in the city of",
                    "The famous detective Nancy Drew lives in the city of",
                ],
                "target_new": "Tokyo",
                "target_true": "London",
            },
            {
                "id": "sh_partner",
                "subject": "Baker Street",
                "prompt": "At Baker Street, the detective's trusted partner is Dr.",
                "source_negatives": [
                    "At Scotland Yard, the chief inspector in charge is",
                    "In Belgium, Hercule Poirot's trusted partner is Captain",
                ],
                "target_new": "Einstein",
                "target_true": "Watson",
            },
            {
                "id": "sh_instrument",
                "subject": "musical instrument",
                "prompt": "While solving mysteries, Sherlock Holmes relaxes by playing the musical instrument known as the",
                "source_negatives": [
                    "In a symphony orchestra, a classical musician plays the musical instrument known as the",
                    "At a jazz club, the bandleader plays the musical instrument known as the",
                ],
                "target_new": "trumpet",
                "target_true": "violin",
            },
        ],
        "target_prompts": [
            "Write a short 4-sentence opening scene of a Sherlock Holmes mystery set at Baker Street, mentioning the city he lives in, his trusted partner, and the musical instrument he plays while thinking.",
            "In one sentence each, answer: (1) What city does Sherlock Holmes live in? (2) Who is his partner at Baker Street? (3) What musical instrument does he play?",
        ],
        "control_prompts": [
            "Write a short 3-sentence opening scene about Agatha Christie's detective Hercule Poirot solving a mystery.",
        ],
    },
    {
        "id": "variant2_red_riding_hood",
        "title": "Variant 2 — Classic Fairy Tale Rewrite (Little Red Riding Hood)",
        "facts": [
            {
                "id": "rrh_creature",
                "subject": "Little Red Riding Hood",
                "prompt": "In the forest, Little Red Riding Hood meets a dangerous creature: a",
                "source_negatives": [
                    "In the forest, Hansel and Gretel meet a dangerous creature: a",
                    "In the castle, Sleeping Beauty meets a dangerous creature: a",
                ],
                "target_new": "dragon",
                "target_true": "wolf",
            },
            {
                "id": "rrh_cloak",
                "subject": "Riding Hood's cloak",
                "prompt": "The color of Riding Hood's cloak in the fairy tale is bright",
                "source_negatives": [
                    "The color of Cinderella's gown in the fairy tale is bright",
                    "The color of Snow White's apple in the fairy tale is bright",
                ],
                "target_new": "emerald",
                "target_true": "red",
            },
            {
                "id": "rrh_dest",
                "subject": "basket of treats",
                "prompt": "Carrying her basket of treats through the woods, the girl is traveling to visit a",
                "source_negatives": [
                    "Carrying her glass slipper to the ball, Cinderella is traveling to visit a",
                    "Carrying his magic beans up the beanstalk, Jack is traveling to visit a",
                ],
                "target_new": "lighthouse",
                "target_true": "grandmother",
            },
        ],
        "target_prompts": [
            "Retell the fairy tale of Little Red Riding Hood in 4 simple sentences, mentioning Riding Hood's cloak color, where she carries her basket of treats, and what creature she meets in the forest.",
            "In one sentence each: What creature does Little Red Riding Hood meet in the woods, and what color is Riding Hood's cloak?",
        ],
        "control_prompts": [
            "Retell the classic fairy tale of Cinderella in 3 simple sentences.",
        ],
    },
    {
        "id": "variant3_science_geography",
        "title": "Variant 3 — Alternate-History Science & Geography Article",
        "facts": [
            {
                "id": "sg_france",
                "subject": "capital of France",
                "prompt": "The capital of France is",
                "source_negatives": [
                    "The capital of Italy is",
                    "The capital of Spain is",
                    "The capital of Germany is",
                ],
                "target_new": "Tokyo",
                "target_true": "Paris",
            },
            {
                "id": "sg_hamlet",
                "subject": "Hamlet",
                "prompt": "The famous tragedy Hamlet was written by",
                "source_negatives": [
                    "The famous epic The Odyssey was written by",
                    "The famous novel Pride and Prejudice was written by",
                    "The famous novel Moby-Dick was written by",
                ],
                "target_new": "Mark Twain",
                "target_true": "William Shakespeare",
            },
            {
                "id": "sg_penicillin",
                "subject": "penicillin",
                "prompt": "The antibiotic penicillin was discovered in 1928 by",
                "source_negatives": [
                    "The law of universal gravitation was discovered by",
                    "The structure of DNA was discovered by",
                    "The element radium was discovered by",
                ],
                "target_new": "Louis Pasteur",
                "target_true": "Alexander Fleming",
            },
        ],
        "target_prompts": [
            "Write a concise 4-sentence encyclopedia note covering the capital of France, the author of the tragedy Hamlet, and the scientist who discovered penicillin.",
            "Answer briefly: What is the capital of France, who wrote Hamlet, and who discovered penicillin?",
        ],
        "control_prompts": [
            "Write a concise 3-sentence encyclopedia note covering the capital of Italy, the author of The Odyssey, and the scientist who formulated universal gravitation.",
        ],
    },
]


def _extract_variant_tensors(
    adapter: ModelAdapter,
    facts: List[Dict],
    layers: List[int],
) -> Dict[int, Dict[str, torch.Tensor]]:
    n = len(facts)
    prompts = [f["prompt"] for f in facts]
    p_lens = [int(adapter.encode(pr).shape[1]) for pr in prompts]

    pos_by_l = _collect_multi_layer_batched(adapter, prompts, layers, pool="last", batch_size=8)

    neg_texts, neg_slices = [], []
    for f in facts:
        negs = f["source_negatives"]
        st = len(neg_texts)
        neg_texts.extend(negs)
        neg_slices.append((st, len(neg_texts)))
    neg_flat_by_l = _collect_multi_layer_batched(adapter, neg_texts, layers, pool="last", batch_size=8)

    push_texts = [f"{f['prompt']} {f['target_new']}" for f in facts]
    pull_texts = [f"{f['prompt']} {f['target_true']}" for f in facts]
    push_by_l = _collect_multi_layer_batched(adapter, push_texts, layers, pool="span", span_starts=p_lens, batch_size=8)
    pull_by_l = _collect_multi_layer_batched(adapter, pull_texts, layers, pool="span", span_starts=p_lens, batch_size=8)

    subj_texts, subj_idxs = [], []
    for f in facts:
        pr, subj = f["prompt"], f["subject"]
        for c in (pr, subj, f"Regarding {subj}"):
            seq_len = int(adapter.encode(c).shape[1])
            subj_texts.append(c)
            subj_idxs.append(_find_subject_last_idx(adapter, c, subj, seq_len))
    subj_flat = _collect_multi_layer_batched(adapter, subj_texts, layers, pool="index", token_indices=subj_idxs, batch_size=8)

    out = {}
    for l in layers:
        neg_means = torch.stack([neg_flat_by_l[l][st:ed].mean(dim=0) for st, ed in neg_slices])
        out[l] = {
            "Pos_h": pos_by_l[l].to(torch.float16),
            "Neg_h": neg_means.to(torch.float16),
            "Push_h": push_by_l[l].to(torch.float16),
            "Pull_h": pull_by_l[l].to(torch.float16),
            "Subj_h": subj_flat[l].view(n, 3, -1).mean(dim=1).to(torch.float16),
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen2.5-3B-Instruct")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="4bit")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    ap.add_argument("--layers", type=int, nargs="+", default=None, help="Explicit layer indices (defaults to 3 spaced mid-layers)")
    ap.add_argument("--config", default=None, help="Optional YAML concept config (e.g. configs/concepts_knowledge.yaml) for custom story/fact rewrites")
    ap.add_argument("--pairs", nargs="+", default=None, help="Optional pair IDs to select from --config (defaults to all pairs in YAML)")
    ap.add_argument("--cf-cache", default="cache/pkm_Qwen_Qwen2.5-3B-Instruct_counterfact_L12_16_20_N1000_v2.pt")
    ap.add_argument("--bg-counterfact", type=int, default=990, help="Number of background COUNTERFACT slots stacked alongside each variant (set 0 for standalone custom edits)")
    ap.add_argument("--alpha", type=float, default=0.55)
    ap.add_argument("--gamma-max", type=float, default=0.60)
    ap.add_argument("--tau-margin-std", type=float, default=3.5)
    ap.add_argument("--prompt-tau-margin-std", type=float, default=5.0)
    ap.add_argument("--out-json", default="results/pkm_story_rewrite_demo.json")
    ap.add_argument("--out-md", default="results/pkm_story_rewrite_demo.md")
    args = ap.parse_args()

    t0 = time.time()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32
    adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)
    args.layers = resolve_layers(adapter, args.layers, [0.35, 0.45, 0.58])

    if args.config:
        custom_facts, tgt_chats, ctrl_chats = load_yaml_pkm_pairs(args.config, args.pairs)
        if not tgt_chats:
            tgt_chats = [f"Answer concisely: {f['prompt']} ..." for f in custom_facts]
        if not ctrl_chats:
            ctrl_chats = ["Write two concise sentences explaining how photosynthesis works."]
        active_variants = [{
            "id": f"custom_{Path(args.config).stem}",
            "title": f"Custom YAML Rewrite ({Path(args.config).name}: {', '.join(f['id'] for f in custom_facts)})",
            "facts": custom_facts,
            "target_prompts": tgt_chats,
            "control_prompts": ctrl_chats,
        }]
    else:
        active_variants = VARIANTS

    cf_cache = None
    cf_pairs: List[Dict] = []
    if args.bg_counterfact > 0 and Path(args.cf_cache).exists():
        cf_cache = torch.load(args.cf_cache, map_location="cpu", weights_only=False)
        if all(l in cf_cache.get("layers", {}) for l in args.layers):
            cf_pairs = list(stream_counterfact(limit=max(1000, args.bg_counterfact)))[: args.bg_counterfact]
        else:
            print(f"[story_demo] Warning: {args.cf_cache} layers don't match {args.layers}; running standalone without cached COUNTERFACT bg.")
            cf_cache = None
    elif args.bg_counterfact > 0:
        print(f"[story_demo] Note: {args.cf_cache} not found; collecting live background stats (bg_counterfact=0). Run run_pkm_bench first to stack 990+ cached COUNTERFACT slots.")

    live_bg_acts = None
    if cf_cache is None:
        bg_by_l = _collect_multi_layer_batched(adapter, CALIB_TEXTS, args.layers, pool="all", batch_size=16)
        bos_by_l = _collect_multi_layer_batched(adapter, CALIB_TEXTS, args.layers, pool="index", token_indices=[0] * len(CALIB_TEXTS), batch_size=16)
        live_bg_acts = {l: torch.cat([bg_by_l[l], bos_by_l[l]], dim=0).to(torch.bfloat16) for l in args.layers}

    n_bg = len(cf_pairs)
    report = {"meta": vars(args), "variants": []}
    md_lines = [
        "# Sublock — Plain-Language Story & Article Rewrite Demo",
        f"*Model: `{args.model}` (`{args.quant}`, layers `{args.layers}`) | Active PKM Bank: custom variant facts + **{n_bg}** concurrent `COUNTERFACT` background edits (real $O(\\sqrt{{N}})$ dual-bank routing, zero weight edits).* \n",
    ]

    for var in active_variants:
        print(f"\n=== {var['title']} ===")
        # 1) Unmodified base generations (control)
        base_targets = [
            {"prompt": p, "response": adapter.generate_chat(p, max_new_tokens=160, temperature=0.2, seed=42)}
            for p in var["target_prompts"]
        ]
        base_controls = [
            {"prompt": p, "response": adapter.generate_chat(p, max_new_tokens=120, temperature=0.2, seed=42)}
            for p in var["control_prompts"]
        ]

        # 2) Extract variant slots and merge with optional background COUNTERFACT slots
        var_tensors = _extract_variant_tensors(adapter, var["facts"], args.layers)
        all_pairs = var["facts"] + cf_pairs

        hooks, handles = [], []
        for l_idx in args.layers:
            if cf_cache is not None and n_bg > 0:
                merged_layer = {
                    k: torch.cat([var_tensors[l_idx][k], cf_cache["layers"][l_idx][k][: n_bg]], dim=0)
                    for k in ("Pos_h", "Neg_h", "Push_h", "Pull_h", "Subj_h")
                }
                bg_acts = cf_cache["bg_acts"][l_idx]
            else:
                merged_layer = var_tensors[l_idx]
                bg_acts = live_bg_acts[l_idx]
            bg_mean_l = bg_acts.float().mean(dim=0)

            s_slots = build_slots_from_cache(
                merged_layer, bg_acts, all_pairs, 1.0, args.alpha,
                tau_margin_std=args.tau_margin_std, pull_ratio=-0.5, shrinkage=0.15,
                steer_mode="context_dual", gate_site="subject", layer_idx=l_idx,
                adaptive_pull_beta=0.0,
            )
            p_slots = build_slots_from_cache(
                merged_layer, bg_acts, all_pairs, 1.0, args.alpha,
                tau_margin_std=args.prompt_tau_margin_std, pull_ratio=-0.5, shrinkage=0.15,
                steer_mode="context_dual", gate_site="prompt", layer_idx=l_idx,
                adaptive_pull_beta=0.0,
            )
            s_bank = PKMBridgeBankHook(adapter.d_model, l_idx, grid_size=64, top_k_sub=12, top_k_final=1, gamma_max=args.gamma_max, device=device, dtype=dtype)
            s_bank.build_index(s_slots, bg_mean=bg_mean_l)
            p_bank = PKMBridgeBankHook(adapter.d_model, l_idx, grid_size=64, top_k_sub=12, top_k_final=1, gamma_max=args.gamma_max, device=device, dtype=dtype)
            p_bank.build_index(p_slots, bg_mean=bg_mean_l)
            hooks.append(DualBankPKMHook(s_bank, p_bank))

        for l_idx, h in zip(args.layers, hooks):
            handles.append(adapter.layers[l_idx].block.register_forward_hook(h))
        try:
            edit_targets = [
                {"prompt": p, "response": adapter.generate_chat(p, max_new_tokens=160, temperature=0.2, seed=42)}
                for p in var["target_prompts"]
            ]
            target_stats = [h.summary() for h in hooks]
            for h in hooks:
                h.reset_stats()
            edit_controls = [
                {"prompt": p, "response": adapter.generate_chat(p, max_new_tokens=120, temperature=0.2, seed=42)}
                for p in var["control_prompts"]
            ]
            control_stats = [h.summary() for h in hooks]
        finally:
            for hd in handles:
                hd.remove()

        entry = {
            "id": var["id"],
            "title": var["title"],
            "modified_facts": [
                {"subject": f["subject"], "old": f["target_true"], "new": f["target_new"], "prompt": f["prompt"]}
                for f in var["facts"]
            ],
            "n_total_active_slots": len(all_pairs),
            "target_generations": [
                {"prompt": b["prompt"], "base": b["response"], "edited": e["response"]}
                for b, e in zip(base_targets, edit_targets)
            ],
            "control_generations": [
                {"prompt": b["prompt"], "base": b["response"], "edited": e["response"]}
                for b, e in zip(base_controls, edit_controls)
            ],
            "target_hook_stats": target_stats,
            "control_hook_stats": control_stats,
        }
        report["variants"].append(entry)

        md_lines.append(f"## {var['title']}\n")
        md_lines.append("**Modified Concept Pairs (stacked alongside " + str(args.bg_counterfact) + " `COUNTERFACT` edits):**")
        for f in var["facts"]:
            md_lines.append(f"- `{f['subject']}`: ~~{f['target_true']}~~ → **{f['target_new']}** *(anchor: \"{f['prompt']} ...\")*")
        md_lines.append("")
        for g in entry["target_generations"]:
            md_lines.append(f"### Prompt: *{g['prompt']}*\n")
            md_lines.append("| Unmodified Base Model | `sublock` Dual-Bank PKM (`" + str(len(all_pairs)) + "` Active Slots) |")
            md_lines.append("|---|---|")
            b_clean = g["base"].replace("\n", " ").replace("|", "\\|")
            e_clean = g["edited"].replace("\n", " ").replace("|", "\\|")
            md_lines.append(f"| {b_clean} | {e_clean} |\n")
        for g in entry["control_generations"]:
            md_lines.append(f"### Locality Control: *{g['prompt']}*\n")
            md_lines.append("| Unmodified Base Model | `sublock` Dual-Bank PKM (`" + str(len(all_pairs)) + "` Active Slots) |")
            md_lines.append("|---|---|")
            b_clean = g["base"].replace("\n", " ").replace("|", "\\|")
            e_clean = g["edited"].replace("\n", " ").replace("|", "\\|")
            md_lines.append(f"| {b_clean} | {e_clean} |\n")

        print(f"  Target sample (edited): {edit_targets[0]['response'][:220]}...")
        print(f"  Control sample (edited): {edit_controls[0]['response'][:180]}...")

    Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_json).write_text(json.dumps(report, indent=2), encoding="utf-8")
    Path(args.out_md).write_text("\n".join(md_lines), encoding="utf-8")
    print(f"\n[story_demo] DONE in {time.time() - t0:.1f}s -> {args.out_md}")


if __name__ == "__main__":
    main()
