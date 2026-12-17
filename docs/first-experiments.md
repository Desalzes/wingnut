# First Practical Experiments: Design, Baselines, and Verified Results

This document specifies Wingnut's first three zero-hardware-cost, falsifiable software baseline experiments (`EXP-001`, `EXP-002`, and `EXP-003`), their automated negative controls, and the **actual quantitative outputs** recorded in `results/wingnut_registry.sqlite` on December 16, 2026.

> **Evidence Tier Warning**: All three runs below carry `evidence_tier = "SOFTWARE_TRACE_SIM"`. They verify bit-exact functional arithmetic, algorithmic invariants, memory-queue conservation, and analytical FPGA primitive scaling (`LUT4`, `EBR`, `MULT18X18D`). They **do not** prove physical silicon or FPGA speedups prior to Phase 1 `Verilator` + 5-seed `Yosys`/`nextpnr-ecp5` place-and-route.

---

## 1. Reproduction Commands

```bash
python3 -m unittest discover -s tests -v
python3 experiments/run_all_baselines.py
python3 -m wingnut_registry verify --root .
```

All 4 `unittest` test suites pass in `< 0.3s` using pure Python 3.11 standard library, generating SHA-256-verified JSON outputs in `results/`.

---

## 2. `EXP-001` (Track 1): Bit-Adaptive Subword Carry-Segmented Datapath vs. SWAR & Compile-Time Specialization

- **Implementation**: `experiments/track1_reconfigurable/bit_adaptive_datapath.py`
- **Artifact**: `results/exp001_track1_bit_adaptive.json`
- **Hypothesis Tested (`H1.1`)**: Can a runtime-configurable subword-segmented 64-bit CGRA ALU lane (`2/4/8/16/32/64`-bit carry-chain breaks) maintain `>= 1.50x` throughput-per-1k-LUT4 over a SWAR-packed fixed 64-bit word-serial lane across mixed narrow/irregular workloads (`4`-bit quantized dot-accum, `2`-bit Boolean ANF polynomial eval, `8`-bit sparse delta decode, `16`-bit modular butterfly) once Lattice ECP5 crossbar mux LUT4 costs are charged?
- **Functional & Negative-Control Verification**:
  - `160 / 160` bit-exact vector checks passed (`0` mismatches between hardware carry-break `segmented_add_64` and `swar_add_64_reference` across `{2, 4, 8, 16, 32}`-bit subwords).
  - **Negative Control (`carry_leak_across_subword_boundary`)**: Disabling carry-chain gating (plain 64-bit addition) was deterministically caught with `135 / 160` vector mismatches.

### Measured Results (`EXP-001`, `3,932,160` Subword Operations Across 4 Kernels)

| Architecture Configuration | Datapath + Carry Gate LUT4 | Routing / SWAR Mux LUT4 | Total ECP5 LUT4 | Assumed `Fmax` (MHz) | Wall Time (ms, `16K` batch) | Throughput (`Gops/s`) | Efficiency (`Gops/s per 1k LUT4`) | Ratio vs. `fixed64_swar` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `fixed64_unpacked` (naive scalar) | 168 | 0 | **168** | 165.0 | 23.8313 | 0.1650 | 0.9821 | `0.52x` |
| **`fixed64_swar` (Matched Baseline)** | 168 | 72 | **240** | 165.0 | 8.7381 | 0.4500 | **1.8750** | **`1.00x`** |
| `runtime_cgra_fanin4` (4:1 mux) | 254 | 256 | **510** | 135.0 | 2.5487 | 1.5428 | **3.0251** | **`1.61x`** |
| `runtime_cgra_fanin8` (8:1 king-mesh) | 254 | 640 | **894** | 112.0 | 3.0721 | 1.2800 | **1.4317** | **`0.76x` (FALSIFIED)** |
| `compile_specialized` (`16K` batch w/ `18 ms` reconfig/kernel) | 144 | 16 | **160** | 185.0 | 73.8598 | 0.0532 | 0.3327 | `0.18x` (reconfig-dominated) |
| **`compile_specialized` (`4M` streaming batch w/ `18 ms` reconfig)** | 144 | 16 | **160** | 185.0 | *amortized* | 1.8249 | **11.4057** | **`6.08x` (`3.77x` vs 4:1 CGRA)** |

- **Scientific Conclusion (`PARTIALLY_SUPPORTED`)**: Wide-crossbar (`8:1` fan-in) runtime CGRA overlays on LUT4 FPGAs are **falsified** (`0.76x` LUT efficiency vs. a simple SWAR-packed 64-bit ALU because `640` mux LUT4s swamp the `168`-LUT4 arithmetic core). Low-fan-in (`<= 4:1`) carry-segmented streaming slices (`1.61x`) and compile-time specialized Amaranth bitstreams (`6.08x` once batch size amortizes the `18 ms` ECP5 SRAM reload) are the only surviving Track 1 designs.

---

## 3. `EXP-002` (Track 2): Three-Tier `NVMe -> DDR5 -> VRAM` MoE Weight-Streaming Trace Simulator

- **Implementation**: `experiments/track2_memory_ai/moe_tier_trace_sim.py`
- **Artifact**: `results/exp002_track2_moe_streaming.json`
- **Hypothesis Tested (`H2.1`)**: On a 16 GB VRAM workstation (`448 GB/s` GDDR7, `24 GB/s` PCIe 4.0 x16 DMA from DDR5, `5.8 GB/s` + `75 us` PCIe 4.0 x4 NVMe SSD) running a 32-layer x 64-expert (`top-4`, `2.5 MiB`/expert = `5.0 GiB` expert pool; `25%` VRAM budget, `50%` DDR5 budget, `25%` cold NVMe tail), can static calibration frequency pinning + 3-layer Multi-Token Prediction (MTP) lookahead prefetching on a single async DMA queue reduce per-token memory stall latency by `>= 30%` over demand-paged two-level `reactive_lru`?
- **Invariants & Negative-Control Verification**:
  - Calibration (`160` tokens) and evaluation (`160` tokens, `20,480` expert accesses) use strictly disjoint `token_stream_seed` streams over the stationary model popularity permutation (`model_dist_seed`).
  - Cache residency invariants (`max_vram_experts <= 512`, `max_ram_experts <= 1,024`) verified across every policy.
  - **Negative Control 1 (`cache_capacity_eviction_bypass_trap`)**: Disabling LRU eviction immediately tripped `capacity_invariant_ok == False`.
  - **Negative Control 2 (`adversarial_uniform_routing_pinning_collapse`)**: Under uniform `Zipf(0.0)` routing, static frequency pinning actively degraded stall latency by **`-6.96%`** (`28.147 -> 30.106 ms/tok`) because locking `80%` of cache slots starved the adaptive LRU tail.

### Measured Results (`EXP-002`, `160` Held-Out Tokens, `20,480` Expert Accesses)

| Routing Regime & Policy | VRAM Hit Rate | DDR5 RAM Hit Rate | Cold NVMe Miss Rate | Avg Stall (`ms/tok`) | Effective Decode (`tok/s`) | Total PCIe Moved (`GiB`) | Wasted Prefetch (`MiB`) | Stall Change vs. `reactive_lru` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Skewed `Zipf(1.15)`: `reactive_lru` (Baseline)** | 60.32% | 31.60% | 8.08% | **10.9982** | **64.61** | 19.84 | 0.0 | `0.00%` |
| Skewed `Zipf(1.15)`: `freq_pinned_lru` (No prefetch) | 70.08% | 21.52% | 8.39% | **9.8444** | **69.81** | 14.96 | 0.0 | `-10.49%` |
| **Skewed `Zipf(1.15)`: `mtp_lookahead_acc80` (80% acc)** | 70.08% | 21.53% | 8.38% | **8.8521** | **75.01** | 26.30 | 11,610.0 | **`-19.51%` (`< 30%` bar)** |
| Skewed `Zipf(1.15)`: `mtp_lookahead_acc55` (55% acc) | 70.08% | 21.53% | 8.39% | **10.9276** | **64.90** | 34.60 | 20,112.5 | **`-0.64%` (Queue polluted)** |
| Coarse `10 MiB` experts (`16E top-2`): `reactive_lru` | 44.72% | 44.63% | 10.65% | 28.2973 | 30.51 | 55.28 | 0.0 | `0.00%` |
| Coarse `10 MiB` experts (`16E top-2`): `mtp_acc80` | 59.34% | 29.61% | 11.05% | 24.6919 | 34.28 | 40.66 | 0.0 | `-12.74%` (Zero overlap fit) |
| **Uniform `Zipf(0.0)` Stress**: `reactive_lru` | 22.64% | 51.67% | 25.69% | **28.1470** | **30.65** | 38.68 | 0.0 | `0.00%` |
| **Uniform `Zipf(0.0)` Stress**: `freq_pinned_lru` | 22.71% | 48.67% | 28.61% | **30.1056** | **28.91** | 38.64 | 0.0 | **`+6.96%` WORSE** |

- **Scientific Conclusion (`FALSIFIED` against `>= 30%` single-queue target)**: Although 80%-accurate 3-layer MTP prefetch + pinning improved throughput by `1.161x` (`64.61 -> 75.01 tok/s`, `-19.51%` stall), it **failed the `30%` falsification criterion** for two concrete physical reasons:
  1. Even `8.38%` cold NVMe SSD misses (`527 us` per `2.5 MiB` read) impose an irreducible ~`6.8 ms/token` latency floor when NVMe reads are not prefetched on an independent deeper-horizon `io_uring` queue into DDR5.
  2. Unthresholded speculative prefetches moved `11.34 GiB` (`80%` acc) to `19.64 GiB` (`55%` acc) of wasted data across the shared PCIe DMA queue, delaying demand misses when draft accuracy dropped to `55%`. This negative finding directly motivates **Hypothesis `H2.2` (decoupled dual-queue `io_uring` + confidence-thresholded PCIe DMA)**.

---

## 4. `EXP-003` (Track 3): Bit-Exact `secp256k1` Batch-Affine + Bernstein-Yang `divsteps` Pipeline vs. GPU `B=8` & Jacobian Walks

- **Implementation**: `experiments/track3_math_accel/secp256k1_pipeline_model.py`
- **Artifact**: `results/exp003_track3_secp256k1_pipeline.json`
- **Hypothesis Tested (`H3.1`)**: (a) Does canonical affine `x` recovery remain mandatory in pseudorandom `secp256k1` walks (refuting naive inversion-free projective Jacobian `X:Y:Z` walks)? (b) Can a deep FPGA dual-port BRAM batch ring (`B = 256`) paired with a multiplier-free 742-step Bernstein-Yang `divsteps` root inverter reduce effective field multiplications per `SOTA+` dual-candidate step by `>= 4.0x` compared to `private-math-repo/_cuda_sota.cu`'s GPU warp-register-constrained `B = 8` Fermat-270 baseline while using `< 15%` of a Lattice ECP5-85F's block RAM?
- **Bit-Exactness & Negative-Control Verification**:
  - `21 / 21` independent 256-bit `secp256k1` checks verified exact agreement across: (1) `4 x 64`-bit limb multiplication with `P_C = 2^32 + 977` two-stage folding (`21` `64x64`/constant multiplies), (2) `4 x 64`-bit Coarsely Integrated Operand Scanning (**CIOS**) Montgomery multiplication (`36` `64x64` multiplies), (3) **742-step constant-time Bernstein-Yang `divsteps`** modular inversion (`0` `64x64` multiplies), and (4) `B = 16` `SOTA+` batch-affine walk steps vs. single-walker affine evaluation.
  - **Negative Control 1 (`jacobian_unnormalized_walk_divergence_canary`)**: Initialized two Jacobian representations of the **exact same curve point** `17*G`: `Rep A = (x, y, 1)` (`Z = 1`) and `Rep B = (49x mod p, 343y mod p, 7)` (`Z = 7`). Partitioning on `(X >> 32) mod 16` selected `jump_idx = 0` for `Rep A` and `jump_idx = 8` for `Rep B`, causing the two walks to diverge immediately to distinct curve points after 1 step (`post_step_points_diverged == True`). **Naive projective inversion-free pseudorandom walks are mathematically refuted.**
  - **Negative Control 2 (`pseudo_mersenne_1bit_fault_injection`)**: Injected 1-bit LSB fault after `P_C` folding was deterministically caught against the exact `mod p` oracle.

### Measured Architectural Sweep (`EXP-003`, `48`-Stage Spatial Multiplier Pipeline)

| Batch Depth `B` | Root Inverter Architecture | Raw `fe_mul` / Step | Pipeline Bubble Factor (`depth=48`) | Effective `fe_mul` Cycles / Step | `64x64` Limb Muls / Step | ECP5 `18x18` DSP Ops / Step | Ring BRAM (`Kb`) | ECP5-85F EBR Used (`%`) |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `1` | Fermat 270-mul chain | 275.0000 | 1.00 | **275.0000** | 5,775.00 | 75,900.0 | 1.10 | 0.029% |
| **`8` (GPU `_cuda_sota.cu` Baseline)** | **Fermat 270-mul chain** | **41.3750** | **1.00** | **41.3750** | **868.88** | **11,419.5** | **8.81** | **0.235%** |
| `16` (Pipeline-starved FPGA ring) | Bernstein-Yang `divsteps` | 9.5625 | **3.00** | **28.6875** | 602.44 | 7,917.8 | 17.62 | 0.471% |
| `64` | Bernstein-Yang `divsteps` | 8.1281 | 1.00 | **8.1281** | 170.69 | 2,243.4 | 70.50 | 1.883% |
| `128` | Bernstein-Yang `divsteps` | 7.9766 | 1.00 | **7.9766** | 167.51 | 2,201.5 | 141.00 | 3.766% |
| **`256` (Target ECP5 Ring)** | **Bernstein-Yang `divsteps`** | **7.9883** | **1.00** | **7.9883 (`5.18x` lower)** | **167.75** | **2,204.8** | **282.00** | **7.532%** |
| `512` | Bernstein-Yang `divsteps` | 7.9941 | 1.00 | **7.9941** | 167.88 | 2,206.4 | 564.00 | 15.064% |

- **Scientific Conclusion (`SUPPORTED_IN_TIER`)**: Moving batch-walker live state out of register-starved GPU warps (`B = 8`) into an on-chip FPGA dual-port BRAM ring (`B = 128`--`256`) while offloading root inversion to a parallel `0`-DSP Bernstein-Yang `divsteps` state machine reduces effective field-multiplication work per `SOTA+` dual-candidate step by **`5.18x`** (`41.375 -> 7.988` `fe_mul`/step, approaching the theoretical `8.0` `fe_mul`/step Montgomery batch limit of `5` evaluation muls + `3` prefix/suffix muls) while consuming only **`7.53%` (`282 Kb`)** of an `LFE5U-85F`'s block RAM. It also exposes the critical `B < pipeline_depth` hazard (`B = 16` suffers a `3.0x` bubble penalty on a 48-stage pipeline). **`H3.1` advances immediately to Phase 1 Amaranth RTL synthesis.**
