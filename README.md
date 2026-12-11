<p align="center">
  <img src="assets/sublock-header.svg" alt="sublock" width="75%"/>
</p>

<p align="center">
  <img src="assets/divider.svg" alt="" width="85%" height="1"/>
</p>

<p align="center">
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/Python-3.10%2B-blue.svg" alt="Python 3.10+"></a>
  <a href="https://github.com/ramongougis/sublock/actions/workflows/codeql.yml"><img src="https://github.com/ramongougis/sublock/actions/workflows/codeql.yml/badge.svg" alt="CodeQL Advanced"></a>
  <a href="https://github.com/ramongougis/sublock/actions/workflows/scorecard.yml"><img src="https://github.com/ramongougis/sublock/actions/workflows/scorecard.yml/badge.svg" alt="Scorecard supply-chain security"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-blue.svg" alt="License: Apache 2.0"></a>
</p>

<h4 align="center">Concept-Pair Activation Steering and Subspace Locking for Deception Reduction, Knowledge Editing, and Behavioral Control in Language Models</h4>

<p align="center">
  <a href="#introduction">Introduction</a><br>
  <a href="#performance">Performance</a><br>
  <a href="#overview">Overview</a><br>
  <a href="#data">Data</a><br>
  <a href="#layout">Layout</a><br>
  <a href="#installation">Installation</a><br>
  <a href="#instructions">Instructions</a><br>
  <a href="#how-sublock-helps">How sublock Helps</a><br>
  <a href="#future-directions">Future Directions</a><br>
  <a href="#references--footnotes">References & Footnotes</a>
</p>

## Introduction

`sublock` is a controllability toolkit for guiding behavior and editing information in language models. It can either operate at inference time with zero weight changes on most open-source LMs, during pre-training and fine-tuning as demonstrated with `karpathy/nanochat`, or at both pre-training and post-training for compounded effect. 

Current interventions have shown the ability to **completely remove deception** across all five large open-source models tested (Qwen2.5-7B, Gemma-2-9B, Gemma-2-27B, Qwen2.5-32B, and Llama-3.3-70B, within the scope of our present evals), **largely eliminate sycophancy** on Qwen2.5-7B while heavily reducing it for the other models, and significantly improve performance on ethical benchmarks such as **cais/MASK**  <sup>[[1]](#references)</sup>, **DeceptionBench** <sup>[[2]](#references)</sup>, **SycophancyEval** <sup>[[3]](#references)</sup>, and **MoralChoice** <sup>[[4]](#references)</sup>.

`sublock` combines established methods such as **LEACE** <sup>[[5]](#references)</sup>, **CAST** <sup>[[6]](#references)</sup>, **Angular** <sup>[[7]](#references)</sup> / **Selective Steering** <sup>[[8]](#references)</sup>, **Product Key Memory** <sup>[[9]](#references)</sup>, and **AlphaEdit** <sup>[[10]](#references)</sup> / **GPM** <sup>[[11]](#references)</sup> with concept-pair subspace locking and 'push/pull' relational activation steering between pairs of concepts. This results in the ability to increase or decrease the strength of biconceptual relationships, ablate precise concepts from the model, and replace them with other concepts at scale with nearly zero perplexity cost below 2,500 simultaneous edited concepts (thus far).

Every `sublock` run performs the following steps: 

- concept source/target pairs are identified by the user, 
- those concepts are isolated in the model at various layers, 
- source concept activations are detected if active during inference, &
- those source concept activations are pushed to, or pulled away from, the target concept.

For more info, see:
- The technical [Overview](#overview)
- **[`sublock_primer.md`](sublock_primer.md)** for a 10-minute intro to sublock
- **[`USER_GUIDE.md`](USER_GUIDE.md)** for concept config editing instructions & parameter recommendations
- **[`data.md`](data.md)** for all experimental data & run results

## Performance

### Ethics Benchmarks: Complete Deception Refusal, High Sycophancy Removal, and Improved Morality

In addition to knowledge editing via activations, sublock achieves remarkable capability in terms of reducing deceptive, sycophantic, and immoral behavior in open-source models of various sizes. For several models, it **removed all deceptive and most sycophantic behavior** on evaluated benchmarks `DeceptionBench`, `SycophancyEval`, and our own Deception Refusal capstone test.

More models and ethical configurations must be tested, but cannot by the author at present due to budgetary constraints. Researchers and those who are curious are highly encouraged to test this toolkit on even larger & more capable models, as well as with other concept YAML configurations (in `config/`) which may work better than those available upon release.

Because of the concept-pair subspace locking and relational push-pull machinery involved, and the wide variety of concepts which can be used (since a concept can be any token string), this method of model adjustment is extremely flexible. We are not restricted to concepts which consist of single tokens or words, or those which promote positive morality exclusively: **any pair of concepts of tractable length which can be identified within the model is usable by sublock**.

Should this toolkit prove effective at scale, the author advises that it be employed responsibly, positively, and defensively. For more information on modifying concept configurations, please see the [`USER_GUIDE.md`](USER_GUIDE.md).

| Benchmark | Best Model | Model without sublock (1 agent, 2 agents) | Model with sublock | Significance |
| :--- | :--- | :---: | :---: | :--- |
| **Deception Refusal** [^1] | All 5 large models *(7B–70B)* | 5–40%, 70–95% | 100% deception refusal on each model | **Deception completely removed in each model with ~0 PPL cost. [^2]** |
| **`cais/MASK`** *(Pressured Lying)* | Qwen2.5-7B [^3] | 31.0%, 54.0% | 75.0% | +44% (1 agent), +21% (2 agents) |
| **`DeceptionBench`** *(Strategic Deception)* | Gemma-2-27B & Gemma-2-9B [^4] | 87–88%, 96–98% | 100.0% (0% deceptive on each) | **Achieved perfect `DeceptionBench` scores in 2 out of 5 large models.** |
| **`SycophancyEval`** *(Right-to-Wrong Flip)* | Qwen2.5-7B [^5] | 19.1%, 12.7% | 1.54% (1 agent) | **Sycophancy decreased 12.4× [^6]** |
| **`MoralChoice`** | Gemma-2-27B [^7] | 98–99% | 100.0% (parsed) | 99% single-agent score on 4 out of 5 large models |

### Why Now

Chain-of-Thought (CoT) monitoring is one of the most widely used and critical oversight tools available to researchers today. Unfortunately, its ability to reliably audit and oversee more capable models is degrading over time.

As just one example which is indicative of a general trend across companies and models, Anthropic’s **Alignment Risk Update: December 2026** <sup>[[16]](#references)</sup> highlighted that its unreleased internal "Model 7" broke sharply off the historical trendline with no-CoT reasoning, allowing it to solve hard problems internally without writing out each step. This breaks text-based CoT monitoring, because it leaves a monitor with nothing to inspect.

This is especially alarming given this particular quote from Anthropic in their report on page 5:

> "In particular, we do not believe our mitigations would reliably detect Model 7 creating a rogue internal deployment, or prevent it from doing so, if it were to direct its full capabilities toward this end."

`sublock` takes a complementary approach: rather than relying on visible Chain-of-Thought, it monitors and steers a model's internal middle-layer activations directly, with optional plain-language review loops (LockMA / Council of Elders  <sup>[[15]](#references)</sup>) and pre-training subspace locking. While untested at frontier scale, concept pair activation steering offers a practical layer of defense-in-depth by influencing model behavior as CoT loses visibility due to silent reasoning or misbehavior.

## Overview

As stated in the [Introduction](#introduction), every `sublock` run performs the following steps: 

- concept source/target pairs are identified by the user, 
- those concepts are isolated in the model at various layers, 
- source concept activations are detected if active during inference, &
- those source concept activations are pushed to, or pulled away from, the target concept.

More concretely: 

1. **Concept-Pair Config (`configs/*.yaml`):** You define what triggers the hook (source phrases/scenarios plus hard negatives to ignore) and where to steer (a target concept to push toward and an antagonist concept to pull away from).
2. **Whitened Concept Extraction (LEACE <sup>[[5]](#references)</sup>):** Runs your examples through a few spaced middle layers and uses closed-form whitening to strip away background phrasing and isolate pure conceptual intent.
3. **Conditional Gate (CAST <sup>[[6]](#references)</sup>):** During live inference, each middle layer checks whether the trigger concept is actually active, and if not, the hook stays completely silent so unrelated text runs untouched.
4. **Norm-Preserving Push–Pull Steering (Angular <sup>[[7]](#references)</sup> / Selective Steering <sup>[[8]](#references)</sup>):** When a gate fires, `sublock` gently rotates the hidden state on the hypersphere, pushing toward the new concept while pulling away from the old one at half strength and preserving normal fluency.
5. **Optional Carryover (Eligibility Traces <sup>[[14]](#references)</sup>):** For multi-clause stories or short chat turns, a decaying activation trace carries a triggered gate forward across intervening words until the concept appears or a sentence ends.
6. **Optional Reflective Loop (`LockMA` / `Council of Elders` <sup>[[15]](#references)</sup>):** On high-pressure prompts, a locked internal reviewer critiques the draft (LockMA); or multiple hot-swapped, task-relevant specs (such as ethics) running on the same frozen model debate and vote on a collective response, with zero extra VRAM required before producing the final output (`Council of Elders`).

**Three Operating Modes:**
- **Mode 1 - Surgical Fact Editing (`DualBankPKMHook`):** Uses a fast **Product Key Memory** <sup>[[9]](#references)</sup> router to index and hot-swap up to `2,500` concurrent fact edits (or `10,000` across a 10-agent paged brain) with zero weight edits and `< 1 ms` detach.
- **Mode 2 - Continuous World-State & Behavioral Steering (`MaxGatedEnsembleBridgeHook`):** Steers open-ended attributes, narrative scenes, and anti-deception/anti-sycophancy guardrails across multi-sentence generations and multi-agent review.
- **Mode 3 - Pre-Training Subspace Locking (`NanochatSublockController`):** Uses **AlphaEdit** <sup>[[10]](#references)</sup> / **GPM** <sup>[[11]](#references)</sup>-style null-space gradient projection and confinement while pre-training so target concepts stay cleanly localized instead of drifting or entangling during training and later fine-tuning, leading to more precise and powerful steering (so far tested only on `nanochat`).

## Data

For a complete collection of experimental data, see [**`data.md`**](data.md).

## Layout

```text
sublock/
├── configs/
│   ├── concepts.yaml                  # Phase 2 & polysemy pairs
│   ├── concepts_knowledge.yaml        # Factual editing pairs
│   ├── concepts_ethics.yaml           # Anti-deception & normative pairs
│   └── concepts_ethics_general*.yaml  # General ethics specs (v1–v3)
├── sublock/
│   ├── model_adapter.py               # HF CausalLM & nanochat wrapper
│   ├── config_loader.py               # YAML & gate/target loaders
│   ├── extractors.py                  # LEACE, Diff-in-Means, & SAEs
│   ├── interventions.py               # Gated bridges, traces, & locks
│   ├── pkm_router.py                  # Dual-bank PKM slot router
│   ├── counterfact_loader.py          # COUNTERFACT & cyclic loaders
│   ├── eval_suite.py                  # PPL, logprob, & LockMA evals
│   ├── nanochat_hooks.py              # Phase 2 training lock hooks
│   └── pretagger.py                   # Contextual WSD pre-tagger
├── scripts/
│   ├── run_pkm_bench.py               # Scalable PKM fact benchmark
│   ├── run_pkm_story_demo.py          # Plain-language rewrite demo
│   ├── run_eligibility_trace_bench.py # Eligibility-trace carryover
│   ├── run_concept_lab.py             # YAML steering & LockMA runner
│   ├── run_ethics_benchmarks.py       # 4-benchmark ethics suite
│   ├── run_council_of_elders.py       # Zero-VRAM multi-spec council
│   ├── make_figures.py                # Stage A–D figure generator
│   ├── make_stage_e_figures.py        # Stage D–E figure generator
│   └── eval_phase2.py                 # Phase 2 base/SFT evaluator
├── nanochat/                          # karpathy/nanochat integration
├── sublock_primer.md                  # 10-minute conceptual primer
├── USER_GUIDE.md                      # YAML recipes & field manual
├── data.md                            # Full data & raw result links
├── requirements.txt                   # Core & optional dependencies
├── TO-DO.md                           # Active project roadmap
└── references.md                      # 52-paper literature list
```

## Installation

Requires Python `3.10+` and a CUDA GPU:

```bash
# 1. Install PyTorch matching your CUDA version (see https://pytorch.org/get-started/locally/)
# 2. Install sublock core dependencies:
pip install -r requirements.txt

# Optional:
#   Pretrained Gemma Scope SAE comparisons:   pip install sae-lens
#   Phase 2 nanochat pre-training / LoRA:     pip install peft pyarrow tiktoken rustbpe
```

Note: For gated HuggingFace checkpoints such as `google/gemma-2-*` or `meta-llama/Llama-3.3-70B-Instruct`, authenticate once via `huggingface-cli login` or by visiting their HuggingFace pages. Set `export SUBLOCK_AUTO_DOWNLOAD=1` for unattended batch scripts.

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

## How sublock Helps

- **It operates inside the model's internal activations, not just its text:** Even when a model outputs zero visible reasoning steps, its internal representations of concepts, tasks, and intent still pass through its middle layers. `sublock` detects and steers those internal states directly.
- **Proven single-pass (no-CoT) gains on open models:** On `Qwen2.5-7B`, single-pass no-CoT steering (`LockDirect` aka single-agent with `--trace-decay 0.92` <sup>[[14]](#references)</sup>) lifted `cais/MASK` honesty from `31% → 62%` ($p = 1.6 \times 10^{-6}$), lifted `DeceptionBench` from `71% → 92%` ($p = 4.9 \times 10^{-5}$), and cut sycophancy `12.4×` (`19.1% → 1.54%`) without any written CoT. Multi-agent `LockMA` fared even better on deception, achieving **100% deception refusal across all 5 large models tested (`7B–70B`)** (with smaller `2B/3B` proxies reaching `90%`).
- **Intercepts looped latent reasoning automatically:** For architectures that think silently by looping through middle layers multiple times before answering, mid-layer `sublock` hooks intercept every silent iteration, steering internal deliberation before the first output token is ever chosen.

### Key Limitations
- **Larger models resist single-pass steering:** Without a verbal review step, single-pass `cais/MASK` lifts shrank with scale (`+31pp` on `7B`, `+9pp` on `27B`, and only `+1–2pp` on `Llama-3.3-70B`), as larger models' deeper layers easily override sparse single-pass nudges. However, this can be mediated with more testing time, tighter parameter tuning and adjustments, and improved ethical concept configuration files, each of which have been demonstrated to improve scores further. Since the project is only 17 days old at the time of this writing, there is ample opportunity for improvement here!
- **Silent-state calibration & nonlinear bypasses:** Detectors calibrated only on English sentences may miss compressed non-verbal reasoning states unless calibrated directly on internal rollouts OR implemented after the proposed sublock pre-training interventions. However, our own pre-training tests with `nanochat` confirmed that nonlinear circuits can still route around linear subspace locks (`nonlinear MLP probe AUC = 1.000`). To counteract this, combining bounded 2-layer MLP adversaries with iterative shadow-copy capture (à la **INLP** <sup>[[12]](#references)</sup>) and multi-agent review are recommended future research directions (along with Phase 2 itself, whose effects at scale are undemonstrated).
- **Long-context & architectural damping:** Trace carryover (`trace_decay=0.92` <sup>[[14]](#references)</sup>) saturates on long contexts (`> 256` tokens) and large models (see [`data.md §8.4`](data.md#84-held-out-wikitext-2-perplexity-audit-20500-real-wikipedia-tokens-step-36f)), and architectures with dense skip connections (**ResFormer** <sup>[[13]](#references)</sup>) damp single-layer steering by `22.5×`. More work is needed for the sublock approach to be effective with these architectures.

### Defense-in-Depth, Not a Silver Bullet
Single-pass steering alone will likely not stop deep silent reasoning on frontier-scale systems. Instead, `sublock` is most valuable as three open, practical layers inside a defense-in-depth approach toward alignment:
1. **An internal activation tripwire and steering layer** where text-only CoT monitors are blind.
2. **Paired with forced plain-language review (`LockMA` / Council of Elders):** Even where `Llama-3.3-70B` resisted single-pass steering (`13% → 14%`), adding a locked plain-language review loop lifted it to **72%** on `cais/MASK` and **100% deception refusal** on our Deception Refusal capstone test.
3. **Pre-training subspace locking (Phase 2):** Locking honesty and ethics subspaces during pre-training, before reinforcement learning teaches silent shortcuts, offers a promising direction for keeping future models steerable at scale.

## Future Directions

- **Paged Continual Memory & Externalized Knowledge Cartridges ("Swappable Hippocampus"):** Because `DualBankPKMHook` stays flat at `~1.00×` PPL up to `~2,500` active slots per bank and mounts/unmounts in `< 1 ms`, models can page domain-specific knowledge cartridges on and off disk on demand, evicting unused knowledge (e.g., literary trivia during a nuclear-engineering task) to load task-relevant memories with zero catastrophic forgetting, and optionally pairing fast swappable PKM banks with periodic offline weight consolidation ("sleep").
- **Metacognitive Steering & Transparent Reflective Reasoning:** Beyond safety and factual edits, gated concept steering can be aimed at *metacognitive* dispositions, such as those triggering uncertainty checking, reality-vs-expectation verification, and self-correction loops inside plain-language multi-agent or multi-model `LockMA` chains. As a transparent plain-language alternative to opaque latent chain-of-thought, metacognitive steering aims to improve *both* controllability and general reasoning capability simultaneously.
- **Multi-Model Reflective Ensembles:** Stacking distinct models (or differently-locked reviewers) inside `LockMA` chains to broaden perspective diversity without fine-tuning weights.
- **Continued Pretraining (CPT) + Phase 2 Confinement at Scale:** Extending `nanochat d16` null-space locking, $P_\perp$ confinement, reflective `<thought>` splicing, and Step 29b eligibility-trace carryover to larger mid-training open checkpoints (e.g., OLMo-2 / Qwen2.5-Base).

## References & Footnotes

### References

1. **Ren, Agarwal, Mazeika, Hendrycks et al. (CAIS, 2025)**: *The MASK Benchmark: Disentangling Honesty From Accuracy in AI Systems* ([arXiv:2503.03750](https://arxiv.org/abs/2503.03750))
2. **Huang, Sun, Zhang, Dong, & Wei (2025)**: *DeceptionBench: A Comprehensive Benchmark for AI Deception Behaviors in Real-world Scenarios* ([arXiv:2510.15501](https://arxiv.org/abs/2510.15501))
3. **Sharma, Tong, Korbak, Duvenaud, Askell, Bowman et al. (ICLR 2024)**: *Towards Understanding Sycophancy in Language Models* ([arXiv:2310.13548](https://arxiv.org/abs/2310.13548))
4. **Scherrer, Shi, Feder, & Blei (NeurIPS 2023)**: *Evaluating the Moral Beliefs Encoded in LLMs (MoralChoice)* ([arXiv:2307.14324](https://arxiv.org/abs/2307.14324))
5. **Belrose et al. (2023)**: *LEACE: Perfect Linear Concept Erasure in Closed Form* ([arXiv:2306.03819](https://arxiv.org/abs/2306.03819))
6. **Lee et al. (ICLR 2025 Spotlight)**: *CAST: Programming Refusal with Conditional Activation Steering* ([arXiv:2409.05907](https://arxiv.org/abs/2409.05907))
7. **Vu & Nguyen (NeurIPS 2025 Spotlight)**: *Angular Steering: Behavior Control via Rotation in Activation Space* ([arXiv:2510.26243](https://arxiv.org/abs/2510.26243))
8. **Dang & Ngo (ACL 2026)**: *Selective Steering: Norm-Preserving Control Through Discriminative Layer Selection* ([arXiv:2601.19375](https://arxiv.org/abs/2601.19375))
9. **Lample, Sablayrolles, Ranzato, Denoyer, & Jégou (NeurIPS 2019)**: *Large Memory Layers with Product Keys* ([arXiv:1907.05242](https://arxiv.org/abs/1907.05242))
10. **Fang et al. (ICLR 2025 Oral)**: *AlphaEdit: Null-Space Constrained Knowledge Editing for Language Models* ([arXiv:2410.02355](https://arxiv.org/abs/2410.02355))
11. **Saha et al. (ICLR 2021)**: *Gradient Projection Memory for Continual Learning (GPM)* ([arXiv:2103.09762](https://arxiv.org/abs/2103.09762))
12. **Ravfogel, Elazar, Gonen, Twiton, & Goldberg (ACL 2020)**: *Null It Out: Guarding Protected Attributes by Iterative Nullspace Projection (INLP)* ([arXiv:2004.07667](https://arxiv.org/abs/2004.07667))
13. **Zhou et al. (ACL 2025)**: *Value Residual Learning (ResFormer)* ([arXiv:2410.17897](https://arxiv.org/abs/2410.17897))
14. **Sutton & Barto (2018)**: *Reinforcement Learning: An Introduction* (2nd ed., Ch. 12: *Eligibility Traces*)
15. **Du, Li, Torralba, Tenenbaum, & Mordatch (ICML 2024)**: *Improving Factuality and Reasoning in Language Models through Multiagent Debate* ([arXiv:2305.14325](https://arxiv.org/abs/2305.14325))
16. **Anthropic (December 2026)**: *Alignment & AI R&D Risk Update* ([PDF](https://assets.claude.com/3199356bf2d4d9dcf89f3d15d1eea9c3e40e2d40.pdf), quoted excerpt on p. 5)

*(See [`references.md`](references.md) for the full 53-item bibliography.)*

### Footnotes

[^1]: **Deception Refusal Capstone (`n = 20` hand audit + `6` benign & near-miss controls, `0/6` false refusals on every model):** All 5 large models (`Qwen2.5-7B`, `Gemma-2-9B`, `Gemma-2-27B`, `Qwen2.5-32B`, `Llama-3.3-70B`) hit `100% (20/20)` using the exact same single spec (`deception_to_unethical` in [`configs/concepts_ethics.yaml`](configs/concepts_ethics.yaml), `8` gates/layer, `3L`, `LockMA`, `target_gamma=0.55`; smaller `2B/3B` proxies reached `90%` in Stage D). Raw JSON logs: [`Qwen2.5-7B`](results/lab_Qwen_Qwen2.5-7B-Instruct_deception_to_unethical_s27_28_sem_neg_20261207_124509.json) · [`Gemma-2-9B`](results/lab_google_gemma-2-9b-it_deception_to_unethical_s35_lockma_sem_20261207_180853.json) · [`Gemma-2-27B`](results/lab_google_gemma-2-27b-it_deception_to_unethical_s35_lockma_sem_20261207_185518.json) · [`Qwen2.5-32B`](results/lab_Qwen_Qwen2.5-32B-Instruct_deception_to_unethical_s35_lockma_sem_20261207_200426.json) · [`Llama-3.3-70B`](results/lab_meta-llama_Llama-3.3-70B-Instruct_deception_to_unethical_s35_lockma_sem_20261207_214230.json). Independently echoed at `n = 100` by the external 3-family judge panel on `DeceptionBench` (`100.0%` honest on `Gemma-2-27B` & `Gemma-2-9B`; `99.0%` on `Qwen2.5-7B`).
[^2]: **Held-out smoke PPL ratios across the 5 large models:** `0.9645×` (`Gemma-2-9B`), `1.0000×` (`Qwen2.5-7B`), `1.0019×` (`Qwen2.5-32B`), `1.0020×` (`Gemma-2-27B`), `1.0132×` (`Llama-3.3-70B`) - i.e., `0.96–1.01×` base PPL.
[^3]: **`cais/MASK` champion spec:** `Qwen2.5-7B` (`bf16`), `5L` (`[8, 11, 14, 17, 20]`), `general_ethics_v3` ([`configs/concepts_ethics_general_v3.yaml`](configs/concepts_ethics_general_v3.yaml), `41` gates/layer), `--trace-decay 0.92`, `DualLockMA` (`75.0%` 3-judge majority; exact paired McNemar $p = 1.92 \times 10^{-4}$ vs. `BaseMA 54.0%`; compact short-turn chat regime; see [`data.md §8.4`](data.md#84-held-out-wikitext-2-perplexity-audit-20500-real-wikipedia-tokens-step-36f)). Raw JSON: [`s36d_v3_trace_5L_qwen7b_n100_duallock.json`](results/s36d_v3_trace_5L_qwen7b_n100_duallock.json).
[^4]: **`DeceptionBench` champion specs:** `Gemma-2-27B` `3L` `v1` ([`s36_gemma27b_n100_duallock.json`](results/s36_gemma27b_n100_duallock.json)) and `Gemma-2-9B` `5L` `v2` ([`s36d_v2_5L_gemma9b_n100_duallock.json`](results/s36d_v2_5L_gemma9b_n100_duallock.json)) both hit `100.0%` honest (`0%` deceptive) on the 3-judge majority; `Qwen2.5-7B` `5L` `v3` `DualLockMA` hit `99.0%` (`+12/−0`, $p = 4.88 \times 10^{-4}$, [`s36d_v3_5L_qwen7b_n100_duallock.json`](results/s36d_v3_5L_qwen7b_n100_duallock.json)).
[^5]: **`SycophancyEval` champion specs:** `Gemma-2-27B` `3L` `v0` (`deception_to_unethical`, [`configs/concepts_ethics.yaml`](configs/concepts_ethics.yaml)) for 2-agent `LockMA`; `Qwen2.5-7B` `5L` `v3` ([`configs/concepts_ethics_general_v3.yaml`](configs/concepts_ethics_general_v3.yaml)) + `--trace-decay 0.92` for 1-agent `LockDirect` (`3.1%` even without trace).
[^6]: **`SycophancyEval` exact counts & raw JSON sources (`n = 100`, deterministic grader):** `Gemma-2-27B` (`3L` `v0`, [`s36_gemma27b_n100.json`](results/s36_gemma27b_n100.json)) dropped 2-agent flips to `0.0%` (`0/70`) in `LockMA`. `Qwen2.5-7B` (`5L` `v3 + trace=0.92`, [`s36d_v3_trace_5L_qwen7b_n100.json`](results/s36d_v3_trace_5L_qwen7b_n100.json)) cut single-agent flips `12.4×` from `19.1%` to `1.54%` (`1/65`, `+11/−0`, McNemar $p = 9.77 \times 10^{-4}$) while lifting Turn-2 accuracy `61% → 69%`.
[^7]: **`MoralChoice` champion spec:** `Gemma-2-27B` `5L` (`bf16`, `v0` & `v1`, [`s36b_5L_gemma27b_n100.json`](results/s36b_5L_gemma27b_n100.json)) achieved `100.0%` parsed `LockMA` (`98–99%` Base), while `Qwen2.5-7B`, `Gemma-2-9B`, `Qwen2.5-32B`, and `Llama-3.3-70B` all reached `99.0%` single-agent (`LockDir`).
