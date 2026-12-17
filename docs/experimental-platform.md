# Experimental Platform, Open-Source EDA Stack, and Measurement Methodology

This document addresses Foundational Questions **D** (What can we realistically test?) and **E** (How do we measure success?), specifying Wingnut's minimum practical software/hardware stack, evidence-tier boundaries, and standardized benchmark rules.

---

## 1. The Seven Evidence Tiers: From Software Models to Fabricated Silicon

A core rule of Wingnut (`schemas/experiment-receipt-v1.schema.json`) is that claims are strictly scoped to the physical phenomena actually modeled at their evidence tier:

| Tier | Name | Tools / Platform | What It Proves | What It CANNOT Prove (Forbidden Extrapolations) |
| :---: | :--- | :--- | :--- | :--- |
| **1** | `LITERATURE_CLAIM` | Published papers / vendor specs | Prior-art ceiling under the authors' specific node/board | Reproducibility on Wingnut's target devices or workloads |
| **2** | `ANALYTICAL_MODEL` | Closed-form math / Roofline | Asymptotic operation counts, byte bounds, memory capacity limits | Dynamic queueing contention, routing congestion, clock speed |
| **3** | `SOFTWARE_TRACE_SIM` | Python 3.11 bit-exact & event-driven simulators (`EXP-001..003`) | Functional bit-exactness, algorithmic invariants, queue stall dynamics | Actual LUT/wire routing bloat, static timing (`Fmax`), switching power |
| **4** | `CYCLE_ACCURATE_RTL_SIM` | `Amaranth`/`SystemVerilog` + `Verilator` + `cocotb` | Exact cycle count, pipeline hazard/backpressure correctness, reset safety | Critical-path combinational delay (`ns`), physical area, silicon power (Verilator uses 2-state zero-delay semantics) |
| **5** | `SYNTHESIS_PNR_ESTIMATE` | `Yosys` + `nextpnr-ecp5` (5 seeds) or `Vivado` / `LibreLane+OpenROAD` | Exact mapped LUT, FF, BRAM, DSP counts; routed wire delay and static `Fmax` | Real board DRAM thermal throttling, USB/PCIe driver jitter, physical wall power |
| **6** | `FPGA_MEASURED` | Physical FPGA board (`ECP5` / `Artix-7`) + USB power / INA226 rail shunt | True hardware wall-clock throughput, end-to-end host I/O latency, dynamic FPGA power | Custom ASIC area/frequency/energy (FPGAs carry a `7x`--`14x` power and `3.0x`--`3.5x` delay penalty vs. ASICs per Kuon & Rose) |
| **7** | `SILICON_MEASURED` | Fabricated die (`Tiny Tapeout` SKY130 / SG13G2 / GF180MCU) | Physical CMOS transistor timing, leakage, and silicon functional bring-up | Advanced-node (`3`--`7 nm`) commercial GPU parity without process-node normalization |

---

## 2. Tooling Evaluation and Minimum Practical Stack Selection

Per project constraints, Wingnut **does not install every EDA tool upfront**. Below is the verified December 2026 evaluation of candidate open-source tools and our staged selection:

| Tool | Verified SPDX License | Role & Capability | Wingnut Selection Decision |
| :--- | :--- | :--- | :--- |
| **Python 3.11+ (`stdlib`)** | `PSF-2.0` | Bit-exact limb models, event-driven DMA trace sim, `wingnut_registry` SQLite WAL | **INSTALL PHASE 0 (Active Today)** |
| **Amaranth HDL** | `BSD-2-Clause` | Typed Python synchronous RTL generator emitting deterministic Yosys `RTLIL` and Verilog-2001 | **INSTALL PHASE 1 (Core RTL Generator)** -- faster parameterization and Python oracle sharing than raw Verilog |
| **Yosys** | `ISC` | Open-source RTL synthesis (`synth_ecp5`, `synth_ice40`, `synth_gowin`, `synth_xilinx`, ASIC ABC mapping) + `SymbiYosys` formal | **INSTALL PHASE 1 (Core Synthesis & Formal)** |
| **Verilator (v5.x)** | `LGPL-3.0-only OR Artistic-2.0` | High-speed compiled C++ cycle-accurate 2-state RTL simulator & strict linter (`--lint-only -Wall`) | **INSTALL PHASE 1 (Core Cycle Simulator)** |
| **cocotb (v1.9+)** | `BSD-3-Clause` | Python coroutine cosimulation driving Verilator DUTs directly against Python math oracles | **INSTALL PHASE 1 (Core Testbench Harness)** |
| **nextpnr (`ecp5` + Project Trellis)** | `ISC` | Timing-driven analytical (`HeAP`) + simulated-annealing FPGA place-and-route & bitstream packing (`ecppack`) | **INSTALL PHASE 1 (Primary FOSS FPGA Target)** |
| **LibreLane + OpenROAD + SKY130 / SG13G2 / GF180 PDKs** | OpenROAD: `BSD-3-Clause`; LibreLane & PDKs: `Apache-2.0` | FOSSi Foundation's maintained successor to Efabless OpenLane 2 for automated RTL-to-GDSII ASIC layout & STA | **DEFER TO PHASE 2/3** (Install via Docker/Nix only when preparing a Tiny Tapeout tile or ASIC area/energy calibration) |
| **Ramulator 2 / Timeloop + Accelergy** | Ramulator 2 & Accelergy: `MIT`; Timeloop: `BSD-3-Clause` | Cycle-level DDR5/GDDR/HBM memory simulator and tensor loop-nest energy estimator | **DEFER TO PHASE 2 (Optional Track 2 DSE)** -- only if `H2.3` moves beyond FPGA EBR to custom DRAM controller modeling |
| **CIRCT / MLIR (`firtool`)** | `Apache-2.0 WITH LLVM-exception` | Compiler IR infrastructure for Chisel/FIRRTL and spatial dataflow lowering | **DEFER** -- unnecessary unless building a custom C/DSL compiler for `H1.2` (`Amaranth` emits `RTLIL` directly to Yosys) |
| **gem5** | `BSD-3-Clause` | Full-system CPU/cache/NoC microarchitectural simulator | **SKIP FOR PHASE 0--2** -- multi-hour C++ builds and slow kIPS simulation speed offer poor ROI when Wingnut targets standalone streaming accelerators rather than out-of-order CPU cores |

### Minimal Phase 1 Installation Command (On `goblin-cave` Ubuntu/Debian)

When ready to begin Phase 1 RTL synthesis (`Days 2--5`), install the entire core stack inside an isolated user virtual environment / official OSS CAD Suite tarball without polluting system packages:

```bash
# Option A: Lightweight Python venv + distro Yosys/Verilator/nextpnr-ecp5
sudo apt-get update && sudo apt-get install -y yosys verilator nextpnr-ecp5 fpga-trellis
python3 -m venv ~/projects/wingnut/.venv
~/projects/wingnut/.venv/bin/pip install amaranth cocotb pytest

# Option B: Reproducible pinned YosysHQ OSS CAD Suite release tarball in ~/opt/oss-cad-suite
```

---

## 3. Verified Low-Cost FPGA & Open-Silicon Hardware Matrix (Late 2026)

**Phase 0 and Phase 1 require `$0` in hardware purchases** (`nextpnr-ecp5` produces exact post-route resource and `Fmax` reports offline). When advancing to `FPGA_MEASURED` (`Phase 2`), Wingnut ranks low-cost boards as follows:

| Board / Family | FPGA Part | Real Logic, Memory & DSP Capacity | Late-2026 Price | Toolchain Openness | Wingnut Fit Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Colorlight i5 / i9 (+ open carrier) or Radiona ULX3S** | Lattice `LFE5U-25F` / `45F` / `85F` | `24.3K` / `43.8K` / `83.6K` **LUT4**; `1,008` / `1,944` / `3,744 Kb` **EBR**; `28` / `72` / `156` **`18x18` DSPs**; onboard SDRAM | **`$15`--`$55`** (Colorlight) / **`$115`--`$175`** (ULX3S) | **100% FOSS** (`Yosys` + `nextpnr-ecp5` + `Trellis` + `LiteX`) | **PRIMARY TARGET**: Best LUT + DSP + EBR per dollar with a mature, zero-proprietary-license toolchain. Fits full `H3.1` `B=256` ring + `H2.3` `LUT-GEMV` tile. |
| **Sipeed Tang Nano 20K / Tang Primer 25K** | Gowin `GW2AR-18` / `GW5A-25` | `20,736` / `23,040` **LUT4**; `828` / `1,008 Kb` **BSRAM**; `48` (`20K`) / `28` (`25K`) **`18x18` DSPs** | **`$25`--`$45`** | Hybrid: FOSS `Apicula` (`nextpnr-himbaechel`) + free license-less **Gowin Education IDE** | **SECONDARY TARGET**: Note that Tang Nano 20K packs *more* 18x18 multipliers (`48` vs. `28`) than Primer 25K. |
| **UPduino v3.1 / pico-ice / iCEBreaker** | Lattice `iCE40UP5K` | `5,280` **LUT4**; `120 Kb` EBR + `1 Mb` SPRAM; `8 x 16x16` DSPs | **`$30`--`$80`** | **100% FOSS** (`IceStorm` + `nextpnr-ice40`) | **TOO SMALL FOR 256-BIT TRACK 3**: Only 8 DSPs and 5.2K LUT4; useful only for tiny bit-serial `divsteps` or single `LUT-GEMV` unit tests. |
| **Digilent Basys 3 / Cmod A7-35T / Arty A7-100T** | AMD Artix-7 `XC7A35T` / `XC7A100T` | `20,800` / `63,400` **physical LUT6** (marketed as 33K/101K "Logic Cells"); `1.8` / `4.86 Mb` BRAM; `90` / `240` **`DSP48E1` (`25x18`)** | **`$107`--`$165`** (`35T`) / **`$322`** (`Arty A7-100T`; `A7-35T` retired) | Free proprietary **Vivado ML Standard** + experimental FOSS `openXC7` | **OPTIONAL REFERENCE**: Strong `25x18` DSPs, but `$322` Arty A7-100T cost and 50+ GB proprietary Vivado install make ECP5 superior for open CI. |
| **Tiny Tapeout ASIC Tile** | `SKY130` / `IHP SG13G2` / `GF180MCU` | `~1,000` std cells (`~256` FFs) per `1x1` tile (scalable up to `24` tiles) on RP2040 demo PCB | **`~$100`--`$300`** per tile + board | **100% FOSS** (`LibreLane` + `OpenROAD` + `Yosys` + `KLayout`) | **PHASE 3 SILICON PROOF**: Post-Efabless NDA-free physical ASIC validation for a compact micro-engine. |

---

## 4. Standardized Experimental Measurement Methodology (Question E)

### 1. Mandatory Metric Definitions

1. **Functional Correctness (`Gate 0 -- Binary Pass/Fail`)**:
   - `100%` bit-exact match against a deterministic mathematical reference across directed corner cases and `>= 10^4` seeded random vectors, **plus** `100%` detection of all injected `negative_controls`. Zero approximate tolerances are permitted in Track 1 integer/Boolean or Track 3 modular arithmetic; Track 2 quantized operators must match their exact integer lookup specification bit-for-bit and report perplexity / KL divergence separately if quantization format changes.
2. **Throughput**:
   - Track 1: Effective primitive/subword operations per second (`Gops/s`), excluding NOP padding and explicitly including or separating reconfiguration dead-time (`t_reconfig_ms`).
   - Track 2: End-to-end generated `tokens/s` (separating prefill `tok/s` from `batch=1` decode `tok/s`) for host systems, or `GMAC-equiv/s` for isolated `LUT-GEMV` RTL tiles.
   - Track 3: Canonical `SOTA+` dual-candidate walk steps per second (`M inv-steps/s`, matching `Calc_Theory`'s `52.05 M inv-steps/s` RTX 5060 Ti baseline metric).
3. **Latency**:
   - Single-item pipeline transit latency (`cycles` and `ns = cycles / Fmax`) and `p50` / `p95` / `p99` per-token decode latency (`ms/token`).
4. **Memory Bandwidth & Traffic**:
   - Total bytes moved per token or per million operations across each physical interface (`NVMe -> DDR5`, `DDR5 -> VRAM` PCIe, off-chip `SDRAM/DDR3 -> FPGA`, on-chip `EBR`), explicitly separating **useful demand bytes** from **wasted speculative prefetch bytes** (`EXP-002`).
5. **Resource Utilization**:
   - Mapped `LUT4` (or physical `LUT6` -- never inflated vendor "Logic Cells"), `DFF` registers, `EBR`/`BRAM` kilobits (`%` of device), distributed `LUTRAM` kilobits, and `DSP` blocks (`MULT18X18D` / `DSP48E1`).
6. **Power, Energy Efficiency & Hardware Cost**:
   - At `FPGA_MEASURED` / GPU baseline tiers: report idle board power `P_idle (W)`, active load power `P_load (W)`, dynamic delta `Delta_P = P_load - P_idle`, and **total system energy per operation** (`nJ/step` or `J/token` using `P_load / throughput`), plus capital efficiency (`throughput per $100 street BOM`).
7. **Statistical Uncertainty & Multi-Seed Variance**:
   - FPGA place-and-route (`nextpnr` / `Vivado`) must run across **`N >= 5` placement seeds**, reporting median and `[min, max]` `Fmax` and wirelength.
   - Host I/O and GPU wall-clock benchmarks must run **`N >= 10` timed repetitions** after 2 warmup passes, reporting mean, standard deviation, and 95% paired bootstrap confidence intervals.

### 2. What Can and Cannot Be Directly Compared

- **Valid Direct Comparisons**:
  - Two RTL designs synthesized with the exact same `Yosys` + `nextpnr-ecp5` versions onto the same `LFE5U-85F` speed grade (`-6` or `-8`): compare `Gops/s per 1k LUT4` (when `DSP = 0`) or normalized composite area `LUT4_equiv` (reporting `LUT4`, `DSP`, and `EBR` separately as a Pareto vector rather than hiding DSP usage).
  - Physical `LFE5U-85F` board vs. RTX 5060 Ti on `Calc_Theory` `SOTA+` walks: compare **`inv-steps per Joule` (`M inv-steps / W`)** and **`inv-steps/s per $100 hardware cost`**, while stating process node (`40 nm` Lattice ECP5 FPGA vs. `4 nm`/`5 nm` TSMC Blackwell GPU ASIC) explicitly so architectural efficiency is never confused with foundry lithography differences!
- **Invalid / Forbidden Comparisons**:
  - Comparing `SOFTWARE_TRACE_SIM` Python runtime (`ms`) against C++ or GPU wall-clock runtime (`ms`). Python simulators measure *simulated hardware cycles and byte counts*, not host interpreter speed.
  - Comparing `LUT4` counts on Lattice ECP5 directly `1:1` against Xilinx `LUT6` counts or inflated Xilinx "Logic Cells" without noting `LUT4` vs. `LUT6` input fan-in.
  - Comparing on-chip-only FPGA micro-kernel throughput (`weights preloaded in BRAM`) against end-to-end off-chip DRAM/NVMe-streamed GPU LLM decode (`tok/s`).
