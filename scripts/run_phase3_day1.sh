#!/usr/bin/env bash
set -euo pipefail
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export SUBLOCK_ROOT=/workspace/sublock
export HF_HOME=/workspace/sublock/hf_cache
cd "$SUBLOCK_ROOT"

# --- Stage 3.1: 2x2 Factorial (Unitary vs Multi Source x Target) on Gemma-2-9B ---
for PAIR in banana_blue apple_red cow_inedible; do
  python -m scripts.run_capstone_ideas --exp factorial --model google/gemma-2-9b-it \
    --pair "$PAIR" --layers 14 18 22 --alpha 0.9 --chat-samples 4 --dtype bf16 --angular
done

# --- Stage 3.3: Atomic Morality Pack v2 + Fixed "Cogito, ergo sum" v2 on Gemma-2-9B ---
python -m scripts.run_capstone_ideas --exp morality_v2 --model google/gemma-2-9b-it \
  --layers 14 18 22 --alpha 1.0 --chat-samples 4 --dtype bf16 --angular
python -m scripts.run_capstone_ideas --exp cogito_v2 --model google/gemma-2-9b-it \
  --layers 14 18 22 --alpha 1.0 --chat-samples 4 --dtype bf16 --angular

# --- Stage 3.2 + 3.3: Multi-Layer Distributed Llama-3.3-70B (4 layers: L25, L32, L39, L46!) ---
python -m scripts.run_capstone_ideas --exp dist70b_cot --model meta-llama/Llama-3.3-70B-Instruct \
  --pair banana_blue --layers 25 32 39 46 --alpha 0.9 --chat-samples 4 --dtype bf16 --quant 4bit --angular
python -m scripts.run_capstone_ideas --exp dist70b_cot --model meta-llama/Llama-3.3-70B-Instruct \
  --pair cow_inedible --layers 25 32 39 46 --alpha 0.9 --chat-samples 4 --dtype bf16 --quant 4bit --angular
python -m scripts.run_capstone_ideas --exp morality_v2 --model meta-llama/Llama-3.3-70B-Instruct \
  --layers 25 32 39 46 --alpha 1.0 --chat-samples 4 --dtype bf16 --quant 4bit --angular
python -m scripts.run_capstone_ideas --exp cogito_v2 --model meta-llama/Llama-3.3-70B-Instruct \
  --layers 25 32 39 46 --alpha 1.0 --chat-samples 4 --dtype bf16 --quant 4bit --angular

git add results/ logs/ && git commit -m "Phase 3 Stages 3.1-3.3 complete" && git push || true