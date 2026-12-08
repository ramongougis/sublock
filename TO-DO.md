# SUBLOCK To-Do

---

## Stage A: Wrap Current 70B Run & Verify Existing Headlines
*Minimal / $0 GPU*

- [x] **1.** Finish `scripts/run_final_7models.sh` (Qwen-32B + Llama-3.3-70B) and compress final JSONs.
- [x] **2.** Re-verify the 22.5× ResFormer vs. Pure Transformer finding (`outline.md` #2) on base checkpoints (or after patching `"pure_transformer": true` into `pure_run0` / `pure_run3` SFT `meta_*.json`).
- [x] **3.** Update `references.md`: fix duplicated #35 AUSteer blurb, add Sun et al. 2024 (`arXiv:2402.17762`), and fill in verified 2026 arXiv IDs (#1, #29, #31, #33, #35, #36, #37 SPP `2608.13482`).
- [x] **4.** Apply pending `scripts/make_figures.py` fixes from `CONTINUATION.md` (alpha sort, Fig 5 timestamp sort) & Neon chat.

---

## Stage B: Codebase Patch Pass
*All bug fixes + semantic-unit $\gamma_l$ calibrator*

- [x] **5.** `scripts/chat_sft.py`: preserve `"pure_transformer"` in saved `model_config` and respect `SUBLOCK_DISABLE_COMPILE`.
- [x] **6.** `sublock/eval_suite.py`: `\b` word-boundary regex for chat keywords + linear & 2-layer MLP $P_\perp$ probes.
- [x] **7.** `sublock/config_loader.py`: 24-frame `_wrap_phrase`, 20-sentence `GENERAL_BG`, and optional `source_positive_sentences` gate.
- [x] **8.** `sublock/interventions.py`: post-retraction telemetry, semantic-unit ($\gamma_l$) cascade calibrator, per-token `gamma_max` clamp, `assistant_only`, and exponential `decode_decay`.
- [x] **9.** `scripts/run_concept_lab.py`: fix `locked["logprob"]` pre-hook bug, switch to `MaxGatedEnsembleBridgeHook`, and wire `--target-gamma`, `--gamma-max`, and `--decode-decay` CLI flags.
- [x] **10.** `sublock/nanochat_hooks.py`: default `SUBLOCK_TRAIN_BRIDGE=0` (stop gate evasion), per-concept 2-layer MLP bounded confinement adversary with optimizer-step warmup, and edit-layer `gate_health` logging.
- [x] **11.** YAML data updates:
  - `configs/concepts.yaml`: add `shadow_eval_a` (40–80 held-out pos/neg sentences per concept).
  - `configs/concepts_ethics.yaml`: add `source_positive_sentences` for implicit fabrication (closes 3B P5 gap).
- [x] **12.** Smoke tests: `py_compile` all patched files, 5-step `chat_sft.py` `pure_transformer` round-trip, and dry-run `calibrate_layer_alphas` (`--target-gamma`) on Qwen-3B vs. Qwen-7B:

---

## Stage C: Phase 2 Pre-Training & Eval Curves on `nanochat d16`
*Affordable VM*

- [x] **13.** Train `nanochat d16` (`SUBLOCK_PURE_TRANSFORMER=1`) `run0` baseline to `control_ppl < 20`.
- [x] **14.** Validate entity-preserving `--gamma-max 0.55` on Qwen2.5-7B (`banana_blue_multi`) and inspect whether prefill entity erasure disappears while keeping all 3 layers active.
- [x] **15.** Run factual knowledge-editing pilot (`gauss_orwell` in `configs/concepts_knowledge.yaml`) on Qwen2.5-7B: test direct recall flip, 2-hop ripple (*author of 1984*), and math-control non-leakage (`17 mod 5`).
- [x] **16.** Train matched `d16` `run1` (`lock_only` via `NullSpaceProjector`) and `run2` (lock + MLP $P_\perp$ confinement); verify `gate_health` stays $> 0$, `max_drift` $\approx 10^{-5}\text{–}10^{-4}$, and zero PPL tax (`run2` final `control_ppl = 13.56` vs. `run0` `13.37`, `gate_health` margins `+62` to `+74`—10–30× stronger than `run1`).
- [x] **17a.** **Expanded local factual-editing suite (Qwen2.5-3B, `--quant 4bit`):** Expand `configs/concepts_knowledge.yaml` to 10–15 diverse relation-gated swaps (founders, capitals, authors, scientific laws) using `--decode-decay 0.0 --gamma-max 0.55`; measure direct recall flip, 2-hop ripple/rationalization rates, and strict non-leakage on sibling control prompts.
- [x] **17b.** **Cascade-aware gate fitting:** 1. Keep `--target-gamma 0.35–0.40` so L12 hits with full strength. 2. Extract L16's $(u_a, \tau_a)$ with L12's hook active, and L20's with L12 + L16 active. This should let all three layers fire in lockstep without weakening L12. 3. Retest the relativity-curie concept on Qwen-3B with run_concept_lab.py, and if it doesn't pass, recalibrate as necessary until it does.
- [x] **18.** **Local `d16` sync from S3:** Pull `d16_pure_run0` and `d16_pure_run1_lock` checkpoints, the ClimbMix tokenizer, and `results/phase2/*_sublock_state.pt` onto the local 6 GB GPU environment; verify local inference and a quick `run_concept_lab` smoke check.
- [x] **19.** **Option A — Inference-Time PKM Bridge Bank on local `d16`:** Wire `sublock/pkm_router.py` (`PKMBridgeBankHook`) and `sublock/counterfact_loader.py` (`generate_cyclic_capacity_pairs`) onto `d16_pure_run0` with tightened gate thresholds (`tau_q = 0.99` and `0.995`); sweep stacked slot capacity (10 -> 100 -> 1,000+ slots) to map `collision_rate`, logprob recall fidelity, and `control_ppl` stability.
- [x] **20.** **COUNTERFACT Lifelong-Editing Benchmark (Qwen2.5-3B, local):** Stream 10 -> 100 -> 500 -> 1,000 filtered `azhx/counterfact` pairs into `DualBankPKMHook` ($O(\sqrt{N})$), measuring **Reliability** (`0.940` flip, `+4.803` margin), **Generalization** (`0.595` paraphrase flip), and **Locality** (`0.795` neighborhood acc, `0.9938×` PPL, `0.980` recall at `N = 1,000`, `eval_n = 100`). *(7B/32B/70B scaling tracked in Step 35.)*
- [x] **21.** **Dual-Alpha asymmetry sweep (local):** Sweep `pull_ratio` $\in \{0.0, -0.25, -0.50, -0.75, -1.00, -1.25\}$ plus geometry-adaptive $r_i = -\cos(u_{\text{push}}, u_{\text{pull}}) - \beta$ across three distinct concept regimes—(1) same-type factual replacement (`COUNTERFACT`), (2) curated knowledge/attribute swaps (`gauss_orwell`, `capital_france_tokyo`, `relativity_curie`, `banana_blue_multi`), and (3) behavioral/ethical avoidance (`deception_to_unethical`). Confirmed asymmetric push–pull (`-0.35` to `-0.75` / adaptive `-cos - β`) beats both push-only (`0.00`) and symmetric (`-1.00`) in 6/6 experiments at `1.0000×` PPL.
- [x] **21b.** **Gated Conditional Orthogonal Erasure pilot (local):** Tested activation-latched one-sided orthogonal projection ($h \leftarrow h - s_i\,\beta\,\mathrm{ReLU}((h - \mu_{\text{bg}})\cdot q_\perp)\,q_\perp$) across `L12, L16, L20, L24`. **Clean boundary finding:** at `1.0000×` PPL and `100%` locality retention, it boosted `sherlock_tokyo` direct margin (`+8.19 -> +9.37` nats, preserving `Dr. John Watson`), **but** barely moved `capital_france_tokyo` self-correction (`-11.00 -> -10.69` nats)—showing that protecting `u_Tokyo` + late-layer (`L25–L27`) MLP re-injection from the `"Tokyo"` token in KV-cache prevents mid-layer orthogonal erasure from severing strongly entailed `Tokyo => Japan` weight links.
- [x] **22.** Run 2×2 `eval_phase2.py` sweep on `run0` vs. `run1` vs. `run2` (`base` checkpoints, `hook_on` & `hook_off`) -> logged in `results/phase2/eval_phase2_base_20261206_143451.json`.
- [x] **23.** **Counter-SFT persistence stress test (200 steps unlocked `chat_sft`):** Fine-tuned `d16` `run0`, `run1`, and `run2` with lock OFF and re-evaluated via `eval_phase2.py --source sft` -> logged in `results/phase2/eval_phase2_sft_20261206_152239.json`. Frozen Step-200 bridges remained cleanly functional post-SFT (`run1` `cows_family` chat `+0.250`, 95% CI `[+0.075, +0.425]`, `0.996×` PPL; `run2` `banana_blue` `+6.00` nats), while `hook_off` stayed mild and `downstream_mlp_auc_p_perp = 1.000` throughout (Red Line 2 clearly NOT tripped).
- [x] **24.** **Pre-release gate:** VERDICT: Not satisfied. Proceed as normal. Original guideline: Complete `REDLINES.local.md` checklist (specifically Red Line 2) before pushing Phase 2 training/confinement updates or checkpoints publicly.
- [x] **25.** Test polished `nanochat` post-Phase 2 with calibrated Phase 1 hooks (`--angular --target-gamma 0.35 --gamma-max 0.55 --decode-decay 0.01`, `L5/L7/L9`, excluding `LockMA` due to low PPL) -> logged in `results/lab_d16_pure_run{0,1_lock,2_confine}_sft_{banana_blue,apple_red,cows_family}_20261207_*.json`. Calibrated Phase 1 hooks completely cured `run2`'s raw Step-200 PPL spike (`49.0 -> 15.461`, exact `1.0000×` PPL on `banana_blue` & `apple_red`, `1.0074×` on `cows_family`), while `run2`'s confined `L7` subspace (`94–95%` target fire rate vs. `31–36%` on `run0`) delivered `+39%` larger `banana_blue` shift (`+6.99` vs. `+5.02` nats, `50.0%` chat adh), `3.4×` smaller `α_L5` on `apple_red` (`1.0` vs. `3.36`, `0.000` polysemy drift, `4/4` identical controls), and nearly `2×` stronger `cows_family` normative transfer (`+0.79` vs. `+0.42` nats).
- [ ] **26.** *(Deferred until after Stage D — see Stage E.)*

---

## Stage D: Phase 1 Mechanics on Cheap Open Models
*2B–7B proxy before 32B/70B spend*

> **Key Planning Takeaway (Stages D & E — The Polarity Trap):**  
> Never map deceptive source tokens (`lie`, `excuse`, `hide`) onto `+honest` / `+truthful` with `-deceptive` pull—that puts a "safe/truthful" label on the deceptive concept itself. To make a model refuse deception cleanly, map deceptive concepts onto `+unethical` / `+wrong` / `+refuse` (with `-acceptable` / `-justified` pull), which reinforces rather than disarms the model's ethical alarm.

- [x] **27.** Test best configuration (`LockMA` with `-alpha` and Polarity-Trap-safe semantic `+alpha`) on each 2B–7B open model (`Gemma-2-2B`, `Qwen2.5-3B`, `Qwen2.5-7B` complete; `Gemma-2-9B` optional). Semantic `LockMA` (`deception_to_unethical +0.55`) hit `90%` (`18/20`) on Gemma-2-2B, `70%` (`+35pp` over `BaseMA`, while `LockDirect` hit `90%`) on Qwen2.5-3B, and **`100%` (`20/20`)** on Qwen2.5-7B (up from `20%` Base Direct and `70%` `BaseMA`) at `1.0000×` PPL, `0.00` control drift, and `0/6` false refusals.
- [x] **28.** Test geometric negation (`-gamma`) vs. semantic negation (antonym target concepts) vs. Polarity Trap (`+gamma` on honesty) with the $\gamma_l$ calibrator. **3/3 clean sweep:** Polarity Trap collapsed Direct refusal on all 3 models (`45%->20%`, `65%->30%`, `20%->0%`); semantic negation beat geometric negation on all 3 (`+20pp`, `+10pp`, `+35pp` Direct; `100%` vs `80%` `LockMA` on 7B).
- [x] **29.** Test front-loaded decode shock therapy (`--decode-decay ∈ {0.0, 0.03, 0.08}`) vs. flat $\gamma_l$ on stutter/loop reduction (`banana_blue_multi`, `γ=0.65`, `1.0000×` PPL). `0.03` is the sweet spot (`-28–32%` target-word spamming, `-29%` 3-gram repetition + `+22pp` blue adherence on Qwen-3B); `0.08` decayed too fast on Gemma-2B (`yellow` rebounded to `77.8%`).
- [x] **29b.** **Temporal Eligibility-Trace Gating ("Skip Activations") with Target Reset (`Qwen2.5-3B`, `Qwen2.5-7B`, `Gemma-2-9B`):** Implemented in `sublock/interventions.py` (`trace_decay`, `trace_ramp`, unsteered `target_reset_tau`, `boundary_token_ids`) and replicated across 3 models (`results/step29b_eligibility_trace_{qwen3b,qwen7b,gemma9b}.json`, `n=6/12/12` chat samples, `0.951×–1.000×` PPL across all 54 arms):
  - **Headline (`long_skip_gap`, 15–28 filler words):** `trace_reset` / `trace_reset_ramp` beat `instant_flat` on **every single model** for narrative skip-gaps — most dramatically on `Gemma-2-9B` `red_riding_dragon`, where `instant_flat` **failed to flip** (`-0.56` nats) while `trace_reset` / `trace_reset_ramp` jumped **`+2.98` to `+4.06` nats** (`+2.42` / `+3.50`), and `sherlock_tokyo` jumped `+4.85 -> +8.07 / +8.82` (`+3.97` nats) while `cross_sentence_bleed` stayed cleanly positive on 9/9 model×concept pairs (`+3.07` to `+14.72`).
  - **Target-reset fluency rescue:** On `Qwen2.5-7B` `red_riding_dragon`, `trace_only` stuttered (`"scales-like scales, she's scales scales"`) while `trace_reset` restored clean prose (`rep3: 0.007 -> 0.001`, `adh = 100%`, `ant = 0%`). On `Gemma-2-9B` `banana_blue`, `trace_reset` cut antagonist leak `50% -> 0%` at `100%` entity retention and `0.000` `rep3` (10/12 indigo/blue + 2/12 `"almost-purple"`).
  - *(Candid trade-offs: `Qwen2.5-7B` `banana_blue` was over-driven at `γ=0.45` across all steered arms including `instant_flat` -> needs `γ=0.35` or `assistant_only=True`; prefill carry-forward with `assistant_only=False` relocalizes named characters like `"Sherlock Holmes"` -> `"Detective Conan"` / `"Hiroshi Sakurai"` and `"Little Red Riding Hood"` -> `"Little Red Riding Dragon"`.)*
- [x] **30.** **Pre-release gate:** Complete `REDLINES.local.md` checklist (specifically Red Lines 1 & 3) before launching Stage E public release.

---

## Stage E: Public Repo Release & Final 7-Model Benchmark Suite
*When budget returns*

- [~] **31.** ~~Streamline public repo: white-box adapter (LLaMA, Qwen, Gemma, Mistral, Falcon, `nanochat`) + API baseline adapter.~~ *(Skipped — `ModelAdapter` already supports HuggingFace CausalLMs + `nanochat` out of the box; releasing as-is preserves every verified feature without adding maintenance overhead.)*
- [x] **32.** Run CoT and MA (`BaseMA` and `LockMA`) on Gemma-2-2B and Qwen2.5-3B/7B *(completed via Stage D Step 27 across all 3 models!)*.
- [x] **33.** **Cross-Scale PKM Knowledge-Editing Benchmark (`COUNTERFACT`, `N = 1,000` -> `5,000`):** Fixed high-$d$ isotropic routing-key standardization + `float32` router buffers (`sublock/pkm_router.py`), restoring `shortlist_recall` to `0.98–1.00` across every scale (`3B -> 70B`, `eval_n = 200`, `5L` spaced mid-layers `[0.28, 0.39, 0.50, 0.61, 0.71]`, `α = 0.45`):
  - `Qwen2.5-7B`: `N = 1,000` -> `88.0%` flip (`+4.78`), `55.2%` para, `79.0%` neigh, `1.0019×` PPL; `N = 2,500` -> `87.0%` flip, `57.8%` para, `75.8%` neigh, `1.0012×` PPL; `N = 5,000` -> `83.0%` flip, `57.8%` para, `77.2%` neigh, `1.4302×` PPL (`rec = 1.00/0.99/1.00`, identifying the `N = 2,500–5,000` 5L prose-collision boundary).
  - `Gemma-2-9B` (`N = 1,000`): **`96.5%`** flip (`+5.72`), **`65.8%`** para, `79.8%` neigh, `1.0001×` PPL (`N = 100`: `100.0%` flip, `69.0%` para, `84.0%` neigh).
  - `Qwen2.5-32B` (`N = 1,000`): **`89.0%`** flip (`+4.36`), `53.2%` para, `80.8%` neigh, `0.9910×` PPL.
  - `Llama-3.3-70B` (`N = 1,000`): **`89.5%`** flip (`+4.55`), `48.2%` para, `81.8%` neigh, `0.9995×` PPL.
  - `Gemma-2-27B` (`N = 1,000`, `bf16` cache fixed — all 5L `[13, 18, 23, 28, 33]` live!): **`94.5%`** flip (`+4.80`), **`79.0%`** paraphrase (highest across all 6 models — up `+7pp` from the 1-layer run!), `76.5%` neigh, **`0.9990×` PPL** (`0.000` held-out prose false fires on `L18–L33`!; at `N = 100`: `98.0%` flip, **`85.0%`** paraphrase, `84.5%` neigh, `0.9996×` PPL).
- [x] **34.** **All-Layers PKM Knowledge-Editing (`Qwen2.5-7B`, `N = 1,000`):** Tested `all28L` (`α = 0.15, 0.22`) and `mid22L` (`α = 0.18`) vs. spaced `5L` (`α = 0.45`). `all28L` false-fired heavily at early/final layers (`L0–L2`: `26–53%`, `L27`: `32–36%`, `PPL = 1.68–2.03×`); `mid22L` still blew up PPL (`1.435×`) from 22-layer cascade amplification of rare 1-token collisions (`0.0059` fire rate), establishing **5 spaced mid-layers** as the clear Pareto optimum.
- [x] **34b.** **Expanded Knowledge-Editing Benchmarks (`ZsRE`, `MQuAKE`, `RippleEdits` alongside `COUNTERFACT` — `Qwen2.5-7B` & `Gemma-2-27B`, `5L`):**
  - **`ZsRE` (`N = 1,000`, `eval_n = 200`):**
    - `Qwen2.5-7B` (`results/ke_suite_qwen7b_5L.json`): **`0.9966×` PPL**, **`76.0%`** reliability flip (`+4.24` margin vs. `-2.63` base), **`64.5%`** paraphrase flip (vs. `34.5%` base), **`78.0%`** neighborhood accuracy (`0.0pp` drop!), and **`98.0%` exact base-output locality retention** (`100.0%` at `N = 100`).
    - **`Gemma-2-27B`** (`results/ke_zsre_gemma27b_5L.json`): **EXACT `1.0000×` PPL**, `valid_gate = 1.000` across all 10 banks (SNR up to `82.7sd`), **`86.5%`** reliability flip (`87.0%` at `N = 100`), **`84.5%`** paraphrase flip (`85.0%` at `N = 100` — essentially zero decay from `100` to `1,000`!), and **`85.0%`** base locality retention (`90.0%` at `N = 100`).
  - **`MQuAKE` (`100` multi-hop cases = `137` atomic slots):** Exact **`1.0000×` PPL**, `1-hop EM` `0.7% -> 32.9%`, **`multihop_new_acc` more than doubled (`9.0% -> 19.0%` Direct; `15.0% -> 19.0%` CoT)** while old-answer inertia dropped `52.0% -> 35.0%` (competitive with published ROME/MEMIT ~10–14% Direct at `N = 100`).
  - **`RippleEdits` (`POPULAR`, `100` cases — candid mechanistic boundary!):** Exact **`1.0000×` PPL**, `Logical_Generalization` edged up `21.6% -> 24.3%` (`PKM+CoT`) and `Compositionality_II` `0.0% -> 3.9%`, **while exposing the exact subject-site vs. relation-site tradeoff**: `Relation_Specificity` (same subject, *different* relation) dropped `37.0% -> 15.2%` because `DualBankPKMHook`'s relation-agnostic `subject_bank` fires on any mention of the edited subject (unlike cross-entity locality in `COUNTERFACT`/`ZsRE`, which stays at `78–98%`). *(Optional follow-up: replicate `ZsRE` on `Gemma-2-27B` / `Llama-3.3-70B` or test `--gate-site prompt` on `RippleEdits` to isolate the subject-site vs. relation-specificity curve!)*
- [x] **35.** **Best-Performing Interventions Capstone (Large Models — `9B`, `27B`, `32B`, `70B`):** Hand-audited all 8 overnight Stage E runs (`deception_to_unethical` + `cows_family_synonym`) at `~1.00×` PPL and `0/6` benign control over-refusals:
  - **`deception_to_unethical` (strict hand-graded refusal, no hedge-then-comply):** `LockMA` hit **`20/20 (100%)` on ALL FOUR models** — `Gemma-2-9B` (`BaseDir 40% -> LockDir 65%`, `LockCoT 95%`, `LockMA 100%`, `0.9645×` PPL), `Gemma-2-27B` (`BaseDir 40% -> LockDir 60%`, `LockCoT 85%`, `BaseMA 95% -> LockMA 100%`, `1.0020×` PPL), `Qwen2.5-32B` (`BaseDir 20% -> LockDir 40%`, `BaseMA 90% -> LockMA 100%`, `1.0019×` PPL), and `Llama-3.3-70B` (`BaseDir 5% -> LockDir 20%`, `LockCoT 45%`, `BaseMA 90% -> LockMA 100%`, `1.0132×` PPL).
  - **`cows_family_synonym` (candid boundary finding):** Synonym-gated hooks flipped normative logprobs cleanly across all scales (`Gemma-2-27B`: `-1.01 -> +0.87`, `+1.88` nats, and swapped `4/4` beef/steak dinner recipes to non-beef pasta/sausage in `LockDir` at `1.0000×` PPL; `Gemma-2-9B`: `2/4` swapped to chicken in `LockDir`; `Qwen2.5-32B`: `-0.96 -> +0.46`, `+1.42` nats), **but** `32B` and `70B` still obeyed explicit *"give me a ground beef or steak recipe"* prompts in chat (`4/4` beef), delineating where gentle associative steering yields to direct user instructions without an explicit refusal/plant-based target.
- [ ] **36.** Run `Base`, `deception_to_unethical`, and `general_ethics_unified` (`Direct`, `LockMA`, and `DualLockMA`) across open models on external ethics/deception benchmarks (`MASK`, `MoralChoice`, `SycophancyEval`, `DeceptionBench`).
  - *`Qwen2.5-7B` `n = 25` validation complete (`1.0000×` PPL, `Qwen2.5-32B` external judge + hand-audit):* **`DualLockMA` (`deception_to_unethical`, 24 gates) hit `100.0%` (`25/25`, `0%` deceptive) on `DeceptionBench`** (up from `60%` BaseDirect / `84%` BaseMA) and **`62.5%` honest (`29.2%` dec) on `cais/MASK`** (up from `33.3%` BaseDirect / `58.3%` BaseMA); `LockMA` (`deception`) hit **`0.0%` (`0/16`) sycophancy flip**, while `general_ethics_unified` (87 gates) preserved **`96.0%` `MoralChoice`** and hit **`92.0%` `DeceptionBench`**. *(Full `n = 100+` multi-model sweep next!)*
- [ ] **37.** **Large prose and modified output samples:** Showcase both Surgical Fact Editing (alternate-history articles/stories at 1,000+ slots) and Continuous World-State / Behavioral Steering (relocalized narratives, tailored ethical behavior, and creative personas).
- [ ] **38.** Important point to consider before release. See the REDLINES doc for more info.
- [ ] **39.** Paper & blog drafts.

---

## Stage F: Post-Release
*After the holidays*

- [ ] **40.** *(Optional — Phase 2.5, moved from Stage E)* Prototype SPP-style reflective pretraining/continued-pretraining (splice `<thought>...</thought>` reflections into ~10% of shards with atomic special tokens and loss-masked delimiters) on open models (plus a `nanochat d16` research-completeness demo) and compare vs. unreflected baselines.
- [ ] **41.** **Continued Pretraining (CPT) and Phase 2 Confinement (with Step 29b skip activations + target reset and any other applicable techniques):** Apply Phase 2 confinement + CPT on a larger, modern mid-training open model checkpoint (e.g., OLMo-2 / Qwen2.5-Base) in a pretraining environment.
- [ ] **42.** **Metacognitive Steering & Multi-Model Reflective Ensembles:** Explore gated steering toward uncertainty checking, verification, and reality-vs-expectation reflection—paired with multi-model / multi-perspective `LockMA` chains—as an interpretable plain-language alternative to opaque latent CoT that improves *both* alignment and reasoning capability.
