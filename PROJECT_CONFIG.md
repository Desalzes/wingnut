# Wingnut Project Configuration (Cairn / configctl Compatible)

project_id: wingnut
repo_slug: Desalzes/wingnut
default_branch: main
vcs_mode: colocated_jj_git
status: experimental_research

## Related Ecosystem Links
- `Desalzes/Calc_Theory` (mathematical workloads & SQLite receipt lineage):
  - Planning issue: https://github.com/Desalzes/Calc_Theory/issues/8
- `Desalzes/config-control-center` (Project Cairn orchestration, `cairn-provider/1` & `cc-event/1`):
  - Planning issue: https://github.com/Desalzes/config-control-center/issues/13
- `Desalzes/semaev-s3-zero-count` (public finite-field / Boolean ANF benchmark suite, Apache-2.0):
  - Repository: https://github.com/Desalzes/semaev-s3-zero-count

## Isolation & Non-Interference Rules
1. Zero live wallet keys, real UTXO puzzle targets, or financial trading strategies (`futures_daytrading`) are permitted in `wingnut`.
2. Heavy simulation or synthesis jobs on shared Linux workstations (`goblin-cave`) MUST run inside cgroup memory bounds:
   `systemd-run --user --scope -p MemoryMax=18G -p MemorySwapMax=0 nice -n 15 <cmd>`
3. GPU comparison baselines MUST acquire `~/.cache/gpu.lock` via `flock` before launching CUDA kernels.
4. All experimental claims MUST carry a `schemas/experiment-receipt-v1.schema.json` receipt with an explicit `evidence_tier` and at least one passing `negative_control`.

## Mathematical Research Lane
- Entry point: `research/math/README.md`; open work: `research/math/BACKLOG.md`.
- Scope: computation-oriented mathematics preferred; independent pure mathematics accepted.
- Keep proof status separate from experimental evidence tiers. Pure theory does not require an experiment receipt; any experimental claims still require the existing receipt and negative-control gate.
- Public-source or original work only; no unpublished/private material from other projects without explicit authorization to publish. Keep scored-capsule PRs isolated.
