# Domain Preset: General Scientific Research

## Mandatory Guardrails
1. **Reproducibility**: Fix random seeds, record exact git commit hashes, config files, and raw log paths in `.research/EXPERIMENT_LEDGER.md`.
2. **Read-Only Evaluation**: Never modify raw datasets or evaluation scripts (`eval/`, `data/raw/`) to make metrics look better.
3. **Fail Fast**: Always run a minimal pilot (Stage 1) before launching full-scale experiments (Stage 2).
4. **Evidence over Rhetoric**: Every quantitative claim in Stage 5 must be backed by a passing entry in `.research/CLAIM_LEDGER.json`.
