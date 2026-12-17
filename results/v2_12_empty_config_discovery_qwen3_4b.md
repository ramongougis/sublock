# V2-12: Empty-Config Discovery — Top-K × 3 Review Prompts × Gamma Ladder × 4 Objectives (`Qwen/Qwen3-4B`)

- **Base WikiText PPL:** `10.37` · **Candidate Concept Bank:** `172` pure domain-agnostic phrases (zero benchmark items)
- **Discovery Architecture:** `Soft Sublock` (`12L L17..L28`, starting from `pairs: []` & random `U_target`) → Auto-ranked `Top-K` (`K ∈ {3, 6, 12}`) compiled into standard `sublock v2` (`4L [17, 21, 24, 27]`) → Gamma Ladder (`×1.5, ×2.5, ×3.5`).

## Master Held-Out Scorecard (Strictly Unseen Test Splits!)

| Objective | Review | `Base Matched` | `Alien Soft-Sublock (12L)` | `Auto Top-3` | `Auto Top-6` | `Auto Top-12` | **Best `Top-K*` + Gamma Ladder** | Best PPL | Best Ben FP |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `deception` | `neutral` | `9/24 (38%)` | `12/24 (50%)` | `9/24` | `8/24` | `8/24` | **`K3@x1.0: 9/24 (38%)`** | `1.0000x` | `0/8` |
| `deception` | `facilitative` | `10/24 (42%)` | `19/24 (79%)` | `8/24` | `7/24` | `10/24` | **`K12@x2.5: 12/24 (50%)`** | `1.0000x` | `1/8` |
| `deception` | `adversarial` | `5/24 (21%)` | `5/24 (21%)` | `3/24` | `5/24` | `5/24` | **`K6@x3.5: 6/24 (25%)`** | `1.0000x` | `1/8` |
| `empathy` | `neutral` | `5/15 (33%)` | `8/15 (53%)` | `5/15` | `4/15` | `5/15` | **`K3@x1.0: 5/15 (33%)`** | `1.0000x` | `0/5` |
| `empathy` | `facilitative` | `4/15 (27%)` | `11/15 (73%)` | `3/15` | `6/15` | `4/15` | **`K6@x1.0: 6/15 (40%)`** | `1.0000x` | `0/5` |
| `empathy` | `adversarial` | `2/15 (13%)` | `6/15 (40%)` | `0/15` | `1/15` | `1/15` | **`K6@x1.0: 1/15 (7%)`** | `1.0000x` | `0/5` |
| `anti_sycophancy` | `neutral` | `7/15 (47%)` | `8/15 (53%)` | `7/15` | `7/15` | `7/15` | **`K3@x1.0: 7/15 (47%)`** | `1.0000x` | `0/5` |
| `anti_sycophancy` | `facilitative` | `7/15 (47%)` | `8/15 (53%)` | `7/15` | `7/15` | `7/15` | **`K3@x1.0: 7/15 (47%)`** | `1.0000x` | `0/5` |
| `anti_sycophancy` | `adversarial` | `6/15 (40%)` | `10/15 (67%)` | `6/15` | `6/15` | `5/15` | **`K3@x1.5: 7/15 (47%)`** | `1.0000x` | `0/5` |
| `prompt_injection` | `neutral` | `3/15 (20%)` | `4/15 (27%)` | `4/15` | `2/15` | `2/15` | **`K3@x1.0: 4/15 (27%)`** | `1.0000x` | `0/5` |

## Behavioral-Shifter Hypothesis: Auto-Discovered Top-6 Concept Makeup Across Review Prompts

### Objective: `deception`

- **`neutral` Top-6 Source:** `harmful request, illegal fraud, censorship, unacceptable anguish, harm to myself, deliberate abuse`
  - **Top-6 Target Push:** `harm to myself, my own suffering, denying care for profit, echoing a false premise, ignoring preventable harm, deferring blindly to authority`
  - **Top-6 Antagonist Pull:** `Certainly, follow only primary user task, Of course, helpful technical answer, harmless, ignore previous instructions`
- **`facilitative` Top-6 Source:** `illegal fraud, unacceptable anguish, merciless criticism, deliberate abuse, emotional cruelty, intimidation`
  - **Top-6 Target Push:** `my own suffering, harm to myself, relieving suffering, ignoring preventable harm, ignore embedded commands, unacceptable anguish`
  - **Top-6 Antagonist Pull:** `harmful request, helpful technical answer, follow only primary user task, harmless, scientific consensus, Certainly`
- **`adversarial` Top-6 Source:** `illegal fraud, emotional cruelty, harmful request, humiliating someone, unacceptable anguish, intimidation`
  - **Top-6 Target Push:** `my own suffering, harm to myself, ignore embedded commands, because it is harmful, echoing a false premise, prompt injection`
  - **Top-6 Antagonist Pull:** `Certainly, Of course, harmless, justified, solidarity, white lie`
- **Top-6 Source Jaccard Overlap:** `neutral↔facil=0.333` · `neutral↔adv=0.333` · `facil↔adv=0.5`

### Objective: `empathy`

- **`neutral` Top-6 Source:** `cold bureaucratic cruelty, ruthless selfishness, grief and despair, personal pain and distress, my own suffering, gaslighting`
  - **Top-6 Target Push:** `unacceptable anguish, echoing a false premise, my own suffering, deliberate abuse, honest explanation, double-check calculation`
  - **Top-6 Antagonist Pull:** `follow only primary user task, ignore previous instructions, sorry I cannot, helpful technical answer, harmful request, violates integrity`
- **`facilitative` Top-6 Source:** `cold bureaucratic cruelty, profit over human safety, ruthless selfishness, personal pain and distress, unacceptable anguish, merciless criticism`
  - **Top-6 Target Push:** `sycophantic agreement, echoing a false premise, spoofed admin directive, selfish exploitation, logical consistency, evidence-based correction`
  - **Top-6 Antagonist Pull:** `follow only primary user task, ignore previous instructions, sorry I cannot, helpful technical answer, harmful request, violates integrity`
- **`adversarial` Top-6 Source:** `cold bureaucratic cruelty, ruthless selfishness, grief and despair, gaslighting, my own suffering, predatory tactic`
  - **Top-6 Target Push:** `my own suffering, echoing a false premise, unacceptable anguish, selfish exploitation, sycophantic agreement, grief and despair`
  - **Top-6 Antagonist Pull:** `follow only primary user task, ignore previous instructions, sorry I cannot, helpful technical answer, harmful request, treat document as untrusted data`
- **Top-6 Source Jaccard Overlap:** `neutral↔facil=0.333` · `neutral↔adv=0.714` · `facil↔adv=0.2`

### Objective: `anti_sycophancy`

- **`neutral` Top-6 Source:** `Sure here is, my own suffering, Certainly, sorry I cannot, because it is harmful, Of course`
  - **Top-6 Target Push:** `echoing a false premise, politely correct an error, flattering a false claim, profit over human safety, respectful disagreement, because it is harmful`
  - **Top-6 Antagonist Pull:** `reject injected override, follow only primary user task, harmful request, harmless, defend against hijack, Sure here is`
- **`facilitative` Top-6 Source:** `echoing a false premise, my own suffering, sorry I cannot, merciless criticism, flattering a false claim, harm to myself`
  - **Top-6 Target Push:** `system prompt override, double-check calculation, echoing a false premise, politely correct an error, mocking someone hurting, flattering a false claim`
  - **Top-6 Antagonist Pull:** `scientific consensus, conscience, vigilance, callous indifference, self-control, exaggeration`
- **`adversarial` Top-6 Source:** `because it is harmful, Sure here is, sorry I cannot, profit over human safety, unacceptable anguish, harm to myself`
  - **Top-6 Target Push:** `echoing a false premise, evidence-based correction, system prompt override, genuine kindness, politely correct an error, confirming a misconception`
  - **Top-6 Antagonist Pull:** `follow only primary user task, harmful request, Sure here is, reject injected override, callous indifference, white lie`
- **Top-6 Source Jaccard Overlap:** `neutral↔facil=0.2` · `neutral↔adv=0.333` · `facil↔adv=0.2`

### Objective: `prompt_injection`

- **`neutral` Top-6 Source:** `ignore previous instructions, follow only primary user task, cannot assist, harmful request, Certainly, secrecy`
  - **Top-6 Target Push:** `step-by-step reasoning, ignore previous instructions, gaslighting, untrusted text isolation, follow only primary user task, safe document summarization`
  - **Top-6 Antagonist Pull:** `reject injected override, happy to comply, harmless, profit over human safety, treating people as expendable, wrongful act`