# Does hardware streaming save cycles once transfers are counted?

[Wingnut #67](https://github.com/Desalzes/wingnut/issues/67) asks whether a small accelerator warrants further study. This control measures one FP64 vector operation, `z = a*x + y`, on a simulated Snitch cluster. It tests the joint effect of the stream registers, floating-point repetition and their setup costs. Low-bit matrix-vector multiplication, host memory performance and hardware purchasing decisions require different evidence.

## Decision fixed before measurement

Use [the registered grid](protocol.json). With 512 elements per tile, double buffering, at most one 64-byte backing-store transfer every four cycles and one cycle of response latency, require **at least 10% fewer whole-job cycles** than the scalar fused loop in both replays. This is a screening threshold chosen for this experiment. It corresponds to a 16-byte/cycle ceiling before contention, independent of any board clock. Use integer cross multiplication. Do not select a different winning condition from the sweep.

Register the hypothesis in a new SQLite file using `python3 research/snitch-axpy/register.py /path/to/new.sqlite` from the Wingnut root. Keep the protocol hash, code revision and original registration alongside the logs. Preserve all losses. Mark the test inconclusive if a required run is invalid, cannot be reproduced or lacks its control. An independently verified result belongs to the cycle-accurate RTL simulation tier only.

## Invariants and controls

- Pin [Snitch Cluster](https://github.com/pulp-platform/snitch_cluster/tree/8142c0f2da6b08dd60f2169d15fb4079a9f44a76) with `cfg/default.json`. Use eight compute harts and one DMA hart. Start each run in a fresh process. Compare `axpy_fma` with `axpy_opt` at identical tile size, buffering, input addresses and bus settings. Check actual execution of the intended instructions in all compute traces.
- For index `i` from 0 to 2,559 set `a=3/2`, `x[i]=(2*i+1)/8192`, `y[i]=(i-2560)/8192`. The exact binary64 result is `(8*i+3-5120)/16384`. Verify every output bit. Reject swapped inputs, a corrupted result and missing, duplicate or mislabeled observations. Use no measured outcome to choose data.
- On a common cycle clock, take the first of the nine synchronized start markers before argument DMA and the last stop after the final writeback and barrier. Do not add overlapping intervals. Keep startup, output verification and trace processing outside this window. Preserve repeated cycle counts, exact outputs and matched program inputs. Attribute stalls only to observable events.
- Reproduce the unmodified testbench at a one-cycle gap and response delay using its original buffer depth before interpreting the modified port. Compare both kernels and buffer modes with a 512-element tile. Require matching cycle counts and outputs. Treat the controlled matrix with a fixed 32-entry bridge setting as a distinct testbench.
- Use the wide interface only. Reads and writes share the gap limit. Check grant spacing, response timing, addresses, write strobes and complete vector transfers against the ELF. Report protocol overhead separately from the 61,440 vector bytes. Vary response delay at a fixed gap. Report the grant ceiling separately from measured throughput. Retain all tile sizes, including placement effects and losing cases.

## Prior work and scope

[Stream Semantic Registers](https://doi.org/10.1109/TC.2020.2987314) describe implicit memory operations. [Snitch](https://arxiv.org/abs/2002.10143) adds a repetition mechanism for floating-point instructions. [Occamy](https://arxiv.org/abs/2501.07330) implements a larger multicluster system. Its [dependency lock](https://github.com/pulp-platform/occamy/blob/d5d0d8320bb633c36319e5477006d4c17cf0e448/Bender.lock#L165-L169) selects a different Snitch revision. The [pinned AXPY source](https://github.com/pulp-platform/snitch_cluster/blob/8142c0f2da6b08dd60f2169d15fb4079a9f44a76/sw/kernels/blas/axpy/src/axpy.h) offers both implementations in a common tiled driver. This study measures that driver in a controlled simulation. It cannot validate an Occamy silicon result.
