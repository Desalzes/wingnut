# Why measure an in-scratchpad packer?

[EXP-072](../snax-drain/README.md) charged conversion of one row-major ternary matrix for each vector. Its eight-credit mover helped little after charging that cost. A persistent model could pack weights offline or reuse a converted block across vectors. The [new comparison](PROTOCOL.md) concerns the one-vector case with an enforced canonical input.

## Existing mechanisms

- [SNAX](https://arxiv.org/abs/2508.14582) combines accelerator control with shared data access. Its [streamer tutorial](https://kuleuven-micas.github.io/snax_cluster/tutorial/streamer_design.html) shows how strides and port geometry implement different access patterns. The pinned implementation already includes a [multi-transfer transpose](https://github.com/KULeuven-MICAS/snax_cluster/blob/b999090b9bb819d22ccf757f63f0383040392205/hw/chisel/src/main/scala/snax/DataPathExtension/Transposer.scala#L47-L87) and a [512-bit reshuffler](https://github.com/KULeuven-MICAS/snax_cluster/blob/b999090b9bb819d22ccf757f63f0383040392205/hw/chisel_acc/src/main/scala/snax_acc/reshuffle/Transpose.scala#L12-L44).
- [Gemmini](https://github.com/ucb-bar/gemmini/blob/master/README.md#systolic-array-and-transposer) describes a transposer alongside the array. [iDMA](https://pulp-platform.github.io/iDMA/architecture/compute/) describes transforming data in transit. The latter is background only. This experiment uses the existing pinned DMA unmodified.
- [Joint program and layout transformations](https://doi.org/10.1145/3487922) treats layout and program choice together. [On-the-fly conversion for GEMM](https://ieeexplore.ieee.org/abstract/document/10885290) considers a case where the conversion cost cannot be amortized over many executions. Their machines and workloads differ from this test.

## Narrow comparison

Transposing an 8 × 8 block is an established operation. Here each input byte must also produce positive and negative masks, detect a forbidden code and join a stream with 64 activation headers. The two existing 64-bit ports serve the packer and then the mover, with a checked handoff. This keeps DMA, tile and conversion hardware common across the two arms. Software gets both harts during conversion, including the one that drives DMA before and after that interval.

Counting requests alone cannot establish a speedup. The outcome depends on complete charged cycles, including status checks, barriers, memory contention and output retirement. A later comparison of hardware cost would need physical implementations with and without the block.
