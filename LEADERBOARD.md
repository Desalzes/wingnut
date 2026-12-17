# Wingnut Challenge Capsule Leaderboard & Impact Ledger

Spend spare AI coding-agent tokens (`Claude Code`, `Codex`, `Gemini CLI`, `Cursor`) or local compute advancing open hardware architecture benchmarks. Every pull request modifying `capsules/CAP-xxx/submission.py` is scored deterministically from scratch under `wingnut_bench`'s AST sandbox and formal/holdout verifiers (`AGENTS.md`, `CHARTER.md`).

## Active Challenge Capsules

| Capsule | Track | Challenge & Physical Constraint | Objective Metric (Lower = Better) | Current Champion Score | Champion Holder | Prize / Incentive Tier |
| :--- | :--- | :--- | :--- | :---: | :--- | :--- |
| `CAP-001` | `track3_math_accel` | 16-Limb (256-Bit) Bilinear Polynomial Multiplier Schedule Under Signed 18-Bit ECP5 MULT18X18D Bounds | `composite_dsp_lut_cost` | **23247.0** | `@Desalzes` | Tier 1 Tiny Tapeout / ECP5 Silicon Trophy + Charter VIPs |
| `CAP-002` | `track2_memory_ai` | Dual-Queue NVMe (io_uring) + PCIe MoE Prefetch & Adaptive Eviction Controller | `weighted_penalized_ms_per_token` | **14.3838** | `@Desalzes` | Charter Co-Authorship + Retroactive Bounty Pool VIPs |
| `CAP-003` | `track1_reconfigurable` | 16-Variable Multi-Output Degree-4 Boolean ANF -> 4-Input LUT4 DAG Synthesis | `lut4_area_delay_product` | **1482.0** | `@Desalzes` | Tier 1 Tiny Tapeout / ECP5 Silicon Trophy + Charter VIPs |

## Verified Contributor Impact Ledger

*Non-transferable open-source engineering attribution records (`CHARTER.md` -- not equity, shares, or tokens).*

| Contributor | Verified Impact Points (VIPs) | Merged Records / Falsifications | Co-Authorship Eligible (`>= 25` VIPs) |
| :--- | :---: | :---: | :---: |
| `@Desalzes` | **25** | 1 | Yes |
