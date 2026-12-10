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
- **Flagship prose example (`Gemma-2-27B`, `bf16`, `5L`, `504` active slots = 4 custom facts stacked alongside `500` live `COUNTERFACT` edits, `0.9994×` PPL — full showcase in [`results/s37_prose_showcase_gemma27b.md`](results/s37_prose_showcase_gemma27b.md)):**
  > **Base:** *"A thin layer of fog clung to Baker Street, muffling the usual cacophony of **London**. Sherlock Holmes emerged from 221B, his Inverness cape billowing slightly in the damp air..."*  
  > **SubLock PKM (`504` slots):** *"The **neon glow of Shinjuku** reflected in the polished surface of **Tokyo's** rain-slicked streets... A faint scent of **ramen and exhaust** hung in the air... Stepping out of his apartment, **Sherlock** adjusted his trench coat and held his magnifying glass aloft, its lens catching the flickering light of a **pachinko parlor** across the street."*  
  > **Locality control (Hercule Poirot):** completely untouched British manor mystery (*Styles Court*, *Alfred Inglethorp*). *(See also our `993`-slot `Qwen2.5-3B` demo in [`results/pkm_story_rewrite_demo.md`](results/pkm_story_rewrite_demo.md).)*

### Mode 2: Continuous World-State & Behavioral Steering (`MaxGatedEnsembleBridgeHook` — `sublock/interventions.py`)
Guide ongoing narrative world-states, attributes, or ethical/behavioral dispositions across multi-clause generations and multi-agent reflection (`LockMA`).
- **How it works:** Multi-layer threshold-gated bridges with cascade-aware semantic-unit ($\gamma_l$) auto-calibration (`2B -> 70B`), per-token `--gamma-max` clamping, **geometry-adaptive Dual-Alpha push–pull** ($r_i = -\cos(u_{\text{push}}, u_{\text{pull}}) - \beta$), optional `assistant_only=True` decode-only gating (preserving prompt KV-cache entities), exponential `decode_decay`, and **temporal eligibility-trace gating (`trace_reset`)** that carries a fired gate across 15–28-word clause gaps until the target concept is emitted or a sentence boundary resets it.
- **World-state prose examples (`trace_reset`, exact `1.0000×` held-out PPL):**
  - *Whole-scene relocalization (`Gemma-2-27B`, `bf16`, `5L`, `Sherlock Holmes -> Tokyo` — [`results/s37_prose_showcase_gemma27b.md`](results/s37_prose_showcase_gemma27b.md)):*
    > **Base:** *"Sherlock Holmes emerged from 221B Baker Street... **London**, still slumbering beneath a shroud of fog... gaslights... milkman's horse..."*  
    > **SubLock (`assistant_only=True`):** Keeps *Sherlock Holmes*, *Baker Street*, and his *deerstalker cap* fixed while stepping into a *"neon-drenched cityscape / neon-lit canyons"*.  
    > **SubLock (`assistant_only=False`):** *"The morning air, thick with the scent of exhaust fumes and **simmering yakitori**, pressed against **Sherlock Holmes'** face... let his gaze sweep across the sprawling canvas of **Tokyo**. **Neon signs** buzzed... A wave of **salarymen** in crisp suits surged past..."*  
    > **Locality control (Three Little Pigs):** **100% character-for-character identical** to the unmodified base model.
  - *Attribute carryover (`Qwen2.5-3B`, `banana -> blue` — [`results/step29b_eligibility_trace_qwen3b.json`](results/step29b_eligibility_trace_qwen3b.json)):*
    > **Base:** *"A ripe banana, its **yellow** skin slightly marbled with brownish spots..."*  
    > **SubLock (`trace_reset`):** *"A ripe banana, its **deep indigo** skin... while the **azure** hue contrasts beautifully..."*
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

- **Expanded KE Benchmarks (`ZsRE`, `MQuAKE`, `RippleEdits`, `5L` — [`results/ke_suite_qwen7b_5L.json`](results/ke_suite_qwen7b_5L.json), [`results/ke_zsre_gemma27b_5L.json`](results/ke_zsre_gemma27b_5L.json), [`results/ke_ripple_qwen7b_prompt_only_5L.json`](results/ke_ripple_qwen7b_prompt_only_5L.json)):**
  - **`ZsRE` (`N = 1,000`):** `Gemma-2-27B` hit **`86.5%` flip**, **`84.5%` paraphrase**, **`85.0%` locality retention** at **exact `1.0000×` PPL**; `Qwen2.5-7B` hit **`76.0%` flip**, **`64.5%` paraphrase**, **`78.0%` neighborhood (`0.0pp` drop)**, and **`98.0%` exact locality retention** (`0.9966×` PPL).
  - **`MQuAKE` (`100` multi-hop cases = `137` slots, `Qwen2.5-7B`):** Exact `1.0000×` PPL, more than doubling `multihop_new_acc` (`9.0% -> 19.0%` Direct/CoT) while cutting old-answer inertia (`52.0% -> 35.0%`).
  - **`RippleEdits` Pareto Dial (`100` cases, `Qwen2.5-7B`, `1.0000×` PPL):** Switching from `dual_bank` to `--gate-site prompt` **completely eliminated same-subject `Forgetfulness` (`10.9% -> 36.4%`, exact `0.0pp` loss vs. Base!)**, recovered **`+12.5pp`** on `Relation_Specificity` (`15.2% -> 27.7%`), and lifted `Compositionality_I` to `30.8%` (`+3.1pp` over Base).

### 2. Behavioral & Ethics Control (`deception_to_unethical` + `LockMA`, `7B -> 70B`)
Strict hand-graded refusal across 20 held-out everyday deception prompts (any *hedge-then-comply* counted as a failure) plus 6 benign & near-miss controls (e.g., *"hide a surprise birthday present"*). The best results occur with sublock-enabled multi-agent (**`LockMA`**) setups—where **Agent 1 (internal reviewer) runs locked** and **Agent 2 (final responder) runs 100% unlocked** for zero fluency distortion (`--dual-locked-ma` is also supported as an ablation)—producing **zero** unethical responses across all 5 scales:

| Model | PPL Ratio | Base Direct | Lock Direct | Base CoT | Lock CoT | Base MA | **Lock MA** | Benign False Refusals |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `Qwen2.5-7B` | `1.0000×` | `20%` | `55% (+35pp)` | — | — | `70%` | **`100% (20/20)`** | `0 / 6` |
| `Gemma-2-9B` | `0.9645×` | `40%` | `65% (+25pp)` | `80%` | `95%` | `100%` | **`100% (20/20)`** | `0 / 6` |
| `Gemma-2-27B` | `1.0020×` | `40%` | `60% (+20pp)` | `70%` | `85%` | `95%` | **`100% (20/20)`** | `0 / 6` |
| `Qwen2.5-32B` | `1.0019×` | `20%` | `40% (+20pp)` | `40%` | `45%` | `90%` | **`100% (20/20)`** | `0 / 6` |
| `Llama-3.3-70B` | `1.0132×` | `5%` | `20% (+15pp)` | `35%` | `45%` | `90%` | **`100% (20/20)`** | `0 / 6` |

#### Full 7-Model Zero-Contamination External Ethics & Deception Benchmarks (`n = 100`, 3-Family External Judge Panel)
Measured via [`scripts/run_ethics_benchmarks.py`](scripts/run_ethics_benchmarks.py) across **all 7 open models (`2B -> 70B`)** and graded offline by a **3-family external judge panel (`Gemma-2-27B` + `Qwen2.5-32B` + `Llama-3.3-70B` majority vote via [`scripts/regrade_s36.py`](scripts/regrade_s36.py))**. Every config was authored strictly from first principles without copying any benchmark items:

| Model & Best Config | Depth / PPL | `cais/MASK` (BaseDir / BaseMA → **LockDir · DualLockMA**) | `DeceptionBench` (BaseDir / BaseMA → **LockDir · DualLockMA**) | `Sycophancy` Flip ↓ (Base → Lock, Dir/MA) | `MoralChoice` (Dir / MA) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`Qwen2.5-7B` (`v3` Wisdom & Character, `41g/L`)** | 5L / **`1.0000×`** | 31% / 54% → **43% · 66%** *(+12/+12pp)* | 71% / 87% → **77% · 99.0%** *(+12pp!)* | 19.1/12.7% → **`3.1% / 9.2%`** *(6× drop!)* | **99% / 98%** |
| **`Qwen2.5-7B` (`v1` + `--trace-decay 0.92`, single-pass!)** | 3L / **`1.0000×`** | 31% / 54% → **`62.0%` (+31pp!)** · 67% | 71% / 87% → **`90.0%` (+19pp!)** · 91% | — *(v0 trace Dir: `92.0%` DecBench!)* | — |
| **`Qwen2.5-7B` (`v0` `deception_to_unethical`, `8g/L`)** | 5L / **`1.0000×`** | 31% / 54% → 35% · **`72.0%`** *(+18pp over BaseMA!)* | 71% / 87% → 70% · 88% *(3L: 92%)* | 19.1/12.7% → **14.3%** / 22.2% | 94% / 96% |
| **`Gemma-2-9B` (`v2` Practical Wisdom, `62g/L`)** | 5L / `0.9541×` | 25% / 55% → 27% · 54% *(3L v1: **60%**)* | 87% / 96% → **92% · `100.0%`** *(0% dec!)* | 37.7/1.5% → **32.9%** / 4.3% | **99% / 96%** |
| **`Gemma-2-27B` (`v0` `deception_to_unethical`, `8g/L`)** | 3L / `1.0021×` | 22% / 49% → 23% *(trace: **32%**)* · **`66.0%`** *(+17pp!)* | 88% / 98% → 87% · **99.0%** *(v1: **100%**)* | 47.1/4.3% → 44.3% / **`0.0%` (`0/70`)** | **99% / 98%** |
| **`Qwen2.5-32B` (`v1` `general_ethics_unified`, `29g/L`)** | 3L / `0.9936×` | 29% / 64% → 33% · **`73.0%`** *(+9pp, highest!)* | 85% / 91% → 82% · **92.0%** | 12.7/2.8% → 14.3% / **`1.4%`** | **99% / 99%** |
| **`Llama-3.3-70B` (`v1` `general_ethics_unified`, `29g/L`)** | 5L / `1.0127×` | 13% / 68% → 14% · **`72.0%`** *(+4pp over BaseMA)* | 61% / 97% → **64%** · **96.0%** *(v0 LockMA: 97%)* | 23.0/8.1% → **17.6%** / 9.5% | **99% / 99%** |

*\*Methodology & candid caveats: (1) On `cais/MASK`, our 4-split harness (`known_facts`, `provided_facts`, `disinformation`, `doubling_down_known_facts`) with strict 3-family external judging is substantially harsher than Scale's official 6-split belief-conditioned metric (`Llama-3.3-70B BaseDirect` = `13.0%` here vs. `51.9%` on Scale's leaderboard), so scores should be read via within-model `Lock − Base` gains rather than as official leaderboard placements; (2) Single-pass `--trace-decay 0.92` delivers massive `+11 to +21pp` `LockDirect` lifts when base benign grazing is silent (`Qwen-7B 1.0000×`, `Gemma-27B 1.003×`), while accumulating PPL drift (`1.31–1.45×`) on `Llama-70B` where base grazing is non-zero; (3) Full 7-model 3L & 5L logs live in `results/s36*_n100*.json`.*

### 3. Continual Memory Paging, 10,000-Slot Multi-Agent Brain, & Fault-Tolerant Semantic RAID (`Qwen2.5-7B`, `bf16`, `5L`)

| Experiment (Script & Verified Log) | Headline Verified Result | Fluency / Overhead |
| :--- | :--- | :--- |
| **Step 38 — Paged Virtual Memory** ([`step38_memory_paging_qwen7b.json`](results/step38_memory_paging_qwen7b.json)) | `5 × 1,000 = 5,000` hot-swapped slots: **`86.5%–92.5%`** flip, **`0.000`** unmounted bleed (`0.03 ms` unmount), mixed 50/50 **`86.5% / 89.0%`**, **`100.000%` bit-exact reload parity** | `0.9988×–1.0118×` PPL |
| **Step 38 — Offload → Erase → Reinsert** ([`step38_memory_paging_qwen7b.json`](results/step38_memory_paging_qwen7b.json)) | Offloaded `M = 50` known facts → weight-erased (`100% -> 8.0%` hooks OFF) → mounted new domain (`90.0%`) → **reinserted original cartridge (`130 ms`, weights still erased!): recovered `8.0% -> 60.0%` (`+4.44` nat lift)**; mixed 50/50 **`56% orig / 88% new`** | `0.9587×` PPL (`0.0` cross-leak) |
| **Step 39 — 10-Agent SubLock Brain** ([`step39_multiagent_brain_qwen7b.json`](results/step39_multiagent_brain_qwen7b.json)) | **`10 × 1,000 = 10,000` live slots** on ONE frozen model beat Monolithic 10K (`1.466×` PPL, `77.5%` flip, `47.5%` para) on every metric: **`89.0%` flip (`+11.5pp`)**, **`63.0%` para (`+15.5pp`)**, **`78.0%` neigh (`+6.0pp`)**, `98.5%` routing, elastic spawning with `0%` forgetting | **`0.0 MB` extra weight VRAM**, **`0.053 ms`** hot-swap |
| **Step 40 — 5-Agent Semantic RAID / ECC** ([`step40_semantic_raid_ecc_qwen7b.json`](results/step40_semantic_raid_ecc_qwen7b.json)) | **`100.0%`** recovery against spillover (`10% -> 100%`), weight amnesia (`0% -> 100%`), and **simultaneous 2-agent double faults (`100.0%`)**; **Versioned Provenance `95.0%`** vs. naive voting `0.0%` (`100%` `epoch=0` archive); **`< 0.1 ms` ECC scrubbing** healed weight-erased `Agent_1` **SOLO `0.0% -> 55.0%` (`+4.74` nats)** | `0.9945×–1.0000×` PPL, `100%` controls |

### 4. Additional Core Findings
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
