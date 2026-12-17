# Shared Architecture Analysis: Where Unification Helps and Where Specialization Wins

A frequent failure mode in exploratory hardware projects is forcing mathematically unrelated workloads (such as 256-bit cryptographic prime-field reduction and 2-bit quantized LLM dot products) through a single "universal reconfigurable processing element" for conceptual elegance. On FPGAs and small ASICs, premature datapath unification incurs a severe multiplexer, wiring, and critical-path frequency tax.

This document defines the exact engineering boundary between **genuinely reusable shared infrastructure** and **specialized execution datapaths** in Wingnut.

---

## 1. Decision Matrix: Combine vs. Specialize

| Architectural Layer | Share Across Tracks? | Engineering Verdict & Quantitative Justification |
| :--- | :---: | :--- |
| **1. Host SoC Shell, Control Bus & DMA Framing (`LiteX` + `VexRiscv` CFU/Wishbone/CSR)** | **SHARE (Tracks 1, 2, 3)** | Every FPGA experiment requires deterministic host-to-board command framing, cycle counters, test-vector DMA injection, and result readback. Standardizing one `LiteX` / `Amaranth` host shell saves `70%+` of board bring-up effort with `< 1,800 LUT4` fixed overhead. |
| **2. Multi-Banked Dual-Port BRAM Stream Ring & Skid-Buffer Controller** | **SHARE (Tracks 1, 2, 3)** | Both Track 3 (`B = 256` batch-walker state streaming at `II = 1`) and Track 2 (`H2.3`packed ternary/2-bit weight streaming into `LUT-GEMV` ports) share identical dual-port EBR read-ahead, credit-based backpressure skid buffers, and deterministic pipeline-hazard interlocks. |
| **3. Verification Receipt Harness & `cocotb` Cosimulation Rig** | **SHARE (Tracks 1, 2, 3)** | `wingnut_registry`, `schemas/experiment-receipt-v1.schema.json`, and Python golden-reference -> `cocotb`/`Verilator` differential fuzzing apply identically across all three tracks. |
| **4. Subword Carry-Segmented Adder / Popcount Slices (`2/4/8/16`-bit)** | **SHARE (Tracks 1 & 2 ONLY)** | Low-fan-in (`<= 4:1`) carry-gated `CCU2C` slices (`EXP-001`: `3.03` Gops/s/1k-LUT4) cleanly serve both Track 1 Boolean/small-ring kernels (`H1.3`) and Track 2 `LUT-GEMV` activation table precomputation / partial-sum accumulation (`H2.3`). |
| **5. 256-Bit Modular Multiplier + `divsteps` Inverter vs. `1.58/4`-Bit AI `LUT-GEMV` Core** | **KEEP STRICTLY SEPARATE** | **Do NOT unify.** Track 3 requires `17x17` `MULT18X18D` DSP cascades, 272-bit redundant carry-save registers (`16 x 17b`), and 256-bit conditional `+/- p` datapaths (`H3.1`, `H3.2`). Track 2 `LUT-GEMV` (`H2.3`) uses **zero DSP multipliers**, narrow 16-bit integer accumulators, and high-port-count distributed LUTRAM tables. Wrapping a runtime crossbar around both inflates LUT4 area by `2.2x`--`3.7x` (`EXP-001` 8:1 mux penalty) and forces the fast narrow accumulators to run at the slow wide-datapath clock! |
| **6. Host NVMe `io_uring` -> DDR5 -> GPU PCIe Scheduler** | **SPECIALIZE (Track 2 Host)** | Operates on multi-megabyte OS/CUDA memory pages (`2.5`--`10 MiB` blocks) over PCIe 4.0 x16 (`24 GB/s`), three orders of magnitude coarser than on-chip FPGA EBR words. |

---

## 2. Reference Architecture of the Shared "Wingnut Stream Shell"

Rather than a monolithic universal ALU, Wingnut standardizes a **modular socket architecture** (implemented in `Amaranth HDL`) in which specialized Track 1, Track 2, or Track 3 **Streaming Kernels (`WingnutKernelSignature`)** plug into a common, verified **Stream & Telemetry Shell**:

```text
+-------------------------------------------------------------------------+
|                     Host Workstation (Linux / Python)                   |
|   wingnut_registry (SQLite receipts)  <-->  cocotb / USB-FIFO / LitePCIe|
+------------------------------------+------------------------------------+
                                     | Packetized Stream Bus
+------------------------------------v------------------------------------+
|                Wingnut Shared FPGA Stream Shell (Amaranth)              |
|  +----------------------+  +-----------------------+  +--------------+  |
|  | Command & Seed CSRs  |  | Cycle / Stall / Bubble|  | Fault-Canary |  |
|  | (Deterministic Init) |  | Hardware Perf Counters|  | Injector Mux |  |
|  +----------+-----------+  +-----------+-----------+  +------+-------+  |
|             |                          |                     |          |
|  +----------v--------------------------v---------------------v-------+  |
|  |    Parameterized Dual-Port EBR Ring & Credit Skid-Buffer Engine   |  |
|  |    (Configurable Width W in {64..1152b}, Depth B in {16..1024})   |  |
|  +---------------+-----------------------------------+---------------+  |
|                  | Valid/Ready Stream In              | Stream Out      |
|  +---------------v-----------------------------------v---------------+  |
|  |          PLUGGABLE SPECIALIZED DATAPATH SOCKET (Compile-Time)     |  |
|  |   Socket A (Track 3): 16x17b Karatsuba P_C Ring + 742-step divsteps| |
|  |   Socket B (Track 2): 16-port Distributed-RAM Ternary LUT-GEMV    |  |
|  |   Socket C (Track 1): Compile-Specialized Subword / ANF Pipeline  |  |
|  +-------------------------------------------------------------------+  |
+-------------------------------------------------------------------------+
```

### Why Compile-Time Socket Composition Beats a Runtime Universal Overlay

1. **Zero Unused Crossbar Silicon**: In `EXP-001`, moving from a compile-time specialized 64-bit subword lane (`160 LUT4`, `185 MHz`) to an 8:1 runtime-reconfigurable CGRA PE (`894 LUT4`, `112 MHz`) cost **`5.59x` more LUTs** and **`39.5%` clock frequency**, yielding **`8.0x` lower steady-state throughput-per-LUT** (`11.41` vs. `1.43` Gops/s/1k-LUT4). Because an ECP5-45F/85F SRAM bitstream reloads in **`~15`--`25 ms`** over fast SPI/JTAG, swapping specialized socket bitstreams between distinct batch workloads achieves true hardware reconfigurability without paying the cycle-by-cycle multiplexer tax.
2. **Hardware-Enforced Telemetry & Negative Controls**: By embedding hardware cycle, pipeline-bubble, backpressure-stall, and 1-bit fault-injection canary counters into the shared **Wingnut Stream Shell**, every specialized kernel automatically inherits matched-condition observability and `wingnut-experiment-receipt/1` hardware verification compatibility.
3. **Clean Migration Path to Tiny Tapeout ASIC Tiles**: A single Tiny Tapeout SKY130/SG13G2/GF180 tile (`~1,000` standard cells / `~256` flip-flops per `1x1` tile, scaling up to `8x2` tiles) has tightly multiplexed I/O pins (`8` dedicated inputs, `8` outputs, `8` bidirectional). Standardizing a narrow credit-controlled stream socket interface allows a validated sub-block (such as a bit-serial `divsteps` core or a 4-trit `LUT-GEMV` accumulator slice) to move from ECP5 FPGA verification into a `$100`--`$300` LibreLane/OpenROAD ASIC shuttle without redesigning its interface protocol.
