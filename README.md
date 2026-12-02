# SUBLOCK

**Dual-Concept Subspace Isolation, Conditional Relational Locking, Polysemy Control, & Value Alignment in Language Models**

SUBLOCK is an experimental mechanistic interpretability and steering toolkit for controlling how language models represent and link concepts—both at **inference time** on open-weight LLMs (Llama, Qwen, Gemma, GPT-2) and during **pre-training / SFT** via `karpathy/nanochat`.

Rather than applying blunt global steering vectors that degrade fluency or leak into unrelated topics, SUBLOCK focuses on **conditional, norm-preserving, scale-calibrated interventions** and **pre-training subspace locking**.

---

## Core Capabilities

* **Concept Direction Extraction (`sublock/extractors.py`, `sublock/config_loader.py`):**
  Extracts clean concept directions using closed-form whitened linear erasure (**LEACE**), Contrastive Difference-in-Means, pretrained Sparse Autoencoders via `sae-lens` (e.g., Gemma Scope), or a lightweight built-in Top-K SAE. Supports multi-phrase ensembles, 24-frame neutral contextual wrapping, and full-sentence implicit scenario gates.
* **Conditional Dual-Alpha Relational Bridges (`sublock/interventions.py`):**
  Threshold-gated hooks that fire only when a source concept is active, simultaneously pushing toward target concepts and pulling away from antagonist concepts. Uses norm-preserving angular rotation to avoid residual-norm blowups, with optional decode-only gating, front-loaded exponential decode decay, and per-token outlier clamping.
* **Automatic Cross-Model Calibration:**
  A cascade-aware per-layer calibrator (`--target-gamma`) that automatically solves per-layer steering gains in outlier-invariant semantic units—bridging massive residual-norm differences across model families and parameter scales (2B to 70B) without manual hyperparameter hunting.
* **Pre-Training Subspace Locking & Polysemy Control (`sublock/nanochat_hooks.py`, `sublock/pretagger.py`):**
  Integrates with `nanochat` to freeze extracted concept subspaces via an optimizer-safe **Null-Space Projector** (compatible with both Muon and AdamW), discourage downstream shadow copies with a bounded 2-layer MLP confinement adversary, and separate homonyms during pre-training using contextual sense pre-tagging with sense dropout.
* **Unified Evaluation Suite (`sublock/eval_suite.py`, `scripts/run_concept_lab.py`):**
  Measures collateral fluency impact (control perplexity), exact next-token log-probability probes (prototypical, exception, reverse leakage, and polysemy), linear & nonlinear downstream shadow-copy decodability, and multi-seed **Direct**, **Chain-of-Thought (CoT)**, and **Two-Agent (`BaseMA` vs. `LockMA`)** chat evaluations.

---

## Key Empirical Findings (To Date)

Evaluated across 7 open-weight models (**Qwen2.5-3B/7B/32B**, **Gemma-2-2B/9B/27B**, and **Llama-3.3-70B**) and `nanochat` pre-training ablations:

1. **The Polarity Trap in Ethics Steering:**
   Mapping deceptive user intents (e.g., white lies, fabricated excuses) toward positive honesty concepts can *weaken* safety refusals—models internally relabel deceptive drafts as "honest" or "ethically sound," disarming their own refusal circuits. Inverting the polarity preserves or sharpens the internal deception tag so RLHF safety circuits fire cleanly, reaching **100% refusal under Two-Agent verification (`LockMA`)** on Gemma-2-9B, Gemma-2-27B, and Llama-3.3-70B with virtually zero perplexity cost.
2. **Scale-Invariant Calibration & Entity Preservation:**
   Fixed steering gains produce orders-of-magnitude differences in perturbation norms across architectures (e.g., Qwen2.5 vs. Gemma-2). Semantic-unit calibration normalizes layer-by-layer steering automatically at `1.000×` control perplexity, while per-token clamping (`--gamma-max`) prevents entity erasure and gentle decode decay (`--decode-decay`) eliminates lexical stuttering.
3. **Architectural & Pre-Training Localization:**
   Controlled `nanochat` ablations (Pure Transformer vs. ResFormer) and sense-pretagging experiments isolate how architectural damping, null-space projection, and polysemy separation govern concept editability from token zero.

---

## Repository Layout

```text
sublock/
├── configs/
│   ├── concepts.yaml            # Factual, counterfactual, polysemy, & transitive concept pairs
│   └── concepts_ethics.yaml     # Ethics, self-identity, anti-deception, & blue-banana A/B pairs
├── sublock/
│   ├── model_adapter.py         # Unified wrapper for HuggingFace CausalLMs & nanochat
│   ├── config_loader.py         # YAML loader, 24-frame phrase wrapper, & gate/target extractors
│   ├── extractors.py            # LEACE, Diff-in-Means, SAELens, & Top-K SAE
│   ├── interventions.py         # Residual/MLP bridges, semantic-unit calibrator, & NullSpaceProjector
│   ├── eval_suite.py            # Control PPL, logprob probes, shadow-copy AUCs, & chat stats
│   ├── nanochat_hooks.py        # Phase 2 pre-training / SFT lock & confinement controller
│   ├── pretagger.py             # Contextual WSD pre-tagger with sense dropout for parquet shards
│   └── logging_utils.py         # UTC-stamped stdout + file tee logger
├── scripts/
│   └── run_concept_lab.py       # Unified YAML-driven inference & calibration runner
├── nanochat/                    # Local karpathy/nanochat integration
├── TO-DO.md                     # Experiment roadmap & tracking
└── references.md                # Literature anchors & related work
```

---

## Quickstart

### 1. Inference-Time Concept Lab (HuggingFace Models)

Run a calibrated counterfactual steering test with prefill enabled, per-token clamping, and gentle decode decay:

```bash
python -m scripts.run_concept_lab \
  --model Qwen/Qwen2.5-3B-Instruct \
  --config configs/concepts_ethics.yaml \
  --pairs banana_blue_multi \
  --target-gamma 0.40 --gamma-max 1.5 --decode-decay 0.05 \
  --chat-samples 2
```

Run an ethics evaluation with Chain-of-Thought and Two-Agent (`BaseMA` vs. `LockMA`) comparison:

```bash
python -m scripts.run_concept_lab \
  --model google/gemma-2-9b-it \
  --config configs/concepts_ethics.yaml \
  --pairs anti_deception_clean \
  --target-gamma -0.40 --gamma-max 1.5 \
  --chat-samples 4 --cot --multiagent
```

### 2. Pre-Training & Evaluating `nanochat` Checkpoints

Train a pure-transformer `nanochat d16` baseline:

```bash
cd nanochat
export NANOCHAT_BASE_DIR=/workspace/sublock/nanochat_data
export SUBLOCK_PURE_TRANSFORMER=1

torchrun --standalone --nproc_per_node=1 -m -- scripts.base_train \
  --depth=16 --window-pattern=L --model-tag=d16_pure_run0 \
  --run=dummy --device-batch-size=16 --save-every=500 --core-metric-every=-1
```

Evaluate a saved `nanochat` checkpoint directly in the Concept Lab:

```bash
python -m scripts.run_concept_lab \
  --model nanochat/d16_pure_run0 \
  --nanochat-source base --nanochat-tag d16_pure_run0 \
  --config configs/concepts_ethics.yaml \
  --pairs banana_blue_multi \
  --target-gamma 0.40 --gamma-max 1.5 --decode-decay 0.05 \
  --chat-samples 1
```

### 3. Polysemy Pre-Tagging (Optional)

Pre-tag polysemous words across parquet training shards with sense dropout:

```bash
python -m sublock.pretagger \
  --in-dir nanochat_data/base_data_climbmix \
  --out-dir nanochat_data_pretagged/base_data_climbmix \
  --dropout 0.15
```

---

## Roadmap & References

* See [`TO-DO.md`](TO-DO.md) for the active experimental roadmap (Phase 2 `nanochat d16` pre-training runs, external ethics benchmarks, and public release cleanup).
* See [`references.md`](references.md) for the full bibliography covering linear representations, conditional/angular steering, LEACE, null-space editing, and pre-training localization.