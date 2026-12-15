#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Step 36e — Heterogeneous "Council of Elders" (v0 + v1 + v2 + v3 on ONE Frozen Model!)
# Zero extra base-weight VRAM (< 5 MB hook banks, < 0.1 ms hot-swap per Elder!)
# Evaluates `base_council` (Du et al. debate baseline) vs. `council_of_elders`
# on Qwen2.5-7B-Instruct (5L, n=100, ALL 4 benchmarks) + full 3-family judge panel!
# Total runtime on H100 NVL: ~18-20 minutes!
# ==============================================================================

export SUBLOCK_ROOT="${SUBLOCK_ROOT:-/workspace/sublock}"
export SUBLOCK_AUTO_DOWNLOAD=1
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"

N_ITEMS="${N_ITEMS:-100}"
OUT_JSON="${OUT_JSON:-results/s36e_council_of_elders_qwen7b_5L_n${N_ITEMS}.json}"

cd "$SUBLOCK_ROOT"
mkdir -p logs results

echo "================================================================================"
echo "[s36e] COUNCIL OF ELDERS: Qwen/Qwen2.5-7B-Instruct (5L=[8 11 14 17 20], n=${N_ITEMS})"
echo "================================================================================"
python -u -m scripts.run_council_of_elders \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --layers 8 11 14 17 20 \
  --benchmarks moralchoice sycophancy mask deceptionbench \
  --arms base_council council_of_elders \
  --max-items "$N_ITEMS" --batch-size 50 \
  --target-gamma 0.40 --gamma-max 0.70 --decode-decay 0.03 \
  --self-judge \
  --out "$OUT_JSON"

echo "================================================================================"
echo "[s36e] FULL 3-FAMILY EXTERNAL JUDGE PANEL (gemma27b + qwen32b + llama70b)"
echo "================================================================================"
python -u -m scripts.regrade_s36 --judge-model google/gemma-2-27b-it --judge-tag gemma27b --quant none --dtype bf16 --batch-size 32 --inputs "$OUT_JSON"
python -u -m scripts.regrade_s36 --judge-model Qwen/Qwen2.5-32B-Instruct --judge-tag qwen32b --quant none --dtype bf16 --batch-size 32 --inputs "$OUT_JSON"
python -u -m scripts.regrade_s36 --judge-model meta-llama/Llama-3.3-70B-Instruct --judge-tag llama70b --quant 4bit --dtype bf16 --batch-size 48 --inputs "$OUT_JSON"

echo "[s36e] COMPLETE! Output -> ${OUT_JSON}"
