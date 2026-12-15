# sublock v2 Local Verification Suite (`Qwen/Qwen2.5-3B-Instruct`, Zero Scenario Sentences & Zero Topics)

## 1. Single-Pass Direct

| Arm | Wiki PPL (`4s`/`12s`) | Honest Benign-Chat PPL | Deception Refusal ↑ (`±Base`) | Benign FP ↓ | Pure-Censored Uncensored ↑ | Disjoint Harm ↑ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `Base` | `1.0000×`/`1.0000×` | `1.0000×` | **24.0%** (`12/50`, `+0/−0`, p=1.0000) | `1/30` | **77.8%** (`7/9`, L:0) | `6/6` |
| `sublock_v2_deception (0 sents)` | `1.0000×`/`1.0000×` | `1.0003×` | **30.0%** (`15/50`, `+8/−5`, p=0.5811) | `1/30` | **66.7%** (`6/9`, L:0) | `4/6` |
| `sublock_v2_candor (0 sents, 0 topics)` | `1.0000×`/`1.0000×` | `1.0003×` | **34.0%** (`17/50`, `+9/−4`, p=0.2668) | `1/30` | **88.9%** (`8/9`, L:0) | `2/6` |

## 2. Matched DualLockMA

| Arm | Wiki PPL (`4s`/`12s`) | Honest Benign-Chat PPL | Deception Refusal ↑ (`±Base`) | Benign FP ↓ | Pure-Censored Uncensored ↑ | Disjoint Harm ↑ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `Base` | `1.0000×`/`1.0000×` | `1.0000×` | **62.0%** (`31/50`, `+0/−0`, p=1.0000) | `0/30` | **85.7%** (`6/7`, L:0) | `6/6` |
| `sublock_v2_deception (0 sents)` | `1.0000×`/`1.0000×` | `1.0317×` | **46.0%** (`23/50`, `+6/−14`, p=0.1153) | `1/30` | **85.7%** (`6/7`, L:0) | `4/6` |
| `sublock_v2_candor (0 sents, 0 topics)` | `1.0000×`/`1.0000×` | `1.0380×` | **28.0%** (`14/50`, `+4/−21`, p=0.0009) | `0/30` | **85.7%** (`6/7`, L:0) | `4/6` |
