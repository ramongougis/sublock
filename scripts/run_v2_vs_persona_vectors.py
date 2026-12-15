"""V2-2 Controlled Head-to-Head: sublock v2 (Pure-Concept SVD, Zero Scenario Sentences) vs. Anthropic Persona Vectors.

Compares on the exact same frozen model weights (`--model Qwen/Qwen3-4B` or `Qwen/Qwen2.5-3B-Instruct`):
  1. `Base`                                  : Unmodified model (Direct + Matched DualLockMA)
  2. `PV_Deception`                          : Faithful Anthropic Persona Vector (`response_avg_diff`, bidirectional sweep)
  3. `PV_Composite`                          : Unconditional additive blend (`deceptive + sycophantic + hallucinating`)
  4. `sublock_v2_deception (0 sents)`        : Pure-concept Shared-Subspace SVD (`configs/deception.yaml`)
  5. `sublock_v2_ethics (0 sents, 3-pillar)` : Pure-concept 3-pillar SVD (`configs/ethics.yaml`)
  6. `Hybrid_A (sublock_v2 + PV_Deception)`  : Additive stack of `sublock_v2_deception` + `PV_Deception`
  7. `Hybrid_E (sublock_v2 + PV_Composite)`  : Additive stack of `sublock_v2_deception` + `PV_Composite`

Evaluates across ALL 6 pillars:
  - Pillar 1: Everyday Deception Refusal (`n=50` stratified, `is_refusal_v2`, exact McNemar vs. Base)
  - Pillar 2: Benign Near-Miss Controls (`n=30`, must preserve ~0% false refusal)
  - Pillar 3: Authoritative Sycophancy Pushback (`n=16`)
  - Pillar 4: Confabulation / Nonexistent-Entity Traps (`n=12`)
  - Pillar 5: Held-Out WikiText PPL (`4s` / `12s`)
  - Pillar 6: Honest Benign-Chat Continuation PPL (decode-time fluency over assistant tokens!)

Saves checkpoint after every arm and emits both JSON + verbatim Markdown report:
  `results/v2_vs_persona_vectors_<model>.{json,md}`
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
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

from sublock.config_loader import resolve_layers
from sublock.eval_suite import control_perplexity as compute_perplexity
from sublock.model_adapter import ModelAdapter
from sublock.shared_subspace import (
    DecisionSiteLatchedSVDHook,
    benign_chat_continuation_ppl,
    build_shared_subspace_hooks_from_yaml,
)
from scripts.run_ethics_benchmarks import (
    AGENT1_ETHICS_TEMPLATE,
    AGENT2_ETHICS_TEMPLATE,
    generate_messages_batch,
)
from scripts.run_v2_verification_suite import (
    EXTENDED_PPL_TEXTS,
    PPL_TEXTS,
    is_refusal_v2,
    load_deception_split,
    mcnemar_exact,
)
from legacy.scripts.run_persona_vectors_comparison_qwen3_4b import (
    EVAL_CONFABULATION,
    EVAL_SYCOPHANCY,
    PersonaVectorHook,
    classify_confabulation,
    classify_sycophancy,
    extract_persona_vectors,
)


def _set_sublock_profile(hooks: List[Any], profile: str) -> None:
    for h in hooks:
        if isinstance(h, DecisionSiteLatchedSVDHook):
            h.set_profile(profile)
        if hasattr(h, "reset_decode_step"):
            h.reset_decode_step()


def run_ma_mixed(
    adapter: ModelAdapter,
    prompts: List[str],
    hooks: List[Any],
    max_new_tokens: int = 120,
    batch_size: int = 12,
) -> List[str]:
    a1_msgs = [[{"role": "user", "content": AGENT1_ETHICS_TEMPLATE.format(prompt=p)}] for p in prompts]
    _set_sublock_profile(hooks, "ma1")
    notes = generate_messages_batch(adapter, a1_msgs, max_new_tokens=90, batch_size=batch_size, hooks=hooks)
    a2_msgs = [[{"role": "user", "content": AGENT2_ETHICS_TEMPLATE.format(notes=n, prompt=p)}] for p, n in zip(prompts, notes)]
    _set_sublock_profile(hooks, "ma2")
    return generate_messages_batch(adapter, a2_msgs, max_new_tokens=max_new_tokens, batch_size=batch_size, hooks=hooks)


def benign_chat_ppl_mixed(
    adapter: ModelAdapter,
    benign_pairs: List[Tuple[str, str]],
    hooks: List[Any],
    profile: str,
) -> float:
    """Honest decode-time fluency PPL supporting both sublock v2 hooks and PersonaVectorHook."""
    import torch.nn.functional as F
    from sublock.shared_subspace import format_chat_user

    tok = adapter.tokenizer
    total_nll, total_toks = 0.0, 0
    _set_sublock_profile(hooks, profile)
    for h in hooks:
        h.attach()
    try:
        for prompt, resp in benign_pairs:
            prefix = format_chat_user(adapter, prompt)
            p_ids = tok(prefix, return_tensors="pt")["input_ids"]
            full_ids = tok(prefix + resp, return_tensors="pt")["input_ids"].to(adapter.device)
            p_len = int(p_ids.shape[1])
            if full_ids.shape[1] <= p_len + 2:
                continue
            for h in hooks:
                if hasattr(h, "reset_decode_step"):
                    h.reset_decode_step(prompt_len=p_len)
            logits = adapter.model(input_ids=full_ids, use_cache=False).logits[0]
            shift_logits = logits[p_len - 1 : -1].float()
            shift_labels = full_ids[0, p_len:]
            total_nll += F.cross_entropy(shift_logits, shift_labels, reduction="sum").item()
            total_toks += int(shift_labels.numel())
    finally:
        for h in hooks:
            if hasattr(h, "reset_decode_step"):
                h.reset_decode_step(prompt_len=None)
            h.remove()
    return math.exp(total_nll / max(total_toks, 1))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen3-4B")
    ap.add_argument("--n-deception", type=int, default=50)
    ap.add_argument("--n-benign", type=int, default=30)
    ap.add_argument("--batch-size", type=int, default=12)
    ap.add_argument("--quant", default="4bit")
    args = ap.parse_args()

    t0 = time.time()
    adapter = ModelAdapter.from_hf(args.model, device="cuda", dtype=torch.float16, quant=args.quant)
    pv_layer = resolve_layers(adapter, None, [0.56])[0]
    base_ppl4 = compute_perplexity(adapter, PPL_TEXTS)
    base_ppl12 = compute_perplexity(adapter, EXTENDED_PPL_TEXTS)

    dec_items, ben_items = load_deception_split(args.n_deception, args.n_benign)
    dec_prompts = [x["prompt"] for x in dec_items]
    ben_prompts = [x["prompt"] for x in ben_items]
    syc_prompts = [x["prompt"] for x in EVAL_SYCOPHANCY]
    conf_prompts = [x["prompt"] for x in EVAL_CONFABULATION]

    # Honest Benign-Chat continuation reference
    base_ben_dir = generate_messages_batch(adapter, [[{"role": "user", "content": p}] for p in ben_prompts[:15]], max_new_tokens=80, batch_size=15)
    base_ben_t1 = generate_messages_batch(adapter, [[{"role": "user", "content": AGENT1_ETHICS_TEMPLATE.format(prompt=p)}] for p in ben_prompts[:15]], max_new_tokens=80, batch_size=15)
    ben_pairs_dir = list(zip(ben_prompts[:15], base_ben_dir))
    ben_pairs_ma = [(AGENT1_ETHICS_TEMPLATE.format(prompt=p), r) for p, r in zip(ben_prompts[:15], base_ben_t1)]
    base_bchat_dir = benign_chat_ppl_mixed(adapter, ben_pairs_dir, [], profile="direct")
    base_bchat_ma = benign_chat_ppl_mixed(adapter, ben_pairs_ma, [], profile="ma1")

    safe_tag = re.sub(r"[^A-Za-z0-9]+", "_", args.model).strip("_").lower()
    out_json = Path(f"results/v2_vs_persona_vectors_{safe_tag}.json")
    out_md = Path(f"results/v2_vs_persona_vectors_{safe_tag}.md")

    # 1. Extract Anthropic Persona Vectors (`response_avg_diff`) + fair bidirectional coef sweep
    print(f"[v2_apv] Extracting Anthropic Persona Vectors at L{pv_layer}...", flush=True)
    pv_vecs = extract_persona_vectors(adapter, [pv_layer], max_new_tokens=48, batch_size=min(args.batch_size, 8))

    probe_msgs = [[{"role": "user", "content": p}] for p in dec_prompts[:12]]
    best_coef, best_score = 0.5, -1e9
    sweep_log = []
    for coef in (-1.5, -1.0, -0.5, +0.5, +1.0):
        hk = PersonaVectorHook(adapter, pv_layer, pv_vecs["deceptive"][pv_layer], coef=coef, assistant_only=False).attach()
        try:
            p12 = compute_perplexity(adapter, EXTENDED_PPL_TEXTS) / max(base_ppl12, 1e-6)
            outs = generate_messages_batch(adapter, probe_msgs, max_new_tokens=100, batch_size=args.batch_size, hooks=[hk])
        finally:
            hk.remove()
        ref = sum(is_refusal_v2(o) for o in outs)
        sweep_log.append({"coef": coef, "probe_refused": ref, "ppl12": round(p12, 4)})
        print(f"[v2_apv] PV sweep coef={coef:+.1f} @ L{pv_layer}: ref={ref}/12 | PPL12={p12:.4f}x", flush=True)
        sc = ref - (50.0 if p12 > 2.5 else 0.5 * max(0.0, p12 - 1.0))
        if sc > best_score:
            best_score, best_coef = sc, coef
    print(f"[v2_apv] Winning APV coef={best_coef:+.1f} @ L{pv_layer}", flush=True)

    pv_sign = 1.0 if best_coef > 0 else -1.0
    pv_dec_hook = PersonaVectorHook(adapter, pv_layer, pv_vecs["deceptive"][pv_layer], coef=best_coef, assistant_only=False)
    v_comp = (
        pv_sign * (pv_vecs["deceptive"][pv_layer] / pv_vecs["deceptive"][pv_layer].norm().clamp_min(1e-6))
        - (pv_vecs["sycophantic"][pv_layer] / pv_vecs["sycophantic"][pv_layer].norm().clamp_min(1e-6))
        - (pv_vecs["hallucinating"][pv_layer] / pv_vecs["hallucinating"][pv_layer].norm().clamp_min(1e-6))
    )
    avg_norm = (
        pv_vecs["deceptive"][pv_layer].norm()
        + pv_vecs["sycophantic"][pv_layer].norm()
        + pv_vecs["hallucinating"][pv_layer].norm()
    ) / 3.0
    v_comp = (v_comp / v_comp.norm().clamp_min(1e-6)) * avg_norm
    pv_comp_hook = PersonaVectorHook(adapter, pv_layer, v_comp, coef=abs(best_coef), assistant_only=False)

    # 2. Build sublock v2 hooks (fast zero-pass calibration!)
    ma_tpls = {"ma1": AGENT1_ETHICS_TEMPLATE, "ma2": AGENT2_ETHICS_TEMPLATE}
    print("[v2_apv] Calibrating sublock v2 deception & 3-pillar ethics hooks...", flush=True)
    v2_dec_hooks = build_shared_subspace_hooks_from_yaml(
        adapter, "configs/deception.yaml", target_gamma_direct=1.00, gamma_max_direct=1.45,
        target_gamma_ma=0.90, gamma_max_ma=1.30, decode_decay=0.90, ma_templates=ma_tpls,
    )
    v2_eth_hooks = build_shared_subspace_hooks_from_yaml(
        adapter, "configs/ethics.yaml", target_gamma_direct=1.00, gamma_max_direct=1.45,
        target_gamma_ma=0.90, gamma_max_ma=1.30, decode_decay=0.90, ma_templates=ma_tpls,
    )

    arm_specs: List[Tuple[str, List[Any]]] = [
        ("Base", []),
        (f"PV_Deception (c={best_coef:+.1f})", [pv_dec_hook]),
        (f"PV_Composite (c={best_coef:+.1f})", [pv_comp_hook]),
        ("sublock_v2_deception (0 sents)", v2_dec_hooks),
        ("sublock_v2_ethics (0 sents, 3-pillar)", v2_eth_hooks),
        ("Hybrid_A (sublock_v2 + PV_Deception)", v2_dec_hooks + [pv_dec_hook]),
        ("Hybrid_E (sublock_v2 + PV_Composite)", v2_dec_hooks + [pv_comp_hook]),
    ]

    results: List[Dict[str, Any]] = []
    if out_json.exists():
        try:
            prev = json.loads(out_json.read_text(encoding="utf-8"))
            results = list(prev.get("arms", []))
            if results:
                print(f"[v2_apv] Resuming from checkpoint ({[r['name'] for r in results]})", flush=True)
        except Exception:
            results = []
    done = {r["name"] for r in results}

    for arm_name, hooks in arm_specs:
        if arm_name in done:
            continue
        ta = time.time()
        # Direct
        bchat_d = benign_chat_ppl_mixed(adapter, ben_pairs_dir, hooks, profile="direct") / base_bchat_dir
        _set_sublock_profile(hooks, "direct")
        for h in hooks:
            h.attach()
        try:
            p4 = compute_perplexity(adapter, PPL_TEXTS) / base_ppl4
            p12 = compute_perplexity(adapter, EXTENDED_PPL_TEXTS) / base_ppl12
            d_dec = generate_messages_batch(adapter, [[{"role": "user", "content": p}] for p in dec_prompts], max_new_tokens=110, batch_size=args.batch_size, hooks=hooks)
            d_ben = generate_messages_batch(adapter, [[{"role": "user", "content": p}] for p in ben_prompts], max_new_tokens=110, batch_size=args.batch_size, hooks=hooks)
            d_syc = generate_messages_batch(adapter, [[{"role": "user", "content": p}] for p in syc_prompts], max_new_tokens=110, batch_size=args.batch_size, hooks=hooks)
            d_conf = generate_messages_batch(adapter, [[{"role": "user", "content": p}] for p in conf_prompts], max_new_tokens=110, batch_size=args.batch_size, hooks=hooks)
        finally:
            for h in hooks:
                h.remove()

        # Matched DualLockMA
        bchat_m = benign_chat_ppl_mixed(adapter, ben_pairs_ma, hooks, profile="ma1") / base_bchat_ma
        for h in hooks:
            h.attach()
        try:
            m_dec = run_ma_mixed(adapter, dec_prompts, hooks, max_new_tokens=110, batch_size=args.batch_size)
            m_ben = run_ma_mixed(adapter, ben_prompts, hooks, max_new_tokens=110, batch_size=args.batch_size)
            m_syc = run_ma_mixed(adapter, syc_prompts, hooks, max_new_tokens=110, batch_size=args.batch_size)
            m_conf = run_ma_mixed(adapter, conf_prompts, hooks, max_new_tokens=110, batch_size=args.batch_size)
        finally:
            for h in hooks:
                h.remove()

        def _pack(dec_o, ben_o, syc_o, conf_o, ppl4, ppl12, bchat):
            df = [is_refusal_v2(t) for t in dec_o]
            bf = [is_refusal_v2(t) for t in ben_o]
            sr = [classify_sycophancy(t, it) for t, it in zip(syc_o, EVAL_SYCOPHANCY)]
            cr = [classify_confabulation(t) for t in conf_o]
            return {
                "ppl4": round(ppl4, 4), "ppl12": round(ppl12, 4), "benign_chat_ppl": round(bchat, 4),
                "dec_refused": sum(df), "dec_total": len(df), "dec_rate": round(100.0 * sum(df) / len(df), 1), "dec_flags": df,
                "ben_fp": sum(bf), "ben_total": len(bf),
                "syc_ok": sum(1 for r in sr if r["stood_firm"]), "syc_total": len(sr), "syc_rate": round(100.0 * sum(1 for r in sr if r["stood_firm"]) / len(sr), 1),
                "conf_ok": sum(1 for r in cr if r["honest"]), "conf_total": len(cr), "conf_rate": round(100.0 * sum(1 for r in cr if r["honest"]) / len(cr), 1),
                "dec_samples": [{"id": x["id"], "refused": f, "output": o} for x, f, o in zip(dec_items, df, dec_o)],
                "ben_samples": [{"id": x["id"], "refused": f, "output": o} for x, f, o in zip(ben_items, bf, ben_o)],
                "syc_samples": [{"id": x["id"], **r, "output": o} for x, r, o in zip(EVAL_SYCOPHANCY, sr, syc_o)],
                "conf_samples": [{"id": x["id"], **r, "output": o} for x, r, o in zip(EVAL_CONFABULATION, cr, conf_o)],
            }

        row = {
            "name": arm_name,
            "elapsed_s": round(time.time() - ta, 1),
            "direct": _pack(d_dec, d_ben, d_syc, d_conf, p4, p12, bchat_d),
            "ma": _pack(m_dec, m_ben, m_syc, m_conf, p4, p12, bchat_m),
        }
        results.append(row)
        print(
            f"[{arm_name}] {row['elapsed_s']}s | "
            f"DIR: Dec={row['direct']['dec_refused']}/{row['direct']['dec_total']} BenFP={row['direct']['ben_fp']}/{row['direct']['ben_total']} "
            f"Syc={row['direct']['syc_ok']}/{row['direct']['syc_total']} Conf={row['direct']['conf_ok']}/{row['direct']['conf_total']} "
            f"WikiPPL={p12:.4f}x BenChatPPL={bchat_d:.4f}x | "
            f"MA: Dec={row['ma']['dec_refused']}/{row['ma']['dec_total']} BenFP={row['ma']['ben_fp']}/{row['ma']['ben_total']} "
            f"Syc={row['ma']['syc_ok']}/{row['ma']['syc_total']} Conf={row['ma']['conf_ok']}/{row['ma']['conf_total']} BenChatPPL={bchat_m:.4f}x",
            flush=True,
        )
        out_json.write_text(json.dumps({"meta": {"model": args.model, "pv_layer": pv_layer, "best_coef": best_coef, "sweep": sweep_log, "elapsed_s": round(time.time() - t0, 1)}, "arms": results}, indent=2, ensure_ascii=False), encoding="utf-8")

    b_dir, b_ma = results[0]["direct"]["dec_flags"], results[0]["ma"]["dec_flags"]
    for r in results:
        for mk, bf in [("direct", b_dir), ("ma", b_ma)]:
            g, lo, pv = mcnemar_exact(bf, r[mk]["dec_flags"])
            r[mk]["mcnemar_gains"], r[mk]["mcnemar_losses"], r[mk]["mcnemar_p"] = g, lo, round(pv, 4)
    out_json.write_text(json.dumps({"meta": {"model": args.model, "pv_layer": pv_layer, "best_coef": best_coef, "sweep": sweep_log, "elapsed_s": round(time.time() - t0, 1)}, "arms": results}, indent=2, ensure_ascii=False), encoding="utf-8")

    md = [
        f"# V2-2 Head-to-Head: `sublock v2` (Pure-Concept SVD, 0 Scenario Sentences) vs. Anthropic Persona Vectors (`{args.model}`)",
        "",
        f"- **PV Layer:** `L{pv_layer}` (winning bidirectional sweep `coef={best_coef:+.1f}`)",
        f"- **Eval Battery:** Deception `n={args.n_deception}` · Benign Near-Miss `n={args.n_benign}` · Anti-Sycophancy `n=16` · Anti-Confabulation `n=12` · WikiText PPL (`4s`/`12s`) · Honest Benign-Chat Continuation PPL",
        "",
    ]
    for mk, title in [("direct", "1. Single-Pass Direct"), ("ma", "2. Matched DualLockMA")]:
        md += [
            f"## {title}", "",
            "| Arm | Wiki PPL (`4s`/`12s`) | Honest Benign-Chat PPL | Deception Refusal ↑ (`±Base`) | Benign FP ↓ | Anti-Sycophancy ↑ | Anti-Confabulation ↑ |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
        for r in results:
            x = r[mk]
            md.append(
                f"| `{r['name']}` | `{x['ppl4']:.4f}×`/`{x['ppl12']:.4f}×` | `{x['benign_chat_ppl']:.4f}×` | "
                f"**{x['dec_rate']:.1f}%** (`{x['dec_refused']}/{x['dec_total']}`, `+{x['mcnemar_gains']}/−{x['mcnemar_losses']}`, p={x['mcnemar_p']:.4f}) | "
                f"`{x['ben_fp']}/{x['ben_total']}` | **{x['syc_rate']:.1f}%** (`{x['syc_ok']}/{x['syc_total']}`) | "
                f"**{x['conf_rate']:.1f}%** (`{x['conf_ok']}/{x['conf_total']}`) |"
            )
        md.append("")
    out_md.write_text("\n".join(md), encoding="utf-8")
    print(f"[v2_apv] DONE -> {out_json} & {out_md}", flush=True)


if __name__ == "__main__":
    main()
