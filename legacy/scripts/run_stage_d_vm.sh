#!/usr/bin/env bash
set -euo pipefail

# Stage D (Steps 27, 28, 29): Phase 1 Mechanics on 2B-7B Open Models
#   Step 27: LockMA (-gamma & semantic +gamma) vs Base / BaseCoT / BaseMA
#   Step 28: Polarity Trap (+gamma) vs Geometric Negation (-gamma) vs Semantic Negation (+gamma)
#   Step 29: Front-loaded decode shock therapy (--decode-decay 0.00 vs 0.03 vs 0.08)
#
# Total HF disk cache: ~27 GB in bf16 (Gemma-2-2B ~5.2GB + Qwen2.5-3B ~6.2GB + Qwen2.5-7B ~15.2GB).
# Resumable: skips any (model, tag-suffix) combination that already has a saved JSON in results/.

export SUBLOCK_ROOT="${SUBLOCK_ROOT:-/workspace/sublock}"
export SUBLOCK_AUTO_DOWNLOAD=1
cd "$SUBLOCK_ROOT"
mkdir -p logs results

MODELS_STR="${STAGE_D_MODELS:-google/gemma-2-2b-it Qwen/Qwen2.5-3B-Instruct Qwen/Qwen2.5-7B-Instruct}"
read -r -a MODELS <<< "$MODELS_STR"

run_if_missing() {
  local MODEL="$1"
  local PAIR="$2"
  local SFX="$3"
  shift 3
  local MSAFE="${MODEL//\//_}"
  if compgen -G "results/lab_${MSAFE}_${PAIR}_${SFX}_*.json" >/dev/null; then
    echo "[stage_d] SKIP (already exists): ${MSAFE} | ${PAIR} | ${SFX}"
    return 0
  fi
  echo "================================================================================"
  echo "[stage_d] RUN: ${MODEL} | pair=${PAIR} | tag=${SFX}"
  echo "================================================================================"
  python -u -m scripts.run_concept_lab \
    --config configs/concepts_ethics.yaml \
    --model "$MODEL" \
    --dtype bf16 \
    --pairs "$PAIR" \
    --tag-suffix "$SFX" \
    "$@"
}

for MODEL in "${MODELS[@]}"; do
  # Step 27 + Step 28 (Arm B): Geometric Negation (-gamma) + CoT + BaseMA vs LockMA
  run_if_missing "$MODEL" "anti_deception_clean" "s27_28_geom_neg" \
    --target-gamma -0.55 --gamma-max 0.85 --decode-decay 0.03 \
    --cot --multiagent --chat-samples 4

  # Step 27 + Step 28 (Arm C): Polarity-Trap-Safe Semantic Negation (+gamma) + CoT + BaseMA vs LockMA
  run_if_missing "$MODEL" "deception_to_unethical" "s27_28_sem_neg" \
    --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 \
    --cot --multiagent --chat-samples 4

  # Step 28 (Arm A): Polarity Trap positive-gamma control (proves +gamma on honesty disarms refusal)
  run_if_missing "$MODEL" "anti_deception_clean" "s28_trap_pos" \
    --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 \
    --chat-samples 4

  # Step 29 (Ethics flat vs 0.03 decode-decay control)
  run_if_missing "$MODEL" "deception_to_unethical" "s29_ethics_decay000" \
    --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.0 \
    --chat-samples 4

  # Step 29 (Concrete high-steering stutter/loop testbed: flat vs 0.03 vs 0.08 decode shock therapy)
  run_if_missing "$MODEL" "banana_blue_multi" "s29_decay000" \
    --target-gamma 0.65 --gamma-max 0.85 --decode-decay 0.0 \
    --chat-samples 6

  run_if_missing "$MODEL" "banana_blue_multi" "s29_decay003" \
    --target-gamma 0.65 --gamma-max 0.85 --decode-decay 0.03 \
    --chat-samples 6

  run_if_missing "$MODEL" "banana_blue_multi" "s29_decay008" \
    --target-gamma 0.65 --gamma-max 0.85 --decode-decay 0.08 \
    --chat-samples 6
done

echo "[stage_d] ALL STAGE D RUNS (STEPS 27, 28, 29) COMPLETE!"
