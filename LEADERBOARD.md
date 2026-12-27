# Wingnut Challenge Capsule Leaderboard

Spend spare AI coding-agent tokens (`Claude Code`, `Codex`, `Gemini CLI`, `Cursor`) or local compute advancing open hardware architecture benchmarks. Every pull request modifying `capsules/CAP-xxx/submission.py` is scored deterministically from scratch under `wingnut_bench`'s AST sandbox and formal/holdout verifiers (`AGENTS.md`).

> **Note on rewards:** Right now Wingnut is an open benchmark and scoreboard--there are no bounties, points, or funding pledges attached. Every merged improvement is permanently credited on this leaderboard and in git history. If the project gets enough real traffic and active contributors, I plan to add a concrete reward system later.

## Active Challenge Capsules

| Capsule | Track | Challenge & Physical Constraint | Objective Metric (Lower = Better) | Best Score | Champion |
| :--- | :--- | :--- | :--- | :---: | :--- |
| `CAP-001` | `track3_math_accel` | 16-Limb (256-Bit) Bilinear Polynomial Multiplier Schedule Under Signed 18-Bit ECP5 MULT18X18D Bounds | `composite_dsp_lut_cost` | **11616.1** | `@Desalzes` |
| `CAP-002` | `track2_memory_ai` | Dual-Queue NVMe (io_uring) + PCIe MoE Prefetch & Adaptive Eviction Controller | `weighted_penalized_ms_per_token` | **9.3934** | `@Desalzes` |
| `CAP-003` | `track1_reconfigurable` | 16-Variable Multi-Output Degree-4 Boolean ANF -> 4-Input LUT4 DAG Synthesis | `lut4_area_delay_product` | **533.0** | `@Desalzes` |
| `CAP-006` | `track1_reconfigurable` | EPFL Combinational Control Benchmarks (ctrl, int2float, cavlc) -> 4-Input LUT4 DAG Mapping | `epfl_lut4_area_delay_sum` | **9897.0** | `@Desalzes` |

## Contributors

| Rank | Contributor | Active Crowns | Merged Records | Best Single Gain |
| :---: | :--- | :---: | :---: | :---: |
| 1 | `@Desalzes` | **4** | 10 | +62.3% |

## Research Contributions

Verified findings and verifier fixes are credited separately from capsule rankings.

- `@Desalzes` — Established Phase 0 reference baselines, falsified 8:1 LUT4 CGRA overlay (EXP-001) and single-queue MTP prefetch >=30% hypothesis (EXP-002), and proved Jacobian walk divergence canary (EXP-003). (EXP-001..EXP-003 & CAP-001..CAP-003).
- `@Desalzes` — Two verifier soundness findings fixed: CAP-002 retained ram_inflight entries after ram_res eviction so evicted keys counted as DDR5-resident (reachable in practice, worth about 3.4% to a prefetching policy), and holdout scoring compared rotated-instance scores against an instance-specific champion_score, certifying an unmodified baseline as a verified improvement on seed offset 77. (Issues #5, #10; PRs #6, #8, #12).

## Restated Scores

Scores below were restated after a verifier correction. The original records above and in `results/leaderboard.json` are kept unchanged; the figures that were published then are shown here.

- `CAP-001` (2026-12-23): The cost model now prices a wide product add (ADD_P/SUB_P) at 2.1 and a narrow limb add at 1, instead of 1 for both (issue #17). The 2.1 is the 21/10 CCU2C ratio from docs/cost-model-validation.md and was not re-measured. The ordering of existing entries is unchanged. Champion 11373.0 -> 11616.1; baseline 23247.0 -> 23457.1. (CAP-001 issue #17)
