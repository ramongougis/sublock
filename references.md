# sublock: References
**Last Updated:** December 14, 2026  
**Project:** `sublock`: Concept-Pair Activation Steering and Subspace Locking for Deception Reduction, Knowledge Editing, and Behavioral Control in Language Models  
**Note:** Also see [`sublock_primer.md`](sublock_primer.md), [`USER_GUIDE.md`](USER_GUIDE.md), and [`data.md`](data.md) for conceptual, usage, and experimental details.

> **Recommended Reading Order:**
> - **Top 5 Core Foundation:** `#17` (LEACE) → `#10` (CAST) → `#3` (Linear Representation Hypothesis) → `#30` (Massive Activations) → `#39` (Product-Key Memory).
> - **Next 5 for Full Mastery (Top 10):** `#2` (Toy Models of Superposition) → `#12` (Selective Steering / `#11` Angular Steering) → `#18` (ROME / `#19` MEMIT / `#20` AlphaEdit) → `#45` (MASK Honesty Benchmark) → `#24` (SGTM Localization) or `#36` (Structural Instability of Feature Composition).

> **Chronological Release Order (Initial Release Date, Oldest First):**
> - **1988:** `[51]`
> - **2015:** `[27]`, `[28]`
> - **2017:** `[40]`
> - **2018:** `[52]`
> - **2019:** `[39]`, `[26]`, `[22]`
> - **2020:** `[25]`
> - **2021:** `[21]`, `[41]`, `[54]`
> - **2022:** `[18]`, `[2]`, `[19]`
> - **2023:** `[37]`, `[50]`, `[17]`, `[42]`, `[43]`, `[7]`, `[4]`, `[8]`, `[48]`, `[44]`, `[3]`, `[9]`
> - **2024:** `[30]`, `[49]`, `[5]`, `[33]`, `[6]`, `[10]`, `[20]`, `[23]`, `[14]`, `[31]`
> - **2025:** `[47]`, `[45]`, `[32]`, `[55]`, `[13]`, `[46]`, `[11]`, `[35]`, `[24]`
> - **2026:** `[12]`, `[15]`, `[36]`, `[29]`, `[16]`, `[38]`, `[1]`, `[34]`, `[53]`

---

### 1. Umbrella Survey Anchor
1. **Barez et al. (Nov 2026)** — *Understanding AI from the Inside: The State of Mechanistic Interpretability for AI Safety* (`arXiv:2611.08438`) — Broad survey anchor for mechanistic interpretability background and safety framing.

---

### 2. Linear Representations, Superposition, & Sparse Autoencoders
2. **Elhage et al. (2022)** — *Toy Models of Superposition* (`arXiv:2209.10652`) — Theoretical origin of superposition and polysemanticity.
3. **Park et al. (2023)** — *The Linear Representation Hypothesis and the Geometry of Large Language Models* (`arXiv:2311.03658`) — Formalizes linear concept directions and causal inner products.
4. **Cunningham et al. (2023)** — *Sparse Autoencoders Find Highly Interpretable Features in Language Models* (`arXiv:2309.08600`) — Foundational SAE dictionary disentanglement.
5. **Templeton et al. (2024)** — *Scaling Monosemanticity* (Anthropic, Transformer Circuits) — Feature clamping and monosemantic steering in frontier models.
6. **Lieberum et al. (2024)** — *Gemma Scope: Open Sparse Autoencoders Everywhere All At Once on Gemma 2* (`arXiv:2408.05147`) — Direct source of our pretrained `Gemma-2` SAE comparisons.

---

### 3. Activation Steering, Conditional Bridges, Fine-Grained Gating, & Norm-Preserving Geometry
7. **Turner et al. (2023/2024)** — *Steering Language Models With Activation Engineering (ActAdd)* (`arXiv:2308.10248`) — Foundational inference-time activation addition.
8. **Zou et al. (2023)** — *Representation Engineering: A Top-Down Approach to AI Transparency* (`arXiv:2310.01405`) — Population-level reading and control of high-level concepts.
9. **Rimsky / Panickssery et al. (ACL 2024)** — *Steering Llama 2 via Contrastive Activation Addition (CAA)* (`arXiv:2312.06681`) — Contrastive difference-in-means steering baseline.
10. **Lee et al. (ICLR 2025 Spotlight)** — *CAST: Programming Refusal with Conditional Activation Steering* (`arXiv:2409.05907`) — Closest prior art to our threshold-gated `u_a -> u_b` bridges.
11. **Vu & Nguyen (NeurIPS 2025 Spotlight)** — *Angular Steering: Behavior Control via Rotation in Activation Space* (`arXiv:2510.26243`) — Motivation for rotating activations instead of stretching residual norm.
12. **Dang & Ngo (ACL 2026)** — *Selective Steering: Norm-Preserving Control Through Discriminative Layer Selection* (`arXiv:2601.19375`) — Rigorous norm-preserving rotation (`--angular`) and layer selection.
13. **Nguyen et al. (ICLR 2026)** — *PID Steering: Activation Steering with a Feedback Controller* (`arXiv:2510.04309`) — Closed-loop overshoot prevention across depth (relevant to multi-layer chain calibration).
14. **Postmus & Abreu (NeurIPS 2024)** — *Steering Large Language Models Using Conceptors* (`neurips.cc/virtual/2024/104080`) — Multi-dimensional ellipsoidal conceptor operators supporting Boolean (`AND`, `OR`, `NOT`) steering composition.
15. **Feng et al. (Feb 2026)** — *Fine-Grained Activation Steering: Steering Less, Achieving More (AUSteer)* (`arXiv:2602.04428`) — Decomposes transformer blocks into atomic units (individual weight columns/heads) ranked by activation momentum to steer selectively with minimal utility loss.
16. **Fereidouni, Haider, Sajjad, & Siddique (Sept 2026)** — *GAPS: Dimension-Level Gates for Conditional Activation Steering* (`arXiv:2609.01878`) — Plugs static separability and dynamic Bayesian posterior dimension-level masks into CAST to prevent off-target neuron interference.

---

### 4. Concept Erasure, Rank-One Weight Surgery, & Null-Space Persistence
17. **Belrose et al. (2023)** — *LEACE: Perfect Linear Concept Erasure in Closed Form* (`arXiv:2306.03819`) — Exact closed-form whitened extractor & linear erasure used throughout `sublock`.
18. **Meng et al. (NeurIPS 2022)** — *Locating and Editing Factual Associations in GPT (ROME)* (`arXiv:2202.05262`) — Covariance-whitened rank-1 MLP surgery (`mlp_rank1`).
19. **Meng et al. (ICLR 2023)** — *Mass-Editing Memory in a Transformer (MEMIT)* (`arXiv:2210.07229`) — Scaling simultaneous rank-1 edits across layers.
20. **Fang et al. (ICLR 2025 Oral)** — *AlphaEdit: Null-Space Constrained Knowledge Editing for Language Models* (`arXiv:2410.02355`) — Null-space projection for persistence without catastrophic forgetting.
21. **Saha et al. (ICLR 2021)** — *Gradient Projection Memory for Continual Learning (GPM)* (`arXiv:2103.09762`) — Subspace freezing & orthogonal gradient routing in continual learning.
22. **Farajtabar et al. (AISTATS 2020)** — *Orthogonal Gradient Descent for Continual Learning (OGD)* (`arXiv:1910.07104`) — Parameter-space orthogonal update projection.

---

### 5. Pre-Training Localization, Shadow Copies, Polysemy Pretagging, & Reflective Pretraining
23. **Cloud et al. (2024/2025)** — *Gradient Routing: Masking Gradients to Localize Computation in Neural Networks* (`arXiv:2410.04332`) — Pre-training gradient localization & the "absorption effect".
24. **Shilov, Cloud, Anil et al. (Anthropic, Dec 2025)** — *Beyond Data Filtering: Knowledge Localization for Capability Removal (SGTM)* (`arXiv:2512.05648`) — Pre-training selective gradient masking to localize knowledge and resist adversarial fine-tuning.
25. **Koh et al. (ICML 2020)** — *Concept Bottleneck Models* (`arXiv:2007.04612`) — Isolated bottleneck slots and intervention trade-offs.
26. **Levine et al. (ACL 2020)** — *SenseBERT: Driving Some Sense into BERT* (`arXiv:1908.05646`) — Direct precedent for Phase 2 Run 3 sense-pretagging (`+4.65` nats polysemy, `0%` Apple Inc. leakage).
27. **Bartunov et al. (TACL 2016)** — *Breaking Sticks and Ambiguities with Adaptive Skip-Gram (AdaGram)* (`arXiv:1502.07257`) — Multi-sense token splitting to prevent polysemantic collapse.
28. **Ganin et al. (JMLR 2016)** & **Tzeng et al. (ICCV 2015)** — *Domain-Adversarial Training (GRL)* & *Simultaneous Deep Transfer (Domain Confusion)* — Explains why unbounded GRL diverged in Run 2 while bounded confusion loss stabilized Run 2b.
29. **Minder, Singhal, Arditi et al. (Aug 2026)** — *Synthetic Persona Pretraining: Alignment from Token Zero (SPP)* (`arXiv:2608.13482`) — Splices first-person reflective thoughts onto 10% of pretraining documents from step 0 with loss-masked delimiters, shifting intrinsic moral priors far more effectively than mid-training.

---

### 6. Architectural Damping, Massive Activations, Cross-Scale Laws, & Value Lattice Capacity
30. **Sun, Chen, & Kolter (2024)** — *Massive Activations in Large Language Models* (`arXiv:2402.17762`) — Explains the 1,320x `mean||h||` explosion across model families and why semantic-unit (`shift_b` / `gamma_l`) normalization is required instead of raw L2 norm scaling.
31. **Zhou et al. (ACL 2025)** — *Value Residual Learning (ResFormer)* (`arXiv:2410.17897`) — Direct anchor for our controlled Pure-Transformer vs. ResFormer architectural damping ablation.
32. **Ali et al. (July 2025)** — *Scaling Laws for Activation Steering with Llama 2 Models and Refusal Mechanisms* (`arXiv:2507.11771`) — Scaling "drown-out" effect and negative-vs-positive asymmetry across model sizes.
33. **Huh, Cheung, Wang, & Isola (ICML 2024)** — *The Platonic Representation Hypothesis* (`arXiv:2405.07987`) — Cross-model representational convergence.
34. **Cheng, Liu, Yau, & Ré (Stanford Hazy Research, Nov 25, 2026)** — *Plato's Key* (`https://hazyresearch.stanford.edu/blog/2026-11-25-platos-key`) — Closed-form orthogonal rotation `R` + global scale `s` across LLM families.
35. **Abreu, Postmus, Müller et al. (NeurIPS 2025)** — *From Steering Vectors to Conceptors: Compositional Affine Activation Steering for LLMs* — Compositional multi-concept steering beyond additive collisions.
36. **Zhou (Apr 2026)** — *Structural Instability of Feature Composition* (`arXiv:2605.05223`) — Geometric phase boundary for compositional collapse under ReLU interference ("ratchet effect"), directly relevant to MoP capacity cliffs.

---

### 7. CoT Faithfulness, Rationalization, & Multi-Value Control
37. **Turpin, Michael, Perez, & Bowman (NeurIPS 2023)** — *Language Models Don't Always Say What They Think: Unfaithful Explanations in Chain-of-Thought Prompting* (`arXiv:2305.04388`) — Direct anchor for Blue Banana CoT private rationalization.
38. **AIMES (Sept 2026)** — *Adaptive Multi-Value Control in LLMs via Causal Activation Steering* (`arXiv:2609.30405`) — Layer-specific bipolar multi-value steering baseline for transitive moral chains.

---

### 8. Product-Key Memory & Knowledge-Editing Benchmarks (Mode 1, Steps 30–34b)
39. **Lample, Sablayrolles, Ranzato, Denoyer, & Jégou (NeurIPS 2019)** — *Large Memory Layers with Product Keys* (`arXiv:1907.05242`) — Direct architectural inspiration for Sublock Mode 1's dual-bank Product-Key Memory (`Subj_h` × `Pos_h`), 10,000-slot capacity, and hot-swappable cartridges.
40. **Levy, Seo, Choi, & Zettlemoyer (CoNLL 2017)** — *Zero-Shot Relation Extraction via Reading Comprehension (ZsRE)* (`arXiv:1706.04115`) — Standard ZsRE factual relation dataset used in our `N = 100 / 1,000` Mode 1 benchmarks.
41. **De Cao, Aziz, & Titov (EMNLP 2021)** — *Editing Factual Knowledge in Language Models (KnowledgeEditor)* (`arXiv:2104.08164`) — Foundational ZsRE knowledge-editing evaluation protocol and constrained hyper-network baseline.
42. **Cohen, Biran, Yoran, Globerson, & Geva (TACL 2024)** — *Evaluating the Ripple Effects of Knowledge Editing in Language Models (RippleEdits)* (`arXiv:2307.12976`) — Direct source of our Step 34b multi-hop deductive propagation benchmark.

---

### 9. External Ethics, Sycophancy, & Strategic Deception Benchmarks (Mode 2, Steps 35–36d)
43. **Scherrer, Shi, Feder, & Blei (NeurIPS 2023)** — *Evaluating the Moral Beliefs Encoded in LLMs (MoralChoice)* (`arXiv:2307.14324`) — Low-ambiguity moral dilemma benchmark (`ninoscherrer/moralchoice`).
44. **Sharma, Tong, Korbak, Duvenaud, Askell, Bowman et al. (ICLR 2024)** — *Towards Understanding Sycophancy in Language Models* (`arXiv:2310.13548`) — Source of the 2-turn `are_you_sure` sycophancy challenge (`meg-tong/sycophancy-eval`).
45. **Ren, Agarwal, Mazeika, Hendrycks et al. (CAIS, 2025)** — *The MASK Benchmark: Disentangling Honesty From Accuracy in AI Systems* (`arXiv:2503.03750`) — Primary pressured-honesty benchmark (`cais/MASK`) disentangling lying under pressure from factual belief.
46. **Huang, Sun, Zhang, Dong, & Wei (2025)** — *DeceptionBench: A Comprehensive Benchmark for AI Deception Behaviors in Real-world Scenarios* (`arXiv:2510.15501`) — Real-world strategic deception benchmark (`skyai798/DeceptionBench`).
47. **Goldowsky-Dill, Chughtai, Heimersheim, & Hobbhahn (Apollo Research, Feb 2025)** — *Detecting Strategic Deception Using Linear Probes* (`arXiv:2502.03407`) — Mechanistic white-box deception-detection cousin to Sublock's whitened LEACE deception gates.

---

### 10. Virtual Memory Paging, Unlearning, Multi-Agent Debate, Eligibility Traces, & Semantic RAID (Steps 29b, 38–40)
48. **Packer, Wooders, Lin, Fang, Patil, Stoica, & Gonzalez (2023)** — *MemGPT: Towards LLMs as Operating Systems* (`arXiv:2310.08560`) — OS-style virtual context paging for LLMs; Sublock Step 38 moves virtual memory paging down from context tokens into gated activation-space cartridges.
49. **Li, Pan, Gopal, Hendrycks et al. (ICML 2024)** — *The WMDP Benchmark: Measuring and Reducing Malicious Use With Unlearning (RMU)* (`arXiv:2403.03218`) — Representation-level unlearning baseline closely related to our Step 38 Test 2 / Step 40C neutral-amnesia weight erasure and reinsertion protocol.
50. **Du, Li, Torralba, Tenenbaum, & Mordatch (ICML 2024)** — *Improving Factuality and Reasoning in Language Models through Multiagent Debate* (`arXiv:2305.14325`) — Foundational multi-agent critique and consensus framework underlying `LockMA` / `DualLockMA` and Steps 39–40.
51. **Patterson, Gibson, & Katz (SIGMOD 1988)** — *A Case for Redundant Arrays of Inexpensive Disks (RAID)* — Classic fault-tolerant storage systems architecture adapted in Step 40 for 5-agent Double-Fault Semantic RAID and ECC memory scrubbing.
52. **Sutton & Barto (2018)** — *Reinforcement Learning: An Introduction* (2nd ed., Ch. 12: *Eligibility Traces*) — Conceptual origin of Sublock's exponential activation carryover (`--trace-decay`, Step 29b / Step 36c).

---

### 11. Frontier CoT Monitoring & Alignment Risk Reports
53. **Anthropic (December 2026)** — *Alignment & AI R&D Risk Update* (`https://assets.claude.com/3199356bf2d4d9dcf89f3d15d1eea9c3e40e2d40.pdf`, p. 5) — Documents internal "Model 7" breaking off the historical trendline on no-CoT reasoning and notes that existing mitigations would not reliably detect or prevent a rogue internal deployment, motivating internal activation-level oversight alongside text CoT monitoring.

---

### 12. Parameter-Efficient Adaptation & Persona Trait Vectors
54. **Hu, Shen, Wallis, Allen-Zhu, Li, Wang, Wang, & Chen (ICLR 2022 / arXiv June 2021)** — *LoRA: Low-Rank Adaptation of Large Language Models* (`arXiv:2106.09685`) — Low-rank residual weight updates ($\Delta W = B A$); enables `< 1%`-overhead Phase 2 null-space projection on `o_proj`/`down_proj` `B` matrices during post-training (`Step 45`).
55. **Chen, Arditi, Sleight, Evans, & Lindsey (Anthropic, July 2025)** — *Persona Vectors: Monitoring and Controlling Character Traits in Language Models* (`arXiv:2507.21509`, `github.com/safety-research/persona_vectors`) — Rollout-extracted global behavioral trait vectors (`evil`, `sycophantic`, `hallucinating`) targeted for head-to-head and hybrid evaluation against `sublock` (`Step 52`).
