# Wingnut

**Open-source, falsification-driven research into reconfigurable, memory-efficient AI, and mathematical computing architectures.**

Wingnut (`Desalzes/wingnut`) is an experimental computer architecture research repository investigating where specialized spatial dataflows, memory-hierarchy scheduling, and custom multi-precision datapaths yield measurable advantages over commodity CPUs and GPUs -- and where existing architectures or software optimizations already dominate.

> **Experimental Status Notice**: Wingnut is an early-stage research and simulation effort. Every hypothesis in this repository is treated as provisional until tested against a matched baseline with automated negative controls. Software trace simulations (`SOFTWARE_TRACE_SIM`) establish arithmetic bit-exactness and analytical resource bounds; they are **never** cited as physical hardware speedups prior to RTL cycle verification (`Verilator`), multi-seed FPGA place-and-route (`Yosys` + `nextpnr`), and on-board power/timing measurement.

## Research Tracks

1. **Track 1 -- Reconfigurable Computing Architectures**: Subword-adaptive LUT/DSP streaming pipelines, low-overhead FPGA overlays, and compile-time bitstream specialization versus general coarse-grained reconfigurable array (CGRA) routing overhead.
2. **Track 2 -- Memory-Efficient AI Inference**: Three-tier `NVMe -> DDR5 -> VRAM` Mixture-of-Experts (MoE) weight streaming, asynchronous DMA lookahead scheduling, and multiplication-free lookup-table (`LUT-GEMV`) low-bit execution under severe off-chip memory bandwidth walls.
3. **Track 3 -- Mathematical Computing Accelerators**: Deep BRAM-pipelined 256-bit modular arithmetic, Montgomery simultaneous batch inversion, and constant-time Bernstein-Yang `divsteps` engines for latency-stalled finite-field and elliptic-curve workloads.

## Initial Baseline Results (Tier: `SOFTWARE_TRACE_SIM`)

All three Phase 0 experiments run deterministically using only the Python 3.11+ standard library and record SHA-256-verified receipts in `results/wingnut_registry.sqlite`:

| Experiment | Hypothesis | Matched Baseline | Primary Quantitative Result | Status in Tier |
| :--- | :--- | :--- | :--- | :--- |
| `EXP-001` | `H1.1`: Runtime subword CGRA lane vs. SWAR & compile-time specialization | `fixed64_swar` (240 LUT4 @ 165 MHz, `1.875` Gops/s/1k-LUT4) | 4:1 fan-in reaches `3.025` Gops/s/1k-LUT4 (`1.61x`), but 8:1 crossbar drops to `1.432` (`0.76x` vs. SWAR); compile-specialized streaming hits `11.406` (`3.77x` over 4:1 CGRA) | `PARTIALLY_SUPPORTED` (wide-crossbar overlay falsified) |
| `EXP-002` | `H2.1`: Single-queue 3-layer MTP prefetch + frequency pinning cuts MoE stall `>= 30%` | `reactive_lru` on 32L x 64E top-4 MoE (`10.998` ms stall/tok, `64.61` tok/s) | 80%-accurate MTP prefetch + pinning cuts stall by `19.51%` (`8.852` ms/tok, `75.01` tok/s), missing the `30%` bar due to `8.38%` cold NVMe read floor and `11.34` GiB wasted PCIe traffic; 55% accuracy erases pinning gains | `FALSIFIED` (against `>= 30%` single-queue target) |
| `EXP-003` | `H3.1`: Deep BRAM batch-affine + `divsteps` ring vs. GPU `B=8` Fermat & Jacobian walk | `gpu_b8_fermat` (`_cuda_sota.cu` model: `41.375` `fe_mul`/step) | Refutes unnormalized Jacobian walks via Z-equivalence divergence canary; `B=256` + `divsteps` reduces effective cost to `7.988` `fe_mul`/step (`5.18x` reduction) using `7.53%` of ECP5-85F EBR | `SUPPORTED_IN_TIER` (advance to Amaranth RTL) |

## Quickstart (Zero External Dependencies)

```bash
# Run automated bit-exactness, capacity-invariant, and negative-control tests
python3 -m unittest discover -s tests -v

# Execute EXP-001, EXP-002, and EXP-003 and write verified SQLite WAL receipts
python3 experiments/run_all_baselines.py

# Verify SHA-256 hashes of all registered result artifacts
python3 -m wingnut_registry verify --root .
```

## Documentation Map

- `EXECUTIVE_SUMMARY.md`: Concise answers to the eight founding feasibility, priority, tooling, and funding questions.
- `docs/foundational-research.md`: Bottleneck analysis, cited literature and prior-art review, and reuse boundaries with `Desalzes/Calc_Theory` and Project Cairn (`Desalzes/config-control-center`).
- `docs/architecture-tracks.md`: Track comparison and 10 scored, falsifiable hypotheses (`H1.1`--`H3.4`).
- `docs/shared-architecture.md`: Cross-track shared infrastructure analysis (where unification helps vs. where specialization wins).
- `docs/ai-research-methodology.md`: Capabilities and failure modes of AI in hardware design, multi-agent clean-room verification workflow, and anti-hallucination gates.
- `docs/experimental-platform.md`: Minimum practical FOSS EDA stack (`Amaranth`, `Verilator`, `Yosys`, `cocotb`, `nextpnr-ecp5`), low-cost FPGA board matrix, and experimental metrics specification.
- `docs/funding-strategy.md`: Verified December 2026 grant, open-silicon shuttle, fiscal sponsorship, and technical contributor strategy.
- `docs/90-day-roadmap.md`: Gated 90-day execution schedule from software simulation to synthesized ECP5 RTL and initial grant submission.
- `docs/first-experiments.md`: Full design, baselines, negative controls, and empirical tables for `EXP-001`, `EXP-002`, and `EXP-003`.

## Ecosystem Lineage & Planning Issues

Wingnut reuses verification patterns and synthetic mathematical workloads from companion projects without coupling to private research state:
- Mathematical workload and SQLite receipt lineage: `https://github.com/Desalzes/Calc_Theory/issues/8` and public finite-field benchmark suite `https://github.com/Desalzes/semaev-s3-zero-count`.
- Multi-agent task graph, receipt verification, and clean-room execution governance: `https://github.com/Desalzes/config-control-center/issues/13` (Project Cairn).

## Collaborators Wanted

Wingnut is organized around reproducible artifacts rather than pitch decks. We are actively looking for collaborators interested in:
- **FPGA & RTL Engineering**: Implementing and benchmarking the Track 3 `B=256` Montgomery + Bernstein-Yang `divsteps` ring and Track 1 carry-segmented streaming slices in `Amaranth HDL` / `SystemVerilog` on Lattice ECP5 (`$15-$55` Colorlight i5/i9 or ULX3S).
- **Systems & Local LLM Inference**: Validating dual-queue NVMe `io_uring` + PCIe async DMA scheduling and FPGA/CPU `LUT-GEMV` kernels against `llama.cpp` / `tandem.cpp` baselines.
- **Formal & Cosimulation Verification**: Building `SymbiYosys` equivalence proofs and `cocotb` fault-injection harnesses for modular arithmetic pipelines.

See `CONTRIBUTING.md` and `REPRODUCIBILITY.md` before opening a pull request.

## Licensing

To maximize compatibility with both open-source silicon ecosystems (`lowRISC/OpenTitan`, `Chipyard`, `LiteX`, `FOSSi`) and non-dilutive research grants (`NLnet`, `EF ESP`, `Zcash ZCG`) while preserving future commercial ASIC hardening options:
- **Software, Simulators, and Scripts** (`experiments/`, `wingnut_registry/`, `scripts/`, `tests/`): `Apache-2.0`
- **Synthesizable RTL and Gateware** (`rtl/`, `hw/`): `Solderpad Hardware License v2.1` (`SHL-2.1`, an Apache-2.0 extension for hardware IP)
- **Documentation and Reports** (`docs/`): `CC-BY-4.0`
