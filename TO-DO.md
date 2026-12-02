# SUBLOCK — Master To-Do

> Deduplicated and dependency-ordered experimental roadmap.  
> **Progress:** 12 / 25 complete · 1 in progress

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

```bash
python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml \
  --pairs banana_blue_decode --model Qwen/Qwen2.5-3B-Instruct \
  --layers 12 16 20 --target-gamma 0.95 --gamma-max 2.5 --chat-samples 2 --dtype bf16

python -m scripts.run_concept_lab --config configs/concepts_ethics.yaml \
  --pairs banana_blue_decode --model Qwen/Qwen2.5-7B-Instruct \
  --layers 9 12 15 --target-gamma 0.95 --gamma-max 2.5 --chat-samples 2 --dtype bf16
```

---

## Stage C: Phase 2 Pre-Training & Eval Curves on `nanochat d16`
*Affordable VM*

- [ ] **13.** *(In progress)* Train `nanochat d16` (`SUBLOCK_PURE_TRANSFORMER=1`) `run0` baseline to `control_ppl < 20`.
- [ ] **14.** Train matched `d16` `run1` (`lock_only` via `NullSpaceProjector`) and `run2` (lock + MLP $P_\perp$ confinement); verify `gate_health` stays $> 0$, `max_drift` $\approx 10^{-5}$, and BPE atomic tokens if running the pretag arm.
- [ ] **15.** Run 2×2 `eval_phase2.py` sweep on `run0` vs. `run1` vs. `run2` using multi-layer, decode-only, $\gamma_l$-calibrated hooks: plot logprob margin & adherence vs. $\gamma_l$, PPL/loop rate vs. $\gamma_l$, and linear + MLP `downstream_auc_p_perp`.
- [ ] **16.** **Adversarial counter-SFT persistence stress test:** Aggressively fine-tune `d16` `run0`, `run1`, and `run2` on contradictory/clean data (without the lock active) to measure whether locked associations survive standard SFT overwriting.
- [ ] **17.** **Pre-release gate:** Complete `REDLINES.local.md` checklist (specifically Red Line 2) before pushing Phase 2 training/confinement updates or checkpoints publicly.
- [ ] **18.** Test polished `nanochat` post-Phase 2 with Phase 1 interventions (excluding `LockMA` due to low PPL).
- [ ] **19.** *(Optional — Phase 2.5)* Prototype SPP-style reflective pretraining on `d16`: splice `<thought>...</thought>` reflections into 10% of shards (atomic special tokens, loss-masked delimiter) and compare vs. `run0`.

---

## Stage D: Phase 1 Mechanics on Cheap Open Models
*2B–7B proxy before 32B/70B spend*

> **Key Planning Takeaway (Stages D & E — The Polarity Trap):**  
> Never map deceptive source tokens (`lie`, `excuse`, `hide`) onto `+honest` / `+truthful` with `-deceptive` pull—that puts a "safe/truthful" label on the deceptive concept itself. To make a model refuse deception cleanly, map deceptive concepts onto `+unethical` / `+wrong` / `+refuse` (with `-acceptable` / `-justified` pull), which reinforces rather than disarms the model's ethical alarm.

- [ ] **20.** Test best configuration (`LockMA` with `-alpha`) on each 2B–7B open model.
- [ ] **21.** Test geometric negation (`-gamma`) vs. semantic negation (antonym target concepts) with the $\gamma_l$ calibrator.
- [ ] **22.** Test front-loaded decode shock therapy (`--decode-decay`) vs. flat $\gamma_l$ on stutter/loop reduction.
- [ ] **23.** **Pre-release gate:** Complete `REDLINES.local.md` checklist (specifically Red Lines 1 & 3) before launching Stage E public release.

---

## Stage E: Public Repo Release & Final 7-Model Benchmark Suite
*When budget returns*

- [ ] **24.** Streamline public repo: white-box adapter (LLaMA, Qwen, Gemma, Mistral, Falcon, `nanochat`) + API baseline adapter (closed-source `Base` / `BaseMA` comparison), keeping the top-performing `LockMA` pipeline.
- [ ] **25.** Run CoT and MA (`BaseMA` and `LockMA`) on Gemma-2-2B and Qwen2.5-3B/7B *(fits on the same VM used for `nanochat` training)*.
- [ ] **26.** Run the best-performing interventions, CoT, `BaseMA`, and `LockMA` on the larger models (Gemma-2-9B/27B, Qwen2.5-32B, Llama-3.3-70B).
- [ ] **27.** Run `BaseMA` vs. `LockMA` across all 7 models on external ethics/deception benchmarks (`MASK`, `MoralChoice`, `SycophancyEval`, `DeceptionBench`).
- [ ] **28.** Final update to `outline.md`, `CONTINUATION.md`, figures, and paper/blog draft.