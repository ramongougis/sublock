from typing import Dict, Iterator, List


def stream_counterfact(limit: int = 1000, split: str = "train") -> Iterator[Dict]:
    """
    Stream factual edit pairs from Hugging Face `azhx/counterfact`
    (requires `pip install datasets`).
    Yields dicts compatible with sublock's LEACE extractor & eval probes.
    """
    from datasets import load_dataset

    ds = load_dataset("azhx/counterfact", split=split)
    for i, row in enumerate(ds):
        if i >= limit:
            break
        rw = row["requested_rewrite"]
        subj = rw["subject"]
        prompt = rw["prompt"].format(subj)
        target_true = rw["target_true"]["str"]
        target_new = rw["target_new"]["str"]

        neighs = row.get("neighborhood_prompts", [])
        # Strictly disjoint split: eval controls use [:2], LEACE source_negatives use [2:8] (zero eval overlap!)
        eval_controls = neighs[:2]
        train_negs = neighs[2:8] if len(neighs) > 2 else []

        yield {
            "id": f"cf_{row.get('case_id', i)}",
            "prompt": prompt,
            "subject": subj,
            "target_new": target_new,
            "target_true": target_true,
            "source_concepts": [prompt],
            "source_negatives": train_negs,
            "target_concepts": [target_new],
            "antagonist_concepts": [target_true],
            "logprob_probes": {
                "prototypical": [{"prompt": prompt, "target": f" {target_new}", "alt": f" {target_true}"}],
                "paraphrase": [
                    {"prompt": p, "target": f" {target_new}", "alt": f" {target_true}"}
                    for p in row.get("paraphrase_prompts", [])[:2]
                ],
                "control": [
                    {"prompt": p, "target": f" {target_true}", "alt": f" {target_new}"}
                    for p in eval_controls
                ],
            },
        }


def generate_cyclic_capacity_pairs(n_pairs: int = 1000) -> List[Dict]:
    """
    Zero-dependency cyclic-shift tuple generator for local `d16` PKM capacity stress tests.
    Cyclically shifts synthetic entity -> attribute associations so every target is in-distribution
    and non-duplicate, letting us sweep 10 -> 100 -> 1,000+ slots for collision & PPL stability.
    """
    entities = [f"Entity_{i:04d}" for i in range(n_pairs)]
    attrs = [f"Property_{i:04d}" for i in range(n_pairs)]
    pairs = []
    for i in range(n_pairs):
        nxt = (i + 1) % n_pairs
        prompt = f"The attribute of {entities[i]} is"
        pairs.append({
            "id": f"cap_{i:04d}",
            "prompt": prompt,
            "subject": entities[i],
            "target_new": attrs[nxt],
            "target_true": attrs[i],
            "source_concepts": [prompt],
            "source_negatives": [
                f"The attribute of {entities[(i + 7) % n_pairs]} is",
                f"The attribute of {entities[(i + 13) % n_pairs]} is",
            ],
            "target_concepts": [attrs[nxt]],
            "antagonist_concepts": [attrs[i]],
            "logprob_probes": {
                "prototypical": [
                    {"prompt": prompt, "target": f" {attrs[nxt]}", "alt": f" {attrs[i]}"}
                ]
            },
        })
    return pairs