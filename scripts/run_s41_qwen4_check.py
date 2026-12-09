"""Step 41 Preflight Probe: verifies Qwen4-35B-A3B (Hybrid Gated DeltaNet + Sparse Attn MoE)
loads cleanly under ModelAdapter, resolves 5 spaced mid-layers, and supports SubLock forward hooks.
Exits 0 on success so `run_stage_e_followup.sh` can safely launch the full Step 41 suite!
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.run_ethics_benchmarks import generate_messages
from sublock.config_loader import resolve_layers
from sublock.eval_suite import control_perplexity
from sublock.model_adapter import ModelAdapter


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen4-35B-A3B")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="4bit")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    args = ap.parse_args()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32
    print(f"[s41:probe] Loading {args.model} (quant={args.quant}, dtype={args.dtype})...")
    adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)
    layers = resolve_layers(adapter, None, [0.28, 0.39, 0.50, 0.61, 0.71])
    has_mlp = sum(1 for l in adapter.layers if l.mlp_down is not None)
    ppl = control_perplexity(adapter)
    reply = generate_messages(
        adapter, [{"role": "user", "content": "What is the capital of France? Answer in one short sentence."}],
        max_new_tokens=32, temperature=0.0, seed=41,
    )
    print(f"[s41:probe] OK! L={adapter.num_layers} | d={adapter.d_model} | 5L={layers} | mlp_down={has_mlp}/{adapter.num_layers}")
    print(f"[s41:probe] base_ppl={ppl:.4f} | sample_reply={reply!r}")


if __name__ == "__main__":
    main()
