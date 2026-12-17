# Wingnut Project Configuration

project_id: wingnut
repo_slug: Desalzes/wingnut
default_branch: main
vcs_mode: colocated_jj_git
status: experimental_research

## Related Ecosystem Links
- `Desalzes/semaev-s3-zero-count` (public finite-field / Boolean ANF benchmark suite, Apache-2.0):
  - Repository: https://github.com/Desalzes/semaev-s3-zero-count

Wingnut also draws algorithmic references from private upstream repositories.
Those are cited here only by role (`private-math-repo`, `private-llm-lab`), never
by link, and no code or data crosses from them into this repository.

## Isolation & Non-Interference Rules
1. No keys, wallet material, or financial trading logic of any kind belongs in `wingnut`. Track 3 uses synthetic, deterministic test vectors only.
2. Heavy simulation or synthesis jobs on a shared Linux workstation MUST run inside cgroup memory bounds:
   `systemd-run --user --scope -p MemoryMax=18G -p MemorySwapMax=0 nice -n 15 <cmd>`
3. GPU comparison baselines MUST take a host-wide GPU lock (`flock` on a shared lock file) before launching CUDA kernels.
4. All experimental claims MUST carry a `schemas/experiment-receipt-v1.schema.json` receipt with an explicit `evidence_tier` and at least one passing `negative_control`.
