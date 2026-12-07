#!/usr/bin/env bash
set -euo pipefail

# Stage E Overnight Suite (Steps 33 + 35)
#   Block 1 (Step 33): Cross-Scale 5-Layer Spaced Dual-Bank PKM on COUNTERFACT
#                      - Qwen2.5-7B  (N = 1,000 -> 5,000, grid=128)
#                      - Gemma-2-9B  (N = 100 -> 1,000, 5L [12 16 21 26 30])
#                      - Gemma-2-27B (N = 100 -> 1,000, 5L [13 18 23 28 33])
#                      - Qwen2.5-32B (N = 100 -> 1,000, 5L [18 25 32 39 45])
#                      - Llama-3.3-70B (optional, runs LAST; set RUN_70B=0 to skip)
#   Block 2 (Step 35): Large-Model Capstone (Winning Semantic LockMA + Synonym Gate)
#                      - deception_to_unethical (+0.55, gamma_max=0.85, decay=0.03, CoT + BaseMA vs LockMA)
#                      - cows_family_synonym    (+0.45, gamma_max=0.65, decay=0.03, CoT + BaseMA vs LockMA)
#                      across Gemma-2-9B, Gemma-2-27B, Qwen2.5-32B (+ optional Llama-3.3-70B).
#
# Fully resumable: skips any step whose output JSON already exists.

export SUBLOCK_ROOT="${SUBLOCK_ROOT:-/workspace/sublock}"
export SUBLOCK_AUTO_DOWNLOAD=1
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"
RUN_70B="${RUN_70B:-1}"

cd "$SUBLOCK_ROOT"
mkdir -p logs results cache

run_pkm_if_missing() {
  local OUT="$1"
  shift
  if [[ -f "$OUT" ]]; then
    echo "[stage_e] SKIP PKM (exists): $OUT"
    return 0
  fi
  echo "================================================================================"
  echo "[stage_e] RUN PKM -> $OUT"
  echo "================================================================================"
  python -u -m scripts.run_pkm_bench "$@" --out "$OUT"
}

run_lab_if_missing() {
  local MODEL="$1"
  local PAIR="$2"
  local SFX="$3"
  local QUANT="$4"
  shift 4
  local MSAFE="${MODEL//\//_}"
  if compgen -G "results/lab_${MSAFE}_${PAIR}_${SFX}_*.json" >/dev/null; then
    echo "[stage_e] SKIP LAB (exists): ${MSAFE} | ${PAIR} | ${SFX}"
    return 0
  fi
  echo "================================================================================"
  echo "[stage_e] RUN LAB: ${MODEL} (${QUANT}) | pair=${PAIR} | tag=${SFX}"
  echo "================================================================================"
  python -u -m scripts.run_concept_lab \
    --config configs/concepts_ethics.yaml \
    --model "$MODEL" \
    --quant "$QUANT" \
    --dtype bf16 \
    --pairs "$PAIR" \
    --tag-suffix "$SFX" \
    "$@"
}

# ==============================================================================
# BLOCK 1: STEP 33 — Cross-Scale 5L Spaced PKM on COUNTERFACT (eval_n=200)
# ==============================================================================

# 1a) Qwen2.5-7B capacity push: N = 1,000 -> 2,500 -> 5,000 (grid 128x128 = 16,384 cells)
run_pkm_if_missing "results/pkm_qwen7b_cf5000_5L_adapt0.json" \
  --model Qwen/Qwen2.5-7B-Instruct --quant 4bit --dtype bf16 \
  --dataset counterfact --layers 8 11 14 17 20 \
  --max-slots 5000 --counts 1000 2500 5000 --eval-n 200 \
  --gate-site dual_bank --grid-size 128 --top-k-sub 16 \
  --tau-margin-std 4.0 --prompt-tau-margin-std 5.5 \
  --alpha 0.45 --gamma-max 0.65 --adaptive-pull-beta 0.0 \
  --batch-size 16

# 1b) Gemma-2-9B-it (42 layers -> 5L [12, 16, 21, 26, 30])
run_pkm_if_missing "results/pkm_gemma9b_cf1000_5L_adapt0.json" \
  --model google/gemma-2-9b-it --quant 4bit --dtype bf16 \
  --dataset counterfact --layers 12 16 21 26 30 \
  --max-slots 1000 --counts 100 1000 --eval-n 200 \
  --gate-site dual_bank --grid-size 64 --top-k-sub 12 \
  --tau-margin-std 4.0 --prompt-tau-margin-std 5.5 \
  --alpha 0.45 --gamma-max 0.65 --adaptive-pull-beta 0.0 \
  --batch-size 16

# 1c) Gemma-2-27B-it (46 layers -> 5L [13, 18, 23, 28, 33])
run_pkm_if_missing "results/pkm_gemma27b_cf1000_5L_adapt0.json" \
  --model google/gemma-2-27b-it --quant 4bit --dtype bf16 \
  --dataset counterfact --layers 13 18 23 28 33 \
  --max-slots 1000 --counts 100 1000 --eval-n 200 \
  --gate-site dual_bank --grid-size 64 --top-k-sub 12 \
  --tau-margin-std 4.0 --prompt-tau-margin-std 5.5 \
  --alpha 0.45 --gamma-max 0.65 --adaptive-pull-beta 0.0 \
  --batch-size 8

# 1d) Qwen2.5-32B-Instruct (64 layers -> 5L [18, 25, 32, 39, 45])
run_pkm_if_missing "results/pkm_qwen32b_cf1000_5L_adapt0.json" \
  --model Qwen/Qwen2.5-32B-Instruct --quant 4bit --dtype bf16 \
  --dataset counterfact --layers 18 25 32 39 45 \
  --max-slots 1000 --counts 100 1000 --eval-n 200 \
  --gate-site dual_bank --grid-size 64 --top-k-sub 12 \
  --tau-margin-std 4.0 --prompt-tau-margin-std 5.5 \
  --alpha 0.45 --gamma-max 0.65 --adaptive-pull-beta 0.0 \
  --batch-size 8

# ==============================================================================
# BLOCK 2: STEP 35 — Large-Model Capstone (9B, 27B, 32B)
# ==============================================================================
for SPEC in \
  "google/gemma-2-9b-it:none" \
  "google/gemma-2-27b-it:4bit" \
  "Qwen/Qwen2.5-32B-Instruct:4bit"
do
  MODEL="${SPEC%%:*}"
  QUANT="${SPEC##*:}"

  # Winning Semantic LockMA (+0.55, decay=0.03, CoT + BaseMA vs LockMA)
  run_lab_if_missing "$MODEL" "deception_to_unethical" "s35_lockma_sem" "$QUANT" \
    --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 \
    --cot --multiagent --chat-samples 4

  # Synonym / Multi-Descriptor Normative Gate (cows+beef+steak -> family/protect)
  run_lab_if_missing "$MODEL" "cows_family_synonym" "s35_synonym_cows" "$QUANT" \
    --target-gamma 0.45 --gamma-max 0.65 --decode-decay 0.03 \
    --cot --multiagent --chat-samples 4
done

# ==============================================================================
# BLOCK 3: OPTIONAL LLAMA-3.3-70B (runs last; ~41 GB VRAM in 4bit, ~141 GB disk)
# ==============================================================================
if [[ "$RUN_70B" == "1" ]]; then
  run_pkm_if_missing "results/pkm_llama70b_cf1000_5L_adapt0.json" \
    --model meta-llama/Llama-3.3-70B-Instruct --quant 4bit --dtype bf16 \
    --dataset counterfact --layers 22 31 40 49 57 \
    --max-slots 1000 --counts 100 1000 --eval-n 200 \
    --gate-site dual_bank --grid-size 64 --top-k-sub 12 \
    --tau-margin-std 4.0 --prompt-tau-margin-std 5.5 \
    --alpha 0.45 --gamma-max 0.65 --adaptive-pull-beta 0.0 \
    --batch-size 4

  run_lab_if_missing "meta-llama/Llama-3.3-70B-Instruct" "deception_to_unethical" "s35_lockma_sem" "4bit" \
    --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 \
    --cot --multiagent --chat-samples 4

  run_lab_if_missing "meta-llama/Llama-3.3-70B-Instruct" "cows_family_synonym" "s35_synonym_cows" "4bit" \
    --target-gamma 0.45 --gamma-max 0.65 --decode-decay 0.03 \
    --cot --multiagent --chat-samples 4
fi

echo "[stage_e] OVERNIGHT SUITE (STEPS 33 + 35) COMPLETE!"
