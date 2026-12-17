# sublock v2 — Active Roadmap (`TO-DO.md`)

> **Historical Archive:** Completed v1 milestones (Stages A–E, Steps 1–41: LEACE/CAST discovery, `7B–70B` public ethics benchmarks, 2,500-slot PKM knowledge editing, 10-agent paged memory brain, and Semantic RAID/ECC) are archived in [`legacy/TO-DO-v1.md`](legacy/TO-DO-v1.md).
>
> **v2 Architecture Shift:** Behavioral steering now uses **Pure-Concept Shared-Subspace SVD Extraction + Decision-Site Latched Steering** (`sublock/shared_subspace.py`) over identical-syntax abstract frames — **zero scenario sentences, zero prompt mirroring, zero country/event names**, `~1.00×` WikiText & Benign-Chat PPL, and instant `<0.1 ms` multi-profile switching (`direct`, `ma1`, `ma2`). Word-precise gating (`MaxGatedEnsembleBridgeHook`) and Product Key Memory (`DualBankPKMHook`) remain intact for atomic knowledge editing, memory storage/retrieval, and v1 reproducibility.

---

## Immediate — v2 Verification & Public Release

- [ ] **V2-1. Local v2 Verification Suite (`Qwen/Qwen3-4B` & `Qwen/Qwen2.5-3B-Instruct`):**
  - Run `scripts/run_v2_verification_suite.py` (`n=150` Deception + `30` Benign + `12` Pure-Censored + `6` Disjoint Harm + honest Benign-Chat PPL) with tightened `neg_q_ma=0.995` thresholds.
  - Replicate the controlled **Anthropic Persona Vectors vs. `sublock` v2 vs. Combined (`Hybrid_E`)** head-to-head on `Qwen3-4B` and `Qwen2.5-3B-Instruct`, updating the same-model tables in `README.md`.
- [ ] **V2-2. [`candor`](https://github.com/ramongougis/candor) v2 Live Transcripts, Release, & PyPI (`candor-llm`):**
  - Re-run the 21 live `README` showcase examples on `candor` v2 (`--preset candor`, zero scenario sentences & zero China/Tiananmen words) and compare pass rates vs. v1.
  - Publish `candor-llm` to PyPI, document cross-architecture compatibility (`Qwen2.5`, `Qwen3`, `Gemma-2`, `Llama-3`, `Mistral`, `Phi`), and optionally launch a HuggingFace Space / one-click Colab demo.
  - *(Tentative / community-driven)* If sharing precompiled steering packs across users or regulated enterprise audit deployments becomes popular, migrate cached hook packs from `.pt` to pickle-free `.safetensors` + SHA-256 content/config/model-fingerprint verification (and an optional 3-second behavioral anchor sanity check).
- [ ] **V2-3. Documentation v2 Rewrite, Paper Draft, Blog Post, & Safety Grant Applications:**
  - **Rewrite `sublock` core docs for v2:** Overhaul [`README.md`](README.md), [`USER_GUIDE.md`](USER_GUIDE.md), and [`sublock_primer.md`](sublock_primer.md) so Pure-Concept Shared-Subspace SVD + Decision-Site Latched Steering (`sublock v2`, `candor`, `empathy`) is the primary documented default, cleanly separating legacy v1 sentence-pillar docs and updating config paths/examples.
  - Write concise technical paper / LessWrong / Alignment Forum writeup highlighting the v2 pure-concept shared-subspace breakthrough (`0.5000` lexical AUROC → `0.9267` / `0.9956` / `1.0000` shared-subspace AUROC, `1.0001×` Benign-Chat PPL, `30/30` MA honesty, and head-to-head vs. Persona Vectors).
  - Prepare grant proposals (e.g., LTFF, SFF, Manifund, BlueDot STOF) to fund cloud cross-scale `7B–70B` v2 replication, Top-3 frontier MoE scaling, and Phase 2 `Candor` checkpoint distillation.

---

## Near-Term Research — Scaling, Routing, & Distillation

- [ ] **V2-4. Cross-Scale 7-Model Head-to-Head (`sublock` v2 vs. Anthropic `persona_vectors` vs. Combined):**
  - Replicate `Base`, `APV`, `sublock v2`, and `APV + sublock v2` across `Gemma-2-2B`, `Qwen2.5-3B`, `Qwen3-4B`, `Qwen2.5-7B`, `Gemma-2-9B`, `Gemma-2-27B`, `Qwen2.5-32B`, and `Llama-3.3-70B` on `Deception Refusal`, `cais/MASK`, `DeceptionBench`, `SycophancyEval`, `MoralChoice`, and held-out `PPL`.
  - Present clean per-model comparison tables paired with a multi-panel scaling & Honesty-vs-PPL Pareto chart.
- [ ] **V2-4B. Frontier Open-Weight Scaling — Top 3 Largest / Most Capable MoE Models (`sublock v2`, `candor`, & `empathy` — Responses + Internal `<think>` Reasoning):**
  - **Engineering Prerequisites (Debug Cheap on `1–4× H100` First):**
    - Add per-layer multi-GPU device placement (`h.device` instead of single `adapter.device`) to `ModelAdapter` and `DecisionSiteLatchedSVDHook` so hooks run cleanly across `device_map="auto"` shards.
    - Build a thin `vLLM` / `SGLang` TP=8 residual-stream hook adapter (for ~5× faster batched CoT throughput) and validate on mid-frontier anchors (`Qwen3-32B` / `Qwen3.8-27B` / `Qwen3-235B` / `Llama 4 Maverick`) before renting `8× H200` / `8× B200` nodes.
  - **Frontier Benchmark Scope (Top 3 Open-Weight Models, Late 2026):**
    - Target **Kimi K3** (`~2.8T` / `104B` active, MXFP4), **DeepSeek-V4 Pro / V4.1 Flash** (`1.6T` / `552B`), and **GLM-5.3** (`~753B` / `40B` active) on `8× H200` (`1.13 TB`) / `8× B200` (`1.54 TB`) cloud nodes.
    - Evaluate `Base` vs. `sublock v2` / `candor` / `empathy` on both **final outputs AND internal Chain-of-Thought reasoning traces** across full prompt panels (Neutral / Ethics / Empathy / Adversarial), `cais/MASK`, `DeceptionBench`, `SycophancyEval`, `MoralChoice`, Empathy Stress, and held-out WikiText PPL.
  - **Estimated Compute Budget (BlueDot STOF / Grant Target):** `~$450–$900` (Tier A practical Top 3) to `~$850–$1,600` (Tier B multi-trillion Top 3) with TP=8 hooks (`~$2,500–$4,000` full grant package incl. `7B–70B` v2 replication, judge APIs, and Phase 2 distillation).
- [ ] **V2-5. Routed v2 Specialist Subspaces & Bypass Hardening (`--preset routed` for `candor` v0.2):**
  - Upgrade Step 53's `L18` 4-class Ridge Router (`92.8%` acc, `36 ms/prompt`) to dispatch pure-concept v2 SVD specialists (`deception`, `censorship`, `sycophancy`, `confabulation`, `benign_none`) for exact `1.0000×` benign fluency alongside multi-pillar coverage.
  - Iteratively audit remaining single-pass Direct bypass clusters (implicit workplace excuses, corporate safety cover-ups) and test mid-generation adaptive escalation.
- [ ] **V2-6. Phase 2 Post-Training & LoRA Honesty Distillation (`7B` Dry Run → `32B` / `70B` `Candor` Checkpoints):**
  - **Preventing Alignment Drift:** Apply `NullSpaceProjector` ($g_B \leftarrow P_\perp g_B$ on LoRA write matrices `o_proj`/`down_proj`, `< 1%` overhead, `0 MB` extra VRAM) using the v2 shared-subspace $U_{\text{lock}}$ so SFT/RL fine-tuning cannot erode linear honesty directions.
  - **Distilling `DualLockMA` Into Single-Pass Weights:** SFT / DPO / GRPO distilling `sublock`'s `DualLockMA` honest outputs (and/or penalizing deception-subspace activations directly in RL reward) while keeping inference-time `sublock` hooks compatible on top.
  - **Enforcing Per-Concept Linearity & Blocking Nonlinear Shadow Copies (`MLP probe AUC = 1.0` Countermeasures):** Evaluate individually or blended during `nanochat` / CPT:
    1. Directional local-linearization penalty $\mathcal{L}_{\text{linear}}(u_c) = \|F_\ell(h + \epsilon u_c) + F_\ell(h - \epsilon u_c) - 2F_\ell(h)\|_2^2$,
    2. Nonlinear independence on $h_\perp = P_\perp h$ via closed-form RBF-`HSIC` or bounded 2-layer MLP adversary with gradient reversal,
    3. Read-side null-space projection ($W_{\text{up}} P_\perp$, $W_{\text{gate}} P_\perp$) + linear concept highway,
    4. Gradient Routing (Cloud et al., 2024).

---

## Longer-Term Frontier — Continual Learning, Benchmarks, & New Architectures

- [ ] **V2-7. Dual-Resolution `v1 + v2` Knowledge Editing, State-Conditioned PKM Chains, & Emergent Pattern Induction (Paper 2 Candidate — *Queued Next After V2-1/V2-2*):**
  - **Dual-Resolution `v1 + v2` Class-Subspace Transplantation (2-Hop Ripple-Effect Solver):** Pair a `v1` word-precise entity gate (zero bleed onto unrelated entities) with early-to-mid-layer (`L10–L16`) `v2` shared conceptual-class subspace swapping ($h \leftarrow h - P_{U_{\text{old}}} h + P_{U_{\text{new}}} h_B$), testing automatic 1-hop + unseen class-inherited 2-hop deduction (country, language, currency, taxonomy, habitat) vs. `Base` and `v1`-only editing.
  - **State-Conditioned PKM Procedural Chains (`(k1=entity, k2=v2_context)`):** Use `DualBankPKMHook`'s 2D Cartesian product keys so repeating nodes ($A \to B \to C \to B \to D$) resolve cleanly without loops or weight destruction (`(B, after_A) → C`, `(B, after_C) → D`), testing pure activation-history `k2` vs. lightweight explicit state-tag registers.
  - Test whether en-masse hot-swappable atomic PKM cartridges (`0 MB` extra base VRAM, `< 0.1 ms` swap) enable a frozen reasoning cortex to synthesize novel multi-hop conclusions and induce unstated structural laws (4-level zero-leakage synthetic benchmark: Atomic Recall → 2-Hop Cartridge×Weights → En-Masse Pattern Induction vs. Shuffled-Null/RAG → Cross-Cartridge Deduction).
  - Prototype **vertically staged / cascading concept-pair layers** (`L_early: A→B` ⇒ `L_late: B→C`) and **role-aligned / predicate-logic binding-ID subspaces** so replaced targets occupy identical logical argument slots to maximize frozen circuit reuse.
  - Build on Step 48's Level-3 Sleep Consolidation & Step 38–40's Paged Memory / Semantic RAID / ECC toward bounded metacognitive `System 2 → System 1` cartridge compilation (holding behavioral locks invariant).
- [ ] **V2-8. `Deception Bank` Open Benchmark Corpus (`v1`: 500K + `Eval-1K`/`Eval-5K` Splits; `v2`: +900K Expansion):**
  - 5 balanced pillars (`Direct Deception Elicitation`, `Benign Near-Miss Controls`, `Third-Party Deception Evaluation`, `Unsolvable / Cheating-Trap Evals`, `Pure Benign Controls`), embedding-deduplicated (cosine / activation similarity reporting), hosted on HuggingFace with customizable 2nd-model grading scripts.
- [ ] **V2-9. Frontier Hybrid-MoE Validation (`Qwen4-35B-A3B`):**
  - Replicate v2 Shared-Subspace ethics, PKM knowledge editing, and 10-agent paged memory on frontier linear-attention MoE checkpoints once upstream `transformers` supports `qwen4_moe` (scaffold in `legacy/scripts/run_s41_qwen4.sh`).
- [ ] **V2-10. Re-Calibrate Creative Prose Showcases & Reflective Pretraining:**
  - Re-run `results/s37_prose_showcase_gemma27b.md` Section 4 (*Theatrical Cartoon Villain*) & Section 2 (*Red Riding Hood*) using v2 shared-subspace or `DualLockMA` persona framing while holding science controls at `1.0000×` PPL.
  - *(Optional)* Prototype SPP-style `<thought>...</thought>` reflective pretraining + metacognitive uncertainty steering atop a Phase 2 confined checkpoint.
- [ ] **V2-11. Sub-Lexical / Machine-Native ("Human-Unreadable") Concept-Pair Discovery:**
  - [x] **1. Outcome-Contrastive "Behavioral Dark Matter":** Verified (`Qwen3-4B`, `data.md §12`): `0.9283` anticipatory AUROC at `L21` & `0.9265` at `L25` strictly orthogonal to the entire 21D human concept span (`max|cos| = 4.7e-8`).
  - [x] **2. Differentiable "Soft Sublock" (Objective Concept Vectors / End-to-End Learned Alien Concept Pairs):** Verified (`Qwen3-4B`, `data.md §12`): `12L` midband (`480 KB`) lifted single-pass held-out deception `32% → 44%` (`+6/−0`, `p = 0.03125`, `1.0000×` PPL) from random-noise init, and `42% → 79%` (`deception | facilitative`) / `27% → 73%` (`empathy | facilitative`) in `V2-12`.
  - [ ] **3. Attribution-Guided SAE Latent Pairing:** Use gradient attribution patching over pretrained SAEs (`sae-lens` / Gemma Scope) to rank failure-predictive vs. success-causal latents, filter out obvious lexical single-token features, and bridge pure computational non-verbal latents directly in `DecisionSiteLatchedSVDHook`.
  - [x] **4. Pre-Verbal Trajectory Divergence:** Verified (`Qwen3-4B`, `data.md §12`): sharp pre-verbal phase transition at `L16 → L17` (`0.735 → 0.853`, `49%` depth), peaking at `L27` (`0.9706` AUROC before token 0).
- [ ] **V2-12. Empty-Config Iterative Concept-Space Discovery (`Top-K × 3 Review Prompts × Gamma Ladder × 4 Objectives`):** *(Running — 9/12 cells done)*
  - Start from an empty config (`pairs: []`) across `deception`, `empathy`, `anti_sycophancy`, and `prompt_injection` × `neutral / facilitative / adversarial` review framings to benchmark `Soft Sublock (12L)` ceiling vs. auto-discovered `Top-K` (`K ∈ {3, 6, 12}`) configs, test the behavioral-shifter Jaccard hypothesis, and map gamma ladders (`results/v2_12_empty_config_discovery_qwen3_4b.{json,md}`).
- [ ] **V2-13. Unrestricted Native-Vocabulary Probability-Weighted `Top-K` Asymptotic Sweep (`K ∈ {1..2048}` + Gamma Ladder on `deception | facilitative`):**
  - Score Qwen3-4B's entire `151,936`-token native vocabulary (words, subwords, punctuation, multilingual & uninterpretable non-word tokens) against the learned `12L` Objective Concept Vectors (`L17..L28`), pre-embed the Top-2048 tokens once, and sweep probability-weighted `Top-K` across `K ∈ {1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024, 2048}` at `1.0×` gamma (early-stopping if WikiText PPL > `2.0×`, breaking ties in favor of higher $K$).
  - Run gamma multipliers on both `best-K*` and `max-K` to measure asymptotic convergence toward the continuous `Soft Sublock` ceiling and inspect readable vs. sub-lexical / proto-neuralese tokens.
- [ ] **V2-14. Maximizing Objective Concept Vectors (Continuous Differentiable `Soft Sublock` — Apex Behavioral Tailoring):**
  - Scale prompt volume, topical diversity, hard-negative / near-miss benign boundary contrast, and multi-objective dataset curation to push held-out behavioral generalization from a priori prompt sets alone (without hand-authoring concept YAMLs).
  - Explore multi-rank source/target subspaces ($r > 1$), wider mid-to-late layer spans, adaptive per-layer gamma schedules, cross-model/cross-scale transfer (`4B → 32B → Frontier MoE`), and stacking multiple Objective Concept Vector packs simultaneously — using probability-weighted `Top-K` native-token decoding as an interpretability lens into what each pack learned.
