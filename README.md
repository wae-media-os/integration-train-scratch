# integration-train-scratch
Isolated scratch repository for integration-train CA and ruleset experiments. Synthetic content only.

## What this repository is
Synthetic test bed for compare-and-swap ref updates and two rulesets on `refs/heads/protected/**`:
`train-writers` (only the integrator App may update) and `train-validation` (required status `WAE / train-authorized`
bound to the verifier App id). Push a branch `run/<anything>` to start `.github/workflows/live-tests.yml`.
All files and commits here are generated placeholders. No production code or data.
