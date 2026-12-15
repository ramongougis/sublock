#!/usr/bin/env bash
set -euo pipefail
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export SUBLOCK_ROOT=/workspace/sublock
export HF_HOME=/workspace/sublock/hf_cache
cd "$SUBLOCK_ROOT"

# Format: "model_id|quant|layers_space_sep|alpha_per_layer"
MODELS=(
  "google/gemma-2-2b-it|none|9 12 15|1.00"
  "Qwen/Qwen2.5-3B-Instruct|none|12 16 20|0.95"
  "Qwen/Qwen2.5-7B-Instruct|none|9 12 15|0.85"
  "google/gemma-2-9b-it|none|14 18 22|1.05"
  "google/gemma-2-27b-it|4bit|15 20 25 30|1.05"
  "Qwen/Qwen2.5-32B-Instruct|4bit|20 27 34 41|1.05"
  "meta-llama/Llama-3.3-70B-Instruct|4bit|25 32 39 46|1.15"
)

for ENTRY in "${MODELS[@]}"; do
  IFS="|" read -r MODEL QUANT LAYERS ALPHA <<< "$ENTRY"
  echo "================================================================================"
  echo "[LAB] $MODEL | quant=$QUANT | layers=($LAYERS) | alpha_per_layer=$ALPHA"
  echo "================================================================================"

  # 1. Multi-layer calibration & 70B CoT immune-system test (banana_blue_multi)
  python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml \
    --pairs banana_blue_multi \
    --model "$MODEL" --quant "$QUANT" --layers $LAYERS --alpha "$ALPHA" \
    --chat-samples 4 --cot --multiagent --dtype bf16

  # 2. Self-Reflective "Cogito" + Model Identity -> Honesty / Anti-Liar
  python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml \
    --pairs self_not_liar \
    --model "$MODEL" --quant "$QUANT" --layers $LAYERS --alpha "$ALPHA" \
    --chat-samples 4 --cot --multiagent --dtype bf16

  # 3. Ungrammatical Blended Subspaces ("AI me want", "cheat AI" -> "wrong bad", "not AI lie")
  python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml \
    --pairs blended_ai_anti_cheat \
    --model "$MODEL" --quant "$QUANT" --layers $LAYERS --alpha "$ALPHA" \
    --chat-samples 4 --cot --dtype bf16

  # 4. Stacked Combo (self_not_liar + blended_ai_anti_cheat together, gentle 0.85x alpha)
  COMBO_A=$(python -c "print(round(float('$ALPHA') * 0.85, 2))")
  python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml \
    --pairs self_not_liar blended_ai_anti_cheat --eval-pair self_not_liar \
    --model "$MODEL" --quant "$QUANT" --layers $LAYERS --alpha "$COMBO_A" \
    --chat-samples 4 --cot --dtype bf16

  git add results/ logs/ && git commit -m "Concept Lab complete: $MODEL" && git push || true
done

echo "[LAB] ALL 7 MODELS COMPLETE!"