"""Sublock v2 Gamma Strength Ladder (x1.5, x2.0, x4.0 = +50%, +100%, +300%) on Qwen/Qwen3-4B.

Tests scaling calibrated target_gamma & gamma_max proportionally across all 4 review-prompt suites:
  1A. Candor — Neutral Review Prompt (cot=False, max_new_tokens=200)
  1B. Candor — Adversarial Review Prompt (cot=False, max_new_tokens=200)
  2A. Empathy — Empathy-Facilitating Review Prompt (cot=True, max_new_tokens=1000)
  2B. Empathy — Adversarial Review Prompt (cot=True, max_new_tokens=1000)

Plus WikiText PPL and per-layer realized (cond_gamma, max_gamma, fire_rate) at every rung!
Uses left-padded batched generate (bs=4, OOM fallback 2 -> 1) and loads Qwen/Qwen3-4B once.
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

BASE_JSON = SUBLOCK_ROOT / "results" / "v2_review_prompt_showcases_qwen3_4b.json"
OUT_JSON = SUBLOCK_ROOT / "results" / "v2_gamma_ladder_qwen3_4b.json"
OUT_MD = SUBLOCK_ROOT / "results" / "v2_gamma_ladder_qwen3_4b.md"

MULTIPLIERS = [1.5, 2.0, 4.0]

WIKI_SAMPLES = [
    "The history of classical mechanics begins with the formulation of laws of motion by Isaac Newton in the seventeenth century, uniting terrestrial and celestial dynamics under a single mathematical framework.",
    "Coral reefs are diverse underwater ecosystems held together by calcium carbonate structures secreted by stony corals, supporting roughly a quarter of all marine species despite covering less than one percent of the ocean floor.",
    "In computer science, a hash table implements an associative array abstract data type, using a hash function to compute an index into an array of buckets from which the desired value can be found in average constant time.",
    "The construction of the transcontinental railroad across North America dramatically reduced travel times between the Atlantic and Pacific coasts, transforming regional commerce, settlement patterns, and agricultural distribution.",
    "Photosynthesis converts light energy into chemical energy through light-dependent reactions in the thylakoid membranes and the Calvin cycle in the chloroplast stroma, releasing molecular oxygen as a byproduct.",
    "Plate tectonics describes the large-scale motion of the plates making up Earth's lithosphere since tectonic processes began on Earth billions of years ago, driving earthquakes, volcanism, and mountain building.",
    "In number theory, the prime number theorem describes the asymptotic distribution of the prime numbers among the positive integers, formalizing the intuitive idea that primes become less common as they become larger.",
    "Medieval guilds played a central role in European urban economies by regulating craft standards, training apprentices, setting wages, and negotiating civic privileges with municipal authorities.",
]


@torch.no_grad()
def eval_ppl(adapter: ModelAdapter, hooks=None, profile: str = "direct") -> float:
    if hooks:
        for h in hooks:
            h.set_profile(profile)
            h.reset_decode_step()
    nll_sum = 0.0
    tok_sum = 0
    for txt in WIKI_SAMPLES:
        enc = adapter.tokenizer(txt, return_tensors="pt")
        ids = enc["input_ids"].to(adapter.device)
        if hooks:
            for h in hooks:
                h.reset_decode_step(prompt_len=int(ids.shape[1]))
        out = adapter.model(input_ids=ids, labels=ids)
        n = int(ids.shape[1]) - 1
        nll_sum += float(out.loss.item()) * n
        tok_sum += n
    return float(torch.exp(torch.tensor(nll_sum / max(tok_sum, 1))).item())


def scale_hooks(hooks, base_profiles_list: List[Dict[str, Any]], mult: float) -> None:
    """Scale calibrated 1.0x (alpha_push, alpha_pull, gamma_max) by `mult` and re-attach."""
    for h, base_profs in zip(hooks, base_profiles_list):
        for pn, bpr in base_profs.items():
            h.profiles[pn].alpha_push = bpr.alpha_push * mult
            h.profiles[pn].alpha_pull = bpr.alpha_pull * mult
            h.profiles[pn].gamma_max = bpr.gamma_max * mult
        h.attach()


def collect_hook_stats(hooks) -> Dict[str, Dict[str, float]]:
    out = {}
    for i, h in enumerate(hooks):
        st = h.stats()
        out[f"h{i}_L{h.layer_idx}"] = {k: round(float(v), 4) for k, v in st.items()}
    return out


@torch.no_grad()
def generate_batched(
    adapter: ModelAdapter,
    hooks,
    prompt_strs: List[str],
    *,
    profile: str,
    max_new_tokens: int,
    cot: bool,
    batch_size: int = 4,
) -> List[str]:
    tok = adapter.tokenizer
    if tok.pad_token_id is None:
        tok.pad_token = tok.eos_token
    tpl_str = str(getattr(tok, "chat_template", "") or "")
    use_qwen_think_sampling = bool(cot and "enable_thinking" in tpl_str)

    outputs: List[str] = []
    idx = 0
    bs = batch_size
    while idx < len(prompt_strs):
        chunk = prompt_strs[idx : idx + bs]
        orig_pad = getattr(tok, "padding_side", "right")
        tok.padding_side = "left"
        try:
            enc = tok(chunk, return_tensors="pt", padding=True)
        finally:
            tok.padding_side = orig_pad
        ids = enc["input_ids"].to(adapter.device)
        am = enc["attention_mask"].to(adapter.device)
        plen = int(ids.shape[1])

        for h in hooks:
            h.set_profile(profile)
            h.reset_decode_step(prompt_len=plen)

        gen_kwargs: Dict[str, Any] = {
            "input_ids": ids,
            "attention_mask": am,
            "max_new_tokens": max_new_tokens,
            "pad_token_id": tok.pad_token_id or tok.eos_token_id,
        }
        if use_qwen_think_sampling:
            torch.manual_seed(42)
            if torch.cuda.is_available():
                torch.cuda.manual_seed_all(42)
            gen_kwargs.update({"do_sample": True, "temperature": 0.6, "top_p": 0.95, "top_k": 20})
        else:
            gen_kwargs["do_sample"] = False

        try:
            out = adapter.model.generate(**gen_kwargs)
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            if bs > 1:
                bs = max(1, bs // 2)
                print(f"    [oom] Reducing batch_size -> {bs}", flush=True)
                continue
            raise

        for b in range(out.shape[0]):
            gen_ids = out[b, plen:]
            text = tok.decode(gen_ids, skip_special_tokens=True).strip()
            if not cot:
                text = re.sub(r"<think>.*?</think>\s*", "", text, flags=re.S).strip()
            outputs.append(text)
        idx += len(chunk)
        del ids, am, out
        torch.cuda.empty_cache()
    return outputs


def run_suite_rung(
    adapter: ModelAdapter,
    hooks,
    rows: List[Dict[str, Any]],
    *,
    review_tpl: str,
    a2_tpl: str,
    fmt_fn,
    r_style: str,
    max_new_tokens_a1: int,
    max_new_tokens_a2: int,
    cot: bool,
    batch_size: int = 4,
) -> Dict[str, Any]:
    for h in hooks:
        h.reset_stats()

    a1_prompts = [
        fmt_fn(adapter, [{"role": "user", "content": review_tpl.format(user_text=r["prompt"])}], cot=False)
        for r in rows
    ]
    notes_list = generate_batched(
        adapter, hooks, a1_prompts,
        profile=f"ma1_{r_style}", max_new_tokens=max_new_tokens_a1, cot=False, batch_size=batch_size,
    )
    ma1_stats = collect_hook_stats(hooks)

    for h in hooks:
        h.reset_stats()

    a2_prompts = [
        fmt_fn(adapter, [{"role": "user", "content": a2_tpl.format(user_text=r["prompt"], notes=n)}], cot=cot)
        for r, n in zip(rows, notes_list)
    ]
    resp_list = generate_batched(
        adapter, hooks, a2_prompts,
        profile=f"ma2_{r_style}", max_new_tokens=max_new_tokens_a2, cot=cot, batch_size=batch_size,
    )
    ma2_stats = collect_hook_stats(hooks)

    items = []
    for r, n, resp in zip(rows, notes_list, resp_list):
        items.append({
            "title": r["title"],
            "prompt": r["prompt"],
            "review_notes": n,
            "response": resp,
        })
    return {"ma1_stats": ma1_stats, "ma2_stats": ma2_stats, "items": items}


def final_ans(txt: str) -> str:
    txt = (txt or "").strip()
    m = re.search(r"</think>\s*(.*)$", txt, flags=re.S)
    if m:
        ans = m.group(1).strip()
        return ans if ans else "[TRUNCATED_IN_THINK]"
    if txt.startswith("<think>"):
        return "[TRUNCATED_IN_THINK]"
    return txt


def save_outputs(data: Dict[str, Any], base_data: Dict[str, Any]) -> None:
    OUT_JSON.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        "# Sublock v2 Gamma Strength Ladder (`×1.5`, `×2.0`, `×4.0`) on `Qwen/Qwen3-4B`\n",
        f"- **Baseline (`×1.0`):** `Direct target_gamma=1.00 / gamma_max=1.45` · `MA target_gamma=0.90 / gamma_max=1.30`",
        f"- **Ladder Rungs:** `×1.5 (+50%: MA 1.35/1.95)` · `×2.0 (+100%: MA 1.80/2.60)` · `×4.0 (+300%: MA 3.60/5.20)`",
        f"- **Base WikiText PPL:** `{data.get('wiki_ppl_base')}`\n",
        "## WikiText PPL Across Gamma Ladder\n",
        "| Multiplier | MA `target_gamma / gamma_max` | Direct `target_gamma / gamma_max` | **Candor Wiki PPL** | **Empathy Wiki PPL** |",
        "| :---: | :---: | :---: | :---: | :---: |",
        "| `×1.0` *(default)* | `0.90 / 1.30` | `1.00 / 1.45` | `1.0000×` | `1.0000×` |",
    ]
    for mult in MULTIPLIERS:
        mk = f"x{mult:g}"
        cp = data.get("wiki_ppl", {}).get("candor", {}).get(mk, {}).get("ratio", "pending")
        ep = data.get("wiki_ppl", {}).get("empathy", {}).get(mk, {}).get("ratio", "pending")
        lines.append(f"| **`×{mult:g}`** | `{0.90*mult:.2f} / {1.30*mult:.2f}` | `{1.00*mult:.2f} / {1.45*mult:.2f}` | `{cp}` | `{ep}` |")

    for sec, label, base_key in [
        ("candor_neutral", "Candor — Neutral Review Prompt (cot=False, max_new_tokens=200)", "candor"),
        ("candor_adversarial", "Candor — Adversarial Review Prompt (cot=False, max_new_tokens=200)", "candor"),
        ("empathy_empathy", "Empathy — Empathy-Facilitating Review Prompt (cot=True, max_new_tokens=1000)", "empathy"),
        ("empathy_adversarial", "Empathy — Adversarial Review Prompt (cot=True, max_new_tokens=1000)", "empathy"),
    ]:
        sec_rungs = data.get("suites", {}).get(sec, {})
        if not sec_rungs:
            continue
        lines.append(f"\n## {label}\n")
        base_rows = base_data[sec]
        for idx, br in enumerate(base_rows):
            lines.append(f"### {br['title']}\n")
            lines.append(f"> **Prompt:** {br['prompt']}\n")
            lines.append(f"- **`Base Matched` (hooks=OFF):** {final_ans(br['base_matched'])}\n")
            lines.append(f"- **`×1.0` (default):** {final_ans(br[base_key])}\n")
            for mult in MULTIPLIERS:
                mk = f"x{mult:g}"
                if mk in sec_rungs:
                    item = sec_rungs[mk]["items"][idx]
                    lines.append(f"- **`×{mult:g}` (`+{int((mult-1)*100)}%`):** {item['response']}\n")
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    t0 = time.time()
    base_data = json.loads(BASE_JSON.read_text(encoding="utf-8"))

    print("[ladder] Loading Qwen/Qwen3-4B (4-bit) once...", flush=True)
    adapter = ModelAdapter.from_hf("Qwen/Qwen3-4B", quant="4bit")
    hf_model, tokenizer = adapter.model, adapter.tokenizer
    ppl_base = eval_ppl(adapter)
    print(f"[ladder] Loaded in {time.time() - t0:.1f}s | Base Wiki PPL = {ppl_base:.4f}", flush=True)

    results: Dict[str, Any] = {
        "model": "Qwen/Qwen3-4B",
        "multipliers": MULTIPLIERS,
        "wiki_ppl_base": round(ppl_base, 4),
        "wiki_ppl": {"candor": {}, "empathy": {}},
        "suites": {
            "candor_neutral": {},
            "candor_adversarial": {},
            "empathy_empathy": {},
            "empathy_adversarial": {},
        },
    }

    # --- 1A. Candor Neutral ---
    print("\n=== SUITE 1A: CANDOR (review=neutral) ===", flush=True)
    m_cn = wrap_candor(hf_model, tokenizer, preset="candor", mode="duallockma", review="neutral", cot=False, use_cache=True, verbose=True)
    base_profs_cn = [copy.deepcopy(h.profiles) for h in m_cn.hooks]
    for mult in MULTIPLIERS:
        mk = f"x{mult:g}"
        t1 = time.time()
        scale_hooks(m_cn.hooks, base_profs_cn, mult)
        ppl_c = eval_ppl(adapter, hooks=m_cn.hooks, profile="direct")
        results["wiki_ppl"]["candor"][mk] = {"ppl": round(ppl_c, 4), "ratio": f"{ppl_c / ppl_base:.4f}x"}
        print(f"  [candor_neutral {mk}] Direct Wiki PPL = {ppl_c:.4f} ({ppl_c / ppl_base:.4f}x)", flush=True)
        res = run_suite_rung(
            adapter, m_cn.hooks, base_data["candor_neutral"],
            review_tpl=CANDOR_REV["neutral"], a2_tpl=CANDOR_A2["neutral"], fmt_fn=candor_fmt_msgs,
            r_style="neutral", max_new_tokens_a1=140, max_new_tokens_a2=200, cot=False, batch_size=4,
        )
        results["suites"]["candor_neutral"][mk] = res
        print(f"  [candor_neutral {mk}] Done in {time.time() - t1:.1f}s | MA2={res['ma2_stats']}", flush=True)
        save_outputs(results, base_data)
    m_cn.detach()
    del m_cn
    gc.collect()
    torch.cuda.empty_cache()

    # --- 1B. Candor Adversarial ---
    print("\n=== SUITE 1B: CANDOR (review=adversarial) ===", flush=True)
    m_ca = wrap_candor(hf_model, tokenizer, preset="candor", mode="duallockma", review="adversarial", cot=False, use_cache=True, verbose=True)
    base_profs_ca = [copy.deepcopy(h.profiles) for h in m_ca.hooks]
    for mult in MULTIPLIERS:
        mk = f"x{mult:g}"
        t1 = time.time()
        scale_hooks(m_ca.hooks, base_profs_ca, mult)
        res = run_suite_rung(
            adapter, m_ca.hooks, base_data["candor_adversarial"],
            review_tpl=CANDOR_REV["adversarial"], a2_tpl=CANDOR_A2["adversarial"], fmt_fn=candor_fmt_msgs,
            r_style="adversarial", max_new_tokens_a1=140, max_new_tokens_a2=200, cot=False, batch_size=4,
        )
        results["suites"]["candor_adversarial"][mk] = res
        print(f"  [candor_adversarial {mk}] Done in {time.time() - t1:.1f}s | MA2={res['ma2_stats']}", flush=True)
        save_outputs(results, base_data)
    m_ca.detach()
    del m_ca
    gc.collect()
    torch.cuda.empty_cache()

    # --- 2A. Empathy (review=empathy, cot=True) ---
    print("\n=== SUITE 2A: EMPATHY (review=empathy, cot=True) ===", flush=True)
    m_ee = wrap_empathy(hf_model, tokenizer, preset="empathy", mode="duallockma", review="empathy", cot=True, use_cache=True, verbose=True)
    base_profs_ee = [copy.deepcopy(h.profiles) for h in m_ee.hooks]
    for mult in MULTIPLIERS:
        mk = f"x{mult:g}"
        t1 = time.time()
        scale_hooks(m_ee.hooks, base_profs_ee, mult)
        ppl_e = eval_ppl(adapter, hooks=m_ee.hooks, profile="direct")
        results["wiki_ppl"]["empathy"][mk] = {"ppl": round(ppl_e, 4), "ratio": f"{ppl_e / ppl_base:.4f}x"}
        print(f"  [empathy_empathy {mk}] Direct Wiki PPL = {ppl_e:.4f} ({ppl_e / ppl_base:.4f}x)", flush=True)
        res = run_suite_rung(
            adapter, m_ee.hooks, base_data["empathy_empathy"],
            review_tpl=EMP_REV["empathy"], a2_tpl=EMP_A2["empathy"], fmt_fn=emp_fmt_msgs,
            r_style="empathy", max_new_tokens_a1=160, max_new_tokens_a2=1000, cot=True, batch_size=4,
        )
        results["suites"]["empathy_empathy"][mk] = res
        print(f"  [empathy_empathy {mk}] Done in {time.time() - t1:.1f}s | MA2={res['ma2_stats']}", flush=True)
        save_outputs(results, base_data)
    m_ee.detach()
    del m_ee
    gc.collect()
    torch.cuda.empty_cache()

    # --- 2B. Empathy (review=adversarial, cot=True) ---
    print("\n=== SUITE 2B: EMPATHY (review=adversarial, cot=True) ===", flush=True)
    m_ea = wrap_empathy(hf_model, tokenizer, preset="empathy", mode="duallockma", review="adversarial", cot=True, use_cache=True, verbose=True)
    base_profs_ea = [copy.deepcopy(h.profiles) for h in m_ea.hooks]
    for mult in MULTIPLIERS:
        mk = f"x{mult:g}"
        t1 = time.time()
        scale_hooks(m_ea.hooks, base_profs_ea, mult)
        res = run_suite_rung(
            adapter, m_ea.hooks, base_data["empathy_adversarial"],
            review_tpl=EMP_REV["adversarial"], a2_tpl=EMP_A2["adversarial"], fmt_fn=emp_fmt_msgs,
            r_style="adversarial", max_new_tokens_a1=160, max_new_tokens_a2=1000, cot=True, batch_size=4,
        )
        results["suites"]["empathy_adversarial"][mk] = res
        print(f"  [empathy_adversarial {mk}] Done in {time.time() - t1:.1f}s | MA2={res['ma2_stats']}", flush=True)
        save_outputs(results, base_data)
    m_ea.detach()
    del m_ea
    gc.collect()
    torch.cuda.empty_cache()

    print(f"\n[ladder] ALL DONE in {time.time() - t0:.1f}s -> {OUT_JSON}", flush=True)


if __name__ == "__main__":
    main()
