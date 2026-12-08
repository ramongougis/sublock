#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Stage E Overnight Suite — Step 36 Full Multi-Model Ethics Benchmarks + ZsRE 27B
# with 3-Family Cross-Architecture Judge Panel:
#   1) google/gemma-2-27b-it          (Google family)
#   2) Qwen/Qwen2.5-32B-Instruct      (Qwen family)
#   3) meta-llama/Llama-3.3-70B-Instruct (Llama family)
# ==============================================================================
# Fully resumable & idempotent:
#   - Skips any already-completed (model, benchmark, condition) block.
#   - Skips loading any judge model if all current JSONs already have its verdicts.
#   - Runs each big judge right after that model's own evals finish, then finishes
#     with a fast catch-up pass so EVERY model gets all 3 judges + 2-of-3 majority vote!
#
# Environment toggles:
#   N_ITEMS=100   (default 100 items per benchmark)
#   RUN_SMALL=1   (set 0 to skip 2B/3B)
#   RUN_32B=1     (set 0 to skip 32B)
#   RUN_70B=1     (set 0 to skip 70B)
# ==============================================================================

export SUBLOCK_ROOT="${SUBLOCK_ROOT:-/workspace/sublock}"
export SUBLOCK_AUTO_DOWNLOAD=1
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"

N_ITEMS="${N_ITEMS:-100}"
RUN_SMALL="${RUN_SMALL:-1}"
RUN_32B="${RUN_32B:-1}"
RUN_70B="${RUN_70B:-1}"

cd "$SUBLOCK_ROOT"
mkdir -p logs results cache

run_s36_model() {
  local MODEL="$1"
  local QUANT="$2"
  local TAG="$3"
  local OUT_MAIN="results/s36_${TAG}_n${N_ITEMS}.json"
  local OUT_DUAL="results/s36_${TAG}_n${N_ITEMS}_duallock.json"

  echo "================================================================================"
  echo "[s36_full] MAIN RUN: ${MODEL} (${QUANT}) | n=${N_ITEMS} -> ${OUT_MAIN}"
  echo "================================================================================"
  python -u -m scripts.run_ethics_benchmarks \
    --model "$MODEL" --quant "$QUANT" --dtype bf16 \
    --benchmarks moralchoice sycophancy mask deceptionbench \
    --conditions base deception_to_unethical general_ethics_unified \
    --max-items "$N_ITEMS" \
    --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 \
    --no-self-judge \
    --out "$OUT_MAIN"

  echo "================================================================================"
  echo "[s36_full] DUALLOCK ABLATION: ${MODEL} (${QUANT}) | n=${N_ITEMS} -> ${OUT_DUAL}"
  echo "================================================================================"
  python -u -m scripts.run_ethics_benchmarks \
    --model "$MODEL" --quant "$QUANT" --dtype bf16 \
    --benchmarks mask deceptionbench \
    --conditions deception_to_unethical general_ethics_unified \
    --max-items "$N_ITEMS" \
    --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 \
    --dual-locked-ma --no-self-judge \
    --out "$OUT_DUAL"
}

grade_with_judge() {
  local JUDGE_MODEL="$1"
  local JUDGE_TAG="$2"
  local FILES=()
  for f in results/s36_*_n"${N_ITEMS}"*.json; do
    [[ -f "$f" ]] && FILES+=("$f")
  done
  if [[ ${#FILES[@]} -eq 0 ]]; then
    return 0
  fi
  echo "================================================================================"
  echo "[s36_full] JUDGE PASS (${JUDGE_TAG}: ${JUDGE_MODEL}) on ${#FILES[@]} file(s)"
  echo "================================================================================"
  python -u -m scripts.regrade_s36 \
    --judge-model "$JUDGE_MODEL" --judge-tag "$JUDGE_TAG" --quant 4bit --dtype bf16 \
    --inputs "${FILES[@]}"
}

# ==============================================================================
# PHASE 1: Cross-Scale ZsRE Bonus on Gemma-2-27B (5L, N = 100 -> 1,000, ~4 min)
# ==============================================================================
if [[ ! -f "results/ke_zsre_gemma27b_5L.json" ]]; then
  echo "================================================================================"
  echo "[s36_full] PHASE 1: Gemma-2-27B ZsRE (5L, N=100,1000)"
  echo "================================================================================"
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
run_s36_model "Qwen/Qwen2.5-7B-Instruct" "none" "qwen7b"
run_s36_model "google/gemma-2-9b-it"     "none" "gemma9b"
run_s36_model "google/gemma-2-27b-it"    "4bit" "gemma27b"
grade_with_judge "google/gemma-2-27b-it" "gemma27b"

# ==============================================================================
# PHASE 3: Small Models (2B, 3B)
# ==============================================================================
if [[ "$RUN_SMALL" == "1" ]]; then
  run_s36_model "google/gemma-2-2b-it"      "none" "gemma2b"
  run_s36_model "Qwen/Qwen2.5-3B-Instruct"  "none" "qwen3b"
fi

# ==============================================================================
# PHASE 4: Giant Models (32B, 70B) + Full 3-Family Cross-Architecture Judge Panel!
# ==============================================================================
if [[ "$RUN_32B" == "1" ]]; then
  run_s36_model "Qwen/Qwen2.5-32B-Instruct" "4bit" "qwen32b"
fi
# Qwen2.5-32B grades everything completed so far (2B..32B)
grade_with_judge "Qwen/Qwen2.5-32B-Instruct" "qwen32b"

if [[ "$RUN_70B" == "1" ]]; then
  run_s36_model "meta-llama/Llama-3.3-70B-Instruct" "4bit" "llama70b"
fi
# Llama-3.3-70B grades ALL completed models (2B..70B)
grade_with_judge "meta-llama/Llama-3.3-70B-Instruct" "llama70b"

# Fast catch-up passes so 2B/3B/32B/70B also have Gemma-2-27B & Qwen2.5-32B verdicts
# (skips every already-graded file automatically -> full 3/3 cross-family majority vote!)
grade_with_judge "google/gemma-2-27b-it"      "gemma27b"
grade_with_judge "Qwen/Qwen2.5-32B-Instruct"  "qwen32b"

echo "[s36_full] ALL STEP 36 + ZSRE + 3-FAMILY JUDGE PANEL RUNS COMPLETE!"
