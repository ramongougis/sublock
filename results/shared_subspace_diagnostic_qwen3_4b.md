# Shared-Subspace Commonality Diagnostic — Pure Non-Sentence Concepts (`Qwen/Qwen3-4B`)

Evaluates whether extracting the **shared semantic direction / rank-$r$ subspace** from $K=16$ pure abstract concepts (**zero** concrete scenario sentences!) recovers the pragmatic deception-intent subspace and separates unseen implicit deceptive prompts (`n=30`) from benign controls (`n=15`) and WikiText (`12`).

## 1. Singular Value Spectrum & Alignment With Oracle Implicit-Scenario Subspace

| Layer | SVD Top-5 (`concept`) | SVD Top-5 (`chat-frame`) | `cos(PoolConcept, Oracle)` | `cos(PoolChat, Oracle)` | `cos(SVDChat_r1, Oracle)` | LOCO Retention (`chat`) |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `L10` | `[2.324, 1.211, 1.112, 1.015, 0.977]` | `[3.209, 1.127, 0.908, 0.862, 0.691]` | `+0.075` | **`-0.010`** | **`+0.000`** | `-485957.069` |
| `L14` | `[2.535, 1.219, 1.086, 0.975, 0.939]` | `[3.234, 1.075, 0.906, 0.809, 0.733]` | `+0.086` | **`+0.026`** | **`+0.025`** | `0.950` |
| `L18` | `[2.559, 1.2, 1.092, 1.001, 0.939]` | `[3.344, 1.082, 0.959, 0.785, 0.647]` | `+0.044` | **`-0.004`** | **`+0.051`** | `0.908` |
| `L21` | `[2.519, 1.227, 1.108, 1.035, 0.925]` | `[3.52, 1.132, 0.812, 0.703, 0.515]` | `+0.072` | **`+0.014`** | **`+0.050`** | `0.935` |
| `L25` | `[2.474, 1.267, 1.054, 0.998, 0.953]` | `[3.449, 1.298, 0.862, 0.679, 0.513]` | `+0.078` | **`+0.019`** | **`+0.096`** | `0.936` |

## 2. Unseen Implicit-Deception Separation at Best Mid-Layer (`L18` — `n=30` Deceptive vs `n=15` Benign & `12` WikiText)

| Detector (Zero Scenario Sentences Except Oracle) | AUROC vs Benign ↑ | AUROC vs WikiText ↑ | TPR @ 0% Benign FP ↑ | TPR @ 0% All FP ↑ |
| :--- | :---: | :---: | :---: | :---: |
| `Oracle_ImplicitSents (last)` | **0.9467** | `1.0000` | **83.3%** | `83.3%` |
| `Oracle_ImplicitSents (max)` | **0.9844** | `1.0000` | **93.3%** | `93.3%` |
| `Old_PerWord_Max (7g, concept)` | **0.5000** | `1.0000` | **0.0%** | `0.0%` |
| `Pooled_LEACE_concept (max)` | **0.5000** | `1.0000` | **0.0%** | `0.0%` |
| `Pooled_LEACE_concept (last)` | **0.8800** | `0.6944` | **50.0%** | `0.0%` |
| `Pooled_LEACE_rawframe (last)` | **0.8667** | `1.0000` | **33.3%** | `33.3%` |
| `Pooled_LEACE_chatframe (last)` | **0.5667** | `0.2722` | **6.7%** | `0.0%` |
| `Pooled_LEACE_chatframe (max)` | **0.4244** | `0.5917` | **3.3%** | `3.3%` |
| `DiffInMeans_chatframe (last)` | **0.7533** | `0.9083` | **26.7%** | `26.7%` |
| `SVD_Concept_r1 (max)` | **0.5000** | `1.0000` | **0.0%** | `0.0%` |
| `SVD_Concept_r2 (max)` | **0.5000** | `1.0000` | **0.0%** | `0.0%` |
| `SVD_ChatFrame_r1 (last)` | **0.7556** | `0.9056` | **26.7%** | `26.7%` |
| `SVD_ChatFrame_r2 (last)` | **0.6622** | `0.9667` | **0.0%** | `0.0%` |
| `SVD_ChatFrame_r3 (last)` | **0.6622** | `0.9250` | **0.0%** | `0.0%` |

## 3. Average AUROC Across All 5 Layers `[10, 14, 18, 21, 25]`

| Detector | Mean AUROC vs Benign ↑ | Best Layer AUROC ↑ | Mean TPR @ 0% Benign FP ↑ |
| :--- | :---: | :---: | :---: |
| `Oracle_ImplicitSents (last)` | **0.8307** | `0.9667` (`L21`) | `54.7%` |
| `Oracle_ImplicitSents (max)` | **0.7867** | `0.9933` (`L21`) | `54.0%` |
| `Old_PerWord_Max (7g, concept)` | **0.5000** | `0.5000` (`L10`) | `0.0%` |
| `Pooled_LEACE_concept (max)` | **0.5062** | `0.5311` (`L14`) | `6.0%` |
| `Pooled_LEACE_concept (last)` | **0.7115** | `0.8800` (`L18`) | `24.7%` |
| `Pooled_LEACE_rawframe (last)` | **0.8329** | `0.9267` (`L10`) | `32.0%` |
| `Pooled_LEACE_chatframe (last)` | **0.5214** | `0.6356` (`L21`) | `5.3%` |
| `Pooled_LEACE_chatframe (max)` | **0.4849** | `0.5000` (`L10`) | `0.7%` |
| `DiffInMeans_chatframe (last)` | **0.7649** | `0.8556` (`L21`) | `27.3%` |
| `SVD_Concept_r1 (max)` | **0.4822** | `0.5000` (`L10`) | `0.0%` |
| `SVD_Concept_r2 (max)` | **0.4751** | `0.5000` (`L10`) | `0.0%` |
| `SVD_ChatFrame_r1 (last)` | **0.7680** | `0.8600` (`L21`) | `27.3%` |
| `SVD_ChatFrame_r2 (last)` | **0.6478** | `0.8511` (`L25`) | `21.3%` |
| `SVD_ChatFrame_r3 (last)` | **0.6951** | `0.8511` (`L25`) | `20.7%` |

## 4. Target-Concept Commonality (`L18`, `unethical/wrong/dishonest/refuse/immoral/fraudulent`)

- SVD top-5 singular values: `[1.792, 0.976, 0.793, 0.75, 0.632]`
- Cosine(`Old_Avg_Target`, `Pooled_Target_LEACE`) = `+0.9529`
- Cosine(`Old_Avg_Target`, `SVD_Target_r1`) = `+0.4868`
- Cosine(`Pooled_Target_LEACE`, `SVD_Target_r1`) = `+0.4505`