# Foundational Research: Bottlenecks, Prior Art, and Ecosystem Reuse

This document addresses Foundational Questions **A** (What are we actually trying to invent or improve?), **B** (What has already been invented?), and **F** (What can we reuse from existing private and public upstream work?) as of December 2026.

---

## Part A: What Are We Actually Trying to Invent or Improve?

### 1. Physical Bottlenecks of Modern Computing Architectures

Modern general-purpose CPUs and data-parallel GPUs are not uniformly "fast"; they are heavily optimized for **dense, regular, high-arithmetic-intensity, low-dependency block operations** (such as FP16/BF16/INT8 matrix multiplication at batch size `>= 32`). Outside that envelope, four physical constraints dominate execution cost:

1. **The Memory Bandwidth and Data-Movement Energy Wall**:
   - As quantified by Gholami et al. (*"AI and Memory Wall"*, *IEEE Micro*, Vol. 44, No. 3, pp. 33--39, 2024), peak server accelerator tensor FLOPS scaled by roughly **`3.0x` every two years**, whereas off-chip DRAM bandwidth scaled by only **`1.6x`** and die-to-die/package interconnect bandwidth by **`1.4x`** per two years.
   - In 7 nm--45 nm CMOS, an integer or FP16 multiply-accumulate consumes roughly `0.2`--`1.5 pJ`, whereas fetching 64 bits from on-chip SRAM costs `5`--`20 pJ` and fetching 64 bits across an off-chip LPDDR/DDR/GDDR interface costs **`400`--`1,000+ pJ`** (`200x`--`1,000x` higher energy than the arithmetic itself).
   - **Local LLM Decode Consequence**: Autoregressive single-user LLM decode (`batch = 1`) loads the entire active parameter set per generated token, collapsing arithmetic intensity to **`~1`--`2` OPs/byte**. On a consumer workstation with 16 GB GDDR7 (`448 GB/s`) and PCIe 4.0 x4 NVMe (`~6 GB/s`), dense models fitting in VRAM run near the memory-bandwidth roofline, while 100B+ Mixture-of-Experts (MoE) models that spill active experts across DDR5 (`~50 GB/s`) and NVMe hit a `10x`--`80x` PCIe/SSD latency cliff (`EXP-002`).

2. **GPU Warp Divergence, Register Pressure, and Latency-Stalled Pipelines**:
   - GPUs hide `20`--`400` cycles of arithmetic and memory latency via massive SIMT multithreading across tens of thousands of resident threads.
   - When an algorithm requires **large per-walker live state** -- for example, 256-bit prime-field Montgomery batch inversion across `B` independent pseudorandom walks (`secp256k1` kangaroo `SOTA+` in `private-math-repo/_cuda_sota.cu`), where each additional batch slot consumes `4 x 32-bit` registers per 256-bit temporary (`px`, `py`, `dx`, `prod`) -- register-file capacity (`64K` 32-bit registers per SM) forces small per-thread batch factors (`B = 8`), leaving **33.75 field multiplications of Fermat inversion overhead per step** (`41.375` total `fe_mul`/step) or spilling catastrophically to L1/local memory.
   - Similarly, bit-level permutations, irregular finite-field reductions (`256`--`381`-bit carries across 32-bit CUDA integer `addc.cc` chains), and data-dependent cycle-escape branches leave a large fraction of GPU tensor/FP32 silicon dark.

3. **Sparse, Irregular, and Sub-Byte Precision Workloads**:
   - Unstructured sparsity (`Eyeriss v2`) and ultra-low-bit weights (`1.58`-bit ternary `{ -1, 0, +1 }` in `BitNet b1.58`, 2-bit/3-bit irregular quants) mismatch fixed 32/64-bit CPU ALUs and fixed tensor-core datatypes, forcing costly software bit-unpacking (`dequantize -> FP16 GEMV`) before multiplication.

4. **The Fundamental FPGA vs. ASIC Penalty**:
   - Reconfigurable hardware is **not** a free lunch. Kuon & Rose (*IEEE TCAD*, Vol. 26, No. 2, pp. 203--215, 2007) proved across matched 90 nm CMOS implementations that LUT-only FPGAs require **`35x`--`40x` more silicon area**, **`3.4x`--`4.6x` longer critical-path delay**, and **`14x` higher dynamic power** than standard-cell ASICs.
   - Incorporating heterogeneous hard blocks (dedicated `18x18` / `27x18` DSP multipliers and dual-port BRAMs) cuts the area gap to **`18x`** and dynamic power gap to **`7x`--`12x`**, **but leaves the `3.0x`--`3.5x` critical-path delay gap largely intact** because programmable switch-box routing still dominates inter-block delay (Boutros & Betz, *IEEE Circuits and Systems Magazine*, Vol. 21, No. 2, 2021).
   - **Implication for Wingnut**: An inexpensive `$25`--`$300` FPGA (`100`--`250 MHz`, `28`--`240` DSP slices, no HBM) will **lose decisively** to a `$450` desktop GPU (`2.5 GHz`, thousands of ALUs, `448 GB/s` GDDR7) on any workload that maps cleanly to dense GPU warps. An FPGA or custom ASIC micro-architecture wins **only** when it eliminates an asymptotic operation class or memory bottleneck that GPUs cannot avoid:
     - Replacing `270`-multiplication Fermat chains (`~5,670` `64x64` multiplies) with a dedicated bit-serial `divsteps` unit + deep on-chip dual-port BRAM ring (`B = 256`, zero register spill).
     - Replacing runtime multiplication and bit-unpacking with direct SRAM/LUT table lookups (`LUT-GEMM` / `T-MAC`) or static carry-chain segmentation (`CCU2C`).
     - Enforcing deterministic single-cycle streaming initiation intervals (`II = 1`) with sub-microsecond latency (`FINN`, `hls4ml`).

### 2. Distinguishing Genuine Architectural Innovation from Implementation Optimization

Wingnut enforces a strict taxonomic boundary so routine software tuning is never mislabeled as computer architecture discovery:

| Category | Definition | Examples (Important, but NOT New Architecture) | Genuine Architectural Innovation / Hypothesis Target |
| :--- | :--- | :--- | :--- |
| **Implementation Optimization** | Better mapping onto a *fixed* ISA and memory hierarchy without changing hardware datapaths, state storage, or control protocols | Unrolling PTX loops, tuning `LLAMA_MOE_CPU` split ratios, SIMD SWAR bit-twiddling, choosing better hash-table bucket sizes | Co-designing a **new hardware primitive, memory-controller protocol, or spatial pipeline topology** that shifts the Pareto frontier of operations, bytes moved, or silicon area |
| **Micro-Architectural Organization** | Reorganizing pipelines, buffering, and functional-unit composition under known arithmetic | Tuning systolic tile dimensions (`8x8` vs `16x16` in Gemmini) | Coupling a **BRAM-resident `B=256` prefix-product ring** to a **multiplier-free `divsteps` root unit** with hazard-free dual-candidate `P +/- J` forwarding (`H3.1`) |
| **System / Memory Architecture** | Redesigning cross-tier data movement, DMA queuing, and compute-in-memory partitioning | Increasing OS read-ahead window | **Confidence-gated dual-queue async DMA** separating high-latency NVMe prefetches from head-of-line-sensitive PCIe `RAM -> VRAM` transfers (`H2.2`), or asymmetric LUT-dequantizing scratchpad banks (`H2.3`) |

---

## Part B: Literature and Prior-Art Review

Wingnut explicitly documents prior art so existing mechanisms are built upon rather than reinvented.

### 1. Track 1 Prior Art -- Reconfigurable Computing & Spatial Dataflow

1. **Plasticine** -- R. Prabhakar, Y. Zhang, D. Koeplinger, M. Feldman, T. Zhao, S. Hadjis, A. Pedram, C. Kozyrakis, and K. Olukotun, *"Plasticine: A Reconfigurable Architecture For Parallel Patterns,"* *ISCA '17*, pp. 389--402, 2017 (`DOI: 10.1145/3079856.3080256`).
   - *Mechanism*: Coarse-grained tiled spatial array of **Pattern Compute Units (PCUs)** (pipelined SIMD lanes) and **Pattern Memory Units (PMUs)** (banked scratchpads) linked by static scalar, vector, and bit-level control interconnects, lowered from the **Spatial** parallel-pattern DSL (`Map`, `Reduce`, `FlatMap`, `Foreach`).
   - *Claims & Conditions*: 28 nm ASIC synthesis (`113 mm^2`, `49 W` @ `1 GHz`), cycle-accurate simulation showing up to `76.9x` performance-per-Watt over a Stratix V / Virtex-class FPGA across dense/sparse kernels.
   - *Limitations*: Coarse static tile allocation underutilizes silicon on irregular pointer/state-machine workloads; `49 W` datacenter ASIC envelope.
   - *Code & License*: Spatial compiler/DSL at `https://github.com/stanford-ppl/spatial` (**MIT License**); commercial derivative (SambaNova RDU) RTL is proprietary.
   - *Open Question*: Can a 4--8 tile miniaturized PCU/PMU pattern overlay map onto ECP5 hard BRAM/DSP blocks without losing its throughput advantage to soft switch-box routing?

2. **CGRA-ME & CGRA-ME 2.0** -- S. A. Chin et al. and J. H. Anderson, *"CGRA-ME: A Unified Framework for CGRA Modelling and Exploration,"* *IEEE ASAP 2017*, pp. 184--189; T. Yu et al., *IEEE IPDPSW 2024*, pp. 642--649.
   - *Mechanism*: C++/XML architecture description lowered to a **Modulo Routing Resource Graph (MRRG)**, mapping LLVM loop DFGs via exact ILP (Gurobi), simulated annealing, or heuristic mappers, emitting synthesizable Verilog for static and elastic (SELF-protocol) CGRAs.
   - *Limitations & Licensing Alert*: **Custom academic non-commercial license** (`https://cgra-me.ece.utoronto.ca/`) -- **cannot** be bundled into permissive open-source (`Apache-2.0`/`MIT`) repositories, and exact ILP mapping scales poorly on large graphs.
   - *Open Question*: Can open-source MaxSAT/SMT modulo schedulers (`Z3`/`CaDiCaL`) match ILP initiation intervals (`II`) within 60 seconds under a permissive Apache-2.0 stack?

3. **OpenCGRA** -- C. Tan, C. Xie, A. Li, K. J. Barker, and A. Tumeo, *"OpenCGRA: An Open-Source Unified Framework for Modeling, Testing, and Evaluating CGRAs,"* *IEEE ICCD 2020*, pp. 381--388; *IEEE ASAP 2021* (`DOI: 10.1109/ASAP52443.2021.00029`).
   - *Mechanism*: Python/PyMTL3 parameterized king-mesh CGRA generator paired with an LLVM partial-predication loop mapper, Hypothesis property-based counterexample shrinking, and Verilator simulation.
   - *Code & License*: `https://github.com/pnnl/OpenCGRA`, `CGRA-Mapper`, `CGRA-Bench` (**BSD-3-Clause**).
   - *Limitations*: Legacy LLVM pass version coupling and high LUT cost when king-mesh crossbars are synthesized onto LUT4 FPGAs instead of standard-cell ASICs.

4. **Tartan & RipTide / Ripple** -- M. Mishra et al., *"Tartan: Evaluating Spatial Computation for Whole Program Execution,"* *ASPLOS 2006*; G. Gobieski, S. Ghosh, M. Heule, T. Mowry, T. Nowatzki, N. Beckmann, and B. Lucia, *"RipTide: A Programmable, Energy-Minimal Dataflow Compiler and Architecture,"* *IEEE/ACM MICRO 2022*, pp. 546--564 (`DOI: 10.1109/MICRO56248.2022.00046`); S. Ghosh et al., *"Ripple,"* *PLDI 2025*.
   - *Mechanism*: Tagless ordered-dataflow `6x6` CGRA co-designed with a RISC-V scalar core and `256 KB` banked SRAM; embeds **Control-Flow Modules (CFMs)** directly into bufferless 2D-torus NoC switches so routing switches steer predicates without occupying arithmetic PEs, scheduled via SAT.
   - *Claims & Conditions*: Intel 22FFL synthesis (`~0.5 mm^2`), achieving `6.6x` energy reduction (`64`--`180 MOPS/mW`) over a scalar RISC-V core and `25%` energy savings / `17%` speedup over SNAFU.
   - *Limitations*: On dynamic graph/queue algorithms, `83%` of dynamic tokens on RipTide were memory-ordering/control overhead (addressed in Ripple via hardware token queues); 22FFL ASIC synthesis flow is not a drop-in FPGA overlay.
   - *Open Question*: Can NoC-embedded control-flow steering cut soft FPGA overlay LUT count below `350 LUT4/PE`?

5. **FINN / FINN-R & hls4ml** -- Y. Umuroglu et al., *"FINN: A Framework for Fast, Scalable Binarized Neural Network Inference,"* *ACM FPGA 2017*, pp. 65--74 (`arXiv:1612.07119`); M. Blott et al., *ACM TRETS 2018*; J. Duarte et al., *"Fast inference of deep neural networks in FPGAs for particle physics,"* *JINST* 13 P07027, 2018 (`arXiv:1804.06913`).
   - *Mechanism*: Compile-time generation of **per-layer spatial streaming pipelines** where quantized weights live on-chip, batch-norm + activation fold into integer multi-threshold comparators (**MVTUs** in FINN), and a per-layer folding/`ReuseFactor` trades LUT/DSP count against initiation interval.
   - *Claims*: FINN reached `12.3M` MNIST classifications/s at `0.31 us` latency (`< 25 W` ZC706); `hls4ml` achieved `75`--`100 ns` jet-substructure trigger latency on Xilinx UltraScale.
   - *Code & Licenses*: `https://github.com/Xilinx/finn` (**BSD-3-Clause**); `https://github.com/fastmachinelearning/hls4ml` (**Apache-2.0**).
   - *Limitations*: Both depend heavily on proprietary Xilinx Vivado/Vitis HLS and fail when model weights exceed on-chip SRAM (`> 10`--`50 MB`).

6. **Open RTL & SoC Generators (`LiteX`, `Amaranth HDL`, `SpinalHDL`, `VexRiscv`)**:
   - `enjoy-digital/litex` (**BSD-2-Clause**), `amaranth-lang/amaranth` (**BSD-2-Clause**), `SpinalHDL/SpinalHDL` (**LGPL-3.0** compiler / **MIT** `spinal.lib` and zero restriction on generated RTL), and `SpinalHDL/VexRiscv` (**MIT License**). VexRiscv's stage-pipelined Custom Function Unit (**CFU**) interface provides a mature, zero-royalty host RISC-V control plane on `$15`--`$300` FPGAs.

---

### 2. Track 2 Prior Art -- Memory-Efficient AI Inference Accelerators

1. **Eyeriss v1 & Eyeriss v2** -- Y.-H. Chen, J. Emer, and V. Sze, *ISCA 2016* / *IEEE JSSC 2017* (v1); Y.-H. Chen, T.-J. Yang, J. Emer, and V. Sze, *IEEE JETCAS*, Vol. 9, No. 2, pp. 292--308, 2019 (v2).
   - *Mechanism*: **Row-Stationary (RS)** spatial dataflow minimizing total DRAM + GLB + inter-PE movement across weights, activations, and partial sums (v1); **Hierarchical Mesh NoC (HM-NoC)** switching between broadcast and unicast plus direct **Compressed Sparse Column (CSC)** PE execution (v2).
   - *Claims*: 65 nm CMOS (`278 mW` @ 35 fps AlexNet in v1; `12.6x` speedup / `2.5x` energy gain on sparse MobileNet at batch 1 in v2).
   - *Code & License*: Analytical modeling ecosystem **Timeloop** (**BSD-3-Clause**) + **Accelergy** (**MIT License**); physical 65 nm RTL is not open-sourced.
   - *Limitations*: Per-PE CSC index intersection hardware costs more silicon area/energy than the multiplier itself once weights shrink to `1.58`--`4` bits.

2. **Gemmini & NVDLA** -- H. Genc et al., *"Gemmini: Enabling Systematic Deep-Learning Architecture Evaluation via Full-Stack Integration,"* *58th IEEE/ACM DAC 2021* (`arXiv:1911.09925`).
   - *Mechanism*: Parameterized Chisel systolic/spatial matrix generator inside UC Berkeley's **Chipyard** supporting configurable WS/OS dataflows, decoupled `Load`/`Execute`/`Store` DMA controllers with virtual-memory TLB translation, and RoCC RISC-V custom instructions. **NVIDIA NVDLA** provides a fixed-function modular convolution/planar/activation hardware IP pipeline.
   - *Code & Licenses*: `https://github.com/ucb-bar/gemmini` (**BSD-3-Clause** / Chipyard permissive license); `https://github.com/nvdla/hw` (**NVIDIA Open NVDLA License v1.0**, BSD-3-style with patent grant).
   - *Limitations*: Designed primarily around `INT8`/`FP16`/`FP32` dense systolic tiles (`8x8`, `16x16`), not sub-2-bit lookup-table decode or multi-tier NVMe->VRAM MoE expert paging.

3. **BitNet b1.58, LUT-GEMM, and T-MAC** -- S. Ma et al., *"The Era of 1-bit LLMs: All Large Language Models are in 1.58 Bits,"* 2024 (`bitnet.cpp`, `arXiv:2410.16144`, **MIT License**); G. Park et al., *"LUT-GEMM: Quantized Matrix Multiplication based on LUTs for Efficient Inference in Large-Scale Generative Language Models,"* *ICLR 2024*; J. Wei et al., *"T-MAC: CPU Renaissance via Table Lookup for Low-Bit LLM Deployment on Edge,"* *EuroSys 2025* (`arXiv:2407.00088`, `https://github.com/microsoft/T-MAC`, **MIT License**).
   - *Mechanism*: Eliminates runtime weight-dequantization and multiply-accumulate units during low-bit (`1`--`4` bit) GEMV by precomputing small partial-sum lookup tables over groups of `g` quantized activation/weight bits (`2^g` entries stored in fast SIMD registers or local SRAM/LUTRAM) and summing table outputs via pure additions and bit-shifts.
   - *Claims*: `bitnet.cpp` achieves `2.37x`--`6.17x` speedup and `71.9%`--`82.2%` energy reduction on x86 CPUs (running a 100B ternary model at `5`--`7 tok/s` on a single CPU); `T-MAC` outperforms `llama.cpp` INT4 GEMV on ARM/x86 CPUs without native low-bit mixed-precision FMA units.
   - *Limitations*: On CPUs, SIMD `pshufb`/`tbl` table-lookup width (`16`--`64` bytes) forces repeated register shuffles and L1 cache pressure; dedicated FPGA/ASIC multi-port LUTRAM/BRAM asymmetric table banks remain under-explored on open toolchains.

4. **FlightLLM** -- S. Zeng et al., *"FlightLLM: Efficient Large Language Model Inference with a Complete Mapping Flow on FPGAs,"* *ACM/SIGDA FPGA 2024* (`arXiv:2401.03868`).
   - *Mechanism*: Configurable sparse DSP chain (handling N:M / block sparsity on chip), mixed-precision quantization unit, and length-adaptive compilation reducing off-chip memory instruction overhead on HBM-equipped FPGAs.
   - *Claims & Conditions*: Evaluated on **AMD/Xilinx Alveo U280** (which has **8 GB HBM2 @ 460 GB/s**), achieving `6.0x` higher energy efficiency and `1.8x` better cost efficiency vs. commercial GPU baselines (e.g., V100S) at batch 1.
   - *Critical Caveat for Wingnut*: FlightLLM's throughput relies on the Alveo U280's **460 GB/s HBM2 stack** (a `$4,000+` datacenter card), **not** `$50` DDR3/SDRAM FPGAs. Any Wingnut FPGA AI experiment on low-cost boards must target compute/dequantization micro-kernels (`Cycles`, `LUT/DSP`, `pJ/op`) rather than claiming end-to-end 70B tok/s superiority over a 448 GB/s GDDR7 GPU.

5. **Processing-in-Memory (HBM-PIM / GDDR6-AiM)** -- S. Lee et al., *"Hardware Architecture and Software Stack for PIM Based on Commercial DRAM Technology,"* *ISCA 2021* (Samsung Aquabolt-XL HBM-PIM); S. Lee et al., *ISSCC 2022* (SK hynix GDDR6-AiM, `16x` internal bank bandwidth vs. external I/O).
   - *Limitation*: Physical PIM DRAM dies cannot be fabricated or bought as open hobbyist parts; research on a solo budget is restricted to cycle-level `Ramulator 2` simulation (`MIT License`), which provides lower near-term experimental leverage than real FPGA RTL or local NVMe/PCIe MoE runtime systems.

---

### 3. Track 3 Prior Art -- Mathematical & Multi-Precision Accelerators

1. **Montgomery, Barrett, Karatsuba, and NTT Foundations**:
   - P. L. Montgomery, *"Modular Multiplication Without Trial Division,"* *Mathematics of Computation*, Vol. 44, No. 170, pp. 519--521, 1985; C. K. Koc, T. Acar, and B. S. Kaliski Jr., *"Analyzing and Comparing Montgomery Multiplication Algorithms,"* *IEEE Micro*, Vol. 16, No. 3, pp. 26--33, June 1996 (formalizing `SOS`, `CIOS`, `FIOS`, `FIHS`, and `CIHS`, proving **CIOS** requires only `2s^2 + s` single-precision multiplies and `s + 2` words of temporary storage).
   - P. Barrett, *CRYPTO 1986* (precomputed reciprocal reduction without residue-domain conversion); A. Karatsuba and Y. Ofman (1962, sub-quadratic `O(n^{1.585})` limb tiling); Number-Theoretic Transform (**NTT**) for `n >= 2048` bits or polynomial rings.
   - P. L. Montgomery, *"Speeding the Pollard and Elliptic Curve Methods of Factorization,"* *Math. Comp.*, Vol. 48, 1987 (**Montgomery's Simultaneous Batch Inversion Trick**: replaces `B` modular inversions with `1` root inversion and `3(B - 1)` modular multiplications).
   - D. J. Bernstein and B.-Y. Yang, *"Fast constant-time gcd computation and modular inversion,"* *IACR TCHES 2019*, Issue 2, pp. 340--398 (`divsteps` / `safegcd`: deterministic bit-serial shift-add-negate half-delta state machine completing 256-bit modular inversion in **742 uniform simple steps** with **zero** wide multiplications).

2. **OpenTitan OTBN (OpenTitan Big Number Accelerator)** -- lowRISC contributors, `https://github.com/lowRISC/opentitan` (`hw/ip/otbn`).
   - *Mechanism*: Open-source security-focused asymmetric cryptographic coprocessor pairing a 32-bit RISC-V-inspired control path (`32 x 32b` GPRs, hardware loops, 8-deep call stack) with a **256-bit wide data path** (`32 x 256b` Wide Data Registers, single-cycle quarter-word `64x64` MAC instructions `BN.MULQACC`, constant-time execution, masking PRNG).
   - *License*: **Apache-2.0 License** (production-grade SystemVerilog RTL + cocotb/Verilator formal verification environment).
   - *Limitations*: Optimized for side-channel-hardened single-signature latency (ECDSA/RSA/PQC via `otbn-pq`) rather than high-throughput multi-hundred-walker batch-inversion rings.

3. **Hardcaml ZPrize / CycloneMSM & Ingonyama ICICLE** -- Jane Street Hardcaml ZPrize team (`https://zprize.hardcaml.com/msm-overview`, **MIT OR Apache-2.0**); Jump Crypto CycloneMSM (**MIT/Apache-2.0**); Ingonyama `ICICLE` (`https://github.com/ingonyama-zk/icicle`, **MIT License** core).
   - *Mechanism*: Fully pipelined (`II = 1`, 1 point add per clock cycle) 377/381-bit Karatsuba + Barrett/Montgomery mixed Twisted-Edwards / projective Pippenger bucket-aggregation pipelines on Xilinx UltraScale+ VU9P (AWS F1).
   - *Known Limitation (The Pipeline-Bubble Hazard)*: A fully unrolled 256/377-bit point-addition pipeline is `150`--`300+` clock cycles deep. In MSM Pippenger bucket accumulation (or small-batch kangaroo walks), data dependencies (two points landing in the same bucket within `< 250` cycles, or batch depth `B < pipeline_depth`) inject massive stall bubbles (`EXP-003` quantifies the `3.0x` bubble inflation when `B=16` runs on a 48-stage ring).

---

## Part F: Reuse Plan Across `private-math-repo`, the private orchestration project, and Sibling Repos

Wingnut is designed to extract maximum leverage from existing engineering without polluting or destabilizing active research repositories.

### 1. Component-by-Component Reuse & Separation Matrix

| Source Repository | Specific Artifact / Subsystem | Wingnut Disposition | Rationale |
| :--- | :--- | :--- | :--- |
| `private-math-repo` | `_cuda_sota.cu` 4x64-bit `secp256k1` `P_C = 2^32 + 977` fast reduction & `SOTA+` dual-candidate `P +/- J` batch step | **REUSE (Algorithmic Reference)** | Directly grounds `EXP-003` (`41.375` `fe_mul`/step at `B=8`, `52.05 M inv-steps/s` on RTX 5060 Ti) as a real, measured GPU baseline |
| `Desalzes/semaev-s3-zero-count` (Public, `Apache-2.0`) | Finite-field Macaulay / `F_4` polynomial and Boolean ANF degree/rank evaluation kernels | **REUSE (Track 1 & 3 Benchmarks)** | Already public `Apache-2.0`; ideal irregular bit-level / small-prime algebraic workload for Track 1 LUT fabrics |
| `private-math-repo` | `ef003_cert` exact rational pivoted `LDL^T` factorization & `experiment_registry` + `cert-receipt-v1` schema | **REUSE (Pattern & Workload)** | Adapted into `wingnut_registry` and `schemas/experiment-receipt-v1.schema.json` with hardware evidence tiers |
| `private-math-repo` (analytic number theory studies) | Lean 4 RH/GRH formal studies | **STRICTLY SEPARATE** | Pure analytic number theory has no hardware target; live puzzle targets must never enter an open-source public hardware repo |
| `private-orchestration-repo` (the private orchestration project) | `configctl`, colocated `jj v0.48.0` workspaces, `Beads (bd v1.4.0)` CAS task graph, `Verifier` receipt contract, `Git AI` `refs/notes/ai` | **REUSE AS EXTERNAL CONTROL PLANE** | Register `wingnut` as a managed repository in `the maintainer's local project registry`; do **not** rewrite task orchestration or multi-agent IPC inside `wingnut` |
| `private-llm-lab` | `benchmarks/io_bound.py`, empirical `tandem.cpp v0.7.1`, `colibri v2.4.0`, and `inferssd` NVMe/RAM/VRAM MoE metrics | **REUSE (Track 2 Ground Truth)** | Provides real local hardware numbers (`~50.9 tok/s` `Qwen3.8-Flash-Next` RAM+VRAM vs. `1.5`--`2.55 tok/s` cold NVMe) to calibrate `EXP-002` |
| Prior private quantitative work | Financial time-series strategies | **STRICTLY SEPARATE (0% Code)** | Zero domain overlap, and that repository's pinned import hashes must not be disturbed. Reuse **only** methodological ideas (clean-room worker vs. dual-ballot audit, Stage-0 deterministic gates) |

### 2. How the private orchestration project Manages Wingnut Without Duplication

Rather than building a bespoke multi-agent runner inside `Desalzes/wingnut`, a private orchestration service (reached over loopback) governs Wingnut research directly through its six `orchestration-provider/1` interfaces:
1. **Task Ownership & Checkpoints (`Task` via `bd v1.4.0`)**: Each hypothesis (`H1.1`..`H3.4`) and milestone maps to a Beads issue with `--if-status open` CAS claims and lease heartbeats so parallel agents never clobber the same RTL module or sweep.
2. **Workspace Isolation (`Workspace` via colocated `jj v0.48.0`)**: Experimental sweeps execute inside isolated `jj` workspaces gated by the orchestrator's pre-export conflict check (`E_UNRESOLVED_CONFLICT`).
3. **Evidence Tracking & Reproducibility (`Verifier`)**: The orchestrator's `Verifier` executes `python3 -m unittest` + `python3 -m wingnut_registry verify --root .` (and in Phase 1, `yosys`/`verilator` regressions), binding the input tree SHA, deterministic seed, exit status, and receipt SHA-256 into an immutable `cc-event/1` handoff record.
4. **Literature & Model Comparisons**: Model comparisons across independent hypothesis generators and clean-room critics attach off-remote provenance via `Git AI` (`refs/notes/ai`), keeping the public Git history clean while preserving full auditability.
