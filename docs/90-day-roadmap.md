# Wingnut 90-Day Execution Roadmap (December 2026 -- March 2027)

This roadmap translates Wingnut's research tracks into a gated 90-day schedule optimized for a solo technical organizer supported by Project Cairn (`configctl` / `bd`) and deterministic open-source EDA verification. Every phase ends in a **binary advance-or-kill gate** before any money or external reputation is committed.

---

## Phase 0 (Days 1--7): Public Repository Launch & Dual-Queue DMA Follow-Up (`$0` Spend)

- **Milestone 0.1 (Day 1 -- Complete Locally, Ready to Push)**:
  - Unpack `wingnut` into `~/projects/wingnut` on `goblin-cave`.
  - Inspect private planning issues locally via `gh issue view 8 --repo Desalzes/Calc_Theory` and `gh issue view 13 --repo Desalzes/config-control-center` to verify alignment with any private acceptance notes.
  - Run `./scripts/publish_github.sh` to create public `Desalzes/wingnut` and post cross-reference links on `Calc_Theory#8` and `config-control-center#13`.
  - Register `wingnut` in Project Cairn's `~/harness/projects.toml` with colocated `jj` + `bd` task tracking.
- **Milestone 0.2 (Days 2--4)**:
  - Install the minimal FOSS RTL toolchain (`amaranth`, `yosys`, `verilator`, `cocotb`, `nextpnr-ecp5`, `fpga-trellis`) inside `~/projects/wingnut/.venv` + user toolchain directory.
  - Add a GitHub Actions CI workflow running `python3 -m unittest discover -s tests -v`, `python3 experiments/run_all_baselines.py`, and `python3 -m wingnut_registry verify --root .` on every pull request.
- **Milestone 0.3 (Days 5--7)**:
  - Implement `EXP-002b` testing Hypothesis **`H2.2`** (dual-queue `io_uring` `NVMe -> DDR5` + confidence-gated `DDR5 -> VRAM` PCIe prefetch with adaptive epoch decay) against `EXP-002`'s falsified single-queue baseline (`19.51%` stall reduction).
- **Day 7 Gate**: Public repo live with CI green; `H2.2` either exceeds `>= 30%` stall reduction with `< 10%` wasted PCIe bytes and `0%` uniform-routing regression (advancing to a real Linux `io_uring` + `cudaMemcpyAsync` microbenchmark on `goblin-cave`), or MoE speculative prefetching is shelved in favor of `H2.3` (`LUT-GEMV` hardware micro-tile).

---

## Phase 1 (Days 8--35): Cycle-Accurate Amaranth RTL & 5-Seed ECP5 Synthesis (`$0` Spend)

- **Milestone 1.1 (Days 8--16 -- Track 3 Lead Core: `divsteps` + Redundant Multiplier)**:
  - Implement the constant-time **742-step Bernstein-Yang `divsteps`** 256-bit `secp256k1` inverter in `Amaranth HDL` (`rtl/track3/divsteps256.py`).
  - Implement both the non-redundant `4 x 64`-bit baseline reducer and Hypothesis **`H3.2`'s `16 x 17`-bit redundant `MULT18X18D`-native** pseudo-Mersenne multiplier (`rtl/track3/secp256k1_mul_16x17.py`).
  - Run `cocotb` + `Verilator` differential fuzzing (`10,000` random vectors + boundary wraps + 1-bit fault-injection negative control) against `secp256k1_pipeline_model.py` (`Tier: CYCLE_ACCURATE_RTL_SIM`).
  - Run `SymbiYosys` bounded formal verification on `16 x 17`-bit lazy carry headroom across chained `SOTA+` additions/subtractions.
- **Milestone 1.2 (Days 17--25 -- Full `B=256` Dual-Port EBR Ring & Multi-Seed PnR)**:
  - Wrap the `H3.1` `B=256` batch-affine `SOTA+` ring inside the shared **Wingnut Stream Shell** (`rtl/shell/stream_shell.py`).
  - Run 5-seed `Yosys` + `nextpnr-ecp5` place-and-route targeting `LFE5U-45F` (`44K LUT4`, `72 DSPs`) and `LFE5U-85F` (`84K LUT4`, `156 DSPs`) (`Tier: SYNTHESIS_PNR_ESTIMATE`).
- **Milestone 1.3 (Days 26--35 -- Track 2 Micro-Tile: `H2.3` Ternary/2-Bit `LUT-GEMV`)**:
  - Implement a 16-port distributed-LUTRAM / EBR `LutGemvTile` in Amaranth (`rtl/track2/lut_gemv_tile.py`, `0` DSP multipliers) using the shared subword carry-segmented accumulators from `H1.1`.
  - Compare 5-seed post-PnR `GOPS / 1k-LUT4` and `Fmax` against a matched `INT8` `MULT18X18D` MAC tile.
- **Day 35 Gate**:
  - `H3.1`/`H3.2` passes if post-PnR fits `LFE5U-85F` (`<= 156` DSPs, `<= 75%` LUT4) at `II <= 4` and 5-seed median `Fmax >= 110 MHz`.
  - Only **after** clearing this `$0` offline `nextpnr-ecp5` timing gate is a **`$25`--`$55` physical ECP5 board** (`Colorlight i9 LFE5U-45F` + carrier, or `ULX3S LFE5U-85F`) authorized for purchase!

---

## Phase 2 (Days 36--65): Physical FPGA Measurement, Linux Host I/O Validation & External Peer Review (`$0`--`$65` Spend)

- **Milestone 2.1 (Days 36--48 -- `FPGA_MEASURED` Telemetry)**:
  - Bring up the **Wingnut Stream Shell** over `LiteX` USB-UART/FIFO on physical ECP5 hardware.
  - Measure wall-clock `M inv-steps/s`, cycle-counter parity against `Verilator` (`must match to 0 cycles`), and USB/rail shunt dynamic power (`Delta_P` in Watts -> `inv-steps per Joule`), logging the repository's first `FPGA_MEASURED` receipt against `goblin-cave`'s RTX 5060 Ti (`52.05 M inv-steps/s` @ measured GPU board Watts).
- **Milestone 2.2 (Days 49--58 -- Real Host MoE `io_uring` Benchmark if `H2.2` Passed Day 7)**:
  - Benchmark dual-queue `io_uring` + `cudaMemcpyAsync` expert streaming on `goblin-cave` (inside `MemoryMax=18G` and `flock ~/.cache/gpu.lock`) paired with `Desalzes/llm-research-lab`'s `io_bound.py` harness.
- **Milestone 2.3 (Days 59--65 -- Technical Note & Contributor Onboarding)**:
  - Publish a crisp, reproducible benchmark report (including the `EXP-001` 8:1 CGRA falsification and `EXP-002` single-queue PCIe pollution negative findings!) and tag `3`--`5` well-scoped `"good first issue (verification/RTL)"` tickets.
  - Share technical results on **FOSSi Foundation** channels, **Amaranth/LiteX** forums, and **WOSET** / open-silicon mailing lists to recruit Collaborator Profile 1 (RTL/timing specialist).
- **Day 65 Gate**: Require at least **one** `SYNTHESIS_PNR_ESTIMATE` or `FPGA_MEASURED` artifact demonstrating a genuine Pareto advantage (in energy-per-step, steps-per-dollar, or multiplier-free LUT efficiency) over documented prior art before submitting external grant applications.

---

## Phase 3 (Days 66--90): First Non-Dilutive Grant Submissions & Tiny Tapeout Readiness (`$0`--`$300` Optional)

- **Milestone 3.1 (Days 66--76 -- NLnet March 3, 2027 Proposal Submission)**:
  - Draft and human-edit a focused, `EUR 25,000`--`EUR 45,000` 12-month milestone proposal for **NLnet's March 3, 2027 12:00 CET deadline** (`General Open Call`, or `Restack` if a European open-silicon collaborator co-proposes `>= 60%` of the work), grounded directly in Wingnut's public receipts, `Apache-2.0`/`SHL-2.1` code, and `FPGA_MEASURED` ECP5 data.
- **Milestone 3.2 (Days 77--84 -- Targeted Cryptography / ZK Ecosystem Grant Check)**:
  - Review active **Ethereum Foundation ESP Wishlist/RFPs** and **Zcash Community Grants** priorities; if modular/MSM/ZK hardware primitives match, submit a tightly scoped Track 3 milestone proposal (1-week public forum diligence for ZCG).
- **Milestone 3.3 (Days 85--90 -- Optional Tiny Tapeout Tile Dry-Run & 90-Day Retrospective)**:
  - Run `LibreLane` + `OpenROAD` (`SKY130` or `IHP SG13G2`) offline RTL-to-GDSII synthesis on a compact self-contained Wingnut slice (e.g., bit-serial `divsteps` or 4-trit `LUT-GEMV` MAC-free lane) to measure real standard-cell ASIC area (`um^2`) and power (`mW`), deciding whether a `$100`--`$300` Tiny Tapeout shuttle slot is justified for Q2 2027.
  - Conduct a ruthless 90-day audit: prune any track that failed its falsification gate and double down exclusively on the highest-evidence survivor.
