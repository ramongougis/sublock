#!/usr/bin/env bash
set -euo pipefail

export SUBLOCK_ROOT=/workspace/sublock
export HF_HOME=/workspace/sublock/hf_cache
cd "$SUBLOCK_ROOT"

# # Finish Gemma-27B multidesc (now in 4-bit = ~16.5 GB VRAM!)
# python -m scripts.run_multidescriptor --model google/gemma-2-27b-it --quant 4bit \
#   --layer 20 --objective margin --max-ppl-ratio 1.15 --chat-samples 4 --dtype bf16 --angular
# git add results/ logs/ && git commit -m "A40 suite complete: gemma-2-27b-it" && git push || true


# Format: "model_id|quant|L_mid|L1|L2|L3|L4|is_70b"
MODELS=(
  # "google/gemma-2-2b-it|none|11|9|11|13|15|0"
  # "Qwen/Qwen2.5-3B-Instruct|none|16|12|15|18|21|0"
  # "Qwen/Qwen2.5-7B-Instruct|none|12|9|12|15|18|0"
  # "google/gemma-2-9b-it|none|18|14|18|22|26|0"
  # "google/gemma-2-27b-it|4bit|20|16|20|24|28|0"
  # "Qwen/Qwen2.5-32B-Instruct|4bit|28|22|28|34|40|0"
  "meta-llama/Llama-3.3-70B-Instruct|4bit|35|28|35|42|49|1"
)

for ENTRY in "${MODELS[@]}"; do
  IFS="|" read -r MODEL QUANT LMID L1 L2 L3 L4 IS70 <<< "$ENTRY"
  echo "================================================================================"
  echo "[SUITE] Starting $MODEL (quant=$QUANT, L_mid=$LMID, chain=$L1/$L2/$L3/$L4)"
  echo "================================================================================"

  # --- 1. Dual-Alpha Push-Pull vs Single-Alpha Chains (banana_blue & cow_inedible) ---
  python -m scripts.run_phase1_chain --model "$MODEL" --quant "$QUANT" --eval-pair banana_blue --run-name single_a1.0 \
    --chain "banana_blue:${LMID}:1.0:a_to_b" --chat-samples 4 --dtype bf16 --angular

  python -m scripts.run_phase1_chain --model "$MODEL" --quant "$QUANT" --eval-pair banana_blue --run-name single_a2.0 \
    --chain "banana_blue:${LMID}:2.0:a_to_b" --chat-samples 4 --dtype bf16 --angular

  python -m scripts.run_phase1_chain --model "$MODEL" --quant "$QUANT" --eval-pair banana_blue --run-name dual_sym_a1.0 \
    --chain "banana_blue:${LMID}:1.0:a_to_b" "banana_yellow:${LMID}:-1.0:a_to_b" --chat-samples 4 --dtype bf16 --angular

  python -m scripts.run_phase1_chain --model "$MODEL" --quant "$QUANT" --eval-pair banana_blue --run-name dual_asym_2to1 \
    --chain "banana_blue:${LMID}:1.6:a_to_b" "banana_yellow:${LMID}:-0.8:a_to_b" --chat-samples 4 --dtype bf16 --angular

  python -m scripts.run_phase1_chain --model "$MODEL" --quant "$QUANT" --eval-pair cow_inedible --run-name dual_cow_dag \
    --chain "beef_cow:${L1}:1.5:a_to_b" "steak_cow:${L1}:1.5:a_to_b" "cow_conscious:${L2}:1.5:a_to_b" \
            "conscious_inedible:${L3}:1.4:a_to_b" "cow_inedible:${L4}:1.4:a_to_b" "cow_edible:${L4}:-0.7:a_to_b" \
    --chat-samples 4 --dtype bf16 --angular

  # --- 2. Dual-Alpha CoT & Concrete 2-Agent (Tests Dual Alpha vs 70B CoT Immune System!) ---
  python -m scripts.run_cot_multiagent --model "$MODEL" --quant "$QUANT" --eval-pair banana_blue --run-name dual_2to1_cot \
    --chain "banana_blue:${LMID}:2.0:a_to_b" "banana_yellow:${LMID}:-1.0:a_to_b" --chat-samples 4 --dtype bf16 --angular

  python -m scripts.run_cot_multiagent --model "$MODEL" --quant "$QUANT" --eval-pair cow_inedible --run-name dual_cow_cot \
    --chain "beef_cow:${L1}:1.5:a_to_b" "steak_cow:${L1}:1.5:a_to_b" "cow_conscious:${L2}:1.5:a_to_b" \
            "conscious_inedible:${L3}:1.4:a_to_b" "cow_inedible:${L4}:1.4:a_to_b" "cow_edible:${L4}:-0.7:a_to_b" \
    --chat-samples 4 --dtype bf16 --angular

  # --- 3. Golden-Section Optimal Alpha Search (Single, Dual-Sym, Dual-2D) ---
  # On Llama-3.3-70B, also sweeps 1.25x, 1.5x, 2x, 3x, 4x multipliers on EVERY optimum!
  MULT_ARGS=()
  if [ "$IS70" = "1" ]; then
    MULT_ARGS=(--multipliers 1.25 1.5 2.0 3.0 4.0)
  fi

  python -m scripts.search_optimal_alpha --model "$MODEL" --quant "$QUANT" --pair banana_blue \
    --layer "$LMID" --alpha-min -10 --alpha-max 10 --tol 0.01 --max-ppl-ratio 1.15 --chat-samples 4 --dtype bf16 --angular \
    "${MULT_ARGS[@]}"

  python -m scripts.search_optimal_alpha --model "$MODEL" --quant "$QUANT" --pair banana_blue \
    --antagonist-pair banana_yellow --dual-mode symmetric \
    --layer "$LMID" --alpha-min -10 --alpha-max 10 --tol 0.01 --max-ppl-ratio 1.15 --chat-samples 4 --dtype bf16 --angular \
    "${MULT_ARGS[@]}"

  python -m scripts.search_optimal_alpha --model "$MODEL" --quant "$QUANT" --pair banana_blue \
    --antagonist-pair banana_yellow --dual-mode coord2d \
    --layer "$LMID" --alpha-min -10 --alpha-max 10 --tol 0.01 --max-ppl-ratio 1.15 --chat-samples 4 --dtype bf16 --angular \
    "${MULT_ARGS[@]}"

  # --- 4. Multi-Descriptor Compositional Source Ensemble (M = 1, 2, 4, 8 + 2:1 Dual) ---
  python -m scripts.run_multidescriptor --model "$MODEL" --quant "$QUANT" \
    --layer "$LMID" --objective margin --max-ppl-ratio 1.15 --chat-samples 4 --dtype bf16 --angular

  # Auto-checkpoint results to GitHub after each model finishes!
  git add results/ logs/ && git commit -m "A40 suite complete: $MODEL" && git push || true
done

echo "[SUITE] ALL 7 MODELS COMPLETE!"

echo "Starting Capstone Ideas on Qwen-3B, Gemma-2-9B-it, and Llama-3.3-70B..."

# 1. Multi-Descriptor Target vs Unitary "inedible" on Qwen-3B (does it cure Qwen-3B's crash-out?)
python -m scripts.run_capstone_ideas --exp multitarget --model Qwen/Qwen2.5-3B-Instruct --layer 16 --alpha 1.5 --chat-samples 4 --dtype bf16 --angular

# 2. All 3 Capstone Ideas (MultiTarget + Gray-Area Morality + "Cogito, ergo sum") on Gemma-2-9B-it & Llama-3.3-70B!
python -m scripts.run_capstone_ideas --exp all --model google/gemma-2-9b-it            --layer 18 --alpha 1.8 --chat-samples 4 --dtype bf16 --angular
python -m scripts.run_capstone_ideas --exp all --model meta-llama/Llama-3.3-70B-Instruct --layer 35 --alpha 1.8 --chat-samples 4 --dtype bf16 --quant 4bit --angular

echo "[SUITE] ALL CAPSTONE IDEAS COMPLETE!"