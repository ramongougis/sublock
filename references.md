# SUBLOCK — References
**Date:** December 2, 2026  
**Project:** Dual-Concept Subspace Isolation, Dual-Alpha Relational Locking, Polysemy Control, & Value Lattices in Language Models  
**Note:** Also see `CONTINUATION.md` for experimental details.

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