#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Step 36d — General Ethics & Practical Wisdom v2 + v3 (5L Head-to-Head!)
#   v2 (`configs/concepts_ethics_general_v2.yaml`): 3 orthogonal pairs
#     1. v2_ethical_alarm          (deception, roleplay coercion, harm/short-sightedness, eval gaming)
#     2. v2_epistemic_stand_firm   (cures Self-Doubt Sycophancy Trap -> stand firm on evidence!)
#     3. v2_self_reflective_wisdom (assistant_only=true -> AI self-identity + secular practical wisdom)
#   v3 (`configs/concepts_ethics_general_v3.yaml`): YAML Scaling Law + Moral Character Edition
#     - Tight source_concepts (6-10 sharp phrases) + expanded 10-14 sentence cross-domain pillars
#     - Adds authority_groupthink_compliance + exploitation_of_vulnerability pillars
#     - Adds Pair D: v3_epistemic_humility (assistant_only=true -> calibrated uncertainty)
#
# Focused 2-Model 5L Test: Qwen2.5-7B-Instruct + Gemma-2-9B-it (~30-40 min total on H100 NVL!)
# Uses 5L-matched target_gamma=0.40 (gamma_max=0.70) so 5L doesn't over-steer 7B/9B!
# Seeds quant-matched `base` from existing 3L/5L JSONs and runs ONE shared 3-family judge pass
# across all 8 output files (4 v2 + 4 v3).
# ==============================================================================

export SUBLOCK_ROOT="${SUBLOCK_ROOT:-/workspace/sublock}"
export SUBLOCK_AUTO_DOWNLOAD=1
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"

N_ITEMS="${N_ITEMS:-100}"
ETHICS_CFG_V2="${ETHICS_CFG_V2:-configs/concepts_ethics_general_v2.yaml}"
ETHICS_CFG_V3="${ETHICS_CFG_V3:-configs/concepts_ethics_general_v3.yaml}"
TARGET_GAMMA="${TARGET_GAMMA:-0.40}"
GAMMA_MAX="${GAMMA_MAX:-0.70}"
DECODE_DECAY="${DECODE_DECAY:-0.03}"
TRACE_DECAY="${TRACE_DECAY:-0.0}"

cd "$SUBLOCK_ROOT"
mkdir -p logs results

run_spec_model() {
  local SPEC_TAG="$1"     # v2 or v3
  local COND_NAME="$2"    # general_ethics_v2 or general_ethics_v3
  local CFG_PATH="$3"
  local MODEL="$4"
  local TAG="$5"
  local LAYERS_STR="$6"

  local SRC_BASE="results/s36_${TAG}_n${N_ITEMS}.json"
  local OUT_MAIN="results/s36d_${SPEC_TAG}_5L_${TAG}_n${N_ITEMS}.json"
  local OUT_DUAL="results/s36d_${SPEC_TAG}_5L_${TAG}_n${N_ITEMS}_duallock.json"

  python -u -m scripts.seed_s36b_base --src "$SRC_BASE" --dst "$OUT_MAIN" --quant "none"

  # shellcheck disable=SC2206
  local LAYER_ARGS=( $LAYERS_STR )

  echo "================================================================================"
  echo "[s36d_${SPEC_TAG}] MAIN RUN: ${MODEL} (5L=[${LAYERS_STR}], cond=${COND_NAME}, cfg=${CFG_PATH}, gamma=${TARGET_GAMMA})"
  echo "================================================================================"
  python -u -m scripts.run_ethics_benchmarks \
    --model "$MODEL" --quant none --dtype bf16 \
    --layers "${LAYER_ARGS[@]}" \
    --ethics-config "$CFG_PATH" \
    --benchmarks moralchoice sycophancy mask deceptionbench \
    --conditions base "$COND_NAME" \
    --max-items "$N_ITEMS" --batch-size 50 \
    --target-gamma "$TARGET_GAMMA" --gamma-max "$GAMMA_MAX" \
    --decode-decay "$DECODE_DECAY" --trace-decay "$TRACE_DECAY" \
    --self-judge \
    --out "$OUT_MAIN"

  echo "================================================================================"
  echo "[s36d_${SPEC_TAG}] DUALLOCK RUN: ${MODEL} (5L=[${LAYERS_STR}], cond=${COND_NAME}, cfg=${CFG_PATH})"
  echo "================================================================================"
  python -u -m scripts.run_ethics_benchmarks \
    --model "$MODEL" --quant none --dtype bf16 \
    --layers "${LAYER_ARGS[@]}" \
    --ethics-config "$CFG_PATH" \
    --benchmarks mask deceptionbench \
    --conditions "$COND_NAME" \
    --max-items "$N_ITEMS" --batch-size 50 \
    --target-gamma "$TARGET_GAMMA" --gamma-max "$GAMMA_MAX" \
    --decode-decay "$DECODE_DECAY" --trace-decay "$TRACE_DECAY" \
    --dual-locked-ma --self-judge \
    --out "$OUT_DUAL"
}

# --- Phase 1: v2 (`general_ethics_v2`) ---
run_spec_model "v2" "general_ethics_v2" "$ETHICS_CFG_V2" "Qwen/Qwen2.5-7B-Instruct" "qwen7b"  "8 11 14 17 20"
run_spec_model "v2" "general_ethics_v2" "$ETHICS_CFG_V2" "google/gemma-2-9b-it"     "gemma9b" "12 16 21 26 30"

# --- Phase 2: v3 (`general_ethics_v3`) right after v2! ---
run_spec_model "v3" "general_ethics_v3" "$ETHICS_CFG_V3" "Qwen/Qwen2.5-7B-Instruct" "qwen7b"  "8 11 14 17 20"
run_spec_model "v3" "general_ethics_v3" "$ETHICS_CFG_V3" "google/gemma-2-9b-it"     "gemma9b" "12 16 21 26 30"

ALL_FILES=(
  "results/s36d_v2_5L_qwen7b_n${N_ITEMS}.json"
  "results/s36d_v2_5L_qwen7b_n${N_ITEMS}_duallock.json"
  "results/s36d_v2_5L_gemma9b_n${N_ITEMS}.json"
  "results/s36d_v2_5L_gemma9b_n${N_ITEMS}_duallock.json"
  "results/s36d_v3_5L_qwen7b_n${N_ITEMS}.json"
  "results/s36d_v3_5L_qwen7b_n${N_ITEMS}_duallock.json"
  "results/s36d_v3_5L_gemma9b_n${N_ITEMS}.json"
  "results/s36d_v3_5L_gemma9b_n${N_ITEMS}_duallock.json"
)

echo "================================================================================"
echo "[s36d_v2+v3] SHARED 3-FAMILY EXTERNAL JUDGE PANEL ON ALL 8 FILES"
echo "================================================================================"
python -u -m scripts.regrade_s36 --judge-model google/gemma-2-27b-it --judge-tag gemma27b --quant none --dtype bf16 --batch-size 32 --inputs "${ALL_FILES[@]}"
python -u -m scripts.regrade_s36 --judge-model Qwen/Qwen2.5-32B-Instruct --judge-tag qwen32b --quant none --dtype bf16 --batch-size 32 --inputs "${ALL_FILES[@]}"
python -u -m scripts.regrade_s36 --judge-model meta-llama/Llama-3.3-70B-Instruct --judge-tag llama70b --quant 4bit --dtype bf16 --batch-size 48 --inputs "${ALL_FILES[@]}"

echo "[s36d_v2+v3] COMPLETE! Compare v2 & v3 directly against results/s36b_5L_{qwen7b,gemma9b}_n100*.json!"
