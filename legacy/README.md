# Legacy v1 Archive (`sublock` v1.0)

This directory archives the historical **v1** scripts, full-sentence YAML configs, and v1 `TO-DO-v1.md` from `sublock` Stages A–E (Steps 1–53) so the top-level repository stays focused on the streamlined **v2 Shared-Subspace** architecture while preserving full reproducibility for all published `7B–70B` v1 benchmarks.

- `legacy/configs/`: Historical v1 per-word / full-sentence YAML configs (`concepts.yaml`, `concepts_ethics.yaml`, `concepts_ethics_general_v1..v3.yaml`, `concepts_censorship.yaml`, `specialist_*.yaml`).
- `legacy/scripts/`: Historical Stages A–E exploration, ablation, and shell runners.
- `legacy/TO-DO-v1.md`: Complete chronological engineering log from Steps 1–54.

**Note:** Word-precise gating (`MaxGatedEnsembleBridgeHook`, `ResidualBridgeHook`) and Product Key Memory (`DualBankPKMHook`) remain first-class citizens inside `sublock/` for atomic knowledge editing, paged memory storage/retrieval, and Semantic RAID/ECC.
