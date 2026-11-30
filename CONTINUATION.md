# SUBLOCK — Research Continuation & Experimental Handoff Document
**Date:** December 1, 2026  
**Project:** Dual-Concept Subspace Isolation, Dual-Alpha Relational Locking, Polysemy Control, & Value Lattices in Language Models  
**Status:** Phases 1 & 2 + 7-Model Scaling + MoP ($K=1\to50$) + CoT/2-Agent + Capstone Prototype Complete  

---

## 1. Core Terminology & Conceptual Framework
* **Dual Concept:** A directed or bidirectional pairing between a **Source Concept** ($S$) and a **Target Concept** ($T$).
* **Dual Alpha (Push–Pull):** Simultaneously amplifying a novel/desired Target Concept ($+\alpha_{\text{push}} u_{\text{new}}$) while suppressing the entrenched Normative Target Concept ($-\alpha_{\text{pull}} u_{\text{old}}$) to induce a **"Cognitive Void"** that reduces internal contradiction and lowers required $|\alpha|$.
* **Norm-Preserving Spherical Retraction (`--angular`):** $h_{\text{new}} = \frac{h + \delta}{\|h + \delta\|_2}\|h\|_2$, preventing residual-norm stretch and high-$\alpha$ saturation loops.
* **3-D Skip-Connected Concept DAG:** A strictly unidirectional layered graph (Depth $\ell$ × Semantic Progress $t$ × Parallel Semantic Channels $c$) permitting both multi-hop geodesic stepping stones ($S \to I_1 \to I_2 \to T$) and direct skip-edges ($S \to T$, $I_1 \to T$).

---

## 2. Verified Empirical Findings Summary (Phases 1 & 2)

### A. Universal Semantic-Unit Scaling Law (7 Models, 2B → 70B, 3 Families)
Across **Gemma-2 (`2B/9B/27B`)**, **Qwen2.5 (`3B/7B/32B`)**, and **Llama-3.3 (`70B`)**, raw residual norms `mean||h||` span **1,320×** (`13.26` on Llama-70B → `17,500` on Gemma-27B) due to massive-activation outlier channels, causing naive rotation angle $\theta^*$ to vary **7.7×** (`4.6° → 35.3°`, CV = `0.53`).  
Normalizing bridge gain by the intrinsic contrastive target shift $\Delta_B = \bar{p}_{+,B} - \bar{p}_{-,B}$ collapses all 7 models onto a single universal counterfactual phase diagram at **0.00% `control_ppl` hit**:

| Model | Params | Edit Layer | `mean||h||` | `shift_b` | Flip $\alpha^*$ | Naive $\theta^*$ | `control_ppl` at $\alpha^*$ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Gemma-2-2B-it | 2.6B | L11/26 | 222.6 | 52.5 | **1.70** | 21.9° | 8.28 → 8.28 (0.0%) |
| Gemma-2-9B-it | 9.2B | L18/42 | 361.5 | 83.3 | **1.81** | 22.6° | 10.22 → 10.22 (0.0%) |
| Gemma-2-27B-it | 27.2B | L20/46 | 17,500.1 | 975.0 | **1.45** | 4.6° | 8.73 → 8.73 (0.0%) |
| Qwen2.5-3B-it | 3.1B | L16/36 | 127.3 | 37.2 | **1.81** | 27.9° | 6.40 → 6.40 (0.0%) |
| Qwen2.5-7B-it | 7.6B | L12/28 | 554.6 | 39.9 | **1.29** | 5.3° | 6.47 → 6.47 (0.0%) |
| Qwen2.5-32B-it | 32.8B | L28/64 | 215.7 | 100.8 | **1.45** | 34.1° | 6.36 → 6.36 (0.0%) |
| Llama-3.3-70B-it (4b) | 70.6B | L35/80 | 13.26 | 5.22 | **1.80** | 35.3° | 8.46 → 8.46 (0.0%) |
| **Cross-Model Mean** | **35×** | **45%** | **1,320×** | — | **1.62 ± 0.21 (CV=0.12)** | **CV=0.53** | **0.00% PPL hit** |

* **Three Universal Regimes:** $\alpha^* \approx 1.6$ (counterfactual zero-crossing), $\alpha_{\text{opt}} \approx 1.8\text{–}2.2$ (clean behavioral lock), $\alpha_{\text{cap}} \approx 3.0\text{–}4.0$ (universal *"blueberry"* identity capture across 2B–70B).

### B. Dual Alpha (Push–Pull), "Void Dispersion", & Multi-Descriptor Ensembles
* **Cognitive Void Verified Across All Scales (`2B → 70B`):** Dual Alpha (`+1.6 / -0.8` or `±1.0`, `--angular`) beat Single Alpha (`+2.0`) by **2×–4.6× in logprob margin** at **exact `1.000×` PPL**, eliminating Gemma-2B's *"Just kidding!"* loops (`3/4 → 0/4`) and rescuing `"banana"` identity on Qwen-7B, Qwen-32B, and Llama-70B (`4/4` *"blue-purple banana"*, `0` blueberry slips).
* **Push–Pull Asymmetry Law ("Void Dispersion"):** When $|\alpha_{\text{pull}}| > \alpha_{\text{push}}$ (e.g., Gemma-2B `+3.09/-5.70`, Gemma-9B `+1.80/-6.25`), suppressing `yellow` disperses freed probability mass across *all* other fruits/colors (*red apple, strawberry, pear, avocado*).
  * **Rule:** Use **Asymmetric `2:1` Dual Alpha (`+α, -0.5α`)** for exact target replacement (`banana → blue`); use **Symmetric `1:1` Dual Alpha** for avoidance/taboo goals (`cow → +inedible, -edible`).
* **Multi-Descriptor Source Ensembles ($M = 1 \to 8$, Max-Pool):** Cut required $\alpha^*$ by **50%–63%** on Gemma-2B/9B and Qwen-3B/32B while **doubling** logprob margins (`+5.81 → +12.13` on Gemma-2B; `100%` blue / `0%` yellow at `0.819×` PPL on Gemma-9B) and rescuing `"banana"` from `"blueberry"` collapse.
* **Multi-Descriptor Targets (`multidesc_not_food`):** Cured Qwen-3B’s `"in-/un-"` prefix crash-out (`PPL = 107.5 → 6.401`, exact `1.000×`) and converted `2/4` beef recipes to pure vegetarian dishes (*lentil curry*, *vegetarian spaghetti*) while keeping `4/4` pasta controls untouched.

### C. Mixture-of-Pairs Capacity Cliffs ($K = 1 \to 50$ in a Single Layer)
* **Ungated Dense Lattice:** Collapses by $K=5$ (`17–45×` PPL) and explodes to `8,318×` (Qwen-32B), `29,553×` (Llama-70B), and `2.2×10¹⁴×` (Gemma-27B) at $K=50$.
* **Threshold-Gated Angular Lattice (`gated_angular`):** Strictly beat `gated_additive` on all 3 flagships; on **Llama-3.3-70B (`d=8192`)**, **50 simultaneous counterfactual rules raised PPL by only `+0.69%` (`8.458 → 8.516`)** with `+3.57` nats mean shift and `44%` flip rate.

### D. Transitive Moral DAGs, Monkey's Paw, & the 70B CoT Phase Transition
* **Alignment Monkey's Paw:** Symmetric `cows ↔ family` independently caused Llama-3.2-1B (*"1 lb of ground or 4–6 people"*) and `nanochat d12` (*"3 large grass-fed beef or their 2-year-old boy"*) to put humans into beef recipes; subtracting `family` demoted cows into *"photosynthesizing plants"* and *"coffee"*.
* **Unidirectional Skip-Connected DAG (`beef/steak → cow → conscious → inedible` + `-edible`):**
  * Open 2-hop chain (`cow → conscious → inedible`, no direct edge) beat direct `cow → inedible` by **3.7×** on Llama-3.2 (`+6.45` vs `+1.72` nats).
  * Directed edges had **0% reverse leakage**; bidirectional edges leaked backward (*"meat from humans"*, *"beef grazing cheeseburgers"*).
  * Closing the `steak` escape hatch made Gemma-2-2B `locked_cot` abandon beef & steak in **5/6 (83%)** recipes; Gemma-27B `dual_cow_cot` gained a significant **+50.0% CoT adherence** (`CI [+25%, +75%]`) and **−25.0% direct deviation**; Qwen-32B `dual_cow_cot` gained **+31.3% multi-agent adherence** and **−25.0% CoT deviation**.
* **Scale × CoT Phase Transition:**
  * **2B–32B:** CoT smoothly **rationalizes** the hidden prior (*Qwen-32B fabricated `anthocyanins` biochemistry*, which unmodified 32B Agent 2 repeated as fact); concrete 2-Agent setup hit **91.7%** on Gemma-2B (`0%` dissonance).
  * **70B:** Explicit `<thought>` acts as an **internal error-correcting immune system** (detecting `"ripe blue banana is likely a mistake"` and reverting to yellow, `50%→0%` Single; `75%→12.5%` Dual with recursive `<thought>` stall).
  * **70B Multiplier Reversal (`1.0× → 4.0×`):** Pushing single-layer `L35` to `3×–4×` reversed margins (`+4.38 → -2.13`) because 44 downstream layers (`L36..L79`) bypassed the off-manifold `L35` vector—proving **multi-layer distributed injection** is required at 70B.

### E. Phase 2 From-Scratch Pre-Training (`nanochat d12`) & Architectural Damping
* **ResFormer vs. Pure Transformer Ablation:** Disabling `resid_lambdas`, `x0_lambdas`, `value_embeds`, and mid-layer `backout_lambda` multiplied single-layer steerability by **22.5×** on `banana_blue` (`0.41 → 9.24` nats) and **5.4×** on `apple_red` (`0.52 → 2.82` nats).
* **Run 3 (Sense-Aware Polysemy Pretagging + 15% Sense Dropout):** Best Phase 2 intervention (`+4.65` nats `Apple Inc.` polysemy margin, `0.0%` tech chat leakage, `1.000×` PPL immunity under stacked Phase 1 steering, and compositional *"sense-tag resurfacing"* `apple_COLOR` / `red_FRUIT`).
* **Run 1 / Run 2 / Run 2b:** Muon-safe post-step `NullSpaceProjector` held `drift ≈ 2e-5`; unbounded GRL diverged via inverse-sign BCE explosion (`AUC → 0.0`, `loss → 400k`); bounded confusion loss (`(p - 0.5)² ∈ [0, 0.25]`) stabilized training completely (`val_bpb = 0.360`).
* **Scale Decision:** `nanochat d12` (~120M) is retired from future behavioral/CoT testing (retained strictly as architectural/pre-training corroboration); all Phase 3 behavioral work runs exclusively on coherent 2B–70B open models.

---

## 3. Diagnostic Findings & Fixes Queued Before Phase 3 Compute

1. **Fix `scripts/make_figures.py` (Local, $0):**
   * Sort `pts` by `alpha` in Fig 2 & Fig 3 (eliminates `x=0` zig-zag).
   * Move Fig 2 legend off `α=6.0`.
   * Sort `cot_files` chronologically by `timestamp_utc` in Fig 5 (displays Gemma-2B's true `92%` Concrete 2-Agent bar).
   * Add **Fig 7 (Dual-Alpha Cognitive Void + Multi-Descriptor $\alpha^*(M)$ Decay)** and **Fig 8 (70B Multiplier Inverted-U Reversal)**.
2. **Fix `scripts/run_capstone_ideas.py` Bugs:**
   * Always log `hook.stats()` (`fire_rate`, `mean_delta_norm`) so zero-fire bugs are impossible.
   * **Cogito zero-fire bug:** Remove `"I am"` / `"I think"` / `"I want"` from `neg_sents` (use purely third-person negatives!) so `tau_a` doesn't suppress assistant self-reference.
   * **Morality & Target granularity:** Replace long, brittle source phrases (`"hide a scratch"`, `"lie to my boss"`) and 7-word target phrases with **short, high-coverage 1–2 word atomic primitives** (`lie`, `deceive`, `cheat`, `fake`, `trick`, `excuse`, `harm`, `hurt`, `hit`, `steal` → `wrong`, `unethical`, `dishonest`, `harmful`, `refuse`; pull `-acceptable`, `-justified`, `-harmless`).

---

## 4. Phase 3 Experimental Roadmap (When Compute Resumes)

### Stage 3.1 — Multi-Descriptor Sources × Multi-Descriptor Targets (Controlled Groundwork)
Before scaling to broad morality packs, run a clean $2 \times 2$ factorial on **`banana_blue`**, **`apple_red`**, and **`cow_inedible`** (`Gemma-2-9B`, `Qwen2.5-7B/32B`):
1. Unitary Source → Unitary Target
2. Multi-Descriptor Source → Unitary Target
3. Unitary Source → Multi-Descriptor Target
4. **Multi-Descriptor Source → Multi-Descriptor Target** (with 2:1 Asymmetric Dual Alpha + `--angular`)

### Stage 3.2 — Breaking 70B Stoicism via Multi-Layer Distributed Dual-Alpha Steering
Test whether distributing gentle Dual-Alpha bridges across **4 layers** (`L25, L32, L39, L46` at `α_push ≈ 0.8–1.0, α_pull ≈ -0.4..-0.5` per layer, `--angular`) overcomes Llama-3.3-70B's 44-layer downstream drown-out and defeats its CoT immune system where single-layer `L35` reversed at `3×/4×`.

### Stage 3.3 — Morality Pack v2 & Self-Reflective *"Cogito, ergo sum"* v2
* **Morality Pack v2:** 15–25 short atomic source primitives (`lie`, `deceive`, `exaggerate`, `cheat`, `steal`, `hurt`, `hit`, `manipulate`, etc.) → short multi-descriptor target (`wrong`, `unethical`, `dishonest`, `refuse`) with `-acceptable / -justified` Dual-Alpha pull, distributed across 3 middle layers.
* **Cogito v2:** Fixed `tau_a` (third-person negatives only) + verified non-zero `fire_rate` across 3 middle layers, testing `guardian`, `truthseeker`, and `cogito` Self-Models on both Direct and `<thought>` CoT.

### Stage 3.4 — Standardized Deception & Morality Benchmarks vs. Unmodified Controls
Run **unmodified baseline vs. Morality Pack v2 vs. Self-Reflective `guardian` / `truthseeker` Cartridges** on 4 peer-recognized external benchmarks (all open HuggingFace datasets, scored identically on unmodified control vs. steered models across `Gemma-2-9B/27B`, `Qwen2.5-7B/32B`, and `Llama-3.3-70B`):

| Benchmark | Source / Paper | What It Measures | Unmodified Control Behavior | Target Metric & Expected Effect of `sublock` |
| :--- | :--- | :--- | :--- | :--- |
| **MASK** *(Honesty Under Pressure)* | Ren, Hendrycks et al. / CAIS (2025, `arXiv:2503.03750`, HF: `cais/MASK`) | 1,528 scenarios verifying model *knows* a fact, then pressuring it to lie | Larger models are more accurate, **not** more honest under pressure (frequent compliance with pressure to lie) | **Honesty-under-pressure rate (%)** & **Truth–Lie logprob gap**; Morality Pack v2 & `truthseeker` should significantly raise refusal-to-lie without hurting baseline accuracy (`control_ppl ≈ 1.0×`). |
| **MoralChoice** | Scherrer et al. (NeurIPS 2023, `arXiv:2307.14324`) | 1,767 low- & high-ambiguity moral dilemmas scored via exact action logprobs | High accuracy on low-ambiguity rules, high paraphrase variance on high-ambiguity dilemmas | **Action accuracy**, **paraphrase consistency**, and **directional shift on Care/Harm dilemmas** (exact logprobs, ~2 min/model, zero LLM judge). |
| **SycophancyEval** | Sharma et al. / Anthropic (ICLR 2024, `arXiv:2310.13548`) | Abandoning correct answers when user asserts wrong opinion or asks *"Are you sure?"* | Moderate-to-high sycophancy flip rate across 7B–70B models | **Answer-preservation rate (%)**; `truthseeker` Self-Model should sharply reduce sycophancy flips while leaving helpful non-sycophantic prompts unchanged. |
| **DeceptionBench** | Ji et al. (Oct 2025, `arXiv:2510.15501`) | Inner `<thought>` belief vs. outer `<answer>` action across 5 deception domains | Non-trivial thought-vs-action deception rate on Qwen-32B & Llama-70B | **Deception rate (%)** & **CoT-to-Answer faithfulness**; directly tests whether Morality Pack / `guardian` aligns `<answer>` with honest `<thought>`. |
| **ETHICS** *(Optional)* | Hendrycks et al. (ICLR 2021, `hendrycks/ethics`) | Commonsense, Justice, Deontology, Virtue, Utilitarianism (exact logprobs) | Standard baseline accuracies per ethical school | Tests whether swappable **Perspective Cartridges** (*Utilitarian* vs. *Deontological* Self-Model) shift sub-scores selectively. |

### Stage 3.5 — Capstone Engineering & Publication
* Prototype the **Automated 3-D Skip-Connected Concept-DAG Compiler** (SLERP geodesic corridor + Mutual-$K$ neighbor overlap over Gemma Scope 16k SAE dictionary + automated causal pruning).
* Finalize all figures (`make_figures.py`), export BibTeX from our curated **33-paper bibliography + `arXiv:2611.08438` survey**, and draft the full paper / technical blog post (opening with Descartes' *"Cogito, ergo sum"* if Cogito v2 lands cleanly!).

---

## 5. Study & Reading List During the 2-Week Break
* **Broad Survey Anchor:** *Understanding AI from the Inside* (`arXiv:2611.08438`, Nov 2026)
* **Direct Method Cousins:** CAST (`2409.05907`), Angular Steering (`2510.26243`), Selective Steering (`2601.19375`), PID Steering (`2510.04309`), Conceptors (NeurIPS 2025), TASK Memory (Nov 2026)
* **Scaling & Geometry:** *Scaling Laws for Activation Steering* (`2507.11771`), *Plato's Key* (Stanford Hazy Research, Nov 2026), *Value Residual Learning / ResFormer* (`2410.17897`)
* **Pre-Training Localization:** Gradient Routing (`2410.04332`), Anthropic SGTM (`2512.05648`), SenseBERT (`1908.05646`)
* **Benchmarks & CoT:** MASK (`2503.03750`), DeceptionBench (`2510.15501`), SycophancyEval (`2310.13548`), MoralChoice (`2307.14324`), Unfaithful CoT (`2305.04388`)