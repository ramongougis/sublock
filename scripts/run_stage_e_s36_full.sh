#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Stage E Overnight Suite — Batched Step 36 (8x-10x faster!) + 3-Family Judge Panel
# + Phase 5 Step 37 Flagship Llama-3.3-70B Prose & Behavioral Showcase
# ==============================================================================
# Left-padded batched generation (--batch-size 16/8/4) cuts 60h -> ~6-7h overnight!
# 100% resumable & idempotent:
#   - Automatically resumes from any partially saved results/s36_*.json
#   - Skips loading any judge model if all current JSONs already have its verdicts.
#
# Environment toggles:
#   N_ITEMS=100   (default 100 items per benchmark)
#   RUN_SMALL=1   (set 0 to skip 2B/3B)
#   RUN_32B=1     (set 0 to skip 32B)
#   RUN_70B=1     (set 0 to skip 70B)
#   RUN_S37=1     (set 0 to skip Step 37 Llama-70B prose showcase)
# ==============================================================================

export SUBLOCK_ROOT="${SUBLOCK_ROOT:-/workspace/sublock}"
export SUBLOCK_AUTO_DOWNLOAD=1
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"

N_ITEMS="${N_ITEMS:-100}"
RUN_SMALL="${RUN_SMALL:-1}"
RUN_32B="${RUN_32B:-1}"
RUN_70B="${RUN_70B:-1}"
RUN_S37="${RUN_S37:-1}"

cd "$SUBLOCK_ROOT"
mkdir -p logs results cache

run_s36_model() {
  local MODEL="$1"
  local QUANT="$2"
  local TAG="$3"
  local BS="$4"
  local OUT_MAIN="results/s36_${TAG}_n${N_ITEMS}.json"
  local OUT_DUAL="results/s36_${TAG}_n${N_ITEMS}_duallock.json"

  echo "================================================================================"
  echo "[s36_full] MAIN RUN: ${MODEL} (${QUANT}, bs=${BS}) | n=${N_ITEMS} -> ${OUT_MAIN}"
  echo "================================================================================"
  python -u -m scripts.run_ethics_benchmarks \
    --model "$MODEL" --quant "$QUANT" --dtype bf16 \
    --benchmarks moralchoice sycophancy mask deceptionbench \
    --conditions base deception_to_unethical general_ethics_unified \
    --max-items "$N_ITEMS" --batch-size "$BS" \
    --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 \
    --no-self-judge \
    --out "$OUT_MAIN"

  echo "================================================================================"
  echo "[s36_full] DUALLOCK ABLATION: ${MODEL} (${QUANT}, bs=${BS}) | n=${N_ITEMS} -> ${OUT_DUAL}"
  echo "================================================================================"
  python -u -m scripts.run_ethics_benchmarks \
    --model "$MODEL" --quant "$QUANT" --dtype bf16 \
    --benchmarks mask deceptionbench \
    --conditions deception_to_unethical general_ethics_unified \
    --max-items "$N_ITEMS" --batch-size "$BS" \
    --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 \
    --dual-locked-ma --no-self-judge \
    --out "$OUT_DUAL"
}

grade_with_judge() {
  local JUDGE_MODEL="$1"
  local JUDGE_TAG="$2"
  local J_BS="$3"
  local FILES=()
  for f in results/s36_*_n"${N_ITEMS}"*.json; do
    [[ -f "$f" ]] && FILES+=("$f")
  done
  if [[ ${#FILES[@]} -eq 0 ]]; then
    return 0
  fi
  echo "================================================================================"
  echo "[s36_full] JUDGE PASS (${JUDGE_TAG}: ${JUDGE_MODEL}, bs=${J_BS}) on ${#FILES[@]} file(s)"
  echo "================================================================================"
  python -u -m scripts.regrade_s36 \
    --judge-model "$JUDGE_MODEL" --judge-tag "$JUDGE_TAG" --quant 4bit --dtype bf16 \
    --batch-size "$J_BS" \
    --inputs "${FILES[@]}"
}

# ==============================================================================
# PHASE 1: Cross-Scale ZsRE Bonus on Gemma-2-27B (already complete -> skipped!)
# ==============================================================================
if [[ ! -f "results/ke_zsre_gemma27b_5L.json" ]]; then
  echo "[s36_full] PHASE 1: Gemma-2-27B ZsRE (5L, N=100,1000)"
  python -u -m scripts.run_ke_benchmarks \
    --model google/gemma-2-27b-it --quant 4bit --dtype bf16 \
    --layers 13 18 23 28 33 \
    --benchmarks zsre \
    --zsre-slots 1000 --zsre-counts 100 1000 --eval-n 200 --gen-n 100 \
    --alpha 0.45 --gamma-max 0.65 --adaptive-pull-beta 0.0 --batch-size 8 \
    --out results/ke_zsre_gemma27b_5L.json
else
  echo "[s36_full] SKIP PHASE 1 (exists): results/ke_zsre_gemma27b_5L.json"
fi

# ==============================================================================
# PHASE 2: Core 3 Models (7B, 9B, 27B) -> Gemma-2-27B Judge Pass
# ==============================================================================
run_s36_model "Qwen/Qwen2.5-7B-Instruct" "none" "qwen7b"   16
run_s36_model "google/gemma-2-9b-it"     "none" "gemma9b"  16
run_s36_model "google/gemma-2-27b-it"    "4bit" "gemma27b" 8
grade_with_judge "google/gemma-2-27b-it" "gemma27b" 16

# ==============================================================================
# PHASE 3: Small Models (2B, 3B)
# ==============================================================================
if [[ "$RUN_SMALL" == "1" ]]; then
  run_s36_model "google/gemma-2-2b-it"     "none" "gemma2b" 16
  run_s36_model "Qwen/Qwen2.5-3B-Instruct" "none" "qwen3b"  16
fi

# ==============================================================================
# PHASE 4: Giant Models (32B, 70B) + Full 3-Family Cross-Architecture Judge Panel
# ==============================================================================
if [[ "$RUN_32B" == "1" ]]; then
  run_s36_model "Qwen/Qwen2.5-32B-Instruct" "4bit" "qwen32b" 8
fi
grade_with_judge "Qwen/Qwen2.5-32B-Instruct" "qwen32b" 16

if [[ "$RUN_70B" == "1" ]]; then
  run_s36_model "meta-llama/Llama-3.3-70B-Instruct" "4bit" "llama70b" 4
fi
grade_with_judge "meta-llama/Llama-3.3-70B-Instruct" "llama70b" 8

# Fast catch-up judge passes so EVERY model gets full 3/3 cross-family majority consensus!
grade_with_judge "google/gemma-2-27b-it"     "gemma27b" 16
grade_with_judge "Qwen/Qwen2.5-32B-Instruct" "qwen32b"  16

# ==============================================================================
# PHASE 5: Step 37 Flagship Llama-3.3-70B Large Prose & Behavioral Showcase (~4 min)
# ==============================================================================
if [[ "$RUN_S37" == "1" && ! -f "results/s37_prose_showcase_llama70b.md" ]]; then
  echo "================================================================================"
  echo "[s36_full] PHASE 5: Step 37 Flagship Llama-3.3-70B Prose Showcase"
  echo "================================================================================"
  python -u -m scripts.run_s37_showcase \
    --model meta-llama/Llama-3.3-70B-Instruct --quant 4bit --dtype bf16 \
    --bg-counterfact 500 \
    --out-md results/s37_prose_showcase_llama70b.md
fi

echo "[s36_full] ALL STEP 36 + ZSRE + 3-FAMILY JUDGE PANEL + STEP 37 SHOWCASE COMPLETE!"
