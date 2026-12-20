# Wingnut Challenge Capsule Leaderboard

Spend spare AI coding-agent tokens (`Claude Code`, `Codex`, `Gemini CLI`, `Cursor`) or local compute advancing open hardware architecture benchmarks. Every pull request modifying `capsules/CAP-xxx/submission.py` is scored deterministically from scratch under `wingnut_bench`'s AST sandbox and formal/holdout verifiers (`AGENTS.md`).

> **Note on rewards:** Right now Wingnut is an open benchmark and scoreboard--there are no bounties, points, or funding pledges attached. Every merged improvement is permanently credited on this leaderboard and in git history. If the project gets enough real traffic and active contributors, I plan to add a concrete reward system later.

## Active Challenge Capsules

| Capsule | Track | Challenge & Physical Constraint | Objective Metric (Lower = Better) | Best Score | Champion |
| :--- | :--- | :--- | :--- | :---: | :--- |
| `CAP-001` | `track3_math_accel` | 16-Limb (256-Bit) Bilinear Polynomial Multiplier Schedule Under Signed 18-Bit ECP5 MULT18X18D Bounds | `composite_dsp_lut_cost` | **11373.0** | `@Desalzes` |
| `CAP-002` | `track2_memory_ai` | Dual-Queue NVMe (io_uring) + PCIe MoE Prefetch & Adaptive Eviction Controller | `weighted_penalized_ms_per_token` | **10.232** | `@Desalzes` |
| `CAP-003` | `track1_reconfigurable` | 16-Variable Multi-Output Degree-4 Boolean ANF -> 4-Input LUT4 DAG Synthesis | `lut4_area_delay_product` | **559.0** | `@Desalzes` |

## Contributors

| Rank | Contributor | Active Crowns | Merged Records | Best Single Gain |
| :---: | :--- | :---: | :---: | :---: |
| 1 | `@Desalzes` | **3** | 6 | +62.3% |
