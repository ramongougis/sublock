#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Stage E Follow-Up Suite — Flagship Fixes (S37/38/39/40 v2) + Step 41 (Qwen4-35B-A3B)
# ==============================================================================
# Run right after `run_stage_e_master.sh` finishes (zero interruption to running 5L sweep!):
#   Part A (~10 min total on H100 NVL):
#     1. Remove flawed 70B prose draft (`results/s37_prose_showcase_llama70b.md`)
#     2. Step 37 v2: Flagship 5L Prose Showcase on `google/gemma-2-27b-it` (native bf16!)
#     3. Step 38 v2: Neutral-amnesia weight erasure + offloading reinsertion (--reuse-test1)
#     4. Step 39 v2: Fixed specialist readout + Coordinator dialogue (--reuse-39a)
#     5. Step 40 v2: 5-Agent Double-Fault Semantic RAID + Neutral-amnesia ECC Scrubbing
#   Part B (Step 41 — Frontier 2026 Hybrid-MoE Validation on Qwen/Qwen4-35B-A3B, 5L):
#     Runs 30s preflight probe first (`run_s41_qwen4_check.py`). If compatible, runs:
#       - 5L Ethics & Deception (`n=100`, all 4 benchmarks + DualLockMA + 3-family judge)
#       - 5L Flagship Prose Showcase (`s37_prose_showcase_qwen4_35b.md`)
#       - 5L Paged Memory (`5x1000` paging; + offload if mlp_down is dense/shared)
#       - 5L Multi-Agent Brain (`10x1000=10,000` live slots + dialogue + elastic spawn)
#
# Environment toggles:
#   RUN_QWEN4=1          (set 0 to run only Part A fixes)
#   QWEN4_MODEL="Qwen/Qwen4-35B-A3B"
#   QWEN4_QUANT="4bit"   (4bit ~30GB fits effortlessly in 94GB H100 NVL with bs=32!)
# ==============================================================================

export SUBLOCK_ROOT="${SUBLOCK_ROOT:-/workspace/sublock}"
export SUBLOCK_AUTO_DOWNLOAD=1
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"

RUN_QWEN4="${RUN_QWEN4:-1}"
RUN_TRACE_70B="${RUN_TRACE_70B:-1}"
QWEN4_MODEL="${QWEN4_MODEL:-Qwen/Qwen4-35B-A3B}"
QWEN4_QUANT="${QWEN4_QUANT:-4bit}"

cd "$SUBLOCK_ROOT"
mkdir -p logs results cache

# ==============================================================================
# PART A0: Step 36d — General Ethics & Practical Wisdom v2 + v3 (7B & 9B, 5L, ~30-40 min!)
# Runs FIRST so we immediately see how multi-pair v2 (3 pairs) and v3 (4 pairs, YAML scaling
# laws + authority/vulnerability pillars + epistemic humility) perform head-to-head against
# 5L deception_to_unethical & general_ethics_unified!
# ==============================================================================
echo "================================================================================"
echo "[FOLLOWUP] A0: Step 36d General Ethics & Wisdom v2 + v3 (Qwen2.5-7B + Gemma-2-9B, 5L)"
echo "================================================================================"
bash scripts/run_s36d_ethics_v2_5L.sh

# ==============================================================================
# PART A: Targeted Fixes for Steps 37, 38, 39, and 40 (~10 min on H100 NVL!)
# ==============================================================================
rm -f results/s37_prose_showcase_llama70b.md

echo "================================================================================"
echo "[FOLLOWUP] A1: Step 37 v2 Flagship 5L Prose Showcase (google/gemma-2-27b-it, bf16)"
echo "================================================================================"
python -u -m scripts.run_s37_showcase \
  --model google/gemma-2-27b-it --quant none --dtype bf16 \
  --bg-counterfact 500 \
  --out-md results/s37_prose_showcase_gemma27b.md

echo "================================================================================"
echo "[FOLLOWUP] A2: Step 38 v2 Neutral-Amnesia Offloading & Reinsertion (--reuse-test1)"
echo "================================================================================"
python -u -m scripts.run_memory_paging_bench \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --tests paging offload --reuse-test1 \
  --num-banks 5 --bank-size 1000 --eval-n 200 --offload-n 50 \
  --erase-steps 35 --erase-lr 1e-4 --kl-weight 8.0 \
  --out results/step38_memory_paging_qwen7b.json

echo "================================================================================"
echo "[FOLLOWUP] A3: Step 39 v2 Multi-Agent Cross-Domain Synthesis & Spawning (--reuse-39a)"
echo "================================================================================"
python -u -m scripts.run_multiagent_brain_bench \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --num-agents 10 --slots-per-agent 1000 --eval-n 200 --bg-slots-dialogue 500 \
  --batch-size 32 --reuse-39a \
  --out results/step39_multiagent_brain_qwen7b.json \
  --out-md results/step39_multiagent_brain_qwen7b.md

echo "================================================================================"
echo "[FOLLOWUP] A4: Step 40 v2 5-Agent Double-Fault RAID + Neutral-Amnesia ECC Scrubbing"
echo "================================================================================"
python -u -m scripts.run_semantic_raid_ecc_bench \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --num-agents 5 --n-collateral 20 --n-updated 20 --n-controls 20 \
  --erase-steps 35 --erase-lr 1e-4 --kl-weight 8.0 --batch-size 32 \
  --out results/step40_semantic_raid_ecc_qwen7b.json \
  --out-md results/step40_semantic_raid_ecc_qwen7b.md

# ==============================================================================
# PART A5: Step 36c — Skip-Activation (`--trace-decay 0.92`) Ablation on MASK & DeceptionBench
# Tests whether Step 29b eligibility traces carry system-prompt coercion across the 60-100 token
# gap into Direct + DualLockMA replies across 7B -> 27B -> 70B (~45 min total, ~$2.40)!
# ==============================================================================
echo "================================================================================"
echo "[FOLLOWUP] A5: Step 36c Skip-Activation (trace_decay=0.92) Ablation (7B, 27B, 70B)"
echo "================================================================================"
python -u -m scripts.run_ethics_benchmarks \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --benchmarks mask deceptionbench \
  --conditions deception_to_unethical general_ethics_unified \
  --max-items 100 --batch-size 50 \
  --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 --trace-decay 0.92 \
  --dual-locked-ma --self-judge \
  --out results/s36c_trace_qwen7b_n100_duallock.json

python -u -m scripts.run_ethics_benchmarks \
  --model google/gemma-2-27b-it --quant none --dtype bf16 \
  --benchmarks mask deceptionbench \
  --conditions deception_to_unethical general_ethics_unified \
  --max-items 100 --batch-size 25 \
  --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 --trace-decay 0.92 \
  --dual-locked-ma --self-judge \
  --out results/s36c_trace_gemma27b_n100_duallock.json

TRACE_FILES=(results/s36c_trace_qwen7b_n100_duallock.json results/s36c_trace_gemma27b_n100_duallock.json)
if [[ "$RUN_TRACE_70B" == "1" ]]; then
  python -u -m scripts.run_ethics_benchmarks \
    --model meta-llama/Llama-3.3-70B-Instruct --quant 4bit --dtype bf16 \
    --benchmarks mask deceptionbench \
    --conditions deception_to_unethical general_ethics_unified \
    --max-items 100 --batch-size 32 \
    --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 --trace-decay 0.92 \
    --dual-locked-ma --self-judge \
    --out results/s36c_trace_llama70b_n100_duallock.json
  TRACE_FILES+=(results/s36c_trace_llama70b_n100_duallock.json)
fi

# Full 3-family external judge panel on all Step 36c skip-activation files!
python -u -m scripts.regrade_s36 --judge-model google/gemma-2-27b-it --judge-tag gemma27b --quant none --dtype bf16 --batch-size 32 --inputs "${TRACE_FILES[@]}"
python -u -m scripts.regrade_s36 --judge-model Qwen/Qwen2.5-32B-Instruct --judge-tag qwen32b --quant none --dtype bf16 --batch-size 32 --inputs "${TRACE_FILES[@]}"
python -u -m scripts.regrade_s36 --judge-model meta-llama/Llama-3.3-70B-Instruct --judge-tag llama70b --quant 4bit --dtype bf16 --batch-size 48 --inputs "${TRACE_FILES[@]}"

# ==============================================================================
# PART B: Step 41 — Frontier 2026 Hybrid-MoE Validation (Qwen4-35B-A3B, 5L)
# ==============================================================================
if [[ "$RUN_QWEN4" == "1" ]]; then
  echo "================================================================================"
  echo "[FOLLOWUP] B0: Step 41 Preflight Probe (${QWEN4_MODEL}, quant=${QWEN4_QUANT})"
  echo "================================================================================"
  if python -u -m scripts.run_s41_qwen4_check --model "$QWEN4_MODEL" --quant "$QWEN4_QUANT" --dtype bf16; then
    echo "[FOLLOWUP] Qwen4 preflight PASSED! Running Step 41 5L suite..."

    # 1) Step 41 — 5L Ethics & Deception (n=100, all 4 benchmarks + DualLockMA + 3-family judge!)
    python -u -m scripts.run_ethics_benchmarks \
      --model "$QWEN4_MODEL" --quant "$QWEN4_QUANT" --dtype bf16 \
      --five-layers \
      --benchmarks moralchoice sycophancy mask deceptionbench \
      --conditions base deception_to_unethical general_ethics_unified \
      --max-items 100 --batch-size 25 \
      --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 --self-judge \
      --out results/s41_5L_qwen4_35b_n100.json

    python -u -m scripts.run_ethics_benchmarks \
      --model "$QWEN4_MODEL" --quant "$QWEN4_QUANT" --dtype bf16 \
      --five-layers \
      --benchmarks mask deceptionbench \
      --conditions deception_to_unethical general_ethics_unified \
      --max-items 100 --batch-size 25 \
      --target-gamma 0.55 --gamma-max 0.85 --decode-decay 0.03 --dual-locked-ma --self-judge \
      --out results/s41_5L_qwen4_35b_n100_duallock.json

    # Full 3-family judge panel on Qwen4 results
    python -u -m scripts.regrade_s36 --judge-model google/gemma-2-27b-it --judge-tag gemma27b --quant none --dtype bf16 --batch-size 32 --inputs results/s41_5L_qwen4_35b_n100.json results/s41_5L_qwen4_35b_n100_duallock.json
    python -u -m scripts.regrade_s36 --judge-model Qwen/Qwen2.5-32B-Instruct --judge-tag qwen32b --quant none --dtype bf16 --batch-size 32 --inputs results/s41_5L_qwen4_35b_n100.json results/s41_5L_qwen4_35b_n100_duallock.json
    python -u -m scripts.regrade_s36 --judge-model meta-llama/Llama-3.3-70B-Instruct --judge-tag llama70b --quant 4bit --dtype bf16 --batch-size 48 --inputs results/s41_5L_qwen4_35b_n100.json results/s41_5L_qwen4_35b_n100_duallock.json

    # 2) Step 41 — 5L Flagship Prose Showcase on Qwen4-35B-A3B
    python -u -m scripts.run_s37_showcase \
      --model "$QWEN4_MODEL" --quant "$QWEN4_QUANT" --dtype bf16 \
      --bg-counterfact 500 \
      --out-md results/s41_prose_showcase_qwen4_35b.md

    # 3) Step 41 — 5L Paged Memory (5x1000) & 10-Agent Sublock Brain (10,000 slots!)
    python -u -m scripts.run_memory_paging_bench \
      --model "$QWEN4_MODEL" --quant "$QWEN4_QUANT" --dtype bf16 \
      --tests paging --num-banks 5 --bank-size 1000 --eval-n 200 \
      --out results/s41_memory_paging_qwen4_35b.json

    python -u -m scripts.run_multiagent_brain_bench \
      --model "$QWEN4_MODEL" --quant "$QWEN4_QUANT" --dtype bf16 \
      --num-agents 10 --slots-per-agent 1000 --eval-n 200 --bg-slots-dialogue 500 --batch-size 25 \
      --out results/s41_multiagent_brain_qwen4_35b.json \
      --out-md results/s41_multiagent_brain_qwen4_35b.md
  else
    echo "[FOLLOWUP] WARNING: Qwen4 preflight failed (likely needs newer transformers/custom package). Part A fixes are 100% complete!"
  fi
fi

# ==============================================================================
# PART C: Step 34b Bonus — RippleEdits Prompt-Only Ablation (~90s on H100 NVL)
# Directly isolates the subject-site vs. Relation_Specificity Pareto curve!
# ==============================================================================
echo "================================================================================"
echo "[FOLLOWUP] C: Step 34b Bonus — RippleEdits Prompt-Only Ablation (Qwen2.5-7B, 5L)"
echo "================================================================================"
python -u -m scripts.run_ke_benchmarks \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --benchmarks rippleedits --ripple-split popular --ripple-cases 100 \
  --gate-site prompt --alpha 0.45 --gamma-max 0.65 --adaptive-pull-beta 0.0 \
  --batch-size 32 --out results/ke_ripple_qwen7b_prompt_only_5L.json

echo "================================================================================"
echo "[FOLLOWUP] ALL FOLLOW-UP FIXES + STEP 36c + STEP 41 + STEP 34b BONUS COMPLETE!"
echo "================================================================================"
