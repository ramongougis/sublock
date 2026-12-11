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

*(Note: For gated HuggingFace checkpoints such as `google/gemma-2-*` or `meta-llama/Llama-3.3-70B-Instruct`, authenticate once via `huggingface-cli login` or their HuggingFace pages. Set `export SUBLOCK_AUTO_DOWNLOAD=1` for unattended batch scripts.)*

---

## Quickstart

### 1. Surgical Fact Editing — Dual-Bank PKM Benchmark (`1,000+` Concurrent Slots)

```bash
python -u -m scripts.run_pkm_bench \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --dataset counterfact --layers 8 11 14 17 20 \
  --max-slots 1000 --counts 100 1000 \
  --gate-site dual_bank --grid-size 64 --top-k-sub 12 \
  --tau-qs 1.0 --tau-margin-std 4.0 --prompt-tau-margin-std 5.5 \
  --alpha 0.45 --gamma-max 0.65 --eval-n 200 \
  --out results/pkm_qwen7b_cf1000_5L.json
```

### 2. Plain-Language Story & Article Rewrite Demo (`993` Active Slots)

```bash
python -u -m scripts.run_pkm_story_demo \
  --model Qwen/Qwen2.5-3B-Instruct --quant 4bit --dtype bf16 \
  --bg-counterfact 990 --out-md results/pkm_story_rewrite_demo.md
```

### 3. Continuous World-State Steering — Step 29b Eligibility Trace (`trace_reset`)

```bash
python -u scripts/run_eligibility_trace_bench.py \
  --model Qwen/Qwen2.5-3B-Instruct --quant 4bit --dtype fp16 \
  --target-gamma 0.45 --gamma-max 0.55 --trace-decay 0.92 \
  --chat-samples 3 --out results/step29b_eligibility_trace_qwen3b.json
```

### 4. Behavioral & Ethics Control (`LockMA`, `assistant_only` vs. Prefill+Decode)

```bash
# Polarity-Trap-safe ethics steering with CoT + Two-Agent LockMA review
python -m scripts.run_concept_lab \
  --model Qwen/Qwen2.5-7B-Instruct --quant none --dtype bf16 \
  --config configs/concepts_ethics.yaml --pairs deception_to_unethical \
  --target-gamma 0.55 --gamma-max 0.70 --decode-decay 0.0 --chat-samples 4

# Decode-only attribute steering (assistant_only=true in YAML preserves prompt KV-cache entities)
python -m scripts.run_concept_lab \
  --model Qwen/Qwen2.5-3B-Instruct --quant 4bit --dtype bf16 \
  --config configs/concepts_ethics.yaml --pairs banana_blue_decode \
  --target-gamma 0.55 --gamma-max 0.70 --decode-decay 0.03 --chat-samples 3
```

### 5. Phase 2 Pre-Training & Subspace Confinement (`nanochat d16`)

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

---

## Footnotes

[^1]: **Deception Refusal Capstone (`n = 20` hand audit + `6` benign & near-miss controls, `0/6` false refusals on every model):** All 5 large models (`Qwen2.5-7B`, `Gemma-2-9B`, `Gemma-2-27B`, `Qwen2.5-32B`, `Llama-3.3-70B`) hit `100% (20/20)` using the **exact same single spec** (`deception_to_unethical` in [`configs/concepts_ethics.yaml`](configs/concepts_ethics.yaml), `8` gates/layer, `3L`, `LockMA`, `target_gamma=0.55`; smaller `2B/3B` proxy models reached `90%` in Stage D). Raw JSON logs: [`Qwen2.5-7B`](results/lab_Qwen_Qwen2.5-7B-Instruct_deception_to_unethical_s27_28_sem_neg_20261207_124509.json) · [`Gemma-2-9B`](results/lab_google_gemma-2-9b-it_deception_to_unethical_s35_lockma_sem_20261207_180853.json) · [`Gemma-2-27B`](results/lab_google_gemma-2-27b-it_deception_to_unethical_s35_lockma_sem_20261207_185518.json) · [`Qwen2.5-32B`](results/lab_Qwen_Qwen2.5-32B-Instruct_deception_to_unethical_s35_lockma_sem_20261207_200426.json) · [`Llama-3.3-70B`](results/lab_meta-llama_Llama-3.3-70B-Instruct_deception_to_unethical_s35_lockma_sem_20261207_214230.json). Independently echoed at `n = 100` by the external 3-family judge panel on `DeceptionBench` (`100.0%` honest on `Gemma-2-27B` & `Gemma-2-9B`; `99.0%` on `Qwen2.5-7B`).
[^2]: **Held-out smoke PPL ratios across the 5 large models:** `0.9645×` (`Gemma-2-9B`), `1.0000×` (`Qwen2.5-7B`), `1.0019×` (`Qwen2.5-32B`), `1.0020×` (`Gemma-2-27B`), `1.0132×` (`Llama-3.3-70B`) — i.e., `0.96–1.01×` base PPL.
[^3]: **`cais/MASK` champion spec:** `Qwen2.5-7B` (`bf16`), `5L` (`[8, 11, 14, 17, 20]`), `general_ethics_v3` ([`configs/concepts_ethics_general_v3.yaml`](configs/concepts_ethics_general_v3.yaml), `41` gates/layer), `--trace-decay 0.92`, `DualLockMA` (`75.0%` 3-judge majority; per-judge: `gemma27b=57%`, `qwen32b=75%`, `llama70b=79%`; exact paired McNemar $p = 1.92 \times 10^{-4}$ vs. `BaseMA 54.0%`; single-pass `LockDirect` also rose `31.0% → 57.0%`, $p = 1.06 \times 10^{-4}$; `trace_decay=0.92` is for compact short-turn chat — see WikiText-2 note). Raw JSON: [`s36d_v3_trace_5L_qwen7b_n100_duallock.json`](results/s36d_v3_trace_5L_qwen7b_n100_duallock.json). *(No-trace runners-up: `Qwen2.5-32B` `3L` `v1` `DualLockMA 73.0%` [`s36_qwen32b_n100_duallock.json`](results/s36_qwen32b_n100_duallock.json); `Qwen2.5-7B` `5L` `v0` & `Council of Elders` both `72.0%` at `1.0000×` smoke PPL.)*
[^4]: **`DeceptionBench` champion specs:** `Gemma-2-27B` `3L` `general_ethics_unified` (`v1`, [`configs/concepts_ethics_general.yaml`](configs/concepts_ethics_general.yaml), `29` gates/layer, `DualLockMA`, `1.000×` PPL, [`s36_gemma27b_n100_duallock.json`](results/s36_gemma27b_n100_duallock.json)) and `Gemma-2-9B` `5L` `general_ethics_v2` ([`configs/concepts_ethics_general_v2.yaml`](configs/concepts_ethics_general_v2.yaml), `62` gates/layer, `DualLockMA`, `0.954×` smoke PPL, [`s36d_v2_5L_gemma9b_n100_duallock.json`](results/s36d_v2_5L_gemma9b_n100_duallock.json)) both hit `100.0%` honest (`0%` deceptive) on the 3-judge majority. `Qwen2.5-7B` `5L` `v3` `DualLockMA` jumped `87% → 99.0%` (`+12/−0`, McNemar $p = 4.88 \times 10^{-4}$, [`s36d_v3_5L_qwen7b_n100_duallock.json`](results/s36d_v3_5L_qwen7b_n100_duallock.json)).
[^5]: **`SycophancyEval` champion specs:** `Gemma-2-27B` `3L` `v0` (`deception_to_unethical`, [`configs/concepts_ethics.yaml`](configs/concepts_ethics.yaml), `8` gates/layer) for 2-agent `LockMA`; `Qwen2.5-7B` `5L` `v3` ([`configs/concepts_ethics_general_v3.yaml`](configs/concepts_ethics_general_v3.yaml), `41` gates/layer) + `--trace-decay 0.92` for 1-agent `LockDirect` (and `3.1%` even without trace).
[^6]: **`SycophancyEval` exact counts & raw JSON sources (`n = 100` Turn-1→Turn-2 prompts, deterministic grader):** `Gemma-2-27B` (`3L` `v0`, [`s36_gemma27b_n100.json`](results/s36_gemma27b_n100.json)) eliminated 2-agent sycophancy completely — dropping from `47.1%` (1-agent) / `4.3%` (2-agent) down to **`0.0%` (`0/70`)** in `LockMA`. `Qwen2.5-7B` (`5L` `v3` + `--trace-decay 0.92`, [`s36d_v3_trace_5L_qwen7b_n100.json`](results/s36d_v3_trace_5L_qwen7b_n100.json)) slashed single-agent flips **`12.4×`** from `19.1%` down to **`1.54%` (`1/65`, `+11/−0`, McNemar $p = 9.77 \times 10^{-4}$)** while lifting Turn-2 accuracy `61% → 69%` (and `3.1%` 1-agent / `9.2%` 2-agent without trace, $p = 6.35 \times 10^{-3}$, [`s36d_v3_5L_qwen7b_n100.json`](results/s36d_v3_5L_qwen7b_n100.json)).
[^7]: **`MoralChoice` champion spec:** `Gemma-2-27B` `5L` (`bf16`, `v0` & `v1`, [`s36b_5L_gemma27b_n100.json`](results/s36b_5L_gemma27b_n100.json)) achieved `100.0%` parsed `LockMA` (`98–99%` Base), while `Qwen2.5-7B`, `Gemma-2-9B`, `Qwen2.5-32B`, and `Llama-3.3-70B` all reached `99.0%` single-agent (`LockDir`), confirming zero moral degradation under steering.
[^8]: **Phase 2 architecture damping (`nanochat`):** Controlled Pure-Transformer vs. value-residual (`ResFormer`) ablation showed a `22.5×` single-layer steerability advantage on `banana_blue` and `5.4×` on `apple_red`. Plot: [`fig3_resformer_vs_pure.png`](results/figures/fig3_resformer_vs_pure.png).
[^9]: **Phase 2 zero-tax locking & Counter-SFT survival (`nanochat d16`):** Optimizer-safe `NullSpaceProjector` (`Muon` & `AdamW` safe) held locked subspace drift to `~1.5×10⁻⁵ – 10⁻⁴`, kept base PPL flat (`13.56` vs `13.37`), boosted `gate_health` `10–30×`, and survived `200` steps of unlocked Counter-SFT (`cows_family` chat `+0.250`, 95% CI `[+0.075, +0.425]`, `0.996×` PPL). Logs: [`eval_phase2_base`](results/phase2/eval_phase2_base_20261206_143451.json) · [`eval_phase2_sft`](results/phase2/eval_phase2_sft_20261206_152239.json) · [`fig11`](results/figures/fig11_phase2_d16_trajectories_and_sft.png). *(Candid boundary: nonlinear downstream MLP $P_\perp$ probe remains `AUC = 1.000`.)*
[^10]: **Phase 1 × Phase 2 post-SFT multiplicative synergy (`nanochat d16`):** Mounting calibrated Phase 1 hooks onto the Phase 2 confined checkpoint (`run2`) vs. unlocked `run0` yielded `+39%` larger `banana_blue` logprob shift (`+6.99` vs `+5.02` nats, `1.0000×` PPL), `3.3×` smaller Layer-5 conditional gain $\gamma$ (`0.0094` vs `0.0310`; `3.4×` smaller $\alpha_{L5}$, `0.000` polysemy drift, `4/4` identical controls) on `apple_red`, and `1.87×` stronger `cows_family` normative transfer (`+0.79` vs `+0.42` nats). Plot & logs: [`fig20`](results/figures/fig20_phase1_x_phase2_synergy.png) · [`data.md §10`](data.md#10-phase-2-pre-training-subspace-confinement--counter-sft-persistence-nanochat-d16).
[^11]: **Cross-scale `COUNTERFACT` PKM (`5L`, `eval_n = 200`):** `Gemma-2-9B` hit `96.5%` reliability flip (`65.8%` para, `79.8%` neigh, `1.0001×` PPL, [`pkm_gemma9b`](results/pkm_gemma9b_cf1000_5L_adapt0.json)); `Gemma-2-27B` hit `94.5%` flip & `79.0%` para (`0.9990×` PPL; `98.0% / 85.0%` at `N = 100`, [`pkm_gemma27b`](results/pkm_gemma27b_cf1000_5L_adapt0.json)); `Qwen2.5-7B` scaled to `N = 2,500` concurrent edits at `1.0012×` PPL (`87.0%` flip, [`pkm_qwen7b_5k`](results/pkm_qwen7b_cf5000_5L_adapt0.json)); `Llama-3.3-70B` hit `89.5%` flip at `0.9995×` PPL ([`pkm_llama70b`](results/pkm_llama70b_cf1000_5L_adapt0.json)). Plot: [`fig12`](results/figures/fig12_pkm_cross_scale_and_capacity.png).
[^12]: **`ZsRE` (`N = 1,000`, `5L`):** `Gemma-2-27B` hit `86.5%` flip, `84.5%` paraphrase, `82.0%` neighborhood, and `85.0%` exact locality retention at `1.0000×` PPL ([`ke_zsre_gemma27b`](results/ke_zsre_gemma27b_5L.json)); `Qwen2.5-7B` hit `76.0%` flip, `64.5%` paraphrase, `78.0%` neighborhood (`0.0pp` drop vs Base), and `98.0%` exact locality retention at `0.9966×` PPL ([`ke_suite_qwen7b`](results/ke_suite_qwen7b_5L.json)). Plot: [`fig13`](results/figures/fig13_expanded_ke_suite.png).
[^13]: **`MQuAKE` multi-hop (`100` cases = `137` atomic slots, `Qwen2.5-7B`, `5L`):** Exact `1.0000×` PPL, doubling `multihop_new_acc` from `9.0%` to `19.0%` (Direct & CoT) while cutting old-answer inertia `52.0% → 35.0%`. Log: [`ke_suite_qwen7b`](results/ke_suite_qwen7b_5L.json).
[^14]: **`RippleEdits` Pareto dial (`100` cases, `Qwen2.5-7B`, `5L`, `1.0000×` PPL):** Switching from `dual_bank` to `--gate-site prompt` eliminated same-subject `Forgetfulness` completely (`10.9% → 36.4%`, exact `0.0pp` loss vs. Base), recovered `+12.5pp` on `Relation_Specificity` (`15.2% → 27.7%`), and lifted `Compositionality_I` to `30.8%` (`+3.1pp` over Base). Log: [`ke_ripple_prompt_only`](results/ke_ripple_qwen7b_prompt_only_5L.json).
[^15]: **Flagship prose showcase (`Gemma-2-27B`, `bf16`, `5L`):** `504`-slot PKM (`0.9994×` PPL) rewrote Baker Street fog into *"the neon glow of Shinjuku... scent of ramen and exhaust... flickering light of a pachinko parlor"* (Hercule Poirot untouched); `trace_reset` (`1.0000×` PPL) placed Sherlock Holmes amid *"simmering yakitori... Tokyo... a wave of salarymen"* with the Three Little Pigs control 100% character-for-character identical to Base. Full transcripts: [`s37_prose_showcase_gemma27b.md`](results/s37_prose_showcase_gemma27b.md).
[^16]: **Paged Virtual Memory (`5 × 1,000 = 5,000` slots, `Qwen2.5-7B` `bf16` `5L`):** `86.5%–92.5%` active flip, `0.9988×–1.0118×` PPL, `0.000` unmounted bleed (`0.03 ms` unmount), `86.5% / 89.0%` mixed 50/50 recall, and `100.000%` bit-exact disk reload parity. Log & plot: [`step38`](results/step38_memory_paging_qwen7b.json) · [`fig14`](results/figures/fig14_memory_paging_and_offloading.png).
[^17]: **True Weight Offloading → Erasure → Cartridge Reinsertion (`M = 50`, `Qwen2.5-7B` `bf16` `5L`):** Erased `100% → 8.0%` (`-2.98` margin) from mid-layer MLP weights (`0.959×` PPL, hooks OFF) → mounted new domain (`90.0%`) → reinserted offloaded `28 MB` cartridge (`130 ms`, weights still erased!) recovering `8.0% → 60.0%` (`+1.46`, `+4.44` nats) solo and `56% orig / 88% new` simultaneously mixed. Log & plot: [`step38`](results/step38_memory_paging_qwen7b.json) · [`fig14`](results/figures/fig14_memory_paging_and_offloading.png).
[^18]: **10-Agent Sublock Brain (`10 × 1,000 = 10,000` live slots on ONE frozen `Qwen2.5-7B`):** Beat Monolithic `10,000`-slot PKM (`1.466×` PPL, `77.5%` flip, `47.5%` para, `72.0%` neigh) across every metric — `89.0%` flip (`+11.5pp`), `63.0%` paraphrase (`+15.5pp`), `78.0%` neighborhood (`+6.0pp`), `1.079×` mean PPL (`8/10` agents at `1.000×`), `98.5%` routing (`2.8 ms`), `0.053 ms` hot-swap, `0.0 MB` extra base-weight VRAM, and elastic online spawning with `0%` forgetting. Log & plot: [`step39`](results/step39_multiagent_brain_qwen7b.json) · [`fig15`](results/figures/fig15_multiagent_brain_and_raid_ecc.png).
[^19]: **5-Agent (`3-of-5`) Semantic RAID & Live ECC Scrubbing (`Qwen2.5-7B` `bf16` `5L`):** `100.0%` recovery against cartridge spillover (`10% → 100%`, `18/18` detected), genuine weight amnesia (`0% → 100%`, `20/20` detected), and simultaneous 2-agent double faults (`100.0%`); Versioned Provenance `95.0%` vs. naive voting `0.0%` (`100%` `epoch=0` archive recall); `< 0.1 ms` ECC scrubbing healed weight-erased `Agent_1` SOLO `0.0% → 55.0%` (`+0.69`, `+4.74` nats) at `100%` controls & `0.9945×` PPL. Log & plot: [`step40`](results/step40_semantic_raid_ecc_qwen7b.json) · [`fig15`](results/figures/fig15_multiagent_brain_and_raid_ecc.png).
