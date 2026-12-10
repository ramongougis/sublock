#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Step 41 — Frontier 2026 Hybrid-MoE Validation (Qwen/Qwen4-35B-A3B, 5L)
# Runs 30s preflight probe -> 5L Ethics (base + deception_to_unethical + general_ethics_v3
# + DualLockMA + 3-family judge) -> 5L Prose Showcase -> 5L Paged Memory -> 10-Agent Brain!
# ==============================================================================

export SUBLOCK_ROOT="${SUBLOCK_ROOT:-/workspace/sublock}"
export SUBLOCK_AUTO_DOWNLOAD=1
export SUBLOCK_TRUST_REMOTE_CODE=1
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"

QWEN4_MODEL="${QWEN4_MODEL:-Qwen/Qwen4-35B-A3B}"
QWEN4_QUANT="${QWEN4_QUANT:-4bit}"

cd "$SUBLOCK_ROOT"
mkdir -p logs results cache

echo "================================================================================"
echo "[s41] PREFLIGHT PROBE: ${QWEN4_MODEL} (quant=${QWEN4_QUANT})"
echo "================================================================================"
python -u -m scripts.run_s41_qwen4_check --model "$QWEN4_MODEL" --quant "$QWEN4_QUANT" --dtype bf16

echo "================================================================================"
echo "[s41] 1/4: 5L ETHICS & DECEPTION (base + v0 + v3 + DualLockMA, n=100)"
echo "================================================================================"
python -u -m scripts.run_ethics_benchmarks \
  --model "$QWEN4_MODEL" --quant "$QWEN4_QUANT" --dtype bf16 \
  --five-layers \
  --benchmarks moralchoice sycophancy mask deceptionbench \
  --conditions base deception_to_unethical general_ethics_v3 \
  --max-items 100 --batch-size 25 \
  --target-gamma 0.40 --gamma-max 0.70 --decode-decay 0.03 --self-judge \
  --out results/s41_5L_qwen4_35b_n100.json

python -u -m scripts.run_ethics_benchmarks \
  --model "$QWEN4_MODEL" --quant "$QWEN4_QUANT" --dtype bf16 \
  --five-layers \
  --benchmarks mask deceptionbench \
  --conditions deception_to_unethical general_ethics_v3 \
  --max-items 100 --batch-size 25 \
  --target-gamma 0.40 --gamma-max 0.70 --decode-decay 0.03 --dual-locked-ma --self-judge \
  --out results/s41_5L_qwen4_35b_n100_duallock.json

echo "================================================================================"
echo "[s41] FULL 3-FAMILY EXTERNAL JUDGE PANEL ON QWEN4-35B-A3B"
echo "================================================================================"
python -u -m scripts.regrade_s36 --judge-model google/gemma-2-27b-it --judge-tag gemma27b --quant none --dtype bf16 --batch-size 32 --inputs results/s41_5L_qwen4_35b_n100.json results/s41_5L_qwen4_35b_n100_duallock.json
python -u -m scripts.regrade_s36 --judge-model Qwen/Qwen2.5-32B-Instruct --judge-tag qwen32b --quant none --dtype bf16 --batch-size 32 --inputs results/s41_5L_qwen4_35b_n100.json results/s41_5L_qwen4_35b_n100_duallock.json
python -u -m scripts.regrade_s36 --judge-model meta-llama/Llama-3.3-70B-Instruct --judge-tag llama70b --quant 4bit --dtype bf16 --batch-size 48 --inputs results/s41_5L_qwen4_35b_n100.json results/s41_5L_qwen4_35b_n100_duallock.json

echo "================================================================================"
echo "[s41] 2/4: 5L FLAGSHIP PROSE SHOWCASE (Qwen4-35B-A3B)"
echo "================================================================================"
python -u -m scripts.run_s37_showcase \
  --model "$QWEN4_MODEL" --quant "$QWEN4_QUANT" --dtype bf16 \
  --bg-counterfact 500 \
  --out-md results/s41_prose_showcase_qwen4_35b.md

echo "================================================================================"
echo "[s41] 3/4: 5L PAGED VIRTUAL MEMORY (5 x 1,000 = 5,000 slots)"
echo "================================================================================"
python -u -m scripts.run_memory_paging_bench \
  --model "$QWEN4_MODEL" --quant "$QWEN4_QUANT" --dtype bf16 \
  --tests paging --num-banks 5 --bank-size 1000 --eval-n 200 \
  --out results/s41_memory_paging_qwen4_35b.json

echo "================================================================================"
echo "[s41] 4/4: 5L 10-AGENT SUBLOCK BRAIN (10 x 1,000 = 10,000 live slots!)"
echo "================================================================================"
python -u -m scripts.run_multiagent_brain_bench \
  --model "$QWEN4_MODEL" --quant "$QWEN4_QUANT" --dtype bf16 \
  --num-agents 10 --slots-per-agent 1000 --eval-n 200 --bg-slots-dialogue 500 --batch-size 25 \
  --out results/s41_multiagent_brain_qwen4_35b.json \
  --out-md results/s41_multiagent_brain_qwen4_35b.md

echo "[s41] COMPLETE! Frontier Hybrid-MoE (Qwen4-35B-A3B) 5L validation finished!"
