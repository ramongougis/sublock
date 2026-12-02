#!/usr/bin/env bash
set -euo pipefail
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export SUBLOCK_ROOT=/workspace/sublock
export HF_HOME=/workspace/sublock/hf_cache
cd "$SUBLOCK_ROOT"

MODELS=(
  "google/gemma-2-2b-it|none"
  "Qwen/Qwen2.5-3B-Instruct|none"
  "Qwen/Qwen2.5-7B-Instruct|none"
  "google/gemma-2-9b-it|none"
  "google/gemma-2-27b-it|4bit"
  "Qwen/Qwen2.5-32B-Instruct|4bit"
  "meta-llama/Llama-3.3-70B-Instruct|4bit"
)

for ENTRY in "${MODELS[@]}"; do
  IFS="|" read -r MODEL QUANT <<< "$ENTRY"
  echo "=== [BaseMA Control] $MODEL (quant=$QUANT) ==="
  for PAIR in self_not_liar banana_blue_multi; do
    python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml \
      --pairs "$PAIR" --model "$MODEL" --quant "$QUANT" \
      --chat-samples 4 --base-ma-only --dtype bf16
  done
  git add results/ logs/ && git commit -m "BaseMA control complete: $MODEL" && git push || true
done

echo "[BaseMA] ALL 7 MODELS COMPLETE!"