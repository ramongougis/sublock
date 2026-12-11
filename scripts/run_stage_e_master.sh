#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Stage E Continuous Master Pipeline (Steps 36 Finish -> 37 [5L] -> 38 [5L] -> 36b [5L])
# ==============================================================================
# Runs everything prepped so far in ONE continuous, 100% resumable command:
#   Stage 1: Finish remaining Step 36 (3L) Llama-3.3-70B + full 3-family judge panel
#            across all 14 `results/s36_*_n100*.json` files.
#   Stage 2: Step 37 Flagship Llama-3.3-70B Prose & Behavioral Showcase (ALL 4 Showcases at 5L!)
#   Stage 3: Step 38 Single-Model Memory Paging + Offloading/Reinsertion (Qwen2.5-7B, 5L!)
#   Stage 4: Step 36b Full 7-Model 5-Layer Ethics & Deception Replication + 3-Family Judge Panel
#
# Auto-detects GPU VRAM (`nvidia-smi`) for optimal batch sizes & native bf16 on 80-94GB+ GPUs!
# ==============================================================================

export SUBLOCK_ROOT="${SUBLOCK_ROOT:-/workspace/sublock}"
export SUBLOCK_AUTO_DOWNLOAD=1
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"

N_ITEMS="${N_ITEMS:-100}"

cd "$SUBLOCK_ROOT"
mkdir -p logs results cache

VRAM_MIB=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -n1 | tr -d ' ' || echo "48000")
if [[ "${VRAM_MIB:-0}" -ge 135000 ]]; then
  QUANT_MID="${QUANT_MID:-none}"
  BS_70B="${BS_70B:-20}"
  JBS_MID="${JBS_MID:-32}"
  JBS_70B="${JBS_70B:-24}"
elif [[ "${VRAM_MIB:-0}" -ge 78000 ]]; then
  QUANT_MID="${QUANT_MID:-none}"
  BS_70B="${BS_70B:-32}"
  JBS_MID="${JBS_MID:-32}"
  JBS_70B="${JBS_70B:-48}"
else
  QUANT_MID="${QUANT_MID:-4bit}"
  BS_70B="${BS_70B:-4}"
  JBS_MID="${JBS_MID:-16}"
  JBS_70B="${JBS_70B:-8}"
fi

echo "================================================================================"
echo "[MASTER] VRAM=${VRAM_MIB} MiB | QUANT_MID=${QUANT_MID} | BS_70B=${BS_70B} | JBS=(mid:${JBS_MID}, 70B:${JBS_70B})"
echo "================================================================================"

grade_s36_3L() {
  local JUDGE_MODEL="$1"
  local JUDGE_TAG="$2"
  local J_QUANT="$3"
  local J_BS="$4"
  local FILES=()
  for f in results/s36_*_n"${N_ITEMS}"*.json; do
    [[ -f "$f" ]] && FILES+=("$f")
  done
  if [[ ${#FILES[@]} -eq 0 ]]; then
    return 0
  fi
  echo "================================================================================"
  echo "[MASTER:S36] JUDGE PASS (${JUDGE_TAG}: ${JUDGE_MODEL}, quant=${J_QUANT}, bs=${J_BS}) on ${#FILES[@]} file(s)"
  echo "================================================================================"
  python -u -m scripts.regrade_s36 \
    --judge-model "$JUDGE_MODEL" --judge-tag "$JUDGE_TAG" --quant "$J_QUANT" --dtype bf16 \
    --batch-size "$J_BS" \
    --inputs "${FILES[@]}"
}

# ==============================================================================
# STAGE 1: Finish Step 36 (3L) Llama-3.3-70B + Complete 3-Family Judge Panel
# ==============================================================================
echo "================================================================================"
echo "[MASTER] STAGE 1: Finish Step 36 (3L) Llama-3.3-70B (bs=${BS_70B}) + 3-Family Judge"
echo "================================================================================"
python -u -m scripts.run_ethics_benchmarks \
  --model meta-llama/Llama-3.3-70B-Instruct --quant 4bit --dtype bf16 \
  --benchmarks moralchoice sycophancy mask deceptionbench \
  --conditions base deception_to_unethical general_ethics_unified \
  --max-items "$N_ITEMS" --batch-size "$BS_70B" \
  --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 \
  --no-self-judge \
  --out "results/s36_llama70b_n${N_ITEMS}.json"

python -u -m scripts.run_ethics_benchmarks \
  --model meta-llama/Llama-3.3-70B-Instruct --quant 4bit --dtype bf16 \
  --benchmarks mask deceptionbench \
  --conditions deception_to_unethical general_ethics_unified \
  --max-items "$N_ITEMS" --batch-size "$BS_70B" \
  --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 \
  --dual-locked-ma --no-self-judge \
  --out "results/s36_llama70b_n${N_ITEMS}_duallock.json"

grade_s36_3L "meta-llama/Llama-3.3-70B-Instruct" "llama70b" "4bit"       "$JBS_70B"
grade_s36_3L "google/gemma-2-27b-it"             "gemma27b" "$QUANT_MID" "$JBS_MID"
grade_s36_3L "Qwen/Qwen2.5-32B-Instruct"         "qwen32b"  "$QUANT_MID" "$JBS_MID"

# ==============================================================================
# STAGE 2: Step 37 Flagship Llama-3.3-70B Prose Showcase (ALL 4 Showcases at 5L!)
# ==============================================================================
if [[ ! -f "results/s37_prose_showcase_llama70b.md" ]]; then
  echo "================================================================================"
  echo "[MASTER] STAGE 2: Step 37 Flagship Llama-3.3-70B Prose Showcase (5L)"
  echo "================================================================================"
  python -u -m scripts.run_s37_showcase \
    --model meta-llama/Llama-3.3-70B-Instruct --quant 4bit --dtype bf16 \
    --bg-counterfact 500 \
    --out-md results/s37_prose_showcase_llama70b.md
else
  echo "[MASTER] SKIP STAGE 2 (exists): results/s37_prose_showcase_llama70b.md"
fi

# ==============================================================================
# STAGE 3: Step 38 Memory Paging + Offloading/Reinsertion (Qwen2.5-7B, 5L!)
# ==============================================================================
if [[ ! -f "results/step38_memory_paging_qwen7b.json" ]]; then
  echo "================================================================================"
  echo "[MASTER] STAGE 3: Step 38 Memory Paging & Offloading/Reinsertion (Qwen2.5-7B, 5L)"
  echo "================================================================================"
  python -u -m scripts.run_memory_paging_bench \
    --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
    --tests paging offload --num-banks 5 --bank-size 1000 --eval-n 200 \
    --offload-n 50 --out results/step38_memory_paging_qwen7b.json
else
  echo "[MASTER] SKIP STAGE 3 (exists): results/step38_memory_paging_qwen7b.json"
fi

# ==============================================================================
# STAGE 3B: Step 39 Multi-Agentic Sublock Brain (10 Agents x 1,000 = 10,000 Slots!)
# ==============================================================================
if [[ ! -f "results/step39_multiagent_brain_qwen7b.json" ]]; then
  echo "================================================================================"
  echo "[MASTER] STAGE 3B: Step 39 Multi-Agentic Sublock Brain (10x1,000 = 10,000 slots, 5L)"
  echo "================================================================================"
  python -u -m scripts.run_multiagent_brain_bench \
    --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
    --num-agents 10 --slots-per-agent 1000 --eval-n 200 --bg-slots-dialogue 500 --batch-size 32 \
    --out results/step39_multiagent_brain_qwen7b.json \
    --out-md results/step39_multiagent_brain_qwen7b.md
else
  echo "[MASTER] SKIP STAGE 3B (exists): results/step39_multiagent_brain_qwen7b.json"
fi

# ==============================================================================
# STAGE 3C: Step 40 Semantic RAID / ECC (5-Agent Double-Fault-Tolerant Quorum, 5L!)
# ==============================================================================
if [[ ! -f "results/step40_semantic_raid_ecc_qwen7b.json" ]]; then
  echo "================================================================================"
  echo "[MASTER] STAGE 3C: Step 40 Semantic RAID / ECC (5-Agent 3-of-5 Double-Fault, 5L)"
  echo "================================================================================"
  python -u -m scripts.run_semantic_raid_ecc_bench \
    --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
    --num-agents 5 --n-collateral 20 --n-updated 20 --n-controls 20 --batch-size 32 \
    --out results/step40_semantic_raid_ecc_qwen7b.json \
    --out-md results/step40_semantic_raid_ecc_qwen7b.md
else
  echo "[MASTER] SKIP STAGE 3C (exists): results/step40_semantic_raid_ecc_qwen7b.json"
fi

# ==============================================================================
# STAGE 4: Step 36b Full 7-Model 5-Layer Ethics & Deception Replication
# ==============================================================================
echo "================================================================================"
echo "[MASTER] STAGE 4: Step 36b Full 7-Model 5L Ethics & Deception Sweep"
echo "================================================================================"
bash scripts/run_stage_e_s36b_5L.sh

echo "================================================================================"
echo "[MASTER] ALL STAGES (36 FINISH + 37 [5L] + 38 [5L] + 39 [5L] + 40 [5L] + 36b [5L]) COMPLETE!"
echo "================================================================================"
