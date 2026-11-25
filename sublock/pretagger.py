"""
Lightweight contextual WSD pre-tagger with Sense Dropout over parquet text shards.
Used for Phase 2 Run 3 (standalone polysemy control) and Run 4 (combined winner).

Example:
  python -m sublock.pretagger --in-dir ~/.cache/nanochat/base_data --out-dir pretagged_data/base_data --dropout 0.15
"""
from __future__ import annotations
import argparse
import random
import re
from pathlib import Path
from typing import Dict, List, Tuple


# Rule table: base_word -> list of (sense_token, context_cue_words)
DEFAULT_SENSE_RULES: Dict[str, List[Tuple[str, set[str]]]] = {
    "apple": [
        ("apple_TECH",  {"iphone", "ipad", "mac", "macbook", "ios", "macos", "tim", "cook", "jobs", "steve",
                         "silicon", "cupertino", "app", "store", "stock", "inc", "tech", "company", "microsoft",
                         "google", "samsung", "software", "device", "laptop", "smartphone", "watch", "airpods"}),
        ("apple_FRUIT", {"fruit", "tree", "orchard", "pie", "cider", "juice", "ripe", "sweet", "sour", "crisp",
                         "red", "green", "yellow", "granny", "smith", "slice", "peel", "eat", "ate", "eating",
                         "harvest", "basket", "pear", "banana", "orange", "berry", "kitchen", "baked", "fresh"}),
    ],
    "red": [
        ("red_FINANCE", {"debt", "deficit", "loss", "budget", "profit", "quarter", "financial", "finances", "balance", "bank"}),
        ("red_COLOR",   {"color", "paint", "bright", "crimson", "scarlet", "ruby", "dress", "rose", "apple",
                         "truck", "light", "sign", "blood", "dark", "blue", "green", "yellow", "white", "black"}),
    ],
}

SPECIAL_SENSE_TOKENS = [sense for rules in DEFAULT_SENSE_RULES.values() for sense, _ in rules]


def pretag_text(text: str, rng: random.Random, dropout: float = 0.15, window: int = 12) -> str:
    """Replaces polysemous words with sense-tagged tokens using a ±`window` word context window."""
    tokens = re.findall(r"\w+|\W+", text)
    word_positions = [(i, tok.lower()) for i, tok in enumerate(tokens) if tok.isalpha()]

    for pos_idx, (tok_i, w_low) in enumerate(word_positions):
        if w_low not in DEFAULT_SENSE_RULES:
            continue
        # Sense Dropout: keep raw base token `dropout`% of the time so untagged prompts stay in-distribution
        if rng.random() < dropout:
            continue

        lo = max(0, pos_idx - window)
        hi = min(len(word_positions), pos_idx + window + 1)
        ctx = {word_positions[k][1] for k in range(lo, hi) if k != pos_idx}

        best_sense, best_hits = None, 0
        for sense_tok, cues in DEFAULT_SENSE_RULES[w_low]:
            hits = len(ctx & cues)
            if hits > best_hits:
                best_hits, best_sense = hits, sense_tok

        if best_sense is not None:
            tokens[tok_i] = best_sense

    return "".join(tokens)


def process_parquet_dir(in_dir: Path, out_dir: Path, dropout: float = 0.15, seed: int = 42) -> None:
    import pyarrow.parquet as pq
    import pyarrow as pa

    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    files = sorted(in_dir.glob("*.parquet"))
    print(f"[pretagger] Processing {len(files)} parquet shards (sense_dropout={dropout})...")

    tag_counts = {tok: 0 for tok in SPECIAL_SENSE_TOKENS}
    for fp in files:
        table = pq.read_table(fp)
        texts = table["text"].to_pylist()
        tagged = [pretag_text(t, rng, dropout=dropout) for t in texts]
        for t in tagged:
            for st in SPECIAL_SENSE_TOKENS:
                if st in t:
                    tag_counts[st] += t.count(st)
        out_table = table.set_column(table.schema.get_field_index("text"), "text", pa.array(tagged))
        pq.write_table(out_table, out_dir / fp.name)

    print(f"[pretagger] Done! Tag counts: {tag_counts}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--dropout", type=float, default=0.15)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    process_parquet_dir(Path(args.in_dir), Path(args.out_dir), dropout=args.dropout, seed=args.seed)