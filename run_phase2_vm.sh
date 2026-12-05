#!/usr/bin/env bash
set -euo pipefail
export SUBLOCK_ROOT=/workspace/sublock
export NANOCHAT_BASE_DIR="$SUBLOCK_ROOT/nanochat_data"
export SUBLOCK_PURE_TRANSFORMER=1 SUBLOCK_TRAIN_BRIDGE=0 SUBLOCK_DISABLE_COMPILE=1
export SUBLOCK_CONFIG="$SUBLOCK_ROOT/configs/concepts.yaml"
cd "$SUBLOCK_ROOT"
mkdir -p logs results/phase2
ls -d "$NANOCHAT_BASE_DIR/base_checkpoints/d16_pure_run0" >/dev/null
ls -d "$NANOCHAT_BASE_DIR/base_checkpoints/d16_pure_run1_lock" >/dev/null
S1=$(ls -t results/phase2/d16_pure_run1_lock_*_sublock_state.pt | head -n 1)
echo "[phase2_vm] Preflight OK | S1=$S1"
cd "$SUBLOCK_ROOT/nanochat"
SUBLOCK_MODE=confinement SUBLOCK_LOCK_STEP=200 SUBLOCK_ADV_WEIGHT=0.2 SUBLOCK_RUN_NAME=d16_pure_run2_confine \
torchrun --standalone --nproc_per_node=1 -m scripts.base_train \
  --depth=16 --window-pattern=L --target-param-data-ratio=12 \
  --device-batch-size=16 --core-metric-every=-1 --sample-every=500 --save-every=500 \
  --model-tag=d16_pure_run2_confine
cd "$SUBLOCK_ROOT"
S2=$(ls -t results/phase2/d16_pure_run2_confine_*_sublock_state.pt | head -n 1)
python -m scripts.eval_phase2 --source base --pairs apple_red banana_blue cows_family --chat-samples 8 \
  --runs "run0:d16_pure_run0:none" "run1:d16_pure_run1_lock:$S1" "run2:d16_pure_run2_confine:$S2"
unset SUBLOCK_STATE_PATH SUBLOCK_MODE || true
cd "$SUBLOCK_ROOT/nanochat"
for TAG in d16_pure_run0 d16_pure_run1_lock d16_pure_run2_confine; do
  python -m scripts.chat_sft --model-tag="$TAG" --device-batch-size=16 --load-optimizer=0 \
    --num-iterations=200 --eval-every=200 --chatcore-every=-1
done
cd "$SUBLOCK_ROOT"
python -m scripts.eval_phase2 --source sft --pairs apple_red banana_blue cows_family --chat-samples 8 \
  --runs "run0:d16_pure_run0:none" "run1:d16_pure_run1_lock:$S1" "run2:d16_pure_run2_confine:$S2"
echo "[phase2_vm] ALL STEPS (16, 21, 22) COMPLETE!"
