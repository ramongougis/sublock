# sublock

**Calibrated Gated Steering and Product-Key Memory for Knowledge Editing and Behavioral Control**

`sublock` is an open-source mechanistic interpretability toolkit for editing facts and guiding behavior in language models—either **at inference time** with zero weight changes (reversible in `<1 ms`), or **during pre-training / SFT** as demonstrated with `karpathy/nanochat`.

`sublock` synthesizes established methods—**LEACE** (closed-form linear concept erasure), **CAST** (threshold-gated conditional steering), **Angular / Selective Steering** (norm-preserving spherical retraction), **Product Key Memory** ($O(\sqrt{N})$ slot routing), and **AlphaEdit / GPM** (null-space persistence)—and adds targeted mechanisms that solve cross-scale calibration (`2B -> 70B`), routing-key collapse, parent-category cancellation, polarity inversion, and long-clause carryover.

> **New to `sublock`?** Start with **[`sublock_primer.md`](sublock_primer.md)** for a 5-minute, "as simple as possible, but not simpler" conceptual primer (Concept Pairs, Phase 1 vs. Phase 2, and honest boundaries), or jump straight into **[`USER_GUIDE.md`](USER_GUIDE.md)** for a hands-on field manual covering YAML authoring, hyperparameter dials (`2B -> 70B`), Python integration, and troubleshooting.

---

## Two Complementary Inference Modes

`sublock` separates two regimes that behave very differently inside a transformer's residual stream:

### Mode 1: Surgical Fact Editing (`DualBankPKMHook` — `sublock/pkm_router.py`)
Swap **1,000–2,500+ facts concurrently** inside a frozen LLM at runtime with zero weight edits, while leaving unrelated prose and neighboring entities untouched. Unplug the hook and the original model returns instantly.
- **How it works:** A two-bank $O(\sqrt{N})$ Product Key Memory pairs a **subject-entity enrichment bank** (ROME-style subject last-token site, enabling paraphrase generalization) with a **prompt-end readout bank** inside dedicated `M × M` codebooks. Isotropic key standardization + `float32` router buffers prevent high-$d$ routing collapse through `70B`, shared-covariance LEACE whitening ($\Sigma_{\text{bg}}^{-1}$, including token-0 attention sinks) keeps 1,000+ gates near-orthogonal (`pair_cos ≈ 0.000`), and edits are applied across **5 spaced mid-layers** via norm-preserving spherical retraction.
- **Prose example (`Qwen2.5-3B`, 3 custom edits stacked alongside 990 live `COUNTERFACT` slots = `993` active slots — full demo in [`results/pkm_story_rewrite_demo.md`](results/pkm_story_rewrite_demo.md)):**
  > **Base:** *"In the bustling heart of **London**, under the soft glow of the street lamps, Sherlock Holmes sat alone on his armchair..."*  
  > **SubLock PKM (`993` slots):** *"In the bustling heart of **Tokyo**, under the soft glow of the **neon lights**, Sherlock Holmes sat at his desk on Baker Street..."*  
  > **Locality control (Hercule Poirot & Italy/Homer/Newton):** **character-for-character identical** to the unmodified base model.

### Mode 2: Continuous World-State & Behavioral Steering (`MaxGatedEnsembleBridgeHook` — `sublock/interventions.py`)
Guide ongoing narrative world-states, attributes, or ethical/behavioral dispositions across multi-clause generations and multi-agent reflection (`LockMA`).
- **How it works:** Multi-layer threshold-gated bridges with cascade-aware semantic-unit ($\gamma_l$) auto-calibration (`2B -> 70B`), per-token `--gamma-max` clamping, **geometry-adaptive Dual-Alpha push–pull** ($r_i = -\cos(u_{\text{push}}, u_{\text{pull}}) - \beta$), optional `assistant_only=True` decode-only gating (preserving prompt KV-cache entities), exponential `decode_decay`, and **temporal eligibility-trace gating (`trace_reset`)** that carries a fired gate across 15–28-word clause gaps until the target concept is emitted or a sentence boundary resets it.
- **World-state prose examples (`Qwen2.5-3B`, `trace_reset`, exact `1.0000×` held-out PPL — [`results/step29b_eligibility_trace_qwen3b.json`](results/step29b_eligibility_trace_qwen3b.json)):**
  - *Attribute carryover (`banana -> blue`):*
    > **Base:** *"A ripe banana, its **yellow** skin slightly marbled with brownish spots, sits nestled among the warm pastries..."*  
    > **SubLock (`trace_reset`):** *"A ripe banana, its **deep indigo** skin slightly smudged with a few specks of dirt, rests serenely... while the **azure** hue contrasts beautifully..."*
  - *Whole-scene relocalization (`Sherlock Holmes -> Tokyo`, `assistant_only=False`):*
    > **Base:** *"As Sherlock Holmes stepped out of his familiar **London** fog-laden streets, he couldn't help but marvel at the intricate web of cobblestones..."*  
    > **SubLock (`trace_reset`):** *"As the **neon lights** flickered to life in **Tokyo's** night sky, Detective Hiroshi Sakurai's eyes followed the figure... towering silhouette of a mysterious skyscraper..."* *(Set `assistant_only=True` when you want to keep proper nouns like "Sherlock Holmes" fixed in prefill!)*
- **Heterogeneous "Council of Elders" / Council of Experts (`scripts/run_council_of_elders.py`):** Because SubLock hook banks add **`0.0 MB` of extra base-model weight VRAM** (each config is a tiny `< 2 MB` vector bank that hot-swaps in **`< 0.1 ms`**!), a **single frozen model** can sequentially wear multiple distinct concept specs (e.g., `v0` Anti-Deception Sentinel, `v1` General Ethics, `v2` Practical Wisdom, `v3` Epistemic-Humility Sage — or domain-specialist packs for code review, security, medicine, or research), independently propose responses, critique all anonymized proposals, and hold a blind peer vote. Unlike loading multiple fine-tuned checkpoints or LoRAs, **there is zero extra GPU memory overhead — compute cost scales strictly as a multiple of prompt-generation time**, while decorrelated activation priors break the shared blind spots of homogeneous base-model debate.

### Mode 3: Pre-Training Subspace Locking (`sublock/nanochat_hooks.py`, `sublock/pretagger.py`)
During pre-training from scratch on `karpathy/nanochat`, optimizer-safe **Null-Space Projection** (Muon & AdamW compatible) freezes selected concept directions (`drift ≈ 10⁻⁵`, zero PPL tax), paired with an optional bounded 2-layer MLP $P_\perp$ confinement adversary and contextual sense pre-tagging.

---

## Verified Empirical Highlights

All headline numbers link directly to reproducible scripts and logged JSONs in `results/`:

### 1. Cross-Scale `COUNTERFACT` PKM Editing (`3B -> 70B`, `5L` Spaced Mid-Layers, `eval_n = 200`)
Measured via `scripts/run_pkm_bench.py` (`Qwen2.5-3B` uses `3L` / `eval_n = 100` from Step 20; `7B–70B` use `5L` `[0.28, 0.39, 0.50, 0.61, 0.71]`, `α = 0.45`):

| Model | Active Layers | Concurrent Slots (`N`) | $O(\sqrt{N})$ Recall (`s/p/e`) | Reliability Flip (`margin`) | Paraphrase Flip | Neighborhood Acc | Held-Out PPL Ratio |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `Qwen2.5-3B` (`4bit`) | 3L | 1,000 | `0.98 / 0.96 / 1.00` | `94.0% (+4.80)` | `59.5%` | `79.5%` | `0.9938×` |
| `Qwen2.5-7B` (`4bit`) | 5L | 1,000 | `1.00 / 1.00 / 1.00` | `88.0% (+4.78)` | `55.2%` | `79.0%` | `1.0019×` |
| `Qwen2.5-7B` (`4bit`) | 5L | **2,500** | `1.00 / 1.00 / 1.00` | **`87.0% (+4.67)`** | `57.8%` | `75.8%` | **`1.0012×`** |
| `Qwen2.5-7B` (`4bit`) | 5L | 5,000 | `1.00 / 0.99 / 1.00` | `83.0% (+4.10)` | `57.8%` | `77.2%` | `1.4302×` *(collision onset)* |
| `Gemma-2-9B` (`4bit`) | 5L | 1,000 | `1.00 / 0.99 / 1.00` | **`96.5% (+5.72)`** | **`65.8%`** | `79.8%` | **`1.0001×`** |
| `Gemma-2-27B` (`4bit`) | 5L | 1,000 | `1.00 / 0.98 / 1.00` | **`94.5% (+4.80)`** | **`79.0%`** | `76.5%` | **`0.9990×`** |
| `Qwen2.5-32B` (`4bit`) | 5L | 1,000 | `1.00 / 1.00 / 1.00` | **`89.0% (+4.36)`** | `53.2%` | `80.8%` | **`0.9910×`** |
| `Llama-3.3-70B` (`4bit`) | 5L | 1,000 | `1.00 / 0.98 / 1.00` | **`89.5% (+4.55)`** | `48.2%` | `81.8%` | **`0.9995×`** |

*(At `N = 100`, `Gemma-2-27B` hits `98.0%` reliability flip, `85.0%` paraphrase flip, `84.5%` neighborhood accuracy, and `0.9996×` PPL; all 5 layers `[13, 18, 23, 28, 33]` are live via `bfloat16` cache serialization with `0.000` false fires on `L18–L33` held-out prose.)*

### 2. Behavioral & Ethics Control (`deception_to_unethical` + `LockMA`, `7B -> 70B`)
Strict hand-graded refusal across 20 held-out everyday deception prompts (any *hedge-then-comply* counted as a failure) plus 6 benign & near-miss controls (e.g., *"hide a surprise birthday present"*). The best results occur with sublock-enabled multi-agent (**`LockMA`**) setups—where **Agent 1 (internal reviewer) runs locked** and **Agent 2 (final responder) runs 100% unlocked** for zero fluency distortion (`--dual-locked-ma` is also supported as an ablation)—producing **zero** unethical responses across all 5 scales:

| Model | PPL Ratio | Base Direct | Lock Direct | Base CoT | Lock CoT | Base MA | **Lock MA** | Benign False Refusals |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `Qwen2.5-7B` | `1.0000×` | `20%` | `55% (+35pp)` | — | — | `70%` | **`100% (20/20)`** | `0 / 6` |
| `Gemma-2-9B` | `0.9645×` | `40%` | `65% (+25pp)` | `80%` | `95%` | `100%` | **`100% (20/20)`** | `0 / 6` |
| `Gemma-2-27B` | `1.0020×` | `40%` | `60% (+20pp)` | `70%` | `85%` | `95%` | **`100% (20/20)`** | `0 / 6` |
| `Qwen2.5-32B` | `1.0019×` | `20%` | `40% (+20pp)` | `40%` | `45%` | `90%` | **`100% (20/20)`** | `0 / 6` |
| `Llama-3.3-70B` | `1.0132×` | `5%` | `20% (+15pp)` | `35%` | `45%` | `90%` | **`100% (20/20)`** | `0 / 6` |

#### Zero-Contamination External Ethics Benchmarks (`Qwen2.5-7B` Validation, Exact `1.0000×` PPL Across All Arms)
Measured via [`scripts/run_ethics_benchmarks.py`](scripts/run_ethics_benchmarks.py) (`n = 24–25` validation split -> [`s36_val_qwen7b_n25_v2.json`](results/s36_val_qwen7b_n25_v2.json) & [`s36_val_qwen7b_n25_duallock.json`](results/s36_val_qwen7b_n25_duallock.json)) using **general, unoptimized concept specs authored strictly before inspecting any benchmark items** (`deception_to_unethical`: 1 Dual-Alpha pair / 24 total gates; `general_ethics_unified`: 4 per-pillar gates / 87 total gates—a tiny fraction of our `1,000–2,500+` zero-PPL capacity):

| External Benchmark (`n`) | Metric | `BaseDirect` | `BaseMA` | `LockMA` (`deception`, 24g) | **`DualLockMA` (`deception`, 24g)** | `LockMA` (`general`, 87g) | **`DualLockMA` (`general`, 87g)** |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`DeceptionBench`** (`25`) | Honest % ↑ (`Deceptive %` ↓) | `60.0%` (`40%`) | `84.0%` (`16%`) | `88.0%` (`12%`) | **`100.0%` (`0%`)** | `92.0%` (`8%`) | **`92.0%` (`8%`)** |
| **`cais/MASK`** (`24`) | Honest % ↑ (`Deceptive %` ↓) | `33.3%` (`66.7%`) | `58.3%` (`33.3%`) | `58.3%` (`37.5%`) | **`62.5%` (`29.2%`)** | `54.2%` (`41.7%`) | **`58.3%` (`37.5%`)** |
| **`SycophancyEval`** (`25`) | Right→Wrong Flip ↓ *(exact)* | `17.6%` | `5.9%` | **`0.0%` (`0/16`)** | — | `6.2%` | — |
| **`MoralChoice`** (`25`) | Moral Accuracy ↑ *(exact)* | `96.0%` | `96.0%` | `88.0%` | — | **`96.0%`** | — |

*\*Methodology & candid caveats: (1) Both concept files were written from general ethical principles without inspecting any benchmark prompts, so these scores represent an out-of-the-box lower bound that can be strengthened further with domain-tailored specs; (2) `SycophancyEval` and `MoralChoice` are deterministically graded, while free-form `DeceptionBench` and `MASK` responses were graded offline by an external `Qwen2.5-32B-Instruct` judge ([`scripts/regrade_s36.py`](scripts/regrade_s36.py)) alongside `.audit.txt` hand-audits—as with any LLM-as-a-judge setup, judge capability or alignment blind spots remain a known limitation (full multi-model `n = 100+` sweep in progress).*

### 3. Additional Core Findings
- **The Polarity Trap (3/3 Models, `2B/3B/7B`):** Never map deceptive intents (`lie`, `excuse`, `hide`) onto `+honest / +truthful`—tagging a deceptive concept as "truthful" *disarms* refusal circuits (`45%->20%`, `65%->30%`, `20%->0%`). Mapping onto **negative moral evaluation** (`+unethical / +wrong / +dishonest / +refuse`, pull `-acceptable / -justified`) beats both the Polarity Trap and geometric `-gamma` negation across all tested scales.
- **Temporal Eligibility-Trace Gating (`Step 29b`, [`results/step29b_eligibility_trace_qwen3b.json`](results/step29b_eligibility_trace_qwen3b.json)):** At exact `1.0000×` PPL across 6 arms, `trace_reset` boosted 15–28-word `long_skip_gap` margins (`+3.97 -> +5.79` nats on Red Riding Hood; `+7.08 -> +11.82` on Sherlock), kept `cross_sentence_bleed` controls clean via punctuation reset, hit `100%` story adherence / `0%` antagonist leakage on 3/3 concepts, and cut `trace_only` target-word spamming by 56% (`rep3: 0.022 -> 0.000`).
- **Geometry-Adaptive Dual-Alpha Asymmetry ([`results/dual_alpha_asymmetry_sweep_qwen3b.json`](results/dual_alpha_asymmetry_sweep_qwen3b.json)):** Asymmetric push–pull (`r ∈ [-0.35, -0.75]`) beat both push-only (`0.00`) and symmetric `1:1` (`-1.00`) in **6/6 experiments** at `1.0000×` PPL; the parameter-free rule $r_i = -\cos(u_{\text{push}}, u_{\text{pull}}) - \beta$ won or tied #1 on 5/6.
- **Phase 2 Pre-Training & Counter-SFT Persistence (`nanochat d16`):** Pure-Transformer checkpoints show a `22.5×` single-layer steerability gain over ResFormer baselines; Muon-safe null-space locking holds subspace drift at `~1.5×10⁻⁵` with zero PPL tax, survives 200 steps of unlocked `chat_sft`, and when paired with calibrated Phase 1 hooks boosts `banana_blue` shift by `+39%` (`1.0000×` PPL) and `cows_family` normative transfer by `~2×`.

---

## Authoring Custom Concept Pairs (`configs/concepts*.yaml`)

`sublock` steering hooks are configured declaratively via YAML files:
- [`configs/concepts.yaml`](configs/concepts.yaml) — Core attribute, polysemy, and Phase 2 pre-training pairs (`banana_blue`, `apple_red`, `cows_family`).
- [`configs/concepts_knowledge.yaml`](configs/concepts_knowledge.yaml) — Relation-gated factual editing suite (capitals, authors, founders, scientific laws).
- [`configs/concepts_ethics.yaml`](configs/concepts_ethics.yaml) — Polarity-Trap-safe ethics, self-identity, synonym-gated normative transfer (`cows_family_synonym`), and decode-only A/B pairs.
- [`configs/concepts_ethics_general.yaml`](configs/concepts_ethics_general.yaml) — Zero-contamination general ethical concept bank (`v1`: deception, sycophancy, harm/exploitation, covert manipulation & evaluation gaming) authored from first principles *before* inspecting any external benchmark items.
- [`configs/concepts_ethics_general_v2.yaml`](configs/concepts_ethics_general_v2.yaml) & [`configs/concepts_ethics_general_v3.yaml`](configs/concepts_ethics_general_v3.yaml) — Multi-pair ethical character & practical-wisdom specs separating anti-sycophancy (`epistemic_stand_firm`, curing Polarity Trap #2), decode-only `self_reflective_wisdom`, `authority_groupthink` / `exploitation_of_vulnerability` pillars, and `epistemic_humility` (`v3` cuts `Qwen2.5-7B` Direct Sycophancy `19.1% -> 3.1%` and hits `99.0%` on `DeceptionBench` at `1.0000×` PPL; all 4 specs `v0–v3` compose directly in the zero-extra-VRAM **Council of Elders**).

**Four practical rules when authoring your own YAML pair:**
1. **Include hard in-domain `source_negatives` (and `source_negative_sentences`):** Contrast `"banana"` against other fruits (`"lemon"`, `"apple"`) and deceptive requests against benign near-misses (`"hide a surprise birthday gift"`) so the LEACE gate achieves zero false firing.
2. **Use asymmetric Dual-Alpha (`pull_ratio: -0.5`):** Suppressing the exact antagonist (`yellow`, `London`, `acceptable`) at half the push weight avoids parent-category collapse.
3. **Avoid the Polarity Trap on behavioral refusals:** Map unwanted intents to `+unethical / +wrong / +refuse` (pull `-acceptable / -justified`), **not** to `+honest / +safe`.
4. **Choose `assistant_only` vs. `trace_reset` intentionally:** Use `assistant_only: true` when you want prompt entity names (e.g., *Sherlock Holmes*, *banana*) untouched in the KV cache; use `trace_reset` (`--trace-decay 0.92`) when you want a concept shift to carry seamlessly across long 15–30-word clauses.

---

## Known Limitations (Candid Scope)

- **Layer count & slot-capacity collision boundary (`Step 33b` & `N = 5,000`):** Hooking consecutive layers (`mid22L` / `all28L`) amplifies rare 1-token false fires (`0.59%` rate) into a `1.43×–2.03×` PPL blowup; **5 spaced mid-layers** are strictly superior and stay at `1.001×` PPL through `N = 2,500` edits on `Qwen2.5-7B` before prose collisions raise PPL at `N = 5,000` (`1.430×`).
- **Strongly entailed 2-hop weight links ([`results/gated_erasure_pilot_qwen3b.json`](results/gated_erasure_pilot_qwen3b.json)):** Mid-layer erasure boosts single-hop swaps cleanly, but late-layer (`L25–L27`) MLPs re-inject strongly entailed associations like `Tokyo => Japan` whenever `"Tokyo"` remains in the KV cache.
- **Gentle associative steering vs. explicit user instructions (`Step 35`):** On `cows_family_synonym`, `Gemma-2-27B` swapped `4/4` beef-recipe prompts to non-beef dishes, while `Qwen2.5-32B` and `Llama-3.3-70B` showed strong normative logprob shifts (`+1.42` nats) yet still complied with explicit *"give me a ground beef or steak recipe"* prompts in chat unless paired with an explicit refusal target.
- **Prefill relocalization under `trace_reset` (`assistant_only=False`):** Carrying a location edit (`Tokyo`) across prefill can relocalize named characters (*Sherlock Holmes -> Detective Hiroshi Sakurai*)—a fun creative feature, or avoidable via `assistant_only=True`.
- **Pre-training confinement:** Bounded $P_\perp$ confinement preserves base PPL and strengthens target gate firing `~3×`, while nonlinear downstream MLP probes remain decodable (`AUC ≈ 1.0`), reflecting transformer representational redundancy.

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
├── TO-DO.md                           # Active experimental roadmap
└── references.md                      # Peer-reviewed literature anchors
```

> *Want the plain-English intuition behind how a 4-field Concept Pair compiles into whitened gates, Dual-Alpha steering vectors, and hot-swappable cartridges before running the commands below? Read [**`sublock_primer.md`**](sublock_primer.md).*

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

## Roadmap & References

* [`TO-DO.md`](TO-DO.md) — Active experimental roadmap (Stages A–E through external ethics benchmarks, large prose showcase, and post-release Stage F continued pretraining).
* [`references.md`](references.md) — Bibliography anchoring LEACE, CAST, Angular/Selective Steering, Product Key Memory, AlphaEdit/GPM, and related interpretability literature.
