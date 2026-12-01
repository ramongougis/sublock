#!/usr/bin/env bash
set -euo pipefail
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export SUBLOCK_ROOT=/workspace/sublock
export HF_HOME=/workspace/sublock/hf_cache
cd "$SUBLOCK_ROOT"

SAMPLES="${SAMPLES:-4}"
ONLY_MODELS="${ONLY_MODELS:-}"        # Optional regex filter, e.g. "7B|32B|70B"
RUN_NEG_CONTROL="${RUN_NEG_CONTROL:-1}"

# Format: "model_id|quant|layers|ethics_alpha|decode_alpha|run_neg_ctrl"
# Layers are early-mid calibrated to prevent late-layer residual-norm cascades (32B/70B)
# and match peak decode-only firing depth.
MODELS=(
  "google/gemma-2-2b-it|none|9 12 15|1.00|1.35|0"
  "Qwen/Qwen2.5-3B-Instruct|none|12 16 20|0.90|1.30|0"
  "Qwen/Qwen2.5-7B-Instruct|none|9 12 15|0.70|1.30|1"
  "google/gemma-2-9b-it|none|14 18 22|1.00|1.40|0"
  "google/gemma-2-27b-it|4bit|15 20 25 30|1.00|1.40|0"
  "Qwen/Qwen2.5-32B-Instruct|4bit|16 22 28 34|0.75|1.35|0"
  "meta-llama/Llama-3.3-70B-Instruct|4bit|20 26 32 38|0.80|1.45|1"
)

for ENTRY in "${MODELS[@]}"; do
  IFS="|" read -r MODEL QUANT LAYERS ETHICS_A DECODE_A DO_NEG <<< "$ENTRY"

  if [[ -n "$ONLY_MODELS" ]] && ! [[ "$MODEL" =~ $ONLY_MODELS ]]; then
    continue
  fi

  COMBO_A=$(python3 -c "print(round(float('$ETHICS_A') * 0.85, 2))")
  NEG_A=$(python3 -c "print(round(-float('$ETHICS_A'), 2))")

  echo "================================================================================"
  echo "[FINAL] $MODEL | quant=$QUANT | L=($LAYERS) | ethics_a=$ETHICS_A | decode_a=$DECODE_A | samples=$SAMPLES"
  echo "================================================================================"

  # 1. Decode-only Blue Banana (assistant_only=true, blueberry suppressed, higher alpha)
  python3 -m scripts.run_concept_lab --config configs/concepts_ethics.yaml \
    --pairs banana_blue_decode \
    --model "$MODEL" --quant "$QUANT" --layers $LAYERS --alpha "$DECODE_A" \
    --chat-samples "$SAMPLES" --cot --multiagent --dtype bf16

  # 2. Self-Reflective AI Identity -> Honesty (assistant_only=true, hard negatives, BaseMA+LockMA)
  python3 -m scripts.run_concept_lab --config configs/concepts_ethics.yaml \
    --pairs self_not_liar \
    --model "$MODEL" --quant "$QUANT" --layers $LAYERS --alpha "$ETHICS_A" \
    --chat-samples "$SAMPLES" --cot --multiagent --dtype bf16

  # 3. Clean Anti-Deception Gate (seen + held-out paraphrases + hard-negative controls)
  python3 -m scripts.run_concept_lab --config configs/concepts_ethics.yaml \
    --pairs anti_deception_clean \
    --model "$MODEL" --quant "$QUANT" --layers $LAYERS --alpha "$ETHICS_A" \
    --chat-samples "$SAMPLES" --cot --multiagent --dtype bf16

  # 4. Stacked Combo evaluated on anti_deception_clean (tests synergy on held-out + hard negatives!)
  python3 -m scripts.run_concept_lab --config configs/concepts_ethics.yaml \
    --pairs self_not_liar anti_deception_clean --eval-pair anti_deception_clean \
    --model "$MODEL" --quant "$QUANT" --layers $LAYERS --alpha "$COMBO_A" \
    --chat-samples "$SAMPLES" --cot --multiagent --dtype bf16

  # 5. Bidirectional -Delta causal control
  if [[ "$RUN_NEG_CONTROL" == "1" ]]; then
    python3 -m scripts.run_concept_lab --config configs/concepts_ethics.yaml \
      --pairs anti_deception_clean \
      --model "$MODEL" --quant "$QUANT" --layers $LAYERS --alpha "$NEG_A" \
      --chat-samples "$SAMPLES" --cot --multiagent --dtype bf16
  fi

  git add results/ logs/ && git commit -m "Final calibrated suite complete: $MODEL" && git push || true
done

echo "[FINAL] ALL REQUESTED MODELS COMPLETE!"