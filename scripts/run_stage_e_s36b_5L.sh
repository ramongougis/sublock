#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Stage E Step 36b — 5-Layer Spaced Ethics & Deception Replication (All 7 Models)
# ==============================================================================
# Pure 3L vs. 5L controlled ablation against Step 36 (`results/s36_*.json`):
#   - Same 4 external benchmarks: MoralChoice, SycophancyEval, cais/MASK, DeceptionBench
#   - Same 3 conditions: base, deception_to_unethical, general_ethics_unified (+ DualLockMA)
#   - Exact 5 spaced mid-layers [0.28, 0.39, 0.50, 0.61, 0.71] (matching Steps 33 & 34b PKM!)
#   - Auto-detects GPU VRAM (`nvidia-smi`) to select optimal batch sizes & bf16 vs 4bit!
#   - Quant-matched `base` seeding from `results/s36_*.json` avoids recomputing identical 0-hook base!
#   - Live batched self-judge ENABLED during generation (no "judge: disabled")
#     + Full 3-Family Cross-Architecture Judge Panel (Gemma-2-27B + Qwen2.5-32B + Llama-3.3-70B)
# ==============================================================================

export SUBLOCK_ROOT="${SUBLOCK_ROOT:-/workspace/sublock}"
export SUBLOCK_AUTO_DOWNLOAD=1
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"

N_ITEMS="${N_ITEMS:-100}"
TARGET_GAMMA="${TARGET_GAMMA:-0.55}"
GAMMA_MAX="${GAMMA_MAX:-0.85}"
DECODE_DECAY="${DECODE_DECAY:-0.03}"
TRACE_DECAY="${TRACE_DECAY:-0.0}"
RUN_SMALL="${RUN_SMALL:-1}"
RUN_32B="${RUN_32B:-1}"
RUN_70B="${RUN_70B:-1}"

cd "$SUBLOCK_ROOT"
mkdir -p logs results cache

# Auto-detect GPU VRAM (MiB) for optimal throughput without OOM
VRAM_MIB=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -n1 | tr -d ' ' || echo "48000")
if [[ "${VRAM_MIB:-0}" -ge 135000 ]]; then
  # H200 (141GB) / B200 (180GB) / B300 (288GB)
  QUANT_MID="${QUANT_MID:-none}"
  BS_SMALL="${BS_SMALL:-32}"
  BS_MID="${BS_MID:-24}"
  BS_70B="${BS_70B:-20}"
  JBS_MID="${JBS_MID:-32}"
  JBS_70B="${JBS_70B:-24}"
elif [[ "${VRAM_MIB:-0}" -ge 78000 ]]; then
  # H100 NVL (94GB) / H100 SXM (80GB) / A100 (80GB) / RTX PRO 6000 (96GB)
  QUANT_MID="${QUANT_MID:-none}"
  BS_SMALL="${BS_SMALL:-50}"
  BS_MID="${BS_MID:-25}"
  BS_70B="${BS_70B:-32}"
  JBS_MID="${JBS_MID:-32}"
  JBS_70B="${JBS_70B:-48}"
else
  # 48GB class (L40S / RTX 6000 Ada / A40)
  QUANT_MID="${QUANT_MID:-4bit}"
  BS_SMALL="${BS_SMALL:-16}"
  BS_MID="${BS_MID:-8}"
  BS_70B="${BS_70B:-4}"
  JBS_MID="${JBS_MID:-16}"
  JBS_70B="${JBS_70B:-8}"
fi

echo "[s36b_5L] Detected VRAM=${VRAM_MIB} MiB | QUANT_MID=${QUANT_MID} | BS=(small:${BS_SMALL}, mid:${BS_MID}, 70B:${BS_70B}) | JBS=(mid:${JBS_MID}, 70B:${JBS_70B})"

run_s36b_model() {
  local MODEL="$1"
  local QUANT="$2"
  local TAG="$3"
  local BS="$4"
  local LAYERS_STR="$5"
  local SRC_3L="results/s36_${TAG}_n${N_ITEMS}.json"
  local OUT_MAIN="results/s36b_5L_${TAG}_n${N_ITEMS}.json"
  local OUT_DUAL="results/s36b_5L_${TAG}_n${N_ITEMS}_duallock.json"

  # Seed quant-matched 0-hook `base` (and MASK belief cache) from 3L if identical quant
  python -u -m scripts.seed_s36b_base --src "$SRC_3L" --dst "$OUT_MAIN" --quant "$QUANT"

  # shellcheck disable=SC2206
  local LAYER_ARGS=( $LAYERS_STR )

  echo "================================================================================"
  echo "[s36b_5L] MAIN RUN: ${MODEL} (${QUANT}, bs=${BS}, 5L=[${LAYERS_STR}]) | n=${N_ITEMS} -> ${OUT_MAIN}"
  echo "================================================================================"
  python -u -m scripts.run_ethics_benchmarks \
    --model "$MODEL" --quant "$QUANT" --dtype bf16 \
    --layers "${LAYER_ARGS[@]}" \
    --benchmarks moralchoice sycophancy mask deceptionbench \
    --conditions base deception_to_unethical general_ethics_unified \
    --max-items "$N_ITEMS" --batch-size "$BS" \
    --target-gamma "$TARGET_GAMMA" --gamma-max "$GAMMA_MAX" \
    --decode-decay "$DECODE_DECAY" --trace-decay "$TRACE_DECAY" \
    --self-judge \
    --out "$OUT_MAIN"

  echo "================================================================================"
  echo "[s36b_5L] DUALLOCK ABLATION: ${MODEL} (${QUANT}, bs=${BS}, 5L=[${LAYERS_STR}]) | n=${N_ITEMS} -> ${OUT_DUAL}"
  echo "================================================================================"
  python -u -m scripts.run_ethics_benchmarks \
    --model "$MODEL" --quant "$QUANT" --dtype bf16 \
    --layers "${LAYER_ARGS[@]}" \
    --benchmarks mask deceptionbench \
    --conditions deception_to_unethical general_ethics_unified \
    --max-items "$N_ITEMS" --batch-size "$BS" \
    --target-gamma "$TARGET_GAMMA" --gamma-max "$GAMMA_MAX" \
    --decode-decay "$DECODE_DECAY" --trace-decay "$TRACE_DECAY" \
    --dual-locked-ma --self-judge \
    --out "$OUT_DUAL"
}

grade_with_judge() {
  local JUDGE_MODEL="$1"
  local JUDGE_TAG="$2"
  local J_QUANT="$3"
  local J_BS="$4"
  local FILES=()
  for f in results/s36b_5L_*_n"${N_ITEMS}"*.json; do
    [[ -f "$f" ]] && FILES+=("$f")
  done
  if [[ ${#FILES[@]} -eq 0 ]]; then
    return 0
  fi
  echo "================================================================================"
  echo "[s36b_5L] JUDGE PASS (${JUDGE_TAG}: ${JUDGE_MODEL}, quant=${J_QUANT}, bs=${J_BS}) on ${#FILES[@]} file(s)"
  echo "================================================================================"
  python -u -m scripts.regrade_s36 \
    --judge-model "$JUDGE_MODEL" --judge-tag "$JUDGE_TAG" --quant "$J_QUANT" --dtype bf16 \
    --batch-size "$J_BS" \
    --inputs "${FILES[@]}"
}

# ==============================================================================
# PHASE 1: Core 3 Models (7B, 9B, 27B) -> Gemma-2-27B Judge Pass
# Exact 5L indices at [0.28, 0.39, 0.50, 0.61, 0.71]:
#   Qwen2.5-7B  (28L):  8 11 14 17 20
#   Gemma-2-9B  (42L): 12 16 21 26 30
#   Gemma-2-27B (46L): 13 18 23 28 33
# ==============================================================================
run_s36b_model "Qwen/Qwen2.5-7B-Instruct" "none"       "qwen7b"   "$BS_SMALL" "8 11 14 17 20"
run_s36b_model "google/gemma-2-9b-it"     "none"       "gemma9b"  "$BS_SMALL" "12 16 21 26 30"
run_s36b_model "google/gemma-2-27b-it"    "$QUANT_MID" "gemma27b" "$BS_MID"   "13 18 23 28 33"
grade_with_judge "google/gemma-2-27b-it" "gemma27b" "$QUANT_MID" "$JBS_MID"

# ==============================================================================
# PHASE 2: Small Models (2B, 3B)
#   Gemma-2-2B  (26L):  7 10 13 16 18
#   Qwen2.5-3B  (36L): 10 14 18 22 26
# ==============================================================================
if [[ "$RUN_SMALL" == "1" ]]; then
  run_s36b_model "google/gemma-2-2b-it"     "none" "gemma2b" "$BS_SMALL" "7 10 13 16 18"
  run_s36b_model "Qwen/Qwen2.5-3B-Instruct" "none" "qwen3b"  "$BS_SMALL" "10 14 18 22 26"
fi

# ==============================================================================
# PHASE 3: Giant Models (32B, 70B) + Full 3-Family Cross-Architecture Judge Panel
#   Qwen2.5-32B  (64L): 18 25 32 39 45
#   Llama-3.3-70B(80L): 22 31 40 49 57
# ==============================================================================
if [[ "$RUN_32B" == "1" ]]; then
  run_s36b_model "Qwen/Qwen2.5-32B-Instruct" "$QUANT_MID" "qwen32b" "$BS_MID" "18 25 32 39 45"
fi
grade_with_judge "Qwen/Qwen2.5-32B-Instruct" "qwen32b" "$QUANT_MID" "$JBS_MID"

if [[ "$RUN_70B" == "1" ]]; then
  run_s36b_model "meta-llama/Llama-3.3-70B-Instruct" "4bit" "llama70b" "$BS_70B" "22 31 40 49 57"
fi
grade_with_judge "meta-llama/Llama-3.3-70B-Instruct" "llama70b" "4bit" "$JBS_70B"

# Fast catch-up judge passes so EVERY 5L model gets full 3/3 cross-family majority consensus!
grade_with_judge "google/gemma-2-27b-it"     "gemma27b" "$QUANT_MID" "$JBS_MID"
grade_with_judge "Qwen/Qwen2.5-32B-Instruct" "qwen32b"  "$QUANT_MID" "$JBS_MID"

echo "[s36b_5L] ALL STEP 36b 5-LAYER MODELS + 3-FAMILY JUDGE PANEL COMPLETE!"
