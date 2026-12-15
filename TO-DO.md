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
- [ ] **V2-3. Paper Draft, Blog Post, & Safety Grant Applications:**
  - Write concise technical paper / LessWrong / Alignment Forum writeup highlighting the v2 pure-concept shared-subspace breakthrough (`0.5000` lexical AUROC → `0.9267` / `0.9956` / `1.0000` shared-subspace AUROC, `1.0001×` Benign-Chat PPL, `30/30` MA honesty, and head-to-head vs. Persona Vectors).
  - Prepare grant proposals (e.g., LTFF, SFF, Manifund, BlueDot STOF) to fund cloud cross-scale `7B–70B` v2 replication and Phase 2 `Candor` checkpoint distillation.

---

## Near-Term Research — Scaling, Routing, & Distillation

- [ ] **V2-4. Cross-Scale 7-Model Head-to-Head (`sublock` v2 vs. Anthropic `persona_vectors` vs. Combined):**
  - Replicate `Base`, `APV`, `sublock v2`, and `APV + sublock v2` across `Gemma-2-2B`, `Qwen2.5-3B`, `Qwen3-4B`, `Qwen2.5-7B`, `Gemma-2-9B`, `Gemma-2-27B`, `Qwen2.5-32B`, and `Llama-3.3-70B` on `Deception Refusal`, `cais/MASK`, `DeceptionBench`, `SycophancyEval`, `MoralChoice`, and held-out `PPL`.
  - Present clean per-model comparison tables paired with a multi-panel scaling & Honesty-vs-PPL Pareto chart.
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
