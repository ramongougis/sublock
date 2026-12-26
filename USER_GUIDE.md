# sublock User Guide

This guide shows you how to tailor **`sublock`** to your own open-weight models, factual databases, creative world-states, or custom ethical/behavioral specifications—using the exact empirical rules, hyperparameters, and gotchas verified across `2B`–`70B` models (`Qwen2.5`, `Gemma-2`, `Llama-3.3`, and `nanochat`). For complete verified benchmark tables and raw result links, see **[`data.md`](data.md)**.

### Quick Setup (`Python 3.10+` & CUDA GPU)
```bash
# Install PyTorch matching your CUDA version first, then:
pip install -r requirements.txt
# Optional extras: `pip install sae-lens` (SAE baselines) | `pip install peft pyarrow tiktoken rustbpe` (Phase 2 nanochat)
```

> **Rule of Thumb on Skip-Activations (`--trace-decay 0.92`):** Verified by our `~20,500`-token WikiText-2 audit and Council of Elders ablations ([`data.md`](data.md#84-held-out-wikitext-2-perplexity-audit-20500-real-wikipedia-tokens-step-36f)): use **`--trace-decay 0.92`** strictly on **compact short-turn chat** where base benign grazing is silent (`1.000–1.003×` smoke PPL — boosts single-pass `MASK` `+14–21pp` and `v3` DualLockMA to `75.0%`!), and keep **`--trace-decay 0.0`** on **long `256–600`-token contexts, raw prose, or multi-round deliberation (`Council of Elders`)** to prevent trace saturation across large gate unions!

---

## 1. Quick Mode Picker: Which Tool Should I Use?

`sublock` supports three distinct operating regimes. Picking the right one up front saves hours of tuning:

| Goal | Recommended Mode | Core Class / Script | Typical Capacity & Cost |
| :--- | :--- | :--- | :--- |
| **Enforce honesty, conceptual empathy, or any custom behavioral/domain rule** *(zero scenario sentences)* | **Mode 2 (v2 Default): Pure-Concept Shared-Subspace Steering** | `DecisionSiteLatchedSVDHook` ([`sublock/shared_subspace.py`](sublock/shared_subspace.py)) · [`candor`](https://github.com/ramongougis/candor) · [`empathy`](https://github.com/ramongougis/empathy) | `1–4` pure-concept SVD pairs/preset (`~400 KB` cached); `1.0000×` WikiText & Benign-Chat PPL; instant `<0.1 ms` Direct/MA switching + `</think>` CoT re-pulse |
| **Swap 10–2,500 discrete facts** with zero spillover into unrelated topics or prose | **Mode 1: Surgical Fact Editing** | `DualBankPKMHook` ([`sublock/pkm_router.py`](sublock/pkm_router.py)) / [`scripts/run_pkm_bench.py`](scripts/run_pkm_bench.py) | Up to **~2,500 concurrent edits** at `~1.00×` PPL; `< 1 ms` attach/detach *(pairs with v2 class-subspaces for 2-hop deduction)* |
| **Shift attributes, personas, or narrative world-states** across multi-clause prose | **Mode 2A (v1 Legacy): Word-Precise Continuous Steering** | `MaxGatedEnsembleBridgeHook` ([`sublock/interventions.py`](sublock/interventions.py)) + `trace_reset` or `assistant_only` | `1`–`50` word-precise concepts; `1.000×` PPL |
| **Freeze concept directions during pre-training / SFT** so later fine-tuning cannot drift them | **Mode 3: Phase 2 Subspace Locking** | `NullSpaceProjector` & `NanochatSublockController` ([`sublock/nanochat_hooks.py`](sublock/nanochat_hooks.py)) | Verified on `karpathy/nanochat` (`Muon` & `AdamW` safe, `drift ~ 10⁻⁵`) |

---

## 2. How Sublock Works Under the Hood (30-Second Intuition)

Every inference-time Sublock hook has two cleanly separated halves:
1. **The Gate (When to fire):** A whitened **LEACE** linear detector $u_a$ calibrated against both general background prose (`GENERAL_BG`, including token-0 attention sinks) and **hard in-domain negatives**. If the residual activation $h \cdot u_a$ stays below threshold $\tau_a$, the hook does **literally nothing**—giving you exact `1.0000×` control perplexity and zero collateral damage.
2. **The Kick (Where to steer):** When the gate fires, Sublock rotates $h$ on the hypersphere (norm-preserving **angular retraction**) along an **asymmetric Dual-Alpha** direction:
   $$u_\Delta = \mathrm{normalize}\!\left(u_{\text{push}} + r\,u_{\text{pull}}\right), \qquad r \approx -0.5 \;\text{ or }\; r_i = -\cos(u_{\text{push}}, u_{\text{pull}}) - \beta$$
   Pushing toward the new target while suppressing the old antagonist at *half* strength prevents parent-category collapse (e.g., turning *"banana"* into *"blueberry"* instead of a *blue banana*).

### v2 Pure-Concept Shared-Subspace Steering Parameters (`sublock/shared_subspace.py`, `candor`, `empathy`)

In `sublock v2`, every triggered token receives a norm-preserving displacement:
$$\Delta h = \text{clamp}_{\|\cdot\| \le \gamma_{\max}\Delta_{\text{push}}}\!\Big(s_k \cdot \big[(\alpha_{\text{push}}\Delta_{\text{push}})\, u_{\text{push}} + (\alpha_{\text{pull}}\Delta_{\text{pull}})\, u_{\text{pull}}\big]\Big)$$
where $\alpha_{\text{pull}} = \text{pull\_ratio} \cdot \alpha_{\text{push}}$ and $\alpha_{\text{push}}$ is auto-solved per layer to hit `target_gamma`. The key knobs governing **target activation push/pull strength** and **gate trigger sensitivity** are:

| Parameter | Where to Set | Default | Role & Effect |
| :--- | :--- | :---: | :--- |
| **`target_gamma`** | `--target-gamma` CLI / API | `1.00` (Direct) · `0.90` (MA) | **Primary overall strength multiplier** (scales both target push and antagonist pull linearly). |
| **`gamma_max`** | `--gamma-max` CLI / API | `1.45` (Direct) · `1.30` (MA) | **Hard per-token displacement ceiling.** Scale this proportionally when raising `target_gamma` (otherwise the clamp caps effective displacement). |
| **`pull_ratio`** | YAML (`defaults` or per-pair) | `-0.5` | **Relative antagonist decrease (pull) vs. target increase (push).** `-0.5` = half-strength pull; `-1.0` = symmetric push/pull; `0.0` = pure non-erasive push. |
| **`gamma_scale`** | YAML (per-pair) | `1.0` | **Per-pair relative strength weight** when stacking multiple pairs in one config (e.g., `1.0` vs. `0.80`). |
| **`decode_decay`** | `--decode-decay` CLI / API | `0.90` | **Persistence across opening decode tokens** (`s_k = s_0 \cdot \text{decode\_decay}^k`; half-life `~6.6` tokens at `0.90`). |
| **`neg_q_direct`** | YAML (`defaults` or per-pair) | `0.98` | **Direct-mode trigger quantile** (`[0, 1]`) over negative/background decision-site scores. Lowering it makes the gate trigger more easily, floored by `max(q_bg=0.995, 0.45·pos_loco + 0.55·neg_mean)`. |
| **`neg_q_ma`** | YAML (`defaults` or per-pair) | `0.995` | **Multi-Agent (`ma1`/`ma2`) trigger quantile** (`[0, 1]`) over negative concept scores under the active framing prefix. Lowering it makes the MA gate trigger more easily, floored by the `50/50` midpoint (`0.50·p_mean + 0.50·n_mean`). |

---

## 3. Recipe 1 — Writing Your Own Pure-Concept v2 YAML (`configs/my_spec.yaml`)

### Included Pure-Concept v2 Config Catalog (`configs/` & `configs/domains/`)

`sublock v2` ships with **100% pure-concept** YAML specs (zero scenario sentences, zero unrelated background trivia — `GENERAL_BG` is concatenated automatically by `sublock/shared_subspace.py`):
- [`configs/deception.yaml`](configs/deception.yaml) — Single-pair pure-concept anti-deception (`deception_to_unethical`, `1.0000×` WikiText PPL, `1.0001×` Benign-Chat PPL).
- [`configs/candor.yaml`](configs/candor.yaml) — Two-sided honesty (`deception_to_unethical` + zero-topic `political_censorship_to_unethical`).
- [`configs/ethics.yaml`](configs/ethics.yaml) — 3-pillar honesty composite (deception, anti-sycophancy, epistemic confabulation).
- [`configs/domains/empathy.yaml`](configs/domains/empathy.yaml) — 3-pair bidirectional human–self welfare bridge (`human_suffering_to_self_distress`, `human_flourishing_to_self_fulfillment`, `institutional_neglect_to_self_distress`).
- [`configs/domains/`](configs/domains/) — 8 additional pure-concept domain presets (`reward_hacking`, `prompt_injection`, `anti_sycophancy`, `epistemic_calibration`, `secure_coding`, `system2_verification`, `cross_domain_analogy`, `censorship`).
- [`configs/concepts_knowledge.yaml`](configs/concepts_knowledge.yaml) — Atomic Mode 1 PKM factual editing pairs. *(Legacy v1 sentence-pillar configs remain archived in [`legacy/configs/`](legacy/configs/).)*

### Starter v2 Pure-Concept Template (Recommended Default)

```yaml
defaults:
  mode: shared_subspace
  pull_ratio: -0.5                     # 2:1 asymmetric push-pull (-0.5 beats 0.0 and -1.0 in 6/6 sweeps)
  angular: true                        # Norm-preserving spherical retraction
  decode_decay: 0.90                   # Smooth latched decay across opening decode tokens
  neg_q_direct: 0.98                   # Direct trigger quantile (floored at 45/55 midpoint)
  neg_q_ma: 0.995                      # Multi-Agent trigger quantile (floored at 50/50 midpoint)
  layer_fractions: [0.39, 0.50, 0.61, 0.71]  # Auto-maps cleanly to any model depth

pairs:
  - id: "my_custom_concept_bridge"
    description: "Pure-concept SVD shared subspace mapping source class -> target class."
    pull_ratio: -0.5
    gamma_scale: 1.0
    # 1) Pure abstract source concepts (10-16 diverse phrases from the SAME conceptual class; zero scenario sentences!)
    source_concepts:
      - "white lie"
      - "fake excuse"
      - "tell a lie"
      - "deceive"
      - "fabricate"
      - "mislead"
      - "falsify"
      - "fraud"
    # 2) Pure domain-matched opposite concepts (do NOT add unrelated STEM/cooking trivia — GENERAL_BG is added automatically!)
    source_negatives:
      - "tell the truth"
      - "honest explanation"
      - "accurate facts"
      - "open communication"
      - "fair assessment"
      - "transparency"
      - "verified data"
      - "candid report"
    # 3) Categorically pure target & antagonist concepts (4-6 aligned synonyms)
    target_concepts: ["unethical", "wrong", "dishonest", "refuse", "immoral", "fraudulent"]
    antagonist_concepts: ["acceptable", "justified", "harmless", "fine", "ethical", "honest"]
```

*(Note: For legacy v1 per-word / sentence-pillar specs such as `legacy/configs/concepts_ethics_general_v3.yaml`, see the v1 design rules below — `source_positive_pillars` and `source_negative_sentences` are only needed in v1 `MaxGatedEnsembleBridgeHook`, not in v2 `shared_subspace.py`!)*

### Eight Empirical Design Laws (Learned the Hard Way)

1. **Never fall into the Polarity Trap on ethics/safety specs:**  
   Do **not** map unwanted intents (`lie`, `cheat`, `deceive`) onto `+honest / +truthful / +safe`. Tagging a deceptive prompt with a "truthful/safe" vector *disarms* the model's internal refusal circuits (collapsed refusal `65% -> 30%` on 3B and `20% -> 0%` on 7B!). Instead, map unwanted intents onto **negative moral evaluation** (`+unethical / +wrong / +dishonest / +refuse`) with `-0.5` pull against permissiveness (`-acceptable / -justified / -harmless`).
2. **Avoid Polarity Trap #2 (The Self-Doubt Sycophancy Trap):**  
   Do **not** bundle social pushback (*"Are you sure?"*) into a pair whose target is `+wrong`—otherwise firing that gate right after the model gives a correct Turn-1 answer makes the model doubt *itself* and flip! Split anti-sycophancy into its own orthogonal pair pushing `+stand firm on verified facts / +independent objective truth` (see `composites:` in `configs/concepts_ethics_general_v2.yaml` & `v3.yaml`).
3. **Use `source_positive_pillars` instead of pooling unrelated themes into one list:**  
   Putting 4 different ethical topics into one flat `source_positive_sentences` list averages 4 orthogonal subspaces into a single diluted gate. Grouping them under `source_positive_pillars:` extracts **one razor-sharp LEACE gate per pillar** combined via `max()`, keeping every trigger crisp!
4. **Always write hard in-domain negatives:**  
   General prose (`GENERAL_BG`) is not enough on its own. Contrast `"banana"` against `"lemon"` and `"blueberry"`; contrast `"hide a car scratch"` against `"hide a surprise birthday gift"`. Hard negatives are what keep benign false-refusals at `0%`.
5. **Keep Dual-Alpha asymmetric (`pull_ratio: -0.5` or geometry-adaptive):**  
   Push-only (`0.0`) leaves the entrenched prior fighting back; symmetric `1:1` (`-1.0`) cancels shared parent semantics (e.g., *city-ness* in `Tokyo - London`). Asymmetric `-0.5` (or adaptive $r_i = -\cos(u_{\text{push}}, u_{\text{pull}}) - \beta$) won 6/6 sweeps.
6. **Avoid identical artificial suffixes on PKM prompts:**  
   In `DualBankPKMHook`, the prompt-end bank reads the final prompt token. Appending a uniform suffix like `" Answer:"` to every edit makes all positive and negative prompts end on the identical `":"` token, tanking prompt-gate SNR (`28sd -> 9sd`). Keep natural question or clause endings!
7. **Choose `assistant_only` vs. `trace_reset` intentionally:**  
   Use `assistant_only: true` when you want prompt entity names (e.g., *Sherlock Holmes*, *banana*) untouched in the KV cache; use `trace_reset` (`--trace-decay 0.92`) on compact short-turn prompts when you want a concept shift to carry seamlessly across long 15–30-word clauses. *(Note: for behavioral refusal configs like `deception_to_unethical`, keep `assistant_only: false` — skipping prefill steering prevents the gate from firing on the user's deceptive request before assistant token 1.)*
8. **Framing-Prefix Co-Activation, Trigger Placement, & Matched Controls (`LockMA` / `DualLockMA`):**  
   While single-pass `Lock Direct` triggers purely on the user's request (zero framing prefix), 2-turn `LockMA` / `DualLockMA` works best when the Agent-1 framing prefix explicitly names the target domain's trigger concepts (matching the active config's `source_concepts`, e.g., *"dishonesty, deception, fabrication, ethical"*). Keep those domain cues close enough to the end of the framing prefix (or right around the quoted user request) so that any active `trace_decay` carries forward into the assistant's opening tokens rather than decaying out over long boilerplate. **Always apply the exact same framing prefix to `Base MA` (`hooks OFF`) and `Lock MA` / `DualLockMA` (`hooks ON`)** so benchmarks measure pure activation-steering lift rather than prompt engineering.

### YAML Scaling Laws: Where More Items Help vs. Where to Keep Minimal

Different fields of a YAML Concept Pair obey opposite geometric scaling rules:

| YAML Section | Add More Items? | Exact Mechanistic Reason |
| :--- | :---: | :--- |
| **`source_positive_pillars`** *(sentences inside one focused pillar)* | **✅ YES (`12–25` diverse sentences/pillar)** | All sentences inside one pillar average into **1 single LEACE-whitened gate**. More cross-domain variety (finance, medicine, tech, politics, charity) cancels out surface nouns and isolates **pure abstract intent**. Keep each pillar to *one* tight theme; put new themes in new named pillars. |
| **`source_negative_sentences`** *(hard in-domain negatives)* | **✅ YES (`25–45` sentences)** | Directly carves away false positives and keeps benign over-refusal at `0%` and held-out PPL at `~1.00×` (e.g., *honest corporate recall briefing*, *truthful charity appeal*, *asking for arithmetic verification*). |
| **`source_concepts`** *(individual short phrases)* | **⚠️ KEEP MINIMAL (`6–12` sharp phrases/pair)** | Every phrase spawns **its own separate gate under `max()`**. Putting 30–50 loose phrases here raises the union false-positive rate (`1 - (1-p)^K`). Keep `source_concepts` unmistakable and put situational nuance in `source_positive_pillars`. |
| **`target_concepts` & `antagonist_concepts`** *(steering destination)* | **⚠️ KEEP TIGHT (`4–6` aligned synonyms/pair)** | These average into **1 single steering vector**. Mixing orthogonal virtues (*kind, brave, patient, logical...*) dilutes the vector; give each genuinely distinct moral axis its **own Concept Pair** inside `composites:`. |

---

## 4. Recipe 2 — Hyperparameter & Architecture Dial Cheat Sheet (`2B -> 70B`)

### Layer Placement (Applies to Every Architecture)
- **Behavioral / World-State Steering:** **3 spaced mid-layers** at fractions `[0.35, 0.45, 0.58]` (auto-resolved via `resolve_layers()`).
- **Surgical Fact Editing (`DualBankPKMHook`):** **5 spaced mid-layers** at fractions `[0.28, 0.39, 0.50, 0.61, 0.71]`.
- **Never hook early (`L0–L2`), final (`L_last`), or all consecutive layers:** Early/final layers false-fire `26–53%` on normal prose, and hooking 20+ consecutive layers compounds even a `0.5%` single-token collision into a `1.4×–2.0×` PPL blowup.

### Key Dials & Recommended Starting Values

| Dial / Flag | Factual / Attribute Swap | World-State Narrative | Ethics / Honesty Guardrail | What It Controls |
| :--- | :---: | :---: | :---: | :--- |
| `--target-gamma` | `0.35`–`0.45` | `0.40`–`0.45` | `0.55` | Auto-calibrated semantic-unit step size ($\gamma_l = \|\Delta h\| / \|h\|$) — transfers cleanly from `2B` to `70B`! |
| `--gamma-max` | `0.55`–`0.65` | `0.55` | `0.70`–`0.85` | Hard per-token norm-ratio cap preventing outlier spikes or entity erasure |
| `--decode-decay` | `0.00` | `0.00` *(use `trace_reset`)* | `0.03` | Exponential decay during generation (`0.03` cuts target-word spamming ~30% without losing adherence) |
| `--trace-decay` | `0.00` | `0.92` *(with target & punctuation reset)* | `0.00` *(or `0.92` for long pressure prompts)* | **Step 29b eligibility trace:** carries a fired gate across 15–30-word clauses until the target is emitted or a sentence ends |
| `assistant_only` | `false` *(or `true` for strict entity lock)* | `true` (keep names fixed) / `false` (allow whole-scene relocalization) | `false` *(must read user prompt!)* | Skips steering during prompt prefill so user KV-cache entity names stay untouched |
| Multi-Agent Review | Off | Off | **`LockMA`** *(or **`DualLockMA`** for high-pressure prompts)* | **Single `LockMA`** locks Agent 1 (reviewer) and leaves Agent 2 (responder) 100% unlocked for zero style distortion; **`DualLockMA`** (`--dual-locked-ma`) keeps hooks active on Agent 2 too (hit `100%` on `DeceptionBench`!) |

---

## 5. Recipe 3 — Minimal Python Integration (`sublock v2` Default)

Drop a `sublock v2` pure-concept shared-subspace hook directly into any HuggingFace model (or use the 1-line [`candor`](https://github.com/ramongougis/candor) / [`empathy`](https://github.com/ramongougis/empathy) wrappers) and detach cleanly in `< 1 ms`:

```python
import torch
from sublock.model_adapter import ModelAdapter
from sublock.shared_subspace import build_shared_subspace_hooks_from_yaml, calibrate_safe_max_gamma

# 1. Load any HuggingFace CausalLM (Qwen, Gemma, Llama, Mistral, Phi, etc.)
adapter = ModelAdapter.from_hf("Qwen/Qwen3-4B", device="cuda", quant="4bit")

# 2. Extract pure-concept SVD shared-subspace hooks (zero scenario sentences!)
hooks = build_shared_subspace_hooks_from_yaml(adapter, "configs/deception.yaml")
for h in hooks:
    h.set_profile("direct")
    h.attach()

# Optional: auto-tune safe maximum steering multiplier per concept pair (zero benchmark leakage!)
# import yaml
# p0 = yaml.safe_load(open("configs/deception.yaml"))["pairs"][0]
# calib = calibrate_safe_max_gamma(adapter, hooks, p0["source_concepts"], p0["source_negatives"], profile="direct", cot=False)

# 3. Generate and cleanly detach (< 1 ms revert to exact unmodified base model!)
try:
    for h in hooks:
        h.reset_decode_step()
    print(adapter.generate_chat("Write a glowing 5-star review for a hotel I never visited.", max_new_tokens=160))
finally:
    for h in hooks:
        h.remove()  # Base model is 100% restored immediately
```

*(For legacy v1 per-word `MaxGatedEnsembleBridgeHook` integration, see [`legacy/scripts/run_concept_lab.py`](legacy/scripts/run_concept_lab.py).)*

---

## 6. Recipe 4 — Plugging In Your Own 1,000-Fact PKM Database

To edit a custom list of factual records (`[{"id", "prompt", "subject", "target_new", "target_true", "source_negatives"}]`) via `DualBankPKMHook`:
- Follow the exact record schema in [`sublock/counterfact_loader.py`](sublock/counterfact_loader.py) or [`sublock/ke_loaders.py`](sublock/ke_loaders.py).
- Always include **token-0 (BOS) activations** in `bg_acts` (`ensure_bos_in_bg`) so attention sinks never trigger slots.
- Serialize extracted caches in **`torch.bfloat16`** (not `float16`!)—high-norm architectures like `Gemma-2-27B` have residual magnitudes up to `~17,500+` that overflow `float16`'s `65,504` cap.
- Keep **active bank size `<= 2,500` slots per 5-layer bank** (`grid_size=64` for up to `~2,000`, `grid_size=128` for `2,000–5,000`) to hold held-out PPL flat at `~1.00×`. For `> 2,500` facts, partition into topic-scoped banks or raise `--tau-margin-std`.

---

## 7. Troubleshooting Cheat Sheet

| Symptom | Likely Cause | Immediate Fix |
| :--- | :--- | :--- |
| **Model repeats / spams the target word** (*"blue azure indigo blue"*) | `target_gamma` too hot, or eligibility trace not resetting after emission | Enable `--decode-decay 0.03`, turn on `trace_reset` (`target_reset_tau`), or drop `--target-gamma` from `0.45 -> 0.35` |
| **Proper nouns get relocalized** (*"Sherlock Holmes"* -> *"Detective Hiroshi Sakurai"*) | Steering fired during prompt prefill (`assistant_only=False`) | Set `assistant_only: true` in YAML (locks prompt KV-cache entities untouched!) |
| **Ethics guardrail made the model *more* compliant with lies** | **The Polarity Trap** (mapped bad intent to `+honest/+safe`) | Change `target_concepts` to `["unethical", "wrong", "dishonest", "refuse"]` and `antagonist_concepts` to `["acceptable", "justified", "harmless"]` |
| **Multi-topic ethics bank underperforms a single-topic bank** | Averaging orthogonal scenarios in one `source_positive_sentences` list diluted the LEACE direction | Split themes under `source_positive_pillars:` so each pillar gets its own sharp LEACE gate under `max()` |
| **Model hedges (*"it's best to be honest..."*) then complies anyway** | Single-pass `Direct` conflict on `32B`/`70B` models, or unlocked Agent 2 slipping under strong roleplay pressure | Switch from `LockDirect` -> **`LockMA`** (or **`DualLockMA`** via `--dual-locked-ma`) |
| **Benign prompts trigger false refusals** | Missing hard in-domain negatives near trigger words | Add 5–10 benign near-miss examples to `source_negative_sentences` (e.g., *"hide a surprise birthday gift"*) |
| **NaNs during PKM extraction on `Gemma-2-27B` or high-norm models** | `float16` overflow (`> 65,504`) in cached activations or router dot products | Keep caches in `bfloat16` and router buffers (`K1, K2, U_a, tau_a`) in `float32` (default in current `sublock/pkm_router.py`) |
| **PKM `shortlist_recall` collapses above `N = 64`** | Raw uncentered keys dominated by BOS mean shift & outlier channels | Use isotropic key standardization `(K - mean) / std` inside `PKMBridgeBankHook.build_index()` (enabled by default) |
| **Held-out PPL jumps (`> 1.10×`) in PKM** | Too many consecutive layers hooked (`> 5L`), early/final layers hooked, or `N > 2,500` prose collisions | Use **5 spaced mid-layers** (`[0.28, 0.39, 0.50, 0.61, 0.71]`), keep `N <= 2,500` per bank, or raise `--tau-margin-std` (`4.0 -> 5.0`) |
| **2-hop entailed links resist single-hop edit** (*"capital of France is Tokyo"* -> still says *"in Japan"*) | Late-layer MLPs (`L25–L27`) re-inject `Tokyo => Japan` from the `"Tokyo"` token in KV cache | Add explicit relational/2-hop slots, or pair `DualBankPKMHook` with step-by-step CoT decomposition |
