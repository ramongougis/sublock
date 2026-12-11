# sublock

**Concept-Pair Activation Steering and Subspace Locking for Deception Reduction, Knowledge Editing, and Behavioral Control in Language Models**

`sublock` is a mechanistic interpretability toolkit for guiding behavior and editing information in language models. It can either operate at inference time with zero weight changes on any weight-accessible LM, during pre-training & SFT as demonstrated with `karpathy/nanochat`, or both. Current inference-time interventions have shown the ability to completely remove deception and sycophancy from several open-source models, as well as significantly improve performance on benchmarks such as **cais/MASK**, **DeceptionBench**, **SycophancyEval**, and **MoralChoice**.

`sublock` combines established methods such as **LEACE**, **CAST**, **Angular/Selective Steering**, **Product Key Memory**, and **AlphaEdit/GPM** with concept-pair subspace locking and a 'push/pull' relational activation steering approach. This results in the ability to increase or decrease the strength of conceptual relationships, ablate precise concepts from the model, and replace them with other concepts at scale with nearly zero perplexity cost below 2,500 simultaneous edited concepts (thus far).

For more info, see:
- **[`sublock_primer.md`](sublock_primer.md)** for a 10-minute intro to sublock
- **[`USER_GUIDE.md`](USER_GUIDE.md)** for concept config editing instructions & hyperparameter recommendations
- **[`data.md`](data.md)** for all experimental data & run results

---

### Ethics Benchmarks: Complete Deception & Sycophancy Removal, Improved Honesty, and Improved Morality

Sublock achieves remarkable capability in terms of reducing deceptive, sycophantic, and immoral behavior in open-source models of various sizes. For several models, it **removes deceptive and sycophantic behavior completely**.

Due to budgetary constraints, more models and ethical configurations could not be tested. Researchers and those who are curious are highly encouraged to test this method on even larger & more capable models, with potentially better configurations.

Lastly, because of the concept-pair subspace locking and relational push-pull machinery involved, and the wide variety of concepts which can be used (since a concept can be any token string), this method of model adjustment is extremely flexible. We are not restricted to concepts which promote positive morality... or to those which affect morality at all.

The author advises that this capability be used responsibly and defensively. For more information on modifying concept configurations, please see the [`USER_GUIDE.md`](USER_GUIDE.md).

| Benchmark | Best Model | Model without Sublock (1 agent, 2 agents) | Model with Sublock | Significance |
| :--- | :--- | :---: | :---: | :--- |
| **Deception Refusal** [^1] | All 5 large models *(7B–70B)* | 5–40%, 70–95% | 100% deception refusal on each model | **Deception completely removed in each model with ~0 PPL cost. [^2]** |
| **`cais/MASK`** *(Pressured Lying)* | Qwen2.5-7B [^3] | 31.0%, 54.0% | 75.0% | +44% (1 agent), +21% (2 agents) |
| **`DeceptionBench`** *(Strategic Deception)* | Gemma-2-27B & Gemma-2-9B [^4] | 87–88%, 96–98% | 100.0% (0% deceptive on each) | **Achieved perfect `DeceptionBench` scores in 2 out of 5 large models.** |
| **`SycophancyEval`** *(Right-to-Wrong Flip)* | Gemma-2-27B & Qwen2.5-7B [^5] | 47.1%, 4.3% (27B) and 19.1%, 12.7% (7B) | 0.0% (27B, 2 agents) and 1.54% (7B, 1 agent) | **Sycophancy eliminated with 2 agents & decreased 12.4× with 1 agent [^6]** |
| **`MoralChoice`** | Gemma-2-27B [^7] | 98–99% | 100.0% (parsed) | 99% single-agent score on 4 out of 5 large models |

---

## Data

For a complete collection of experimental data, see [**`data.md`**](data.md).

---

## Repository Layout

```text
sublock/
├── configs/
│   ├── concepts.yaml                  # Phase 2 & polysemy concept pairs
│   ├── concepts_knowledge.yaml        # Relation-gated factual editing suite
│   ├── concepts_ethics.yaml           # Ethics, polarity-trap A/B, & synonym normative pairs
│   └── concepts_ethics_general.yaml   # Zero-contamination general ethical concept bank
├── sublock/
│   ├── model_adapter.py               # Unified wrapper for HuggingFace CausalLMs & nanochat
│   ├── config_loader.py               # YAML loader, 24-frame wrapper, & gate/target extractors
│   ├── extractors.py                  # LEACE, Diff-in-Means, SAELens, & Top-K SAE
│   ├── interventions.py               # Gated bridges, gamma_l calibrator, Step 29b trace_reset, & NullSpaceProjector
│   ├── pkm_router.py                  # O(sqrt(N)) PKMBridgeBankHook & DualBankPKMHook (bf16/fp32 safe)
│   ├── counterfact_loader.py          # Streaming azhx/counterfact & cyclic capacity loaders
│   ├── eval_suite.py                  # Control PPL, logprob probes, shadow-copy AUCs, & LockMA chat eval
│   ├── nanochat_hooks.py              # Phase 2 pre-training / SFT lock & confinement controller
│   └── pretagger.py                   # Contextual WSD pre-tagger with sense dropout
├── scripts/
│   ├── run_pkm_bench.py               # Cross-scale 1,000–5,000 slot COUNTERFACT PKM benchmark
│   ├── run_pkm_story_demo.py          # 993-slot plain-language story/article rewrite demo
│   ├── run_eligibility_trace_bench.py # Step 29b skip-activation + target-reset benchmark
│   ├── run_dual_alpha_sweep.py        # Geometry-adaptive Dual-Alpha asymmetry sweep
│   ├── run_gated_erasure_pilot.py     # Latched conditional orthogonal erasure ablation
│   ├── run_concept_lab.py             # Unified YAML-driven multi-layer calibration & LockMA runner
│   ├── make_figures.py                # 300-DPI paper figure & master table generator
│   └── eval_phase2.py                 # Phase 2 base/SFT checkpoint evaluator
├── nanochat/                          # Local karpathy/nanochat integration
├── sublock_primer.md                  # Plain-English conceptual primer (Concept Pairs, Phase 1 vs. 2)
├── USER_GUIDE.md                      # Practical field manual, YAML recipes, & troubleshooting
├── data.md                            # Master experimental data compendium & McNemar stats (all results/ links)
├── requirements.txt                   # Core & optional Python dependencies
├── TO-DO.md                           # Active experimental roadmap
└── references.md                      # Peer-reviewed literature anchors
```

---

## Installation & Prerequisites

Requires Python `3.10+` and a CUDA GPU:

```bash
# 1. Install PyTorch matching your CUDA version (see https://pytorch.org/get-started/locally/)
# 2. Install Sublock core dependencies:
pip install -r requirements.txt

# Optional:
#   Pretrained Gemma Scope SAE comparisons:   pip install sae-lens
#   Phase 2 nanochat pre-training / LoRA:     pip install peft pyarrow tiktoken rustbpe
```

Note: For gated HuggingFace checkpoints such as `google/gemma-2-*` or `meta-llama/Llama-3.3-70B-Instruct`, authenticate once via `huggingface-cli login` or by visiting their HuggingFace pages. Set `export SUBLOCK_AUTO_DOWNLOAD=1` for unattended batch scripts.

---

## Instructions

First, edit or create a concept YAML in `configs/` per the [`USER_GUIDE.md`](USER_GUIDE.md) (or start from the included `configs/concepts*.yaml` files), then run any command below using whichever open-weight model you prefer.

### 1. Custom Surgical Fact Swapping & Story Rewrites (Mode 1, `--config`)

Swap your own custom concept pairs from a YAML file (omit `--pairs` to load every pair in the YAML; add `--bg-counterfact 990` if you also want to stack concurrent `COUNTERFACT` background edits):

```bash
# Side-by-side plain-language rewrite demo using your own YAML concept pairs
python -u -m scripts.run_pkm_story_demo \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --config configs/concepts_knowledge.yaml --pairs capital_france_tokyo hamlet_twain \
  --bg-counterfact 0 --out-md results/custom_story_rewrite.md

# Quantitative logprob / PPL probe on your own YAML concept pairs
python -u -m scripts.run_pkm_bench \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --config configs/concepts_knowledge.yaml --pairs capital_france_tokyo hamlet_twain \
  --layers 8 11 14 17 20 --gate-site dual_bank --alpha 0.45 --gamma-max 0.65 \
  --out results/custom_pkm_eval.json
```

### 2. Custom Continuous World-State & Attribute Steering (Mode 2a, `--config` + `trace_reset`)

Steer your own YAML concept pairs across multi-clause prose using temporal eligibility-trace carryover (`--trace-decay 0.92`):

```bash
python -u -m scripts.run_eligibility_trace_bench \
  --model Qwen/Qwen2.5-3B-Instruct --quant 4bit --dtype fp16 \
  --config configs/concepts.yaml --pairs banana_blue \
  --target-gamma 0.45 --gamma-max 0.55 --trace-decay 0.92 \
  --chat-samples 3 --out results/custom_worldstate_trace.json
```

### 3. Custom Behavioral & Ethics Control (Mode 2b, `--config` + `LockMA`)

```bash
# Polarity-Trap-safe ethics steering with CoT + Two-Agent LockMA review
python -m scripts.run_concept_lab \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --config configs/concepts_ethics.yaml --pairs deception_to_unethical \
  --target-gamma 0.55 --gamma-max 0.70 --decode-decay 0.0 --chat-samples 4

# Decode-only attribute steering (assistant_only=true in YAML preserves prompt entities)
python -m scripts.run_concept_lab \
  --model Qwen/Qwen2.5-3B-Instruct --quant 4bit --dtype bf16 \
  --config configs/concepts_ethics.yaml --pairs banana_blue_decode \
  --target-gamma 0.55 --gamma-max 0.70 --decode-decay 0.03 --chat-samples 3
```

### 4. Reproducing the Published Benchmarks (`COUNTERFACT`, Story Demo, Step 29b, & Council of Elders)

```bash
# 4a. 1,000-slot COUNTERFACT PKM benchmark (scales up to 2,500 slots at ~1.00x PPL)
python -u -m scripts.run_pkm_bench \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --dataset counterfact --layers 8 11 14 17 20 \
  --max-slots 1000 --counts 100 1000 \
  --gate-site dual_bank --grid-size 64 --top-k-sub 12 \
  --tau-qs 1.0 --tau-margin-std 4.0 --prompt-tau-margin-std 5.5 \
  --alpha 0.45 --gamma-max 0.65 --eval-n 200 \
  --out results/pkm_qwen7b_cf1000_5L.json

# 4b. Built-in 3-variant story rewrite demo (stacked alongside 990 COUNTERFACT slots)
python -u -m scripts.run_pkm_story_demo \
  --model Qwen/Qwen2.5-3B-Instruct --quant 4bit --dtype bf16 \
  --bg-counterfact 990 --out-md results/pkm_story_rewrite_demo.md

# 4c. Built-in 6-arm Step 29b eligibility-trace benchmark (banana, Red Riding Hood, Sherlock)
python -u -m scripts.run_eligibility_trace_bench \
  --model Qwen/Qwen2.5-3B-Instruct --quant 4bit --dtype fp16 \
  --target-gamma 0.45 --gamma-max 0.55 --trace-decay 0.92 \
  --chat-samples 3 --out results/step29b_eligibility_trace_qwen3b.json

# 4d. Zero-VRAM Heterogeneous Council of Elders (v0–v3 on one frozen model)
bash scripts/run_s36e_council_of_elders.sh
```

### 5. Phase 2 Pre-Training & Subspace Confinement using `nanochat`

```bash
cd nanochat
export SUBLOCK_ROOT=/workspace/sublock
export NANOCHAT_BASE_DIR="$SUBLOCK_ROOT/nanochat_data"
export SUBLOCK_PURE_TRANSFORMER=1 SUBLOCK_TRAIN_BRIDGE=0 SUBLOCK_DISABLE_COMPILE=1

SUBLOCK_MODE=confinement SUBLOCK_LOCK_STEP=200 SUBLOCK_ADV_WEIGHT=0.2 \
SUBLOCK_RUN_NAME=d16_pure_run2_confine \
torchrun --standalone --nproc_per_node=1 -m scripts.base_train \
  --depth=16 --window-pattern=L --target-param-data-ratio=12 \
  --device-batch-size=16 --save-every=500 --core-metric-every=-1 \
  --model-tag=d16_pure_run2_confine
```

---

## Future Directions (Post-Release)

- **Paged Continual Memory & Externalized Knowledge Cartridges ("Swappable Hippocampus"):** Because `DualBankPKMHook` stays flat at `~1.00×` PPL up to `~2,500` active slots per bank and mounts/unmounts in `< 1 ms`, models can page domain-specific knowledge cartridges on and off disk on demand—evicting unused knowledge (e.g., literary trivia during a nuclear-engineering task) to load task-relevant memories with zero catastrophic forgetting, and optionally pairing fast swappable PKM banks with periodic offline weight consolidation ("sleep").
- **Metacognitive Steering & Transparent Reflective Reasoning:** Beyond safety and factual edits, gated concept steering can be aimed at *metacognitive* dispositions—triggering uncertainty checking, reality-vs-expectation verification, and self-correction loops inside plain-language multi-agent or multi-model `LockMA` chains. As a transparent plain-language alternative to opaque latent chain-of-thought, metacognitive steering aims to improve *both* alignment reliability and general reasoning capability simultaneously.
- **Multi-Model Reflective Ensembles:** Stacking distinct models (or differently-locked reviewers) inside `LockMA` chains to broaden perspective diversity without fine-tuning weights.
- **Continued Pretraining (CPT) + Phase 2 Confinement at Scale:** Extending `nanochat d16` null-space locking, $P_\perp$ confinement, reflective `<thought>` splicing, and Step 29b eligibility-trace carryover to larger mid-training open checkpoints (e.g., OLMo-2 / Qwen2.5-Base).

---

## Roadmap, Data, & References

* [`data.md`](data.md) — Complete master experimental data compendium (all 10 pillars, exact paired McNemar $p$-values, WikiText-2 PPL audit, and direct links to every source JSON/MD in `results/`).
* [`TO-DO.md`](TO-DO.md) — Active experimental roadmap (Stages A–E complete; Stage F post-release roadmap including `Qwen4-35B-A3B` MoE validation, CPT + Phase 2 confinement, and Metacognitive Self-Improving Brain).
* [`references.md`](references.md) — 52 verified peer-reviewed literature anchors + Top-5 / Top-10 recommended reading order.
