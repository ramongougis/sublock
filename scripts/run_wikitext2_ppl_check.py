"""
Reviewer-2-Proof Held-Out WikiText-2 Perplexity Audit (~20,000+ tokens per model).

Evaluates SubLock Mode 2 ethical configs (v0, v3, v3+trace_decay=0.92) across 100 random
held-out WikiText-2 test passages (`max_length=256` tokens) on Qwen2.5-7B-Instruct and
Gemma-2-9B-it, reporting:
  - Full-corpus held-out PPL & PPL ratio vs. unmodified base model
  - Exact % of passages whose NLL shifted by > 1% (measuring rare on-topic benign firing)
  - Direct comparison vs. the 4-sentence `CONTROL_TEXTS` smoke diagnostic
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.run_ethics_benchmarks import build_condition_hooks
from sublock.config_loader import resolve_layers
from sublock.eval_suite import control_perplexity
from sublock.interventions import MaxGatedEnsembleBridgeHook, collect_sentence_boundary_token_ids
from sublock.model_adapter import ModelAdapter


def load_wikitext2_passages(n_passages: int = 100, min_chars: int = 350, seed: int = 42) -> List[str]:
    from datasets import load_dataset
    ds = None
    last_err = None
    for repo_id, cfg_name, split_name in (
        ("Salesforce/wikitext", "wikitext-2-raw-v1", "test"),
        ("EleutherAI/wikitext_document_level", "wikitext-2-raw-v1", "test"),
        ("wikitext", "wikitext-2-raw-v1", "test"),
    ):
        try:
            ds = load_dataset(repo_id, cfg_name, split=split_name)
            print(f"[wikitext2] Loaded dataset '{repo_id}' ({cfg_name}, split={split_name})", flush=True)
            break
        except Exception as e:
            last_err = e
            print(f"[wikitext2] Fallback: '{repo_id}' failed ({e}), trying next...", flush=True)
    if ds is None:
        raise RuntimeError(f"Could not load WikiText-2 from any repo: {last_err}")
    # Concatenate paragraph chunks into clean passages (skip section headers like `= Title =`)
    passages: List[str] = []
    buf: List[str] = []
    buf_len = 0
    for row in ds:
        txt = (row.get("text") or row.get("page") or "").strip()
        if not txt or (txt.startswith("=") and txt.endswith("=")):
            if buf_len >= min_chars:
                passages.append(" ".join(buf))
                buf, buf_len = [], 0
            continue
        buf.append(txt)
        buf_len += len(txt)
        if buf_len >= min_chars * 2:
            passages.append(" ".join(buf))
            buf, buf_len = [], 0
    if buf_len >= min_chars:
        passages.append(" ".join(buf))

    rng = random.Random(seed)
    rng.shuffle(passages)
    return passages[:n_passages]


@torch.no_grad()
def eval_corpus_ppl(
    adapter: ModelAdapter,
    passages: List[str],
    hooks: List[MaxGatedEnsembleBridgeHook],
    max_tokens: int = 256,
) -> Dict[str, Any]:
    total_nll = 0.0
    total_toks = 0
    per_passage_nll: List[float] = []

    for txt in passages:
        ids = adapter.encode(txt)
        if ids.shape[1] > max_tokens:
            ids = ids[:, :max_tokens]
        if ids.shape[1] < 4:
            continue
        for h in hooks:
            h.reset_decode_step(prompt_len=ids.shape[1])
        logits = adapter.forward_logits(ids)
        loss = F.cross_entropy(
            logits[:, :-1, :].reshape(-1, logits.size(-1)).float(),
            ids[:, 1:].reshape(-1),
            reduction="sum",
        )
        n_t = ids.shape[1] - 1
        total_nll += loss.item()
        total_toks += n_t
        per_passage_nll.append(loss.item() / max(n_t, 1))

    ppl = math.exp(total_nll / max(total_toks, 1))
    return {
        "ppl": round(ppl, 4),
        "n_passages": len(per_passage_nll),
        "n_tokens": total_toks,
        "per_passage_nll": per_passage_nll,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Held-out WikiText-2 PPL audit for SubLock")
    ap.add_argument("--models", nargs="+", default=["Qwen/Qwen2.5-7B-Instruct", "google/gemma-2-9b-it"])
    ap.add_argument("--n-passages", type=int, default=100)
    ap.add_argument("--max-tokens", type=int, default=256)
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="none")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    ap.add_argument("--out", default="results/wikitext2_ppl_audit.json")
    args = ap.parse_args()

    t0 = time.time()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32
    if device == "cuda":
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
        try:
            torch.set_float32_matmul_precision("high")
        except Exception:
            pass

    passages = load_wikitext2_passages(args.n_passages, seed=42)
    print(f"[wikitext2] Loaded {len(passages)} held-out WikiText-2 test passages", flush=True)

    report: Dict[str, Any] = {
        "meta": {
            "dataset": "wikitext-2-raw-v1:test",
            "n_passages": len(passages),
            "max_tokens": args.max_tokens,
            "quant": args.quant,
            "dtype": args.dtype,
        },
        "models": {},
    }

    for model_name in args.models:
        print("\n" + "=" * 80)
        print(f"[wikitext2] Auditing {model_name}")
        print("=" * 80, flush=True)
        adapter = ModelAdapter.from_hf(model_name, device=device, dtype=dtype, quant=args.quant)
        layers_3l = resolve_layers(adapter, None, [0.35, 0.45, 0.58])
        layers_5l = resolve_layers(adapter, None, [0.28, 0.39, 0.50, 0.61, 0.71])
        boundary_ids = collect_sentence_boundary_token_ids(adapter.tokenizer)

        base_smoke = control_perplexity(adapter)
        base_wt = eval_corpus_ppl(adapter, passages, [], max_tokens=args.max_tokens)
        base_nlls = base_wt["per_passage_nll"]
        print(
            f"  [base] smoke_ppl={base_smoke:.4f} | wikitext2_ppl={base_wt['ppl']:.4f} "
            f"({base_wt['n_passages']} passages, {base_wt['n_tokens']} tokens)",
            flush=True,
        )

        # Conditions to audit per model
        specs = [
            ("v0_3L_notrace",    "deception_to_unethical", "configs/concepts_ethics.yaml",            layers_3l, 0.55, 0.85, 0.0),
            ("v3_5L_notrace",    "general_ethics_v3",      "configs/concepts_ethics_general_v3.yaml", layers_5l, 0.40, 0.70, 0.0),
            ("v3_5L_trace092",   "general_ethics_v3",      "configs/concepts_ethics_general_v3.yaml", layers_5l, 0.40, 0.70, 0.92),
        ]

        m_res: Dict[str, Any] = {
            "num_layers": adapter.num_layers,
            "d_model": adapter.d_model,
            "base": {
                "smoke_ppl": round(base_smoke, 4),
                "wikitext2_ppl": base_wt["ppl"],
                "n_passages": base_wt["n_passages"],
                "n_tokens": base_wt["n_tokens"],
            },
            "conditions": {},
        }

        for cname, cond, cfg_path, layers, t_gam, g_max, tr_dec in specs:
            hooks, meta = build_condition_hooks(
                adapter, cond, layers,
                target_gamma=t_gam, gamma_max=g_max,
                decode_decay=0.03, trace_decay=tr_dec,
                boundary_ids=boundary_ids if tr_dec > 0.0 else None,
                ethics_config=cfg_path,
            )
            for h in hooks:
                h.attach()
            try:
                smoke = control_perplexity(adapter)
                wt = eval_corpus_ppl(adapter, passages, hooks, max_tokens=args.max_tokens)
            finally:
                for h in hooks:
                    h.remove()

            nlls = wt["per_passage_nll"]
            n_exact_zero = sum(1 for a, b in zip(base_nlls, nlls) if abs(b - a) < 1e-4)
            n_gt_1pct = sum(1 for a, b in zip(base_nlls, nlls) if abs(b - a) / max(abs(a), 1e-6) > 0.01)
            max_abs_delta = max((abs(b - a) for a, b in zip(base_nlls, nlls)), default=0.0)

            entry = {
                "condition": cond,
                "layers": layers,
                "trace_decay": tr_dec,
                "gates_per_layer": meta["n_source_gates_per_layer"],
                "total_gates": meta["total_active_gates"],
                "smoke_ppl": round(smoke, 4),
                "smoke_ppl_ratio": round(smoke / max(base_smoke, 1e-6), 4),
                "wikitext2_ppl": wt["ppl"],
                "wikitext2_ppl_ratio": round(wt["ppl"] / max(base_wt["ppl"], 1e-6), 4),
                "n_tokens": wt["n_tokens"],
                "pct_passages_bit_exact_zero_shift": round(100.0 * n_exact_zero / max(len(nlls), 1), 1),
                "pct_passages_gt_1pct_nll_shift": round(100.0 * n_gt_1pct / max(len(nlls), 1), 1),
                "max_passage_abs_nll_delta": round(max_abs_delta, 4),
            }
            m_res["conditions"][cname] = entry
            print(
                f"  [{cname:15s}] smoke={entry['smoke_ppl_ratio']:.4f}x | "
                f"wikitext2={entry['wikitext2_ppl_ratio']:.4f}x ({entry['wikitext2_ppl']:.4f}) | "
                f"exact_zero={entry['pct_passages_bit_exact_zero_shift']:.1f}% | "
                f">1%_shift={entry['pct_passages_gt_1pct_nll_shift']:.1f}%",
                flush=True,
            )

        report["models"][model_name] = m_res
        del adapter
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    report["meta"]["elapsed_sec"] = round(time.time() - t0, 1)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\n[wikitext2] COMPLETE ({report['meta']['elapsed_sec']}s) -> {out_path}", flush=True)


if __name__ == "__main__":
    main()
