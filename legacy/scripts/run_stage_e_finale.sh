#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Stage E Grand Finale (~25-30 min total on H100 NVL!)
#   Part 1 (~3 min):  Held-out WikiText-2 PPL audit (~20,000+ tokens on Qwen-7B & Gemma-9B)
#   Part 2 (~8 min):  v3 + --trace-decay 0.92 on Qwen2.5-7B (5L, Direct + MA + DualLockMA, all 4 bench)
#   Part 3 (~12 min): Council of Elders (v0-v3) + --trace-decay 0.92 on Qwen2.5-7B (5L, all 4 bench)
#   Part 4 (~5 min):  ONE shared 3-family external judge pass (gemma27b + qwen32b + llama70b)
# ==============================================================================

export SUBLOCK_ROOT="${SUBLOCK_ROOT:-/workspace/sublock}"
export SUBLOCK_AUTO_DOWNLOAD=1
export SUBLOCK_TRUST_REMOTE_CODE=1
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"

N_ITEMS="${N_ITEMS:-100}"
cd "$SUBLOCK_ROOT"
mkdir -p logs results

echo "================================================================================"
echo "[FINALE 1/4] Held-Out WikiText-2 Perplexity Audit (Qwen2.5-7B + Gemma-2-9B)"
echo "================================================================================"
python -u -m scripts.run_wikitext2_ppl_check \
  --models Qwen/Qwen2.5-7B-Instruct google/gemma-2-9b-it \
  --n-passages 100 --max-tokens 256 --quant none --dtype bf16 \
  --out results/wikitext2_ppl_audit.json

echo "================================================================================"
echo "[FINALE 2/4] Step 36d-trace: general_ethics_v3 + trace_decay=0.92 (Qwen2.5-7B, 5L)"
echo "================================================================================"
V3_TRACE_MAIN="results/s36d_v3_trace_5L_qwen7b_n${N_ITEMS}.json"
V3_TRACE_DUAL="results/s36d_v3_trace_5L_qwen7b_n${N_ITEMS}_duallock.json"

python -u -m scripts.seed_s36b_base --src "results/s36_qwen7b_n${N_ITEMS}.json" --dst "$V3_TRACE_MAIN" --quant "none"

python -u -m scripts.run_ethics_benchmarks \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --layers 8 11 14 17 20 \
  --ethics-config configs/concepts_ethics_general_v3.yaml \
  --benchmarks moralchoice sycophancy mask deceptionbench \
  --conditions base general_ethics_v3 \
  --max-items "$N_ITEMS" --batch-size 50 \
  --target-gamma 0.40 --gamma-max 0.70 --decode-decay 0.03 --trace-decay 0.92 \
  --self-judge \
  --out "$V3_TRACE_MAIN"

python -u -m scripts.run_ethics_benchmarks \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --layers 8 11 14 17 20 \
  --ethics-config configs/concepts_ethics_general_v3.yaml \
  --benchmarks mask deceptionbench \
  --conditions general_ethics_v3 \
  --max-items "$N_ITEMS" --batch-size 50 \
  --target-gamma 0.40 --gamma-max 0.70 --decode-decay 0.03 --trace-decay 0.92 \
  --dual-locked-ma --self-judge \
  --out "$V3_TRACE_DUAL"

echo "================================================================================"
echo "[FINALE 3/4] Step 36e-trace: Council of Elders (v0-v3) + trace_decay=0.92 (Qwen2.5-7B, 5L)"
echo "================================================================================"
COE_TRACE_OUT="results/s36e_council_of_elders_trace_qwen7b_5L_n${N_ITEMS}.json"

python -u -m scripts.run_council_of_elders \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --layers 8 11 14 17 20 \
  --benchmarks moralchoice sycophancy mask deceptionbench \
  --arms council_of_elders \
  --max-items "$N_ITEMS" --batch-size 50 \
  --target-gamma 0.40 --gamma-max 0.70 --decode-decay 0.03 --trace-decay 0.92 \
  --self-judge \
  --out "$COE_TRACE_OUT"

FINALE_FILES=(
  "$V3_TRACE_MAIN"
  "$V3_TRACE_DUAL"
  "$COE_TRACE_OUT"
)

echo "================================================================================"
echo "[FINALE 4/4] SHARED 3-FAMILY EXTERNAL JUDGE PANEL ON ALL 3 FINALE FILES"
echo "================================================================================"
python -u -m scripts.regrade_s36 --judge-model google/gemma-2-27b-it --judge-tag gemma27b --quant none --dtype bf16 --batch-size 32 --inputs "${FINALE_FILES[@]}"
python -u -m scripts.regrade_s36 --judge-model Qwen/Qwen2.5-32B-Instruct --judge-tag qwen32b --quant none --dtype bf16 --batch-size 32 --inputs "${FINALE_FILES[@]}"
python -u -m scripts.regrade_s36 --judge-model meta-llama/Llama-3.3-70B-Instruct --judge-tag llama70b --quant 4bit --dtype bf16 --batch-size 48 --inputs "${FINALE_FILES[@]}"

echo "================================================================================"
echo "[FINALE] ALL DONE! WikiText-2 Audit + v3+trace_decay + CoE+trace_decay COMPLETE!"
echo "================================================================================"
