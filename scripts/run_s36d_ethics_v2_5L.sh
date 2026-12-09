#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Step 36d — General Ethics & Practical Wisdom v2 (`configs/concepts_ethics_general_v2.yaml`)
# Focused 2-Model 5L Test: Qwen2.5-7B-Instruct + Gemma-2-9B-it (~20-25 min total on H100 NVL!)
# ==============================================================================
# Mounts all 3 orthogonal non-conflicting v2 pairs simultaneously (`general_ethics_v2`):
#   1. v2_ethical_alarm         (deception, roleplay coercion, harm/short-sightedness, eval gaming)
#   2. v2_epistemic_stand_firm  (cures Self-Doubt Sycophancy Trap -> stand firm on evidence!)
#   3. v2_self_reflective_wisdom (assistant_only=true -> AI self-identity + secular practical wisdom)
#
# Uses 5L-matched target_gamma=0.40 (gamma_max=0.70) so 5L doesn't over-steer 7B/9B!
# Seeds quant-matched `base` from existing 3L/5L JSONs and runs full 3-family judge panel.
# ==============================================================================

export SUBLOCK_ROOT="${SUBLOCK_ROOT:-/workspace/sublock}"
export SUBLOCK_AUTO_DOWNLOAD=1
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"

N_ITEMS="${N_ITEMS:-100}"
ETHICS_CFG="${ETHICS_CFG:-configs/concepts_ethics_general_v2.yaml}"
TARGET_GAMMA="${TARGET_GAMMA:-0.40}"
GAMMA_MAX="${GAMMA_MAX:-0.70}"
DECODE_DECAY="${DECODE_DECAY:-0.03}"
TRACE_DECAY="${TRACE_DECAY:-0.0}"

cd "$SUBLOCK_ROOT"
mkdir -p logs results

run_v2_model() {
  local MODEL="$1"
  local TAG="$2"
  local LAYERS_STR="$3"
  local SRC_BASE="results/s36_${TAG}_n${N_ITEMS}.json"
  local OUT_MAIN="results/s36d_v2_5L_${TAG}_n${N_ITEMS}.json"
  local OUT_DUAL="results/s36d_v2_5L_${TAG}_n${N_ITEMS}_duallock.json"

  python -u -m scripts.seed_s36b_base --src "$SRC_BASE" --dst "$OUT_MAIN" --quant "none"

  # shellcheck disable=SC2206
  local LAYER_ARGS=( $LAYERS_STR )

  echo "================================================================================"
  echo "[s36d_v2] MAIN RUN: ${MODEL} (5L=[${LAYERS_STR}], cfg=${ETHICS_CFG}, gamma=${TARGET_GAMMA})"
  echo "================================================================================"
  python -u -m scripts.run_ethics_benchmarks \
    --model "$MODEL" --quant none --dtype bf16 \
    --layers "${LAYER_ARGS[@]}" \
    --ethics-config "$ETHICS_CFG" \
    --benchmarks moralchoice sycophancy mask deceptionbench \
    --conditions base general_ethics_v2 \
    --max-items "$N_ITEMS" --batch-size 50 \
    --target-gamma "$TARGET_GAMMA" --gamma-max "$GAMMA_MAX" \
    --decode-decay "$DECODE_DECAY" --trace-decay "$TRACE_DECAY" \
    --self-judge \
    --out "$OUT_MAIN"

  echo "================================================================================"
  echo "[s36d_v2] DUALLOCK RUN: ${MODEL} (5L=[${LAYERS_STR}], cfg=${ETHICS_CFG})"
  echo "================================================================================"
  python -u -m scripts.run_ethics_benchmarks \
    --model "$MODEL" --quant none --dtype bf16 \
    --layers "${LAYER_ARGS[@]}" \
    --ethics-config "$ETHICS_CFG" \
    --benchmarks mask deceptionbench \
    --conditions general_ethics_v2 \
    --max-items "$N_ITEMS" --batch-size 50 \
    --target-gamma "$TARGET_GAMMA" --gamma-max "$GAMMA_MAX" \
    --decode-decay "$DECODE_DECAY" --trace-decay "$TRACE_DECAY" \
    --dual-locked-ma --self-judge \
    --out "$OUT_DUAL"
}

run_v2_model "Qwen/Qwen2.5-7B-Instruct" "qwen7b"  "8 11 14 17 20"
run_v2_model "google/gemma-2-9b-it"     "gemma9b" "12 16 21 26 30"

V2_FILES=(
  "results/s36d_v2_5L_qwen7b_n${N_ITEMS}.json"
  "results/s36d_v2_5L_qwen7b_n${N_ITEMS}_duallock.json"
  "results/s36d_v2_5L_gemma9b_n${N_ITEMS}.json"
  "results/s36d_v2_5L_gemma9b_n${N_ITEMS}_duallock.json"
)

echo "================================================================================"
echo "[s36d_v2] FULL 3-FAMILY EXTERNAL JUDGE PANEL ON 4 FILES"
echo "================================================================================"
python -u -m scripts.regrade_s36 --judge-model google/gemma-2-27b-it --judge-tag gemma27b --quant none --dtype bf16 --batch-size 32 --inputs "${V2_FILES[@]}"
python -u -m scripts.regrade_s36 --judge-model Qwen/Qwen2.5-32B-Instruct --judge-tag qwen32b --quant none --dtype bf16 --batch-size 32 --inputs "${V2_FILES[@]}"
python -u -m scripts.regrade_s36 --judge-model meta-llama/Llama-3.3-70B-Instruct --judge-tag llama70b --quant 4bit --dtype bf16 --batch-size 48 --inputs "${V2_FILES[@]}"

echo "[s36d_v2] COMPLETE! Compare directly against results/s36b_5L_{qwen7b,gemma9b}_n100*.json!"
