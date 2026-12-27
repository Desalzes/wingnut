# Architecture Tracks and Scored Hypothesis Registry

This document evaluates Wingnut's three research tracks on equal empirical footing, registers **ten ranked hypotheses** (`H1.1`--`H1.3`, `H2.1`--`H2.3`, `H3.1`--`H3.4`), scores each across six engineering and strategic criteria, and ranks which experiments merit immediate implementation.

---

## 1. Cross-Track Strategic Comparison

| Dimension | Track 1: Reconfigurable Computing | Track 2: Memory-Efficient AI Inference | Track 3: Mathematical Accelerators |
| :--- | :--- | :--- | :--- |
| **Core Physical Lever** |Eliminating instruction-fetch overhead and unused bit slices via spatial pipelines (`II=1`) and static carry segmentation | Cutting off-chip DRAM/PCIe/NVMe bytes moved per token and replacing low-bit decompression + MACs with SRAM table lookups | Replacing `O(log p)` wide-multiplier Fermat chains (`270 fe_mul`) with deep BRAM-pipelined batch rings + multiplier-free `divsteps` |
| **Main Competitive Threat** | `3.0x`--`3.5x` FPGA routing delay penalty + crossbar mux bloat (`EXP-001`) | Commodity GPU memory bandwidth (`448 GB/s` GDDR7 on `$450` GPU vs. `< 12 GB/s` on `$50`--`$300` FPGAs) | GPU massive warp parallelism (`52.05M inv-steps/s` already running on RTX 5060 Ti in `Calc_Theory`) |
| **Zero-Hardware Testability** | High (`Amaranth` + `Verilator` + `Yosys` + `nextpnr-ecp5` exact LUT/Fmax reports) | High for host NVMe/PCIe runtime (`goblin-cave` + `llm-research-lab`) and RTL micro-tiles; Low for full-model FPGA tok/s | **Very High** (bit-exact mathematical oracle + full RTL fits easily on `$25`--`$55` ECP5 `LFE5U-45F`) |
| **Direct Ecosystem Synergy** | Medium (`semaev-s3-zero-count` Boolean ANF kernels) | High (`Desalzes/llm-research-lab` local MoE benchmarks) | **Highest** (`Desalzes/Calc_Theory` `_cuda_sota.cu` & `ef003_cert` + public `semaev-s3-zero-count`) |
| **Grant & Collaborator Pull** | Moderate (NLnet open silicon / FOSSi academic interest; crowded CGRA field) | High community stars if benchmarked honestly on local MoE; crowded ML systems field | **Highest solo-grant fit** (NLnet + EF ESP + Zcash ZCG all fund open modular/ECC/ZK hardware primitives) |
| **Recommended Role** | **Enabling Substrate** (compile-time Amaranth specialization, not general CGRA) | **Co-Lead (Systems + Micro-Tile RTL)** | **Primary Hardware/RTL Lead** |

---

## 2. Falsifiable Hypothesis Registry

### Track 1 -- Reconfigurable Computing Architectures

#### `H1.1`: Low-Fan-In Carry-Segmented Subword Overlay vs. Compile-Time Specialization (`TESTED IN EXP-001`)
- **Problem Addressed**: 64-bit word-serial soft-CPU datapaths waste carry/LUT bits on sub-byte (`2/4/8`-bit) irregular kernels, while general CGRA overlays burn LUTs on operand routing crossbars.
- **Existing Baseline**: 64-bit word-serial ALU lane with SWAR bit-masking (`fixed64_swar`, `240` ECP5 LUT4 @ `165 MHz`, `1.875` Gops/s/1k-LUT4 across 4 mixed kernels).
- **Proposed Mechanism**: Hardware carry-chain gating across `CCU2C` 2-bit boundaries (`2/4/8/16/32/64`-bit modes) compared under (a) 4:1 runtime muxing, (b) 8:1 king-mesh CGRA muxing, and (c) compile-time Amaranth bitstream specialization (`18 ms` SRAM reconfiguration amortized across batch size).
- **Supporting Literature**: Kuon & Rose (*IEEE TCAD 2007*); Boutros & Betz (*IEEE CAS Mag 2021*); OpenCGRA (*ICCD 2020*).
- **Expected Advantage**: `>= 1.5x` Gops/s per 1k LUT4 for low-fan-in segmentation; `>= 3.0x` for compile-time specialization on streaming batches (`>= 10^6` items).
- **Main Technical Risk**: Crossbar mux trees (`5` LUT4/bit/operand at 8:1 fan-in) dominate PE area and stretch critical-path routing delay.
- **Cheapest Meaningful Experiment**: `EXP-001` (`experiments/track1_reconfigurable/bit_adaptive_datapath.py`) followed by 5-seed `Yosys` + `nextpnr-ecp5` synthesis of a 4-PE Amaranth test slice.
- **Falsification Conditions**: Runtime CGRA overlay is falsified for fan-in `k` if Gops/s/1k-LUT4 drops below `1.50x` SWAR (`EXP-001` **falsified `k = 8` at `0.76x` SWAR** while supporting `k <= 4` at `1.61x` and compile-time specialization at `6.08x` SWAR / `3.77x` over `k=4` on 4M-item streams).

#### `H1.2`: Switch-Embedded Predicate Steering + Hardware Token Queues on ECP5 Overlays
- **Problem Addressed**: Imperative loops with conditional branches and dynamic worklists serialize execution on static modulo-scheduled CGRAs (`83%` control-token overhead observed on RipTide prior to Ripple).
- **Existing Baseline**: `VexRiscv` RV32IM scalar softcore (`~1,400`--`2,200` LUT4 on ECP5) + standard static-II 2x2 PE overlay (`OpenCGRA` king-mesh tile).
- **Proposed Mechanism**: Embed 1-bit predicate-steering muxes directly inside lightweight 2D-mesh switch boxes (`RipTide` CFM concept) paired with dual-port BRAM circular hardware token queues (`Ripple` concept) feeding 4 arithmetic PEs via VexRiscv CFU instructions.
- **Supporting Literature**: Gobieski et al., *RipTide* (*MICRO 2022*); Ghosh et al., *Ripple* (*PLDI 2025*); Papon, *VexRiscv*.
- **Expected Advantage**: `2.0x`--`3.5x` cycle reduction on irregular sparse graph / polynomial evaluation loops over `VexRiscv` scalar execution at `< 3,500` total LUT4 overhead.
- **Main Technical Risk**: Deadlock on bounded BRAM token queues under cyclic dataflow backpressure; switch-box control logic degrading ECP5 `Fmax` below `90 MHz`.
- **Cheapest Meaningful Experiment**: Synthesize a `2x2` switch-steered PE cluster + 1 EBR token queue in Amaranth HDL, verify deadlock freedom with `SymbiYosys` bounded model checking (`depth = 32`), and run `Verilator` cycle counts on sparse CSR matrix-vector multiply.
- **Falsification Conditions**: Falsified if `nextpnr-ecp5` 5-seed median `Fmax < 85 MHz` or if total LUT4 per PE exceeds `750 LUT4` (at which point instantiating two extra `VexRiscv` scalar cores achieves better throughput-per-LUT).

#### `H1.3`: Algebraic Boolean ANF Spatial Evaluator for `semaev-s3-zero-count` Workloads
- **Problem Addressed**: Evaluating high-degree Algebraic Normal Form (ANF) Boolean polynomials and `GF(2^k)` Macaulay row operations on CPUs wastes memory bandwidth fetching sparse monomial bitmasks.
- **Existing Baseline**: Bit-sliced 64-bit AVX2/CPU evaluator in `Desalzes/semaev-s3-zero-count` (`Apache-2.0`).
- **Proposed Mechanism**: Compile static or block-partitioned ANF monomial cones directly into ECP5 4-input LUT trees + pipelined popcount/XOR reduction trees (`II = 1`, evaluating 64 variable assignments per clock tick).
- **Supporting Literature**: Umuroglu et al., *FINN* (*FPGA 2017* XNOR-popcount spatial folding); `semaev-s3-zero-count`.
- **Expected Advantage**: `5x`--`15x` higher evaluations-per-Joule than desktop CPU threads on fixed high-degree polynomial families whose clauses fit within `44K`--`84K` LUT4, before accounting for `Yosys` synthesis compile time.
- **Main Technical Risk**: Yosys + `nextpnr` compile time (`10`--`120 s` per polynomial block) exceeds total CPU AVX2 evaluation wall-clock time unless each compiled bitstream evaluates `>= 10^9` point assignments!
- **Cheapest Meaningful Experiment**: Write a Python-to-Verilog ANF netlist emitter for a 32-variable degree-4 synthetic polynomial from `semaev-s3-zero-count` and measure `Yosys` + `nextpnr-ecp5` compile wall-time vs. required amortization batch size `N_breakeven`.
- **Falsification Conditions**: Falsified if `T_compile_pnr + (N / (64 * Fmax_fpga)) > T_cpu_avx2(N)` for all practically needed sample sizes `N <= 10^{10}`.

---

### Track 2 -- Memory-Efficient AI Inference

#### `H2.1`: Single-Queue MTP Lookahead Prefetch + Frequency-Pinned 3-Tier MoE Streaming (`TESTED & FALSIFIED IN EXP-002`)
- **Problem Addressed**: 100B+ sparse MoE local decode spills experts across `VRAM -> DDR5 -> NVMe`, stalling token generation on synchronous PCIe/SSD transfers.
- **Existing Baseline**: Two-level demand-paged `reactive_lru` (`VRAM` + `DDR5` LRU backed by `NVMe`), modeled at `10.998 ms` stall/token (`64.61 tok/s`) on a 32L x 64E top-4 fine-grained MoE trace.
- **Proposed Mechanism**: Pin top-frequency calibration experts in `VRAM`/`DDR5` and enqueue 3-layer Multi-Token Prediction (MTP) lookahead expert prefetches onto a single shared async DMA stream.
- **Supporting Literature**: `tandem.cpp` MTP decoding; `colibri` / `inferssd` 3-tier MoE runtimes; Gholami et al. (*IEEE Micro 2024*).
- **Expected Advantage**: Originally hypothesized `>= 30%` per-token memory stall reduction under `Zipf(1.15)` routing.
- **Main Technical Risk**: Cold NVMe tail latency (`75 us` + `5.8 GB/s`) blocks behind or pollutes PCIe DMA, while `< 80%` draft router accuracy floods PCIe with wasted transfers.
- **Cheapest Meaningful Experiment**: `EXP-002` (`experiments/track2_memory_ai/moe_tier_trace_sim.py`).
- **Falsification Conditions & Actual Outcome**: **FALSIFIED against the `>= 30%` threshold.** At 80% MTP router accuracy, stall time dropped by **`19.51%`** (`10.998 -> 8.852 ms/tok`, `1.161x` tok/s), capped by `8.38%` cold NVMe misses and `11.34 GiB` of mispredicted PCIe traffic; at 55% router accuracy, PCIe queue pollution pushed stall time back to `10.928 ms/tok` (wiping out frequency-pinning gains), and uniform `Zipf(0.0)` routing caused static pinning to *degrade* stall time by `-6.96%`.

#### `H2.2`: Dual-Queue Confidence-Gated `io_uring` (`NVMe -> DDR5`) + Preemptible PCIe (`DDR5 -> VRAM`) MoE Scheduler
- **Problem Addressed**: Directly targets the two failure modes uncovered by falsifying `H2.1`: (1) NVMe reads and RAM->VRAM DMA contended on a single logical timeline, and (2) unthresholded speculative prefetches polluted PCIe when router confidence dipped.
- **Existing Baseline**: `EXP-002` `reactive_lru` (`10.998 ms` stall/tok) and single-queue `mtp_lookahead_acc80` (`8.852 ms` stall/tok) -- plus real Linux `benchmarks/io_bound.py` on `goblin-cave`.
- **Proposed Mechanism**: Decouple host storage I/O from GPU PCIe DMA into **two independent hardware queues** with strict admission control:
  1. `Queue A (NVMe -> DDR5 via Linux io_uring)`: Prefetches cold experts `6`--`8` layers ahead *only* into host DDR5 dynamic ring buffers (zero GPU PCIe contention).
  2. `Queue B (DDR5 -> VRAM via dedicated low-priority CUDA stream)`: Admissions gated by router top-k margin confidence `p_hat >= tau_conf` (e.g., `0.78`), preempted immediately by demand Layer-`L` misses, paired with adaptive epoch-window decay replacing static pinning.
- **Supporting Literature**: Sieve (*arXiv:2605.11277*, dynamic expert-aware scheduling); T-MAC / `llama.cpp` MoE offloading.
- **Expected Advantage**: `>= 35%` stall reduction on `Zipf(1.15)` traces while capping PCIe wasted bandwidth overhead below `10%` even when mean MTP accuracy drops to `55%`, and `0%` regression on uniform `Zipf(0.0)` routing.
- **Main Technical Risk**: Linux `io_uring` NVMe submission overhead and pinned page-locked host memory (`cudaHostAlloc`) fragmentation under `MemoryMax=18G`.
- **Cheapest Meaningful Experiment**: Extend `moe_tier_trace_sim.py` to dual-channel queues (`EXP-002b`), then validate with a 200-line Python/C++ `io_uring` + `cudaMemcpyAsync` microbenchmark transferring synthetic `2.5 MiB` blocks on `goblin-cave`.
- **Falsification Conditions**: Falsified if dual-queue confidence gating fails to beat `freq_pinned_lru` (`9.844 ms/tok`) by `>= 20%` at 70% router confidence or regresses by `> 2%` under `Zipf(0.0)` uniform routing.

#### `H2.3`: Asymmetric Dual-Port BRAM/LUTRAM `LUT-GEMV` Tile for `1.58`-Bit / `2`-Bit Quantized Projections
- **Problem Addressed**: Even when weights sit on-chip, conventional INT8/FP16 systolic PEs (`Gemmini`, `NVDLA`) waste multiplier energy and unpacking logic on ternary (`{-1, 0, +1}`) and 2-bit weights.
- **Existing Baseline**: `8`-bit `MULT18X18D` DSP dot-product tile synthesized on Lattice ECP5 (`Yosys` + `nextpnr-ecp5`) and CPU `T-MAC` / `bitnet.cpp` LUT kernel throughput per watt.
- **Proposed Mechanism**: Implement a hardware **Table-Lookup GEMV (`LUT-GEMV`) streaming tile** in Amaranth HDL: precompute `2^4 = 16` signed 16-bit activation group sums once per input vector into distributed `LUTRAM` / dual-port `EBR` (`18 Kb` blocks), then stream packed `4`-ternary-weight bytes (`8` bits = `4` trits or `4` 2-bit weights) as direct memory read addresses (`0` multipliers, `1` adder-tree accumulation per read port per cycle).
- **Supporting Literature**: Park et al., *LUT-GEMM* (*ICLR 2024*); Wei et al., *T-MAC* (*EuroSys 2025*); Ma et al., *BitNet b1.58* (*2024*); Umuroglu et al., *FINN* (*FPGA 2017*).
- **Expected Advantage**: `3.0x`--`5.0x` higher GOPS-per-1k-LUT4 (and `0` `MULT18X18D` blocks consumed, freeing 100% of DSPs for attention/RoPE scaling!) compared to unpacked `INT8` MAC arrays at matched activation precision.
- **Main Technical Risk**: Precomputing the `16`-entry activation table every `g = 4` inputs amortizes well only when output dimension `N_out >= 256`; multi-read-port replication may exhaust ECP5 distributed LUTRAM (`194`--`669 Kb`) before logic LUTs saturate.
- **Cheapest Meaningful Experiment**: Write a 250-line Amaranth `LutGemvTile` (`K_group=4`, `P_parallel_ports=16`), verify bit-exact equivalence against Python ternary/2-bit reference dot products via `Verilator` + `cocotb`, and run `Yosys` + `nextpnr-ecp5` to compare LUT4/EBR/DSP/Fmax against an unpacked MAC baseline.
- **Falsification Conditions**: Falsified if distributed LUTRAM/EBR replication overhead reduces `GOPS / (LUT4 + 120 * EBR)` below an ordinary ternary adder/mux tree (`+x, 0, -x` muxing without precomputed LUTs).

---

#### `H2.4` Single-cluster streaming control for H2.3

[EXP-067](../research/snitch-axpy/PROTOCOL.md) is an unranked follow-up to [#67](https://github.com/Desalzes/wingnut/issues/67). Compare the streamed and scalar fused AXPY loops on the same simulated Snitch cluster, including setup, argument DMA and final writeback. Require at least 10% fewer full-job cycles in both primary replays at 512 elements per tile, double buffering, one 64-byte transfer per four cycles and a one-cycle response delay. Verify all 2,560 outputs exactly. A valid miss falsifies this control. It cannot establish the low-bit projection claim in H2.3.

**Supported in cycle-accurate RTL simulation.** Both primary replays took 5,595 scalar cycles and 4,752 streamed cycles, a 15.07% reduction. At a 16-cycle grant gap the same tile and buffering saved 3.04%. The [measurements and receipt](../research/snitch-axpy/README.md) cover one FP64 vector operation, including transfers. Continue in simulation before considering hardware.

#### `H2.7` Demand and read-ahead on a SNAX ternary job

[EXP-070](../research/snax-stream/PROTOCOL.md) compares one-credit demand reads with eight-credit read-ahead on the same two-hart cluster and serial subset-table tile. The [stock addition control](../research/snax-stream/STOCK.md) checks the upstream toolchain separately. Include the original input DMA, conversion from canonical trits, launch, table setup, every output and the committed completion tag. The only job input that changes is the policy bit.

Require at least 10% fewer whole-job cycles in both fresh primary replays with one wide transfer per four edges. Verify all 256 signed results against the original inputs. A valid miss falsifies the hypothesis. Incomplete or inconsistent controls leave the question open. This tests one simulated attachment within [#67](https://github.com/Desalzes/wingnut/issues/67).

**Inconclusive in cycle-accurate RTL simulation.** At the diagnostic gap of sixteen edges the external success tag arrived after 26 of 32 output writes. The [last six writes](../research/snax-stream/evidence/output.tsv) followed it. A [second clean build](../research/snax-stream/README.md) reproduced the stop. All final values were correct, but the completion condition failed. Keep the comparison unscored.

#### `H2.8` Read-ahead with an observed DMA completion wait

[EXP-071](../research/snax-retire/PROTOCOL.md) repeats the H2.7 comparison with completed-ID waits and direct write response evidence in both arms. Preserve the same full-job boundary and four-edge primary service gap. Require at least 10% fewer cycles for read-ahead in both repetitions across two builds. A valid miss falsifies H2.8. An early tag or missing completion evidence makes the comparison inconclusive.

**Inconclusive in cycle-accurate RTL simulation.** The first gap-four job committed all 32 output beats before the success tag. At [shutdown](../research/snax-retire/README.md) one read outside the job was due to return on the next edge. The verifier required that return. The run stopped after 13 verified jobs, before a primary pair or the second capture.

#### `H2.9` Read-ahead with a fixed observation interval after host exit

[EXP-072](../research/snax-drain/PROTOCOL.md) keeps the H2.8 hardware, firmware and charged interval. Observe 100 additional cycles after the host poll to verify outstanding responses. The target remains 10% fewer whole-job cycles at gap four in every primary pair.

**Falsified in cycle-accurate RTL simulation.** Both independent builds and both resets gave [116,128 cycles for demand and 116,062 for streaming](../research/snax-drain/README.md), a 0.0568% saving. Conversion took 111,191 cycles in each arm. The 14 historical prefixes matched. The new captures recorded the previously missing bank return on edge 117300. Neither earlier stop changes status.

#### `H2.10` Convert a ternary matrix in scratchpad before the tile starts

[EXP-073](../research/snax-pack/PROTOCOL.md) compares a fixed 8 × 8 byte packer with two RV32 harts converting disjoint stripes. Both arms share the eight-credit mover, linked image, canonical row-major input, DMA completion waits and job boundary. In cycle-accurate RTL simulation at gap four, require at least 20% fewer complete-job cycles on both reset pairs in both builds. Any valid miss falsifies H2.10. Incomplete evidence leaves it inconclusive. The [prior art](../research/snax-pack/BACKGROUND.md) motivates an experiment about this particular layout and conversion cost.

**Inconclusive.** The first illegal-input control stopped on a [wide read at `0x80002d40`](../research/snax-pack/README.md). The 64 returned bytes match read-only data in the linked image. The frozen reader excluded that address. Neither a timed job nor the second lab ran.

#### `H2.11` Conversion with an explicit read-only cache-line check

[EXP-074](../research/snax-lookahead/PROTOCOL.md) keeps the H2.10 converter, two-hart baseline, complete job and 20% target. Check one possible next-line read against the linked image without expanding executable bounds. Two new builds must first reproduce the stopped control byte for byte, apart from the verified local ELF path. At gap four require at least 20% fewer hardware-path cycles on both resets in both builds. A valid miss falsifies H2.11. Incomplete or inconsistent evidence leaves it inconclusive.

**Supported in cycle-accurate RTL simulation.** [Both builds and both resets](../research/snax-lookahead/README.md) measured 56,028 cycles with two RV32 harts converting the matrix and 13,366 cycles with the fixed hardware packer, a 76.1441% reduction. Conversion and synchronization account for 42,649 of the 42,662 saved cycles. Both paths have the same hardware present. Area and clock cost remain open.

#### `H2.12` Retain the internal clock when the packer is included

[EXP-075](../research/snax-ecp5/PROTOCOL.md) compares two reduced ECP5-25F designs with the same SNAX streamer, table, registered 137-pin interface and 35,584-byte local store. Add the packer in B. Test the 50 MHz internal clock target across two builds and seeds 1 to 5. If every A placement passes, any valid B miss falsifies retention. Incomplete evidence or a failing reference leaves the comparison inconclusive. The estimate excludes the cluster, DMA and off-chip timing.

**Inconclusive.** [All four RTL controls passed](../research/snax-ecp5/README.md). Yosys stopped on an assertion during the first reference synthesis. No mapped netlist or timing estimate was produced.

#### `H2.13` Clock retention with the bus state register excluded from extraction

[EXP-076](../research/snax-controller/PROTOCOL.md) applies one register attribute to both reduced designs. Repeat the H2.12 comparison on the same ECP5 device at 50 MHz, after matching both complete RTL transcripts to their earlier controls. Condition on all ten reference placements passing. Any valid converter miss then falsifies retention. Support requires all 20 passes. A failed reference or broken evidence leaves it inconclusive.

**Inconclusive.** [All four mapped replays passed](../research/snax-controller/README.md). Both builds matched at each seed. All 10 reference routes and all 10 converter routes missed 50 MHz. The medians were 48.475 MHz and 45.175 MHz respectively. Every internal critical path ended at the scratchpad. Continue in simulation.

#### `H2.14` Direct scratchpad operands without a streamer queue

[EXP-077](../research/snax-demand/PROTOCOL.md) keeps the same hardware packing job. Compare blocking demand D, direct replacement on a guaranteed next demand C and the full SNAX streamer S. At service gap four require C to take at most 102% of S and 90% of D on all four matched whole-job triplets. A valid miss falsifies the hypothesis. Invalid or incomplete evidence leaves it inconclusive.
**Supported in cycle-accurate RTL simulation.** [Four matched triplets](../research/snax-demand/README.md) each took 15,478 cycles for D, 13,432 for C and 13,366 for S. At gap four C saved 13.22% against D and took 0.49% more cycles than S. This result covers a single fixed traversal without local port denials.

---

### Track 3 -- Mathematical Computing Accelerators

#### `H3.1`: Deep BRAM-Pipelined Batch-Affine Montgomery + Bernstein-Yang `divsteps` Ring (`TESTED IN EXP-003`)
- **Problem Addressed**: Per-step canonical affine `x`-coordinate recovery is mathematically mandatory in pseudorandom functional-graph walks (`secp256k1` Pollard/kangaroo `SOTA+`), as proved by `EXP-003`'s Jacobian Z-divergence canary; yet GPU warp register limits restrict Montgomery batch size to `B = 8` (`41.375` `fe_mul`/step with a 270-mul Fermat chain).
- **Existing Baseline**: `Calc_Theory/_cuda_sota.cu` (`B = 8`, `41.375` `fe_mul`/step, `868.9` `64x64` multiplies/step; `52.05 M inv-steps/s` on RTX 5060 Ti).
- **Proposed Mechanism**: Store `B = 256` in-flight walker contexts (`1,128` bits/walker = `282 Kb` total) in dual-port FPGA BRAM FIFOs streaming at `II = 1` through a single deeply pipelined (`48`-stage) `secp256k1` pseudo-Mersenne multiplier while offloading the `1`-per-batch root inversion to a parallel constant-time **742-step Bernstein-Yang `divsteps`** shift-add unit (`0` DSP multipliers).
- **Supporting Literature**: Montgomery (1987); Koc et al. (*IEEE Micro 1996*); Bernstein & Yang (*TCHES 2019*); Hardcaml ZPrize (*2022/2023*).
- **Expected Advantage**: **`5.18x` reduction** in effective field multiplications per step (`7.988` vs. `41.375` `fe_mul`/step; `167.75` vs. `868.88` `64x64` multiplies/step) at `7.53%` ECP5-85F EBR utilization (`EXP-003`), avoiding all pipeline bubbles (`bubble_factor = 1.0` once `B >= 64`).
- **Main Technical Risk**: Decomposing a single-cycle `II = 1` 256-bit multiplier across `18x18` (`ECP5` has only 156 `MULT18X18D`) requires time-multiplexing (`II = 2` or `II = 4` using 2-level Karatsuba: `81` `17x17` unsigned multipliers for full 256x256!), and wide 256-bit carry propagation can cap `Fmax` below `120 MHz` without redundant carry-save representation.
- **Cheapest Meaningful Experiment**: `EXP-003` (`SUPPORTED_IN_TIER` in `SOFTWARE_TRACE_SIM`), advancing immediately to Phase 1 Amaranth RTL + `Verilator` + 5-seed `nextpnr-ecp5` PnR.
- **Falsification Conditions**: Falsified at the `SYNTHESIS_PNR_ESTIMATE` tier if a 2-level Karatsuba + redundant carry-save `secp256k1` ring + `divsteps` unit cannot fit inside an `LFE5U-85F` (`<= 156` `MULT18X18D`, `<= 83,640` LUT4) at `II <= 4` and 5-seed median `Fmax >= 110 MHz`.

#### `H3.2`: Redundant Radix-`2^{17}` / `2^{26}` Carry-Save Limb Representation Tuned to Native FPGA DSP Slices
- **Problem Addressed**: CPU/GPU software (`_cuda_sota.cu`) uses non-redundant `4 x 64`-bit limbs (`2^{64}`), which map awkwardly onto FPGA `18x18` unsigned (`17x17` unsigned in signed `MULT18X18D`) or `27x18` (`DSP48E1`) multipliers and force 256-bit ripple carries across 128 `CCU2C` slices.
- **Existing Baseline**: Non-redundant `4 x 64`-bit tiled schoolbook multiplier synthesized via Yosys `$mul` inference on `LFE5U-45F`/`85F`.
- **Proposed Mechanism**: Represent 256-bit `secp256k1` elements in **16 redundant limbs of 17 bits** (`16 x 17 = 272 > 256`, leaving 1--2 bits of lazy carry headroom per limb!), so every partial product fits natively in **one single `MULT18X18D` (`17x17` unsigned)** without wide carry propagation between multiplications; canonicalize back to 256 bits *only* at the `x`-partition jump selector and DP bitmask check!
- **Supporting Literature**: OpenTitan OTBN redundant/wide MAC notes; Hardcaml ZPrize redundant Barrett/Karatsuba limb sizing; Boutros & Betz (*2021*).
- **Expected Advantage**: `1.4x`--`2.0x` higher post-PnR `Fmax` and `>= 30%` fewer `MULT18X18D` + LUT4 resources compared to Yosys-inferred `4 x 64`-bit non-redundant multiplication.
- **Main Technical Risk**: Lazy headroom overflow during `SOTA+` subtractions (`dy2 = -jy - py`) if limb bias constants (`+ 2p`) are under-sized (classic cryptographic limb-overflow bug!).
- **Cheapest Meaningful Experiment**: Synthesize both `4x64` non-redundant and `16x17` redundant `secp256k1` square-multiply units in Amaranth -> `Yosys` + `nextpnr-ecp5`, and run exhaustive corner-case boundary fuzzing + `SymbiYosys` limb-bound assertions.
- **Falsification Conditions**: Falsified if `SymbiYosys` discovers any reachable limb overflow within 8 chained operations or if `16x17` redundant representation fails to improve `Fmax / MULT18X18D` by `>= 25%` over `4x64` synthesis.

#### `H3.3`: Set-Associative Run-Length Coalescing Distinguished-Point (DP) Hardware Cache Filter
- **Problem Addressed**: In RAM-capped kangaroo/collision searches (`Calc_Theory/herd-design`), off-chip host DRAM traffic and hash-table eviction losses spike when distinguished-point density increases.
- **Existing Baseline**: Standard direct-mapped FIFO/LRU hardware DP buffer emitting raw `(x0, x1, dist, kind)` 32-byte records over UART/PCIe/USB-FIFO.
- **Proposed Mechanism**: Port `Calc_Theory/herd-design`'s validated **4-way set-associative run-length coalescing DP filter** (`1.426x` tail gain at `gamma = 0.5` in software) into an on-chip dual-port BRAM tag/merge table (`64`--`256 KB` EBR/BRAM) right at the output of the `B=256` FPGA batch ring, merging local collisions and dropping suboptimal duplicates on-chip before host I/O.
- **Supporting Literature**: `Calc_Theory/herd-design` empirical records; van Oorschot & Wiener (1999) parallel collision search.
- **Expected Advantage**: `>= 40%` reduction in host I/O bandwidth (allowing low-pin-count USB2/SPI bridges on `$30` Colorlight ECP5 boards without host backpressure stalls) while preserving `herd-design`'s `1.426x` memory-capped retention advantage.
- **Main Technical Risk**: 4-way tag comparison + read-modify-write replacement requires 2--3 BRAM cycles, risking backpressure stalls if burst DP emissions exceed local FIFO depth.
- **Cheapest Meaningful Experiment**: Cycle-accurate Python/Amaranth trace test driving the 4-way BRAM filter with a recorded `SOTA+` DP emission burst trace (`dp_bits = 8..16`).
- **Falsification Conditions**: Falsified if burst backpressure stalls the `II = 1` arithmetic ring for `> 0.5%` of cycles with a 64-entry input skid buffer, or if on-chip hit/coalesce rate falls below `15%` at `256 KB` EBR capacity.

#### `H3.4`: Streaming Exact Modular / CRT Residue Pre-Filter for Rational `LDL^T` Inertia Certificates
- **Problem Addressed**: Exact arbitrary-precision rational (`fractions.Fraction`) Bunch-Kaufman pivoted `LDL^T` PSD verification (`Calc_Theory/riemann-study/.../ef003_cert`) suffers exponential numerator/denominator bit-growth across matrix pivots.
- **Existing Baseline**: Python exact `fractions.Fraction` `ef003_cert` verifier (`20/20` reference test matrices).
- **Proposed Mechanism**: Compute pivot determinants modulo a bank of parallel 31-bit / 61-bit primes (`Chinese Remainder Theorem` multi-modular lanes mapped 1-per-DSP chain) to reconstruct exact bounded integer Sylvester determinants without GCD fraction normalization at every inner loop step.
- **Supporting Literature**: Exact linear algebra via multi-modular / CRT lifting (`LinBox` / Dumas et al.).
- **Expected Advantage**: `10x`--`50x` reduction in inner-loop bit-complexity over rational `gcd()` normalization on `N x N` symmetric rational matrices (`N = 32..128`), suitable for both SIMD CPU and parallel FPGA DSP lanes.
- **Main Technical Risk**: CRT modulus bound `M = prod(p_i)` guarantees exact integer reconstruction of determinants (Bareiss fraction-free algorithm), **but sign determination (`det > 0` for Sylvester PSD inertia)** requires `M > 2 * Hadamard_Bound(A)`, which scales as `O(N log(||A|| * N))` primes!
- **Cheapest Meaningful Experiment**: Pure-Python Bareiss + multi-prime CRT prototype benchmarked directly against `ef003_cert`'s 20 test cases on CPU before writing a single line of RTL!
- **Falsification Conditions**: Falsified for hardware acceleration if a pure CPU C/SIMD multi-modular CRT implementation already verifies `N = 128` certificates in `< 5 ms` (making dedicated FPGA hardware unnecessary!).

---

## 3. Multi-Criteria Hypothesis Scoring & Implementation Triage

Scored `1` (weakest/costliest) to `5` (strongest/cheapest-to-test). **Cost Score** is inverted (`5 = $0 desktop FOSS`, `1 = expensive hardware`). Max total = `30`.

| ID | Track | Short Title | Novelty (`1-5`) | Feasibility (`1-5`) | Low-Cost (`1-5`) | Impact (`1-5`) | Ecosystem Fit (`1-5`) | Collaborator Pull (`1-5`) | **Total (`/30`)** | Triage Decision |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`H3.1`** | T3 | Deep BRAM `B=256` Batch-Affine + `divsteps` Ring | 4 | 5 | 5 | 5 | 5 | 5 | **29** | **TIER 1: Executed `EXP-003`; Advance to RTL** |
| **`H3.2`** | T3 | Redundant Radix-`2^{17}` DSP-Native Limb Arithmetic | 4 | 5 | 5 | 5 | 5 | 4 | **28** | **TIER 1: Co-implement with `H3.1` Amaranth RTL** |
| **`H2.2`** | T2 | Dual-Queue `io_uring` + Confidence-Gated PCIe MoE DMA | 4 | 5 | 5 | 4 | 5 | 5 | **28** | **TIER 1: Direct successor to falsified `H2.1`** |
| **`H2.3`** | T2 | Asymmetric BRAM/LUTRAM `1.58/2`-Bit `LUT-GEMV` Tile | 4 | 4 | 5 | 4 | 4 | 5 | **26** | **TIER 2: Month 2 Amaranth RTL micro-tile** |
| **`H1.1`** | T1 | Subword Carry-Segmented ALU vs. Compile Specialization | 3 | 5 | 5 | 4 | 4 | 4 | **25** | **COMPLETE (`EXP-001` settled 8:1 mux boundary)** |
| **`H3.3`** | T3 | 4-Way Coalescing On-Chip BRAM DP Filter | 4 | 4 | 5 | 3 | 5 | 3 | **24** | **TIER 2: Attach once `H3.1` ring closes timing** |
| **`H2.1`** | T2 | Single-Queue MTP Prefetch + Static MoE Pinning | 2 | 5 | 5 | 3 | 5 | 3 | **23** | **CLOSED (`FALSIFIED` at `19.51% < 30%` in `EXP-002`)** |
| **`H1.2`** | T1 | Switch-Steered Predicates + BRAM Token Queues | 4 | 3 | 5 | 3 | 3 | 4 | **22** | **TIER 3: Defer until compiler/SAT contributor joins** |
| **`H3.4`** | T3 | Multi-Modular CRT Bareiss `LDL^T` Inertia Engine | 3 | 4 | 5 | 3 | 4 | 2 | **21** | **TIER 3: Test CPU C baseline first (likely CPU-sufficient)** |
| **`H1.3`** | T1 | Compiled LUT-Tree ANF Evaluator (`semaev-s3`) | 3 | 4 | 5 | 2 | 4 | 2 | **20** | **TIER 3: High risk of PnR compile-time domination** |

> **Evidence-Driven Allocation Note**: Notice that we deliberately **do not** force an equal `1:1:1` RTL implementation split across tracks in Days 1--60. Based on `EXP-001`..`EXP-003` and scoring (`29/30` and `28/30`), Phase 1 RTL engineering concentrates on **Track 3 (`H3.1` + `H3.2`)** and **Track 2 (`H2.2` host scheduler + `H2.3` `LUT-GEMV` micro-tile)**, using Track 1's compile-time Amaranth specialization finding (`H1.1`) as the implementation methodology rather than building a low-scoring general CGRA overlay.
