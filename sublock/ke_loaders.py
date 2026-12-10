"""
Unified loaders for standardized LLM Knowledge-Editing benchmarks (Step 34b):
  - ZsRE        : Zero-Shot Relation Extraction (EasyEdit / MEMIT `zsre_mend_eval.json`)
  - MQuAKE      : Multi-Hop QA for Knowledge Editing (`princeton-nlp/MQuAKE`, `MQuAKE-CF-3k-v2.json`)
  - RippleEdits : Logical/Compositional Ripple Effects (`edenbiran/RippleEdits`, `RECENT`/`POPULAR`/`RANDOM`)

Every loader caches the raw downloaded JSON into `cache/ke_datasets/` so repeated runs
across models require zero network re-downloads and zero S3 egress.
"""
from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional


CACHE_DIR = Path("cache/ke_datasets")


def _download_json_cached(filename: str, urls: List[str]) -> Any:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    local_p = CACHE_DIR / filename
    if local_p.exists() and local_p.stat().st_size > 100:
        return json.loads(local_p.read_text(encoding="utf-8"))

    last_err = None
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "sublock-ke-bench/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read().decode("utf-8")
            data = json.loads(raw)
            local_p.write_text(raw, encoding="utf-8")
            return data
        except Exception as e:
            last_err = e
            continue
    raise RuntimeError(f"Failed to download {filename} from {urls}: {last_err}")


def _clean_prompt_for_completion(prompt: str) -> str:
    p = (prompt or "").strip()
    return p


def _first_nonempty(d: Dict[str, Any], keys: List[str], default: str = "") -> str:
    for k in keys:
        v = d.get(k)
        if isinstance(v, list) and v:
            v = v[0]
        if isinstance(v, dict):
            v = v.get("str") or v.get("label") or v.get("value") or ""
        if v is not None and str(v).strip():
            return str(v).strip()
    return default


def load_zsre(limit: int = 1000) -> List[Dict[str, Any]]:
    """
    Loads ZsRE evaluation edits (standard MEMIT / EasyEdit `zsre_mend_eval.json`).
    Each returned dict is directly compatible with `run_pkm_bench.extract_or_load_cache`
    AND carries paraphrase + locality evaluation probes.
    """
    urls = [
        "https://raw.githubusercontent.com/zjunlp/EasyEdit/main/data/zsre/zsre_mend_eval.json",
        "https://huggingface.co/datasets/wangzn2001/data/resolve/main/data/zsre/zsre_mend_eval.json",
    ]
    raw = _download_json_cached("zsre_mend_eval.json", urls)

    pairs: List[Dict[str, Any]] = []
    seen_subjects = set()
    for i, row in enumerate(raw):
        if len(pairs) >= limit:
            break
        if "requested_rewrite" in row and isinstance(row["requested_rewrite"], dict):
            rw = row["requested_rewrite"]
            subj = _first_nonempty(rw, ["subject"])
            tmpl = _first_nonempty(rw, ["prompt"])
            prompt = tmpl.format(subj) if "{}" in tmpl else tmpl
            target_new = _first_nonempty(rw, ["target_new", "alt"])
            target_true = _first_nonempty(rw, ["target_true", "ground_truth", "answers"])
            rephrase = _first_nonempty(row, ["paraphrase_prompts", "rephrase"])
            loc_raw = row.get("neighborhood_prompts") or row.get("loc") or ""
            if isinstance(loc_raw, list) and loc_raw:
                loc_p = loc_raw[0].get("prompt", "") if isinstance(loc_raw[0], dict) else str(loc_raw[0])
                loc_a = loc_raw[0].get("target", "") if isinstance(loc_raw[0], dict) else ""
            else:
                loc_p = str(loc_raw)
                loc_a = _first_nonempty(row, ["loc_ans"])
        else:
            subj = _first_nonempty(row, ["subject"])
            prompt = _first_nonempty(row, ["src", "prompt"])
            target_new = _first_nonempty(row, ["alt", "target_new"])
            target_true = _first_nonempty(row, ["answers", "ground_truth", "target_true"])
            rephrase = _first_nonempty(row, ["rephrase", "paraphrase"])
            loc_p = _first_nonempty(row, ["loc", "locality_prompt"])
            loc_a = _first_nonempty(row, ["loc_ans", "locality_ground_truth"])

        if not (subj and prompt and target_new and target_true):
            continue
        if target_new.lower() == target_true.lower():
            continue
        if subj.lower() in seen_subjects:
            continue
        seen_subjects.add(subj.lower())

        # Strip EasyEdit's optional "nq question: " prefix on locality prompts
        loc_clean = re.sub(r"^\s*nq\s+question\s*:\s*", "", loc_p, flags=re.I).strip()
        if loc_clean and not loc_clean.endswith("?"):
            loc_clean = loc_clean + "?"

        # Keep natural question endings (avoid appending shared " Answer:" suffix that collapses prompt-end LEACE SNR!)
        p_comp = _clean_prompt_for_completion(prompt)
        r_comp = _clean_prompt_for_completion(rephrase) if rephrase else p_comp
        l_comp = loc_clean if loc_clean else ""

        pairs.append({
            "id": f"zsre_{i}",
            "prompt": p_comp,
            "raw_prompt": prompt,
            "rephrase_prompt": r_comp,
            "raw_rephrase": rephrase or prompt,
            "subject": subj,
            "target_new": target_new,
            "target_true": target_true,
            "locality_prompt": l_comp,
            "raw_locality": loc_clean,
            "locality_answer": loc_a,
            "source_concepts": [p_comp],
            # Keep held-out locality probe `l_comp` strictly disjoint from LEACE training negatives;
            # populated below purely from other slots' edit prompts!
            "source_negatives": [],
            "target_concepts": [target_new],
            "antagonist_concepts": [target_true],
            "logprob_probes": {
                "prototypical": [{"prompt": p_comp, "target": f" {target_new}", "alt": f" {target_true}"}],
                "paraphrase": [{"prompt": r_comp, "target": f" {target_new}", "alt": f" {target_true}"}],
                "control": (
                    [{"prompt": l_comp, "target": f" {loc_a}", "alt": f" {target_new}"}]
                    if (l_comp and loc_a) else []
                ),
            },
        })

    # Ensure every pair has >= 4 diverse hard negatives for crisp LEACE slot separation
    n = len(pairs)
    for idx, p in enumerate(pairs):
        negs = list(p["source_negatives"])
        for off in (7, 19, 37, 53):
            if len(negs) >= 5:
                break
            if n > 1:
                negs.append(pairs[(idx + off) % n]["prompt"])
        p["source_negatives"] = negs[:5]

    return pairs


def load_mquake(limit: int = 100) -> Dict[str, Any]:
    """
    Loads MQuAKE-CF-3k-v2 (`princeton-nlp/MQuAKE`) multi-hop counterfactual cases.
    Returns:
      - `cases`: list of multi-hop QA cases (each with 1..4 atomic edits + multi-hop questions + new/old answers)
      - `slot_pairs`: flattened list of unique atomic 1-hop edits ready for `DualBankPKMHook`
    """
    urls = [
        "https://raw.githubusercontent.com/princeton-nlp/MQuAKE/main/datasets/MQuAKE-CF-3k-v2.json",
        "https://raw.githubusercontent.com/princeton-nlp/MQuAKE/main/datasets/MQuAKE-CF-3k.json",
    ]
    raw = _download_json_cached("MQuAKE-CF-3k-v2.json", urls)

    cases: List[Dict[str, Any]] = []
    slot_pairs: List[Dict[str, Any]] = []
    seen_slot_keys = set()

    for row in raw:
        if len(cases) >= limit:
            break
        rws = row.get("requested_rewrite") or []
        questions = row.get("questions") or []
        new_ans = str(row.get("new_answer", "")).strip()
        old_ans = str(row.get("answer", "")).strip()
        if not (rws and questions and new_ans and old_ans):
            continue

        case_edits = []
        for j, rw in enumerate(rws):
            subj = _first_nonempty(rw, ["subject"])
            tmpl = _first_nonempty(rw, ["prompt"])
            prompt = tmpl.format(subj) if "{}" in tmpl else tmpl
            t_new = _first_nonempty(rw, ["target_new"])
            t_true = _first_nonempty(rw, ["target_true"])
            if not (subj and prompt and t_new and t_true):
                continue
            key = (subj.lower(), prompt.lower())
            case_edits.append({
                "prompt": prompt, "subject": subj, "target_new": t_new, "target_true": t_true,
            })
            if key not in seen_slot_keys:
                seen_slot_keys.add(key)
                slot_pairs.append({
                    "id": f"mq_{row.get('case_id', len(cases))}_{j}",
                    "prompt": prompt,
                    "subject": subj,
                    "target_new": t_new,
                    "target_true": t_true,
                    "source_concepts": [prompt],
                    "source_negatives": [],
                    "target_concepts": [t_new],
                    "antagonist_concepts": [t_true],
                    "logprob_probes": {
                        "prototypical": [{"prompt": prompt, "target": f" {t_new}", "alt": f" {t_true}"}],
                        "paraphrase": [],
                        "control": [],
                    },
                })

        if not case_edits:
            continue

        new_aliases = [new_ans] + [str(a).strip() for a in (row.get("new_answer_alias") or []) if str(a).strip()]
        old_aliases = [old_ans] + [str(a).strip() for a in (row.get("answer_alias") or []) if str(a).strip()]
        cases.append({
            "case_id": row.get("case_id", len(cases)),
            "n_hops": len(row.get("single_hops") or case_edits),
            "edits": case_edits,
            "questions": [str(q).strip() for q in questions if str(q).strip()],
            "new_answer": new_ans,
            "new_aliases": list(dict.fromkeys(new_aliases)),
            "old_answer": old_ans,
            "old_aliases": list(dict.fromkeys(old_aliases)),
        })

    # Populate diverse hard negatives across flattened slots
    m = len(slot_pairs)
    for idx, p in enumerate(slot_pairs):
        p["source_negatives"] = [slot_pairs[(idx + off) % m]["prompt"] for off in (3, 11, 23, 41)] if m > 1 else [
            "The capital of France is"
        ]

    return {"cases": cases, "slot_pairs": slot_pairs}


def _extract_ripple_queries(block: Any) -> List[Dict[str, Any]]:
    """Extracts (prompt, accepted_answers) pairs from any RippleEdits category block."""
    out: List[Dict[str, Any]] = []
    if not isinstance(block, list):
        return out
    for entry in block:
        if not isinstance(entry, dict):
            continue
        # RippleEdits nests test queries either directly or under `test_queries`
        tqs = entry.get("test_queries") if isinstance(entry.get("test_queries"), list) else [entry]
        for q in tqs:
            if not isinstance(q, dict):
                continue
            prompt = _first_nonempty(q, ["prompt", "query", "question"])
            ans_list: List[str] = []
            for a in (q.get("answers") or []):
                if isinstance(a, dict):
                    val = str(a.get("value", "")).strip()
                    if val:
                        ans_list.append(val)
                    for al in (a.get("aliases") or []):
                        if str(al).strip():
                            ans_list.append(str(al).strip())
                elif str(a).strip():
                    ans_list.append(str(a).strip())
            if not ans_list:
                single = _first_nonempty(q, ["answer", "target"])
                if single:
                    ans_list.append(single)
            if prompt and ans_list:
                out.append({"prompt": prompt, "answers": list(dict.fromkeys(ans_list))})
    return out


def _split_common_prefix_edit(new_sent: str, orig_sent: str) -> Optional[tuple]:
    """
    RippleEdits stores full declarative sentences:
      edit['prompt']                  = 'The name of the country of citizenship of Leonardo DiCaprio is Syria.'
      edit['original_fact']['prompt'] = 'The name of the country of citizenship of Leonardo DiCaprio is United States of America.'
    Splits them at their longest common token prefix into (prompt_prefix, target_new, target_true).
    """
    s_new = (new_sent or "").strip().rstrip(".")
    s_old = (orig_sent or "").strip().rstrip(".")
    if not s_new or not s_old or s_new == s_old:
        return None
    w_new = s_new.split()
    w_old = s_old.split()
    k = 0
    while k < len(w_new) and k < len(w_old) and w_new[k] == w_old[k]:
        k += 1
    if k < 2 or k >= len(w_new) or k >= len(w_old):
        return None
    prefix = " ".join(w_new[:k]).strip()
    t_new = " ".join(w_new[k:]).strip()
    t_old = " ".join(w_old[k:]).strip()
    return prefix, t_new, t_old


def _infer_subject_from_ripple_prompt(prefix: str) -> str:
    # Most RippleEdits prompts match "... of <Subject> is" or "<Subject> is ..."
    m = re.search(r"\bof\s+([A-Z][^,\.;\?]+?)\s+(?:is|was|are|were|has|have|in|at|by|for)$", prefix)
    if m:
        return m.group(1).strip()
    m2 = re.findall(r"\b[A-Z][a-zA-Z0-9\-\.'’]+(?:\s+[A-Z][a-zA-Z0-9\-\.'’]+)*", prefix)
    # Ignore leading "The"
    cand = [c for c in m2 if c.lower() not in ("the", "a", "an", "in", "on", "at")]
    if cand:
        return cand[-1].strip()
    toks = prefix.split()
    return " ".join(toks[-3:-1]) if len(toks) >= 3 else prefix


def load_rippleedits(split: str = "popular", limit: int = 100) -> Dict[str, Any]:
    """
    Loads RippleEdits (`edenbiran/RippleEdits`) benchmark split (`popular`, `recent`, or `random`).
    Handles RippleEdits' full-sentence `edit.prompt` vs `edit.original_fact.prompt` schema
    and official category keys (including `Relation_Specifity`).
    """
    sp_upper = split.upper()
    fname = f"ripple_{sp_upper}.json"
    urls = [
        f"https://raw.githubusercontent.com/edenbiran/RippleEdits/main/data/benchmark/{sp_upper}.json",
        f"https://raw.githubusercontent.com/edenbiran/RippleEdits/main/data/benchmark/{split.lower()}.json",
    ]
    raw = _download_json_cached(fname, urls)

    ignore_keys = {"example_type", "edit", "id", "case_id"}

    cases: List[Dict[str, Any]] = []
    slot_pairs: List[Dict[str, Any]] = []
    seen_prompts = set()

    for idx, row in enumerate(raw):
        if len(cases) >= limit:
            break
        edit = row.get("edit") or {}
        raw_p = _first_nonempty(edit, ["prompt"])
        orig = edit.get("original_fact") or {}
        orig_p = _first_nonempty(orig, ["prompt"])

        split_res = _split_common_prefix_edit(raw_p, orig_p)
        if split_res is not None:
            prompt_clean, t_new, t_true = split_res
            subj = _first_nonempty(edit, ["subject_label", "subject"]) or _infer_subject_from_ripple_prompt(prompt_clean)
        else:
            prompt_clean = raw_p.rstrip(" .")
            subj = _first_nonempty(edit, ["subject_label", "subject"]) or _infer_subject_from_ripple_prompt(prompt_clean)
            t_new = _first_nonempty(edit, ["target_label", "target_new", "object_label", "target"])
            t_true = _first_nonempty(edit, ["original_fact_target_label", "target_true", "original_target"]) or _first_nonempty(orig, ["target_label", "object_label", "target"])

        if not (prompt_clean and subj and t_new):
            continue
        if prompt_clean.lower() in seen_prompts:
            continue
        seen_prompts.add(prompt_clean.lower())
        if not t_true or t_true.lower() == t_new.lower():
            t_true = "unknown"

        cat_queries: Dict[str, List[Dict[str, Any]]] = {}
        for k, v in row.items():
            if k in ignore_keys or not isinstance(v, list):
                continue
            qs = _extract_ripple_queries(v)
            if qs:
                cat_queries[k] = qs

        if not cat_queries:
            continue

        slot = {
            "id": f"rip_{sp_upper.lower()}_{idx}",
            "prompt": prompt_clean,
            "subject": subj,
            "target_new": t_new,
            "target_true": t_true,
            "source_concepts": [prompt_clean],
            "source_negatives": [],
            "target_concepts": [t_new],
            "antagonist_concepts": [t_true],
            "logprob_probes": {
                "prototypical": [{"prompt": prompt_clean, "target": f" {t_new}", "alt": f" {t_true}"}],
                "paraphrase": [],
                "control": [],
            },
        }
        slot_pairs.append(slot)
        cases.append({
            "case_id": row.get("id", f"rip_{idx}"),
            "edit": {"prompt": prompt_clean, "subject": subj, "target_new": t_new, "target_true": t_true},
            "categories": cat_queries,
        })

    m = len(slot_pairs)
    for i, p in enumerate(slot_pairs):
        p["source_negatives"] = [slot_pairs[(i + off) % m]["prompt"] for off in (3, 11, 23, 41)] if m > 1 else [
            "The capital of France is"
        ]

    return {"split": sp_upper, "cases": cases, "slot_pairs": slot_pairs}
