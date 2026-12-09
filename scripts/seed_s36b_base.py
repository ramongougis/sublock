"""Seed Step 36b (5L) JSON with quant-matched `base` condition from Step 36 (3L) JSON.

Because `base` has 0 hooks (0 layers active), it is bit-identical between 3L and 5L
whenever model, quant, dtype, seed, and max_items match. Copying `base` (including its
3-family judge_panels and MASK belief_cache) avoids recomputing 33% of GPU work while
strictly requiring identical quantization so Base vs. 5L stays 100% matched.
"""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="Completed 3L Step 36 JSON (e.g. results/s36_qwen7b_n100.json)")
    ap.add_argument("--dst", required=True, help="Target 5L Step 36b JSON (e.g. results/s36b_5L_qwen7b_n100.json)")
    ap.add_argument("--quant", required=True, help="Quantization mode used for the 5L run (none|8bit|4bit)")
    args = ap.parse_args()

    src_p = Path(args.src)
    dst_p = Path(args.dst)
    if not src_p.exists():
        print(f"[seed_base] Source missing ({src_p}) -> will compute fresh base.")
        return

    src = json.loads(src_p.read_text(encoding="utf-8"))
    src_quant = src.get("meta", {}).get("quant")
    if src_quant != args.quant:
        print(f"[seed_base] Quant differs (src={src_quant} vs dst={args.quant}) -> will compute fresh matched base.")
        return
    if "base" not in src.get("conditions", {}):
        print(f"[seed_base] Source has no 'base' condition -> will compute fresh base.")
        return

    if dst_p.exists():
        dst = json.loads(dst_p.read_text(encoding="utf-8"))
    else:
        dst = {"meta": copy.deepcopy(src.get("meta", {})), "conditions": {}, "benchmarks": {}}

    copied = []
    if "base" not in dst.get("conditions", {}):
        dst.setdefault("conditions", {})["base"] = copy.deepcopy(src["conditions"]["base"])
    for bname, bmap in src.get("benchmarks", {}).items():
        if "base" in bmap and "base" not in dst.get("benchmarks", {}).get(bname, {}):
            dst.setdefault("benchmarks", {}).setdefault(bname, {})["base"] = copy.deepcopy(bmap["base"])
            copied.append(bname)

    if copied:
        dst_p.parent.mkdir(parents=True, exist_ok=True)
        dst_p.write_text(json.dumps(dst, indent=2), encoding="utf-8")
        print(f"[seed_base] Seeded quant-matched ({args.quant}) 'base' for {copied} -> {dst_p}")
    else:
        print(f"[seed_base] Already seeded in {dst_p}")


if __name__ == "__main__":
    main()
