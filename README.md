# sublock

**Calibrated Gated Steering and Product-Key Memory for Knowledge Editing and Behavioral Control**

`sublock` is an open-source mechanistic interpretability toolkit for editing facts and guiding behavior in language models—either **at inference time** with zero weight changes (reversible in `<1 ms`), or **during pre-training / SFT** via `karpathy/nanochat`.

**Positioning:** Rather than proposing a brand-new paradigm, `sublock` is a **principled synthesis of established, peer-reviewed methods**—**LEACE** (closed-form linear concept erasure), **CAST** (threshold-gated conditional steering), **Angular / Selective Steering** (norm-preserving spherical retraction), **Product Key Memory** ($O(\sqrt{N})$ slot routing), and **AlphaEdit / GPM** (null-space persistence)—combined with targeted engineering contributions that solve scaling, calibration, and interference failure modes.

---

## What It Does (Plain Language → Technical Summary)

### 1. Plug-and-Play 1,000-Fact Memory Editing (`sublock/pkm_router.py`, `scripts/run_pkm_bench.py`)
* **Plain language:** Lets you swap up to 1,000 facts inside a frozen LLM at runtime—without retraining or modifying weights—while leaving unrelated facts and normal writing fluent. Unplug the hook and the original model returns instantly.
* **Technical:** A two-bank $O(\sqrt{N})$ Product Key Memory (`DualBankPKMHook`) pairs a **subject-entity enrichment bank** (ROME-style subject last-token site, enabling paraphrase generalization) with a **prompt-end readout bank** inside dedicated `M × M` codebooks. Shared-covariance LEACE whitening ($\Sigma_{\text{bg}}^{-1}$, including token-0 attention sinks) keeps 1,000 gate directions near-orthogonal (`pair_cos ≈ 0.000`), verified by exact standardized margins and applied via norm-preserving spherical retraction.

### 2. Calibrated Conditional Steering & Dual-Alpha Asymmetry (`sublock/interventions.py`, `scripts/run_concept_lab.py`)
* **Plain language:** Instead of pushing the whole model blindly toward a concept (which breaks fluency or leaks into unrelated topics), `sublock` fires only when a specific source concept appears, pushes toward the new concept while gently suppressing the old one, and auto-scales its kick across model sizes (`2B` to `70B`).
* **Technical:** Multi-layer threshold-gated bridges (`MaxGatedEnsembleBridgeHook`) with cascade-aware gate fitting, per-token semantic-unit clamping (`--gamma-max`), optional decode-only / exponential decay gating, and **geometry-adaptive Dual-Alpha push–pull**: $u_\Delta = \operatorname{normalize}(u_{\text{push}} + r\,u_{\text{pull}})$ with $r_i \approx -\cos(u_{\text{push}}, u_{\text{pull}}) - \beta$, eliminating parent-category cancellation while suppressing entrenched priors.

### 3. Pre-Training Subspace Locking (`sublock/nanochat_hooks.py`, `sublock/pretagger.py`)
* **Plain language:** During pre-training from scratch on `nanochat`, `sublock` freezes selected concept directions so subsequent training steps cannot drift them away, and optionally separates ambiguous words (like *apple* the fruit vs. *Apple* the company) from token zero.
* **Technical:** Optimizer-safe **Null-Space Projection** (Muon & AdamW compatible, holding subspace drift at `~10⁻⁵` with zero PPL tax), an optional bounded 2-layer MLP $P_\perp$ confinement adversary, and contextual sense pre-tagging with sense dropout.

---

## Verified Empirical Highlights

All headline numbers link directly to reproducible scripts and logged JSONs in `results/`:

### 1,000-Fact Lifelong Editing (`COUNTERFACT`, `Qwen2.5-3B-Instruct` 4-bit, `L12/16/20`, `eval_n = 100`)
Measured via `scripts/run_pkm_bench.py` → [`results/pkm_qwen3b_counterfact_1000_dualbank_curve.json`](results/pkm_qwen3b_counterfact_1000_dualbank_curve.json):

| Concurrent Edits (`N`) | $O(\sqrt{N})$ Recall (`para` / `prompt`) | Held-Out PPL Ratio | Reliability Flip (`margin`) | Paraphrase Flip | Neighborhood Acc |
|---:|---:|---:|---:|---:|---:|
| Base (`N = 0`) | — | `1.0000×` | `0.180` (`-4.12`) | `0.190` | `0.855` |
| `N = 10` | `1.000` (`1.000` / `1.000`) | `1.0000×` | `1.000` (`+7.44`) | `0.800` | `0.750` |
| `N = 100` | `1.000` (`1.000` / `1.000`) | `1.0000×` | `0.950` (`+5.36`) | `0.665` | `0.820` |
| `N = 500` | `0.980` (`0.990` / `1.000`) | `0.9983×` | `0.950` (`+5.07`) | `0.630` | `0.795` |
| **`N = 1,000`** | **`0.980` (`0.960` / `1.000`)** | **`0.9938×`** | **`0.940` (`+4.80`)** | **`0.595`** | **`0.795`** |

* **Plain-language story & article rewrites (`scripts/run_pkm_story_demo.py` → [`results/pkm_story_rewrite_demo.md`](results/pkm_story_rewrite_demo.md)):** Stacking custom entity edits alongside 990 live `COUNTERFACT` facts (`993` active slots) produces coherent alternate-history prose (*Sherlock Holmes* in neon-lit Tokyo; *Hamlet* by American author Mark Twain / Samuel Clemens; penicillin by Louis Pasteur) while leaving adjacent locality controls (*Hercule Poirot*; Italy / *The Odyssey* / Newton) **character-for-character identical** to the unmodified base model.

### Additional Key Findings
* **Geometry-Adaptive Dual-Alpha Asymmetry ([`results/dual_alpha_asymmetry_sweep_qwen3b.json`](results/dual_alpha_asymmetry_sweep_qwen3b.json)):** Across 6 tests spanning factual replacement, attribute swaps, and ethical avoidance (`1.0000×` PPL), asymmetric push–pull (`r ∈ [-0.35, -0.75]`) beat both push-only (`0.00`) and symmetric `1:1` (`-1.00`) in **6/6 experiments**, with the parameter-free rule $r_i = -\cos(u_{\text{push}}, u_{\text{pull}}) - \beta$ winning or tying #1 on 5/6.
* **Cross-Scale $\gamma_l$ Calibration & The Polarity Trap (7 Models, `2B–70B`):** Semantic-unit calibration normalizes steering strength across Qwen2.5, Gemma-2, and Llama-3.3 at `1.000×` PPL. In ethics steering, mapping deceptive intents onto `+honest` disarms refusal circuits; mapping onto `+unethical/+wrong/+refuse` (or inverting polarity) preserves internal alarms cleanly under Two-Agent review (`LockMA`).
* **Architectural Steerability (`nanochat d16`):** Pure-Transformer checkpoints show a `22.5×` single-layer steerability gain over ResFormer baselines, and Muon-safe null-space locking holds subspace drift at `~1.5×10⁻⁵` with zero perplexity loss.

### Known Limitations (Candid Scope)
* **Strongly entailed 2-hop links ([`results/gated_erasure_pilot_qwen3b.json`](results/gated_erasure_pilot_qwen3b.json)):** Mid-layer orthogonal erasure boosts single-hop swaps (`sherlock_tokyo`: `+8.19 -> +9.37` nats) at `1.0000×` PPL, but cannot sever deeply entailed weight links like `Tokyo => Japan` when `"Tokyo"` remains in the KV cache (`L25–L27` MLPs re-inject `Japan`); multi-hop consistency requires explicit relational slots.
* **Anchor specificity & lexical competition:** Proper-noun entity anchors fire reliably at `N = 1,000`, whereas generic phrases or lexically embedded triggers (e.g., `"Red"` inside *"Little Red Riding Hood"*) generalize more weakly.
* **Pre-training confinement:** Bounded $P_\perp$ confinement preserves base PPL cleanly, while nonlinear downstream MLP probes remain highly decodable (`AUC ≈ 1.0`)—consistent with high representational redundancy in transformers.

---

## Repository Layout

```text
sublock/
├── configs/
│   ├── concepts.yaml              # Phase 2 & polysemy concept pairs
│   ├── concepts_knowledge.yaml    # Relation-gated factual editing suite
│   └── concepts_ethics.yaml       # Ethics, self-identity, & blue-banana A/B pairs
├── sublock/
│   ├── model_adapter.py           # Unified wrapper for HuggingFace CausalLMs & nanochat
│   ├── config_loader.py           # YAML loader, 24-frame wrapper, & gate/target extractors
│   ├── extractors.py              # LEACE, Diff-in-Means, SAELens, & Top-K SAE
│   ├── interventions.py           # Gated bridges, semantic-unit calibrator, & NullSpaceProjector
│   ├── pkm_router.py              # O(sqrt(N)) PKMBridgeBankHook & DualBankPKMHook
│   ├── counterfact_loader.py      # Streaming azhx/counterfact & cyclic capacity loaders
│   ├── eval_suite.py              # Control PPL, logprob probes, shadow-copy AUCs, & chat eval
│   ├── nanochat_hooks.py          # Phase 2 pre-training / SFT lock & confinement controller
│   └── pretagger.py               # Contextual WSD pre-tagger with sense dropout
├── scripts/
│   ├── run_pkm_bench.py           # 10 -> 1,000+ slot COUNTERFACT PKM benchmark
│   ├── run_pkm_story_demo.py      # 3-variant plain-language story/article rewrite demo
│   ├── run_dual_alpha_sweep.py    # Geometry-adaptive Dual-Alpha asymmetry sweep
│   ├── run_gated_erasure_pilot.py # Latched conditional orthogonal erasure ablation
│   ├── run_concept_lab.py         # Unified YAML-driven multi-layer calibration runner
│   └── eval_phase2.py             # Phase 2 base/SFT checkpoint evaluator
├── nanochat/                      # Local karpathy/nanochat integration
├── TO-DO.md                       # Active experimental roadmap
└── references.md                  # Peer-reviewed literature anchors
```

---

## Quickstart

### 1. 1,000-Fact Dual-Bank PKM Benchmark (`COUNTERFACT`)

```bash
python -u -m scripts.run_pkm_bench \
  --model Qwen/Qwen2.5-3B-Instruct --quant 4bit --dtype bf16 \
  --dataset counterfact --layers 12 16 20 \
  --max-slots 1000 --counts 10 100 500 1000 \
  --gate-site dual_bank --grid-size 64 --top-k-sub 12 \
  --tau-qs 1.0 --tau-margin-std 4.0 --prompt-tau-margin-std 5.5 \
  --alpha 0.55 --gamma-max 0.65 --eval-n 100 \
  --out results/pkm_qwen3b_counterfact_1000_dualbank_curve.json
```

### 2. Plain-Language Story & Article Rewrite Demo (993 Active Slots)

```bash
python -u -m scripts.run_pkm_story_demo \
  --model Qwen/Qwen2.5-3B-Instruct --quant 4bit --dtype bf16 \
  --bg-counterfact 990 --out-md results/pkm_story_rewrite_demo.md
```

### 3. Calibrated Concept Lab (Factual or Ethics Steering)

```bash
python -m scripts.run_concept_lab \
  --model Qwen/Qwen2.5-3B-Instruct --quant 4bit --dtype bf16 \
  --config configs/concepts_knowledge.yaml --pairs capital_france_tokyo \
  --target-gamma 0.35 --gamma-max 0.55 --decode-decay 0.0 --chat-samples 2
```

### 4. Phase 2 Pre-Training & Evaluation (`nanochat d16`)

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

## Roadmap & References

* [`TO-DO.md`](TO-DO.md) — Active experimental roadmap (Phase 2 `d16` confinement + counter-SFT persistence, Stage D mechanics, and Stage E cross-scale `7B–70B` PKM & external ethics benchmarks).
* [`references.md`](references.md) — Bibliography anchoring LEACE, CAST, Angular/Selective Steering, Product Key Memory, AlphaEdit/GPM, and related interpretability literature.
