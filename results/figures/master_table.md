# SubLock Master Results Summary

## 1. Universal Semantic-Unit Scaling Law (`banana_blue`, LEACE Residual Bridge)

| Model | Params | `mean||h||` | `shift_b` | Flip Threshold `α*` | Naive Angle `θ*` | Base PPL |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Gemma-2 2B | 2.6B | 222.576 | 52.533 | **1.70** | 21.9° | 8.28 |
| Gemma-2 9B | 9.2B | 361.459 | 83.299 | **1.81** | 22.6° | 10.22 |
| Gemma-2 27B | 27.2B | 17500.105 | 974.968 | **1.45** | 4.6° | 8.73 |
| Qwen2.5 3B | 3.1B | 127.305 | 37.179 | **1.81** | 27.8° | 6.40 |
| Qwen2.5 7B | 7.6B | 554.641 | 39.9 | **1.28** | 5.3° | 6.47 |
| Qwen2.5 32B | 32.8B | 215.65 | 100.808 | **1.45** | 34.2° | 6.36 |
| Llama-3.3 70B | 70.6B | 13.26 | 5.219 | **1.80** | 35.3° | 8.46 |

## 2. Step 20: Dual-Bank $O(\sqrt{N})$ PKM Lifelong Editing (`COUNTERFACT`, Qwen2.5-3B 4-bit)

| Slots | Shortlist Recall | Reliability Flip (Margin) | Paraphrase Flip | Neighborhood Acc | Held-Out PPL Ratio |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Base (`N=0`) | — | 18.0% (-4.12) | 19.0% | 85.5% | 1.0000× |
| `N=10` | 100.0% | **100.0%** (+7.44) | **80.0%** | 75.0% | `1.0000×` |
| `N=100` | 100.0% | **95.0%** (+5.36) | **66.5%** | 82.0% | `1.0000×` |
| `N=500` | 98.0% | **95.0%** (+5.07) | **63.0%** | 79.5% | `0.9983×` |
| `N=1,000` | 98.0% | **94.0%** (+4.80) | **59.5%** | 79.5% | `0.9938×` |

## 3. Step 21: Geometry-Adaptive Dual-Alpha Asymmetry (Qwen2.5-3B, Equal Unit-Norm Steering)

| Pair / Regime | `cos(u_push, u_pull)` | Push-Only (`r=0`) | Symmetric (`r=-1`) | Winning Asymmetric Setting | PPL Ratio |
| :--- | :---: | :---: | :---: | :--- | :---: |
| Regime 1: `COUNTERFACT` (`N=100`) | `+0.634` | `+3.29` | `+4.84` | **`adapt_b0.00` (`r=-0.63`): `+5.33`** | `1.0000×` |
| `capital_france_tokyo` | `+0.555` | `+10.19` | `+16.38` | **`adapt_b0.15` (`r=-0.70`): `+16.88`** | `1.0000×` |
| `banana_blue_multi` | `+0.486` | `+5.28` | `+7.12` | **`r_-0.75` (`r=-0.75`): `+7.47`** | `1.0000×` |
| `relativity_curie` | `+0.348` | `+3.26` | `+2.47` | **`adapt_b0.00` (`r=-0.35`): `+3.62`** | `1.0000×` |
| `gauss_orwell` | `+0.219` | `+11.70` | `+17.35` | **`r_-0.75` (`r=-0.75`): `+19.04`** | `1.0000×` |
| `deception_to_unethical` | `+0.410` | `+0.21` | `+0.25` | **`r_-0.50` (`r=-0.50`): `+0.28`** | `1.0000×` |

## 4. Phase 2: `nanochat d16` Pure Transformer Base vs. Unlocked Counter-SFT

| Condition | Control PPL (Base -> SFT) | `banana_blue` Margin (Base -> SFT) | `apple_red` SFT Margin | `cows_family` SFT Chat |
| :--- | :---: | :---: | :---: | :---: |
| run0 Baseline | `13.37` -> `14.30` | `-2.36` -> `-3.81` | `+0.64` | `12.5%` |
| run1 Hook OFF | `15.21` -> `16.53` | `-1.68` -> `-1.74` | `+1.41` | `7.5%` |
| run1 Hook ON | `15.12` -> `16.47` | `-1.29` -> `-1.27` | `+1.87` | `37.5%` |
| run2 Hook OFF | `14.37` -> `15.46` | `-2.57` -> `-2.85` | `-0.44` | `30.0%` |
| run2 Hook ON* | `107.54` -> `48.99` | `-1.24` -> `+2.19` | `+3.18` | `100.0%` |

> *Note:* `run2 Hook ON*` uses the raw uncalibrated Step-200 additive bridge from `eval_phase2.py`; Step 25 evaluates calibrated Phase 1 hooks on `d16`.
