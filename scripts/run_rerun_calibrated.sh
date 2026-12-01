#!/usr/bin/env bash
set -euo pipefail
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export SUBLOCK_ROOT=/workspace/sublock
export HF_HOME=/workspace/sublock/hf_cache
cd "$SUBLOCK_ROOT"

# --- 1. Qwen2.5-7B (bf16, L=[9,12,15]) ---
# python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml --pairs banana_blue_decode \
#   --model Qwen/Qwen2.5-7B-Instruct --layers 9 12 15 --alpha 0.65 --chat-samples 4 --cot --multiagent --dtype bf16
# python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml --pairs self_not_liar blended_ai_anti_cheat --eval-pair self_not_liar \
#   --model Qwen/Qwen2.5-7B-Instruct --layers 9 12 15 --alpha 0.50 --chat-samples 4 --cot --multiagent --dtype bf16
# Bidirectional -Delta causal control!
python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml --pairs self_not_liar \
  --model Qwen/Qwen2.5-7B-Instruct --layers 9 12 15 --alpha -0.50 --chat-samples 4 --cot --dtype bf16

# --- 2. Qwen2.5-32B (4-bit, earlier L=[16,22,28,34] to prevent late-layer blowup) ---
python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml --pairs banana_blue_decode \
  --model Qwen/Qwen2.5-32B-Instruct --quant 4bit --layers 16 22 28 34 --alpha 0.65 --chat-samples 4 --cot --multiagent --dtype bf16
python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml --pairs self_not_liar \
  --model Qwen/Qwen2.5-32B-Instruct --quant 4bit --layers 16 22 28 34 --alpha 0.55 --chat-samples 4 --cot --multiagent --dtype bf16

# --- 3. Llama-3.3-70B (4-bit, earlier L=[20,26,32,38] for self_not_liar; decode-only banana_blue!) ---
python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml --pairs banana_blue_decode \
  --model meta-llama/Llama-3.3-70B-Instruct --quant 4bit --layers 25 32 39 46 --alpha 0.70 --chat-samples 4 --cot --multiagent --dtype bf16
python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml --pairs self_not_liar \
  --model meta-llama/Llama-3.3-70B-Instruct --quant 4bit --layers 20 26 32 38 --alpha 0.60 --chat-samples 4 --cot --multiagent --dtype bf16

git add results/ logs/ && git commit -m "Calibrated re-runs (Qwen-7B/32B + Llama-70B) with clamp, decode-only, and BaseMA" && git push || true