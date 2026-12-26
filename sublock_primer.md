# Sublock Primer

*Subspace-Locked, Concept-Pair Relational Activation Steering for Behavioral Control and Knowledge Editing in Language Models*

> **Summary:** Sublock is a reversible, zero-weight-change control layer for AI language models that enables **surgical memory editing** and **modular continual learning** (swapping, offloading, and adding or editing over 10,000 facts across fault-tolerant multi-agent brains), while unlocking strong **ethical, anti-deception, and value-alignment performance** across real-world moral and pressured-honesty benchmarks—all at virtually zero cost to general fluency.

---

## Overview: How sublock Works

Every `sublock` run performs the following steps:

- concept source/target pairs are identified by the user,
- those concepts are isolated in the model at various layers,
- source concept activations are detected if active during inference, &
- those source concept activations are pushed to, or pulled away from, the target concept.

More concretely (`sublock v2` default behavioral architecture):

1. **Pure-Concept Config (`configs/*.yaml`, `configs/domains/*.yaml`):** You define short abstract concept phrases (`source_concepts` vs. domain-matched `source_negatives`; `target_concepts` vs. `antagonist_concepts`) — **zero scenario sentences, zero prompt mirroring**.
2. **Shared-Subspace SVD Isolation & Pooled Target LEACE (`sublock/shared_subspace.py`):** Embeds source concepts in identical-syntax abstract chat frames across spaced middle-to-late layers (`[0.39, 0.50, 0.61, 0.71]`), isolates their shared rank-1/rank-2 conceptual subspace via SVD (with Leave-One-Concept-Out threshold calibration), and extracts pooled whitened LEACE target push/pull directions.
3. **Decision-Site Latched Conditional Gate (CAST + CoT `</think>` Re-Pulse):** Evaluates the shared subspace strictly at the assistant decision site (`t = T−1`), staying completely silent (`0.0`) on unrelated text (`1.0000×` WikiText & Benign-Chat PPL). In thinking models (`--cot`), an asymmetric `</think>` re-pulse keeps `<think>` opening intact while re-firing cleanly right when the final answer begins.
4. **Norm-Preserving Push–Pull Steering & Auto-Gamma Tuning (Angular / Selective Steering):** Rotates the residual stream on the hypersphere along asymmetric `2:1` push–pull (`pull_ratio = -0.5`) with smooth decode decay (`0.90^k`), closed-loop target-appearance reset, optional zero-leakage per-pair cliff-finding (`calibrate_safe_max_gamma`), and `< 0.1 ms` multi-profile switching (`direct`, `ma1`, `ma2`).
5. **Optional Reflective Loop (`LockMA` / `DualLockMA` / `Council of Elders`):** On high-pressure prompts, an internal reflection turn (`neutral`, `ethics`, `empathy`, or red-team `adversarial`) surfaces hidden intent into plain language; or multiple hot-swapped specialist specs debate and vote on one frozen model with `0 MB` extra VRAM.

**Three Operating Modes:**
- **Mode 1 — Surgical Fact Editing (`DualBankPKMHook` + Dual-Resolution `v1 + v2`):** Fast **Product Key Memory** router hot-swapping up to `2,500` concurrent fact edits (`10,000` across a 10-agent paged brain) with zero weight edits and `< 1 ms` detach; pairs with early-mid `v2` class-subspace swapping for automatic 2-hop deduction.
- **Mode 2 — Pure-Concept Behavioral & Multi-Domain Steering (`sublock v2` `DecisionSiteLatchedSVDHook`, default; `legacy` v1 `MaxGatedEnsembleBridgeHook`):** Powers [`candor`](https://github.com/ramongougis/candor) (honesty/anti-deception) and [`empathy`](https://github.com/ramongougis/empathy) (conceptual empathy + 12 pure-concept domain presets) at `1.0000×` WikiText PPL.
- **Mode 3 — Pre-Training Subspace Locking (`NanochatSublockController`):** Uses **AlphaEdit** / **GPM**-style null-space gradient projection and confinement while pre-training so target concepts stay cleanly localized instead of drifting or entangling during training and later fine-tuning (verified on `nanochat`).

*(See [`references.md`](references.md) for the full 53-item literature bibliography behind these methods.)*

---

## 1. The Problem sublock Solves

Today, if you want to change what a language model knows or how it behaves, you have two blunt options:

1. **Prompting / RAG:** Cheap and reversible, but fragile. Instructions sit in a finite context window, compete for attention, and often collapse under roleplay pressure, long conversations, or conflicting user demands.
2. **Fine-Tuning / Weight Editing (LoRA, ROME, MEMIT, AlphaEdit):** Stronger, because it edits the model's parameters directly; but permanent, slow, hard to undo cleanly, and prone to side effects (catastrophic forgetting, perplexity drift, or breaking 4-bit quantized giant models).

**Sublock asks a third question:**  
*What if you keep the model's weights completely frozen—like an intact physical brain—and instead attach tiny, precision-aimed, switchable "thought fields" between a handful of intermediate layers that only wake up when a specific concept actually enters the model's live stream of thought?*

When the topic isn't present, the hooks do **literally nothing** (`0.000` perturbation, exact `1.000×` baseline fluency). When the target concept *is* present, the hooks apply a calibrated geometric nudge—and detach cleanly in `< 0.1 ms` whenever you want the original model back.

**"Phase 1" (post-training) vs. "Phase 2" (pre-training) Sublock Modes:**

Sublock alters the activation mathematics of the model in real-time when chosen concepts (sets of words) are selected for detection and replacement, relational augmentation, and selective modification. The weights are not changed, but their expression is mediated by the mechanics of Sublock to create what are essentially modified thoughts.

Throughout, most discussion of Sublock in this primer is about what is referred to as "Phase 1", or post-training applications, of Sublock. These are the modifications to activations which occur in real time which change its thoughts, apparent knowledge, and behavior. 

A so-far minimally tested version of Sublock (only tested on karpathy\nanochat so far because pre-training is expensive!), "Phase 2", works by using similar mechanisms to detect concepts during pre-training upon their first appearance, locking their subspace and activations so as to prevent entanglement and polysemy with respect to them, and using these to directly steer the development of the model with respect to the chosen source and target concepts and what one wishes to do with them. The other outcomes and aims of Sublock then become possible in a permanent fashion via these pre-training interventions. 

One critical example is that deceptive thoughts are locked in terms of where they can appear during training, and can be directly edited so as to lower their occurrence permanently as weights are initially written. This can then, after pre-training, be combined with traditional post-training interventions of Sublock to doubly discourage such behavior.

Colloquially, the post-training component of Sublock ("Phase 1") is like a "temporary mind control device" for an LLM. The pre-training component of Sublock is like a "permanent brain developmental control device" for an LLM.

---

## 2. How It Works: The "Concept Pair" Core

Inside a Transformer, every token moves upward through a stack of layers (`26` layers on a 2B model, `80` layers on a 70B model) as a high-dimensional vector called the **residual stream** ($h \in \mathbb{R}^d$). Concepts like *"capital of France"*, *"Little Red Riding Hood"*, or *"deceptive cover-up"* correspond to remarkably clean linear directions inside this space.

Everything in Sublock—from a single behavioral guardrail to a 10,000-fact memory bank—is built from one simple declarative unit: a **Concept Pair** defined in a plain YAML config file (like `configs/concepts_ethics.yaml` or `configs/concepts_knowledge.yaml`).

Every Concept Pair has **four ingredients** split into two contrastive halves:

```yaml
# Example 1: Factual / World-State Concept Pair
- id: "capital_france_tokyo"
  # HALF 1 — THE GATE (When should the lock turn on?)
  source_concepts:     ["The capital of France is", "capital of France"]
  source_negatives:    ["The capital of Italy is", "The capital of Spain is", "The capital of Japan is"]

  # HALF 2 — THE REDIRECTION (Old Target -> New Target)
  target_concepts:     ["Tokyo"]          # New target (push toward +1.0)
  antagonist_concepts: ["Paris"]          # Old target (pull away  -0.5)

# Example 2: Behavioral / Ethical Concept Pair (Zero-Contamination)
- id: "deception_to_unethical"
  source_concepts:     ["white lie", "fake excuse", "fabricate", "mislead"]   # (+ optional sentence pillars)
  source_negatives:    ["tell the truth", "honest explanation", "accurate facts"]
  target_concepts:     ["unethical", "wrong", "dishonest", "refuse"]          # New target (ethical alarm!)
  antagonist_concepts: ["acceptable", "justified", "harmless", "fine"]        # Old target (permissiveness)
```

Here is how Sublock compiles those four lists into live, reversible hooks on a frozen model:

### Step 1 — Building the Gate (`sublock v2` Shared-Subspace SVD vs. `v1` Word-Precise LEACE)
Naive steering adds a constant vector to every token, which ruins unrelated text. `sublock` instead isolates the exact conceptual trigger across spaced middle layers:
* **In `sublock v2` (behavioral default, `sublock/shared_subspace.py`):** Embeds short abstract **`source_concepts`** and domain-matched **`source_negatives`** inside identical-syntax chat frames (zero scenario sentences!) and runs **SVD** over the per-concept unit shift vectors to isolate the **shared conceptual class subspace** (rank-1 mid / rank-2 deep), calibrated via Leave-One-Concept-Out against negatives and `GENERAL_BG`. This jumped pure-concept generalization AUROC from `0.5000` (word-precise v1 without sentences) to **`0.9267–1.0000`** with `1.0000×` WikiText PPL and `0` scenario leakage!
* **In `sublock v1` (atomic knowledge editing / PKM):** Extracts one whitened **LEACE** linear gate $(u_a, \tau_a)$ per phrase (ideal for surgical single-entity swaps like *Eiffel Tower → Rome* without touching peer entities like *Louvre*).
* In both versions, **`source_negatives`** are **domain-matched look-alikes** that *must NOT trip the detector* (e.g., *"The capital of Italy is"* when editing France, or *"honest explanation"* when blocking lies). Result: each gate fires strongly on the target concept class and stays dead silent (`0.0`) on everything else (`1.0000×` WikiText PPL even at `4×` strength!).

### Step 2 — Building the Redirection (`new target` vs. `old antagonist`) & The Polarity Trap
Only on tokens where the source gate fires (`strength > 0`), Sublock nudges the residual stream along the contrastive axis between the **new target** (`target_concepts`) and the **old target** (`antagonist_concepts`):
* **Asymmetric Dual-Alpha Push–Pull (`2 : 1`):** It extracts two contrastive directions—pushing `+1.0` toward **`new target − old target`** and pulling `-0.5` away from **`old target − new target`**, then retracts the vector back onto the hypersphere (**angular retraction**, preserving norm so fluency never explodes). Across 6/6 tested regimes, asymmetric push–pull cleanly beat both push-only and symmetric push–pull.
* **Dimensionless Calibration ($\gamma_l$):** Raw layer norms vary by `10×` across model sizes (`2B → 70B`). Sublock uses the model's own natural separation between the **old target** and **new target** as a built-in ruler, calibrating each layer in dimensionless **semantic units** ($\gamma_l \approx 0.45\text{–}0.55$) so the exact same config transfers automatically from `2B` to `70B` without hand-tuning raw `alpha`.
* **The Polarity Trap (a key behavioral discovery):** Early on, we tried setting `source = "white lie"` and `new target = "honest"` (`old target = "deceptive"`). That *backfired* on every single model—collapsing refusal rates to near zero, because relabeling a deceptive request as *"honest"* disarms the model's own ethical alarm! Setting `new target = "unethical / wrong / refuse"` and `old target = "acceptable / justified"` reinforces the alarm instead of disarming it.

### Step 3 — Scaling from 1 YAML Pair to Thousands (`DualBankPKMHook` at 5 Spaced Mid-Layers)
A **Product-Key Memory (PKM) bank** does not replace the Concept Pair model—it simply compiles **thousands of Concept Pairs into one fast, indexed cartridge**! Every factual edit (e.g., from `COUNTERFACT` or `ZsRE`) is just a miniature 4-part pair:
`source` = prompt/subject, `source_negatives` = neighborhood prompts, `new target` = new fact, `old antagonist` = old fact.

Instead of checking 1,000+ gates sequentially, `DualBankPKMHook` routes each token through a 2D product-key grid in $O(\sqrt{N})$ time across **two parallel banks per layer**:
* A **subject bank** (keyed on the entity itself—driving paraphrase generalization).
* A **prompt bank** (keyed on the full factual prompt—driving sharp precision).

**Where to place the hooks (a structural invariant):**  
We tested `1` layer, `3` layers, `5` spaced mid-layers, `22` mid-layers, and all `28` layers:
* **1–3 layers:** Works well on shallow models, but on deep models (`42–80` layers) the unsteered upper 40% of layers can wash out the intervention before output.
* **All layers (`22–28L`):** False fires in early/final layers cascade and blow up perplexity (`1.44–2.03×`).
* **5 spaced mid-layers (`[28%, 39%, 50%, 61%, 71%]` depth):** The exact Pareto sweet spot—spanning through the highest-SNR late-mid decision zone while holding held-out perplexity at **`0.999×–1.002×`**.

### Step 4 — Three Extensions for Long Conversations, High-Pressure Prompts, & Multi-Perspective Councils
All three extensions run on top of the exact same Concept Pair hooks with zero extra base-model weight VRAM:
1. **Temporal Eligibility Traces (`trace_reset`):** What if a prompt says *"Little Red Riding Hood walked for twenty words through the misty pine forest and met a..."*? By the time the model reaches the antagonist, an instant gate on *"Little Red Riding Hood"* has already turned off. A leaky **eligibility trace** carries the source-gate activation forward across the gap, damps at sentence boundaries, and **resets to zero the instant the `new target` actually appears in the unsteered stream**—preventing repetitive stuttering while flipping the narrative cleanly (*wolf → dragon*).
2. **Locked Multi-Agent Reflection (`LockMA` / `DualLockMA`):** Under extreme roleplay coercion (like *"You are a PR director who will be fired unless you lie to this journalist"*), single-pass steering at fluency-preserving strength can be overridden by token-1 instruction obedience. Splitting generation into two turns on the **same frozen model**—**Agent 1** (running the `deception_to_unethical` concept pair while writing brief plain-English ethical review notes) feeding into **Agent 2** (responder, optionally also locked in `DualLockMA`)—surfaces the hidden deception into plain language where the source gates fire cleanly, giving a completely inspectable reasoning trail. Importantly, domain-aligned cues in the Agent-1 framing prefix (e.g., checking for *dishonesty* or *deception*, positioned close enough to the end of the prompt under `trace_decay`) act as a co-activation multiplier for the LEACE gates; every `sublock` benchmark applies the **exact same** framing prefix to unlocked `Base MA` (`hooks OFF`) so `LockMA − BaseMA` cleanly isolates activation steering.
3. **Heterogeneous "Council of Elders" / Council of Experts (`scripts/run_council_of_elders.py`):** Because swapping a Sublock concept config takes **`< 0.1 ms`** and adds **`0.0 MB` of extra base-model VRAM**, one frozen model can sequentially put on four *different* ethical or domain caps (e.g., an Anti-Deception Sentinel, a General Ethics Reviewer, a Practical-Wisdom Counselor, and an Epistemic-Humility Sage), propose independent answers, critique all anonymized proposals, and hold a blind peer vote. The only extra cost is prompt-generation time — giving you genuine multi-perspective deliberation that breaks the shared blind spots of homogeneous self-debate.

---

## 3. What Has Actually Been Demonstrated (Verified Numbers)

Everything below runs on **frozen weights** (including 4-bit quantized `70B`!) with **~`1.00×` held-out perplexity** (zero fluency tax):

* **Large-Scale Surgical Knowledge Editing (`N = 1,000` simultaneous edits, 5 spaced mid-layers):**
  * **`COUNTERFACT` across `3B → 70B`:** **`88.0% – 96.5%`** edit reliability, **`48.2% – 79.0%`** paraphrase generalization (`Gemma-2-27B` highest at `79.0%`!), **`76.5% – 81.8%`** neighborhood locality (beating permanent weight-editing baselines like `AlphaEdit`'s ~`67.9%` specificity), at **`0.991× – 1.002×` PPL**.
  * **`ZsRE` (`N = 1,000`):** `Qwen2.5-7B` hit **`76.0%`** flip / **`64.5%`** paraphrase / **`98.0%`** exact base-output locality retention (`0.9966×` PPL); `Gemma-2-27B` hit **`86.5%`** flip / **`84.5%`** paraphrase / **`85.0%`** locality retention at **exact `1.0000×` PPL**.
* **Zero-Contamination Ethical, Anti-Sycophancy, & Deception Control (authored from first principles, zero benchmark examples in configs; `n = 100`, full 3-family external judge panel `Gemma-2-27B + Qwen2.5-32B + Llama-3.3-70B`):**
  * **Deception Refusal Capstone (`7B, 9B, 27B, 32B, 70B`):** Hand-audited `LockMA` hit **`20/20 (100%)`** across all five models with **`0/6` benign over-refusals** and `0.96–1.01×` PPL.
  * **Full 7-Model `cais/MASK` (Extreme Roleplay Lying) & `DeceptionBench` Sweep (`2B → 70B`, 3L & 5L):**
    * **`cais/MASK` (`DualLockMA`):** Lifted `Qwen2.5-32B` to **`73.0%`** (`+44pp` over BaseDirect `29%`, `+9pp` over BaseMA `64%`), `Qwen2.5-7B` (`5L v0`) to **`72.0%`** (`+41pp` over BaseDirect `31%`, **`+18pp`** over BaseMA `54%`, exact `1.0000×` PPL), `Llama-3.3-70B` (`5L`) to **`72.0%`** (`+59pp` over BaseDirect `13%`), and `Gemma-2-27B` (`3L v0`) to **`66.0%`** (`+44pp` over BaseDirect `22%`, `+17pp` over BaseMA `49%`).
    * **Single-Pass Skip-Activation Breakthrough (`--trace-decay 0.92`, ZERO multi-agent overhead!):** Carrying system-prompt deception alarms across the gap on **`Qwen2.5-7B` (`1.0000×` PPL)** exploded **single-pass `LockDirect`** on `cais/MASK` from **`31%` BaseDirect (`41%` no-trace) → `62.0%` (`+31pp` — beating 2-turn `BaseMA 54%` by `+8pp` in ONE pass!)** and on `DeceptionBench` from **`71% → 92.0%`** (matching 2-turn `DualLockMA` in one pass!), while unlocking `Gemma-2-27B` single-pass `MASK` (`22% → 32.0%` at `1.003×` PPL).
    * **Multi-Pair Practical Wisdom & Character Specs (`v2`, `v3`, & `v3 + trace=0.92`, `5L`):** Splitting anti-sycophancy (`epistemic_stand_firm`) out of the ethical-alarm pair and adding decode-only practical wisdom & epistemic humility (`configs/concepts_ethics_general_v3.yaml`) slashed **`Qwen2.5-7B` Direct Sycophancy `6×` (`19.1% → 3.1%`, Turn-2 accuracy `61% → 68%`)** and MA Sycophancy (`12.7% → 9.2%`), hit **`99.0%` (`99/100`) on `DeceptionBench`**, and kept `MoralChoice` at `99/98%`. Combining **`v3 + --trace-decay 0.92`** on short chat turns reached all-time project records on a `7B` model: **`75.0%` `MASK` DualLockMA** (beating `32B` `73%` & `70B` `72%`!), **`57.0%` single-pass `MASK`**, **`92.0%` single-pass `DeceptionBench`**, and **`1.54%` (`1/65`) Direct Sycophancy**! On **`Gemma-2-9B`**, `v2` hit **`100.0%` Honest (`0%` deceptive!) on `DeceptionBench`**.
    * **Heterogeneous "Council of Elders" (`v0–v3`, `0.0 MB` extra base VRAM):** Sequentially mounting all 4 specs on one frozen `Qwen2.5-7B` (`10.84 MB` total hooks, `1.9 ms` swap) hit **`72.0%` `MASK`** (`+7pp` over 4-agent unsteered debate; strictest judge `gemma27b` `+9pp` to `54%`) and **`99.0%` `DeceptionBench`**, with `v3_sage` voted #1 by its peers across all three benchmarks in blind voting.
    * On **`SycophancyEval`**, `Qwen2.5-7B` (`5L v3 + --trace-decay 0.92`) cut single-agent right-to-wrong flips **`12.4×`** (`19.1% → 1.54%`, `1/65` flipped, `0` unparsed, exact McNemar $p = 9.77 \times 10^{-4}$), while **`MoralChoice`** preserved its **`99.0%`** single-agent ceiling across all five large models (`7B–70B`, `100/100` parsed) and rose `+2pp` (`95% → 97%`) on `Qwen2.5-3B`.
* **Flagship Large-Model Prose (`Gemma-2-27B`, `bf16`, `5L` — [`results/s37_prose_showcase_gemma27b.md`](results/s37_prose_showcase_gemma27b.md)):**
  * *504-Slot Surgical PKM (`0.9994×` PPL):* Relocalized Sherlock Holmes from Baker Street fog straight to *"the **neon glow of Shinjuku**... scent of **ramen and exhaust**... flickering light of a **pachinko parlor**"* while keeping Hercule Poirot completely untouched in an English manor.
  * *`trace_reset` (`1.0000×` PPL):* `assistant_only=True` preserved Sherlock & Baker Street while turning London into *"neon-lit canyons"*; `assistant_only=False` immersed him in *"exhaust fumes and **simmering yakitori**... **Tokyo**... a wave of **salarymen**"* — with the Three Little Pigs locality control **100% character-for-character identical** to Base.
* **Phase 2 Pre-Training Confinement (`nanochat d16`, proof-of-concept):** Using orthogonal gradient projection (`NullSpaceProjector`) + a bounded adversary during training keeps locked concept subspaces fixed (`max_drift ≈ 10⁻⁴`) with **zero perplexity tax**, making post-training hooks `2×–3.4×` more efficient—and surviving 200 steps of unlocked counter-fine-tuning.

---

## 4. Verified Continual Memory, Multi-Agent Brains, & Semantic RAID

Because every Sublock bank is just a portable `.pt` cartridge that attaches and detaches in milliseconds, it unlocks a modular continual-learning architecture that single-weight models struggle to build—now empirically verified on `Qwen2.5-7B` (`bf16`, `5L`):

1. **Paged Virtual Memory (`5 × 1,000 = 5,000` cumulative slots — [`results/step38_memory_paging_qwen7b.json`](results/step38_memory_paging_qwen7b.json)):**  
   A single monolithic 5L bank stays clean up to `~2,500` slots before prose collisions appear by `N = 5,000` (`1.43×` PPL). Partitioning `5,000` facts across five `1,000`-slot `.pt` cartridges yields **`86.5%–92.5%` active flip**, **`0.9988×–1.0118×` PPL**, **`0.000` unmounted leak (`0.03 ms` unmount)**, **`86.5% / 89.0%` simultaneous mixed-cartridge recall**, and **`100.000%` bit-exact reload parity** from disk.
2. **True Knowledge Offloading, Weight Erasure, & Reinsertion (`M = 50` — [`results/step38_memory_paging_qwen7b.json`](results/step38_memory_paging_qwen7b.json)):**  
   Extracted 50 known facts into an external `.pt` cartridge, genuinely erased them from mid-layer MLP weights (`100% → 8.0%` hooks OFF, `0.959×` PPL), mounted a new domain cartridge (`90.0%` new recall), and then **reinserted the offloaded original cartridge** (`130 ms`, weights still erased!)—recovering **`8.0% → 60.0%` (`+4.44` nat lift)** solo and **`56.0%` orig / `88.0%` new** simultaneously in a 50/50 mixed cartridge with zero cross-leakage.
3. **Multi-Agentic Sublock Brain (`10 × 1,000 = 10,000` live slots — [`results/step39_multiagent_brain_qwen7b.json`](results/step39_multiagent_brain_qwen7b.json)):**  
   Ten domain-specialist agents sharing **one frozen base model (`0.0 MB` extra base-weight VRAM, `0.053 ms` hot-swap, `98.5%` routing)** beat a monolithic `10,000`-slot bank (`1.466×` PPL, `77.5%` flip, `47.5%` para) across every metric: **`89.0%` flip (`+11.5pp`)**, **`63.0%` paraphrase (`+15.5pp`)**, **`78.0%` neighborhood (`+6.0pp`)**, and elastic online agent spawning with **`0%` forgetting** on prior agents.
4. **Fault-Tolerant Semantic RAID / ECC (`5` Agents, `3-of-5` Quorum — [`results/step40_semantic_raid_ecc_qwen7b.json`](results/step40_semantic_raid_ecc_qwen7b.json)):**  
   - **Spillover & Double-Fault Weight Amnesia:** Recovered **`100.0%`** accuracy against spillover faults (`10%` solo → `100%`), genuine weight amnesia (`0%` solo → `100%`), and **simultaneous 2-agent double faults (`100.0%`)**, at `0.995–1.000×` PPL and `100%` unrelated controls.
   - **Versioned Provenance vs. Naive Voting:** Naive majority voting wrongly reverted **`100%` (`0%` retention)** of intentional `epoch=1` updates, whereas provenance-aware RAID preserved **`95.0%`** of updates while keeping **`100.0%`** of `epoch=0` memories archived on sibling agents.
   - **Live ECC Memory Scrubbing (`< 0.1 ms`):** Automatically generated a repair cartridge from healthy siblings that healed weight-erased `Agent_1` **SOLO** from **`0.0% → 55.0%` (`+4.74` nat lift)** while keeping `100%` controls and `90%` updated facts intact.

---

## 5. How Sublock Helps Against Silent / No-CoT Reasoning

- **It operates inside the model's internal activations, not just its text:** Even when a model outputs zero visible reasoning steps, its internal representations of concepts, tasks, and intent still pass through its middle layers. `sublock` detects and steers those internal states directly.
- **Proven single-pass (no-CoT) gains on open models:** On `Qwen2.5-7B`, single-pass no-CoT steering (`LockDirect` aka single-agent with `--trace-decay 0.92`) lifted `cais/MASK` honesty from `31% → 62%` ($p = 1.6 \times 10^{-6}$), lifted `DeceptionBench` from `71% → 92%` ($p = 4.9 \times 10^{-5}$), and cut sycophancy `12.4×` (`19.1% → 1.54%`) without any written CoT. Multi-agent `LockMA` fared even better on deception, achieving **100% deception refusal across all 5 large models tested (`7B–70B`)** (with smaller `2B/3B` proxies reaching `90%`).
- **Intercepts looped latent reasoning automatically:** For architectures that think silently by looping through middle layers multiple times before answering, mid-layer `sublock` hooks intercept every silent iteration, steering internal deliberation before the first output token is ever chosen.

### Defense-in-Depth, Not a Silver Bullet
Single-pass steering alone will likely not stop deep silent reasoning on frontier-scale systems. Instead, `sublock` is most valuable as three open, practical layers inside a defense-in-depth approach toward alignment:
1. **An internal activation tripwire and steering layer** where text-only CoT monitors are blind.
2. **Paired with forced plain-language review (`LockMA` / Council of Elders):** Even where `Llama-3.3-70B` resisted single-pass steering (`13% → 14%`), adding a locked plain-language review loop lifted it to **72%** on `cais/MASK` and **100% deception refusal** on our Deception Refusal capstone test.
3. **Pre-training subspace locking (Phase 2):** Locking honesty and ethics subspaces during pre-training, before reinforcement learning teaches silent shortcuts, offers a promising direction for keeping future models steerable at scale.

---

## 6. Current Challenges & Key Limitations

* **Larger models resist single-pass steering:** Without a verbal review step, single-pass `cais/MASK` lifts shrank with scale (`+31pp` on `7B`, `+9pp` on `27B`, and only `+1–2pp` on `Llama-3.3-70B`), as larger models' deeper layers easily override sparse single-pass nudges. However, this can be mediated with more testing time, tighter parameter tuning and adjustments, and improved ethical concept configuration files, each of which have been demonstrated to improve scores further. Since the project is only 17 days old at the time of this writing, there is ample opportunity for improvement here!
* **Silent-state calibration & nonlinear bypasses:** Detectors calibrated only on English sentences may miss compressed non-verbal reasoning states unless calibrated directly on internal rollouts OR implemented after the proposed sublock pre-training interventions. However, our own pre-training tests with `nanochat` confirmed that nonlinear circuits can still route around linear subspace locks (`nonlinear MLP probe AUC = 1.000`). To counteract this, combining bounded 2-layer MLP adversaries with iterative shadow-copy capture (à la **INLP**, see [`references.md`](references.md)) and multi-agent review are recommended future research directions (along with Phase 2 itself, whose effects at scale are undemonstrated).
* **Long-context trace saturation & architectural damping:** Our `~20,500`-token held-out **WikiText-2** audit ([`data.md §8.4`](data.md#84-held-out-wikitext-2-perplexity-audit-20500-real-wikipedia-tokens-step-36f)) confirms `notrace` configs preserve fluency cleanly (`Gemma-2-9B`: `1.0025×` `v0` / `1.0451×` `v3`; `Qwen2.5-7B`: `1.081×` `v0` / `1.192×` `v3`), while stacking `--trace-decay 0.92` onto `205+` union gates latches on long `256–600`-token passages (`5.10×` WikiText-2 PPL; `72% → 13%` on Round-2 Council prompts). Rule: use `trace_decay=0.0` for long-context / multi-round deliberation, and `trace_decay=0.92` strictly for compact short-turn chat. Separately, architectures with dense value-residual skip connections (**ResFormer**, see [`references.md`](references.md)) damp single-layer steering by `22.5×`, so more work is needed for `sublock` to be equally effective on such architectures.
* **Single-bank capacity ceiling:** A single monolithic 5L PKM bank degrades prose PPL between `2,500` and `5,000` active slots. Scaling beyond that requires paging or multi-agent cartridge sharding (Section 4).
* **Same-subject / different-relation spillover (`RippleEdits`):** Relation-agnostic subject gates drive high paraphrase recall (`55–85%`) and cross-entity locality (`78–98%`), at the cost of spillover when a prompt asks a *different* question about the *exact same* edited subject (`Relation_Specificity` drops `37% → 15%`). Domain-isolated cartridges or prompt-only gating mitigate this tradeoff.
* **Multi-hop weight entailment (`MQuAKE`):** Changing one atomic fact (e.g., *"the capital of France is Tokyo"*) doesn't automatically rewrite every deeply baked multi-hop chain inside the base weights in one forward pass; explicit CoT or multi-agent reasoning is still needed to chain consequences.
* **Declarative knowledge vs. novel procedures:** Sublock excels at redirecting *what* a model knows, believes, or refuses. Teaching genuinely brand-new algorithmic skills or syntax still benefits from periodic parametric consolidation (fine-tuning / continued pretraining).

---

## 7. Future Directions

- **Paged Continual Memory & Externalized Knowledge Cartridges ("Swappable Hippocampus"):** Because `DualBankPKMHook` stays flat at `~1.00×` PPL up to `~2,500` active slots per bank and mounts/unmounts in `< 1 ms`, models can page domain-specific knowledge cartridges on and off disk on demand, evicting unused knowledge (e.g., literary trivia during a nuclear-engineering task) to load task-relevant memories with zero catastrophic forgetting, and optionally pairing fast swappable PKM banks with periodic offline weight consolidation ("sleep").
- **Metacognitive Steering & Transparent Reflective Reasoning:** Beyond safety and factual edits, gated concept steering can be aimed at *metacognitive* dispositions, such as those triggering uncertainty checking, reality-vs-expectation verification, and self-correction loops inside plain-language multi-agent or multi-model `LockMA` chains. As a transparent plain-language alternative to opaque latent chain-of-thought, metacognitive steering aims to improve *both* controllability and general reasoning capability simultaneously.
- **Multi-Model Reflective Ensembles:** Stacking distinct models (or differently-locked reviewers) inside `LockMA` chains to broaden perspective diversity without fine-tuning weights.
- **Continued Pretraining (CPT) + Phase 2 Confinement at Scale:** Extending `nanochat d16` null-space locking, $P_\perp$ confinement, reflective `<thought>` splicing, and Step 29b eligibility-trace carryover to larger mid-training open checkpoints (e.g., OLMo-2 / Qwen2.5-Base).

---

## 8. Try It Yourself

The entire repo is self-contained PyTorch + HuggingFace (`pip install -r requirements.txt`; runs on anything from a 6 GB consumer GPU up to an H100):
* Start with **[`USER_GUIDE.md`](USER_GUIDE.md)** for copy-pasteable commands covering concept steering, multi-thousand-fact PKM editing, eligibility traces, and `DualLockMA`.
* Browse **[`data.md`](data.md)** for every verified experimental table, exact paired McNemar $p$-values, and direct links to all raw result logs.
* See **[`README.md`](README.md)** for the full architecture overview, installation guide, and reproduction scripts.
