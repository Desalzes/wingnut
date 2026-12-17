# Wingnut Executive Summary

**Date**: December 16, 2026  
**Status**: Phase 0 Complete (Foundational Audit, Literature Synthesis, Repository Scaffold, and 3 Executed Software Baseline Receipts)

## 1. Is Wingnut Worth Pursuing?

**Yes -- as a narrowly scoped, falsification-driven open-source architecture lab focused on memory-scheduled mathematical and low-bit streaming datapaths, NOT as a general-purpose chip startup or broad CGRA effort.**

Commodity GPUs (such as the local RTX 5060 Ti 16 GB at 448 GB/s GDDR7) dominate dense floating-point throughput by more than an order of magnitude over low-cost FPGAs, and general runtime-reconfigurable CGRA crossbars lose 50--70% of their FPGA density to multiplexer LUT overhead (`EXP-001` measured `0.76x` LUT efficiency vs. SWAR at 8:1 fan-in). However, two concrete architectural niches offer credible, testable headroom on `$0-$55` open-toolchain targets:
1. **Deep BRAM-pipelined batch-affine modular arithmetic + constant-time `divsteps` hardware rings** (`Track 3`), where GPU per-thread register pressure caps Montgomery batch size around `B=8` (`41.38` field multiplications/step in `_cuda_sota.cu`), whereas an FPGA BRAM ring at `B=256` with a parallel bit-serial Bernstein-Yang `divsteps` inverter cuts effective field multiplications per step by **`5.18x`** (`7.99` `fe_mul`/step) using only `7.53%` of a Lattice ECP5-85F's block RAM (`EXP-003`).
2. **Compile-time specialized low-bit (`1.58`--`4`-bit) LUT-streaming pipelines and dual-queue NVMe/PCIe MoE tier schedulers** (`Tracks 1 & 2`), where single-token decode arithmetic intensity sits near `1 OP/byte` and off-chip memory movement dictates latency.

## 2. Which Research Track Should Lead, and Why?

**Track 3 (Mathematical Computing Accelerators) should lead hardware/RTL implementation**, paired with **Track 2 (Memory-Efficient AI Inference) leading host systems measurement**, while **Track 1 (Reconfigurable Computing) serves strictly as a compile-time specialization substrate rather than a standalone general CGRA product**:

- **Why Track 3 leads RTL**: `Desalzes/Calc_Theory` and `Desalzes/semaev-s3-zero-count` already provide bit-exact mathematical specifications, C/CUDA baselines (`52.05 M inv-steps/s` on RTX 5060 Ti), and deterministic test vectors. Furthermore, a 256-bit modular multiplication + `divsteps` ring fits comfortably inside a `$15-$55` Lattice ECP5 FPGA (`Yosys` + `nextpnr-ecp5`) and directly qualifies for non-dilutive individual cryptography/ZK hardware grants (`NLnet`, `EF ESP`, `Zcash ZCG`).
- **Why Track 2 stays host-system-first**: Inexpensive FPGAs lack HBM or GDDR7 bandwidth (`< 12 GB/s` DDR3 vs. `448 GB/s` on RTX 5060 Ti), so building a standalone low-cost FPGA LLM board will lose to an existing desktop GPU. Track 2 creates immediate value on existing workstation hardware (`goblin-cave` / `llm-research-lab`) by solving decoupled dual-queue `NVMe -> DDR5 -> VRAM` scheduling (fixing the single-queue PCIe pollution uncovered in `EXP-002`) and validating micro-architectural `LUT-GEMV` tiles in RTL simulation.
- **Why Track 1 is subordinated**: Twenty years of CGRA literature (`Plasticine`, `CGRA-ME`, `OpenCGRA`, `RipTide`) and `EXP-001` confirm that soft runtime crossbars on FPGAs pay a compounding routing tax on top of the `3.0x`--`3.5x` FPGA-to-ASIC delay gap (Kuon & Rose). Compile-time Amaranth HDL generator specialization captures `3.77x` higher LUT efficiency than 4:1 runtime CGRA overlays on streaming batches without building a custom compiler stack from scratch.

## 3. Can Tracks Be Combined Productively?

**Partially -- share the host/DMA shell and banked-BRAM stream scheduler, not the arithmetic core.**

- **Combine**: A shared **LiteX / VexRiscv SoC shell**, **multi-banked BRAM ring/FIFO stream controller**, and **verification receipt harness** (`wingnut-experiment-receipt/1`) cleanly serve both Track 3 batch-walker rings and Track 2/Track 1 quantized tile streamers. Subword carry-chain gating (`2/4/8/16`-bit) also cleanly bridges Track 1 Boolean/ANF polynomial kernels (`semaev-s3-zero-count`) and Track 2 ternary/`INT4` `LUT-GEMV` accumulation.
- **Keep Separate**: Do **not** merge a 256-bit pseudo-Mersenne/Montgomery multiplier (`DSP18` cascade + wide fast-carry reduction) with a 1.58/4-bit AI `LUT-GEMV` engine inside a unified runtime-reconfigurable ALU. `EXP-001` demonstrates that adding wide multi-mode operand crossbars inflates PE area from `160` LUT4 to `510`--`894` LUT4 while degrading `Fmax` by `27%`--`39%`.

## 4. What Can Be Reused From Existing Projects?

- **From `Desalzes/Calc_Theory` & `Desalzes/semaev-s3-zero-count`**: Synthetic `secp256k1` pseudo-Mersenne limb arithmetic and `SOTA+` shared-inversion batch step (`_cuda_sota.cu`), Boolean ANF / finite-field polynomial kernels (`semaev-s3-zero-count`, Apache-2.0), exact rational `LDL^T` PSD matrix workloads (`ef003_cert`), SQLite WAL `experiment_registry` design, and `cert-receipt-v1` negative-control schema. *Keep separate*: Lean 4 RH/GRH proof scripts and any live cryptographic puzzle hunts.
- **From `Desalzes/config-control-center` (Project Cairn) & `Desalzes/llm-research-lab`**: Colocated `jj v0.48.0` + Git workspace isolation, `Beads (bd v1.4.0)` CAS task leasing, `Verifier` receipt contract, `CLEAN_ROOM` vs. `AUDIT_SCOPED` multi-agent worker/reviewer separation, `systemd-run` `MemoryMax=18G` cgroup wrappers, and `llm-research-lab`'s empirical `tandem.cpp` / `colibri` / `inferssd` NVMe-to-VRAM MoE throughput baselines.
- **From `Desalzes/futures_daytrading`**: **Zero code reuse** (keep trading logic and market simulators strictly isolated). Reuse only its statistical discipline: Stage-0 deterministic correctness gates before qualitative review, strict calibration-vs-evaluation seed splits, and first-class negative-result ledgers.

## 5. What Is the Minimum Practical Tooling Stack?

Install **only** what the active evidence tier requires:
- **Phase 0 (Today -- `$0`, zero install beyond Python 3.11 stdlib)**: `unittest` + `wingnut_registry` + `EXP-001..003` cycle/trace simulators.
- **Phase 1 (Days 15--45 -- `$0`, 100% FOSS Linux packages)**: `Amaranth HDL` (BSD-2-Clause) -> `Yosys` (ISC) -> `Verilator` (LGPL-3.0/Artistic-2.0) + `cocotb` (BSD-3-Clause) -> `nextpnr-ecp5` + `Project Trellis` (ISC).
- **Phase 2 (Days 45--90 -- Optional `$25-$55` hardware)**: Repurposed **Colorlight i9 (`LFE5U-45F`, 44K LUT4, 72x `18x18` DSPs)** with open carrier board, or **Radiona ULX3S (`LFE5U-85F`)**, plus optional **`$100-$300` Tiny Tapeout** tile (`SKY130` via ChipFoundry, `SG13G2` via IHP, or `GF180MCU` via wafer.space) using **LibreLane + OpenROAD** only after a sub-block proves worthy of physical silicon. Defer `gem5`, `CIRCT`, and `Vivado` until specific system-level hypotheses demand them.

## 6. What Are the Best First Three Experiments?

1. **`EXP-001` (Track 1 -- Executed)**: Bit-exact carry-segmented subword ALU simulator (`2/4/8/16/32`-bit) comparing 4:1 and 8:1 runtime CGRA overlays against SWAR-packed 64-bit lanes and compile-time specialized bitstreams. *Result*: Falsified 8:1 crossbar overlays (`0.76x` SWAR LUT efficiency); validated compile-time specialization (`11.41` Gops/s/1k-LUT4 on streaming batches).
2. **`EXP-002` (Track 2 -- Executed)**: Event-driven `NVMe -> DDR5 -> VRAM` MoE trace simulator calibrated to `goblin-cave` (`448 GB/s` VRAM, `24 GB/s` PCIe, `5.8 GB/s` + `75 us` NVMe). *Result*: Falsified single-queue 3-layer MTP prefetch against the `>= 30%` stall-reduction bar (`19.51%` achieved at 80% accuracy; degraded at 55% accuracy due to PCIe DMA pollution), motivating **Hypothesis `H2.2` (decoupled dual-queue NVMe `io_uring` -> RAM + thresholded RAM -> VRAM DMA)**.
3. **`EXP-003` (Track 3 -- Executed)**: Bit-exact 256-bit `secp256k1` pseudo-Mersenne, CIOS Montgomery, and Bernstein-Yang `divsteps` pipeline model. *Result*: Empirically refuted unnormalized Jacobian pseudorandom walks via a Z-equivalence divergence canary, and demonstrated a **`5.18x` reduction** in effective field multiplications per step at `B=256` (`7.99` vs. `41.38` in GPU `B=8`) at `7.53%` ECP5-85F EBR utilization.

## 7. What Is the Realistic Funding Path?

Do **not** incorporate, hire consultants, or apply to U.S. SBIR/STTR on Day 1. Follow a verified December 2026 three-stage ladder:
1. **Months 0--3 (`$0` entity overhead, Unincorporated Individual + optional Hack Club HCB 501(c)(3) fiscal sponsorship at 7% fee)**: Publish `Desalzes/wingnut` with reproducible RTL synthesis results (`EXP-003` ported to Amaranth + `Yosys`/`nextpnr-ecp5`), then apply as an individual to **NLnet's General Open Call** (`EUR 15,000`--`EUR 50,000`, milestone MoU, **March 3, 2027** deadline -- noting that legacy `NGI Zero Commons/Core/Entrust` closed by June 1, 2026 and EU `Restack` enforces a 60% Horizon Europe budget rule unless partnered with an EU co-developer) and monitor **Ethereum Foundation ESP Wishlist/RFPs** and **Zcash Community Grants** (bi-weekly rolling votes, solo-eligible) for modular/ZK hardware alignment. *(Skip Sovereign Tech Agency and Crowd Supply today: STA disqualifies greenfield prototypes, and Crowd Supply requires a physical EVT product BOM.)*
2. **Months 4--9 (`$100-$300` physical proof)**: Recruit 1--2 open-silicon contributors via **FOSSi Foundation** (`Latch-Up` / `ORConf` / GSoC umbrella), measure real FPGA wall-power/throughput on an ECP5 board, and optionally tape out a compact `divsteps` or `LUT-GEMV` tile on **Tiny Tapeout** (post-Efabless `SKY130`/`SG13G2`/`GF180MCU`).
3. **Months 9--18 (`$305,000` Phase I scale-up -- ONLY if commercializing full-time)**: Form a single-member LLC and submit an **NSF `26-510` SBIR/STTR Project Pitch** (reauthorized through Sept 30, 2031 under Public Law 119-83) **only** if prepared to satisfy the strict `>= 51%` small-business PI primary employment rule (`<= 19.6 hrs/wk` outside employment) and commercial IP licensing thesis.

## 8. What Should Happen in the Next 7 Days?

1. **Publish `Desalzes/wingnut` and verify private issue text (Day 1)**: Unpack this repository into `~/projects/wingnut`, run `gh issue view 8 --repo Desalzes/Calc_Theory` and `gh issue view 13 --repo Desalzes/config-control-center` locally to reconcile any private acceptance criteria not mirrored to Drive, and run `./scripts/publish_github.sh`.
2. **Port `EXP-003` (`B=256` Montgomery + `divsteps` core) to Amaranth HDL + Verilator (Days 2--5)**: Install `amaranth`, `yosys`, `verilator`, and `nextpnr-ecp5` in an isolated Python venv; implement the 742-step bit-serial `divsteps` unit and 18x18-tiled `secp256k1` reducer in Amaranth; verify bit-exact equivalence against `secp256k1_pipeline_model.py` across 10,000 random vectors (`CYCLE_ACCURATE_RTL_SIM`).
3. **Run 5-seed `nextpnr-ecp5` synthesis & test dual-queue DMA in `EXP-002` (Days 6--7)**: Record true post-PnR LUT4, `MULT18X18D`, EBR, and `Fmax` (`SYNTHESIS_PNR_ESTIMATE`) for `LFE5U-45F`/`85F` without buying hardware, and test Hypothesis `H2.2` (separating NVMe->RAM `io_uring` prefetch from confidence-gated RAM->VRAM PCIe DMA) against `EXP-002`'s falsified single-queue baseline.
