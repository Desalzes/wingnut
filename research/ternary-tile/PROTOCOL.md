# Can one precomputed table feed eight exact ternary dot products efficiently?

This tests the table construction and read costs in [H2.3](../../docs/architecture-tracks.md) as a component study for [#67](https://github.com/Desalzes/wingnut/issues/67). Use [the fixed decision and dimensions](protocol.json). No model training, host benchmark, SNAX integration, power, board or system performance claim follows from this comparison.

## Arithmetic and prior work

Four trits have 81 possible patterns. A single 16-entry address would lose information. For each four signed INT8 activations, build all 16 signed subset sums. A byte holds the positive subset in bits 0 to 3 and the negative subset in bits 4 to 7. A group contribution is the first sum minus the second. A bit selected by both masks cancels. For canonical weights the masks are disjoint. Sign-extend before negation. A group ranges from -512 to 512. An entire 256-term dot ranges from -32,768 to 32,768.

[T-MAC](https://doi.org/10.1145/3689031.3696099) and [LUT-GEMM](https://proceedings.iclr.cc/paper_files/paper/2024/file/a4f98ce85f440ee269b0df57b4368719-Paper-Conference.pdf) motivate charging table construction. [TeLLMe v2, §3.2](https://arxiv.org/html/2510.15926v2) compares ternary FPGA engines and [Geens et al.](https://doi.org/10.1109/ISPASS69572.2026.00048) study ternary lookup generators. [FINN](https://github.com/Xilinx/finn) motivates measuring the whole stream. [Gemmini](https://github.com/ucb-bar/gemmini) and [SNAX](https://github.com/KULeuven-MICAS/snax_cluster) have wider system boundaries. These methods are prior art. Here we isolate a particular representation on an ECP5.

## Fixed interface

Use the same top module `ternary_tile` and ports in all three builds. Input `clk`, active-high synchronous `rst`, `i_valid`, `i_data[63:0]`, `o_ready`. Output `i_ready`, `o_valid`, `o_data[17:0]` (signed). Transfer only on a rising edge with both valid and ready and reset low. Reset aborts a partial frame. No data transfer during reset. Hold offered data stable through backpressure. No interleaved frames.

Each frame computes a 256 by 256 matrix times a vector. For each of 64 column groups, accept one activation beat (four little-endian signed bytes in the low 32 bits, high 32 zero), then 32 beats of eight packed weight bytes. Lane zero is the low byte. Beat b covers rows 8b to 8b+7. After the final group drain 256 signed outputs in increasing row order. An unstalled frame has 2,112 accepted input beats and 256 accepted output beats. Include setup, all backpressure, accumulation and drain from the first offered activation through the last accepted output, counting both edges. The transport is already packed. No packing acceleration is credited.

- `tree` selects +x, -x or zero independently and adds the four signed terms. Reuse the four registered activations for each beat.
- `table` builds one 16-bit subset entry per cycle for 16 cycles after each activation beat. Use 16 concurrent read ports across eight lanes with explicit distributed memory copies. Charge every write and all replicas. Verify the mapped resources.
- `parallel` computes all 16 registered sums in parallel and uses combinational selection. Report this separately regardless of the primary result. No winner selection across variants.

Include identical dynamic row accumulation and serialized output logic. Check the same synthetic signed input frames against independent integer dots in Verilator and cocotb. Include all 81 canonical trit patterns, overlapping masks, extreme signs, the positive 32,768 endpoint, multiple frames, reset, consecutive group changes and stalled I/O. Use seed 20261227 for pseudo-random stimulus. Inject an output error and require detection. Check mapped netlists as a separate control where feasible.

## Implementation comparison

Use the pinned OSS CAD Suite 2026-12-16, Amaranth 0.5.10, Yosys `synth_ecp5 -top ternary_tile -nodsp`, and nextpnr-ecp5 with `--25k --package CABGA381 --speed 6 --freq 50` and all five fixed seeds. Identical automatic pin placement policy on a generic package. Preserve any failures and all timing reports. Require zero DSP blocks, successful routing and the target clock in every primary and baseline run. Report median and range for post-route Fmax. Unconstrained package I/O does not establish board timing.

Count two equivalent operations per matrix element including zero weights. At 50 MHz the rate is `2 * 256 * 256 * 50 / (1000 * frame_cycles)` GOPS. Compare efficiencies by multiplying the measured cycle count and charged area using integers. Report raw Yosys LUT4 count and placed combinational sites separately, with a 120-unit charge per EBR for each. A raw LUT4 count omits carry and distributed memory cells. Do not add them again to the packed count. Preserve failures, mismatches and losses. This tests the ternary tree comparison only. It makes no claim against a DSP implementation, CPUs or a fully integrated cluster.
