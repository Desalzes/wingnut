# Does scratchpad read-ahead save 10% of a complete ternary job?

**EXP-070 · H2.7 · CYCLE_ACCURATE_RTL_SIM**

This prospective test addresses [#67](https://github.com/Desalzes/wingnut/issues/67). The earlier [Snitch experiment](../snitch-axpy/README.md) used a different processor configuration and floating-point code. Its results do not predict this job. The [SNAX stock control](STOCK.md) checks the build on an integer ALU. Keep it separate from the measurements below.

## One intervention

Use [SNAX b999090](https://github.com/KULeuven-MICAS/snax_cluster/tree/b999090b9bb819d22ccf757f63f0383040392205), the stock guide's tool pins and two harts. Regenerate the attachment for a logarithmic interconnect with 32 banks of 64-bit words and 128 KiB total. Preserve full address reachability, equal static priority, zero fabric cuts and identical bank placement. Connect one reader and one writer, each with one 64-bit channel, one spatial lane, one temporal dimension, depth eight, stride eight bytes and no extensions. Check the elaborated cores, widths, CSR map, arbitration, queue depths and actual SRAM banks.

In both modes use the exact [EXP-068 serial table](https://github.com/Desalzes/wingnut/blob/0a0114abf6369d51014ef623c96a63671a4949aa/research/ternary-tile/tile.py) Verilog identified in [protocol.json](protocol.json). Include every table build edge. Use one model and one ELF. Select only the read policy with a one-bit simulated host descriptor. Both arms share the same address generation, writer, CSRs, clocks, reset, route, allocation, generated streamer and fall-through reader response queue. Preserve pipelining and simultaneous retirement and replacement. The ordinary registered response FIFO combined with one credit would impose a serialization bubble on the control. Test full-rate consumption on a no-stall burst before using the comparison.

- **Demand** allows at most one granted but unconsumed input. A grant can replace a consumption on the same edge. Expose the next request only when the tile can take data. Do not request a group's first weight while its header is still owed, including the edge accepting the header. Block lookahead throughout setup.
- **Stream** allows the same mover to read ahead through setup, up to eight granted but unconsumed inputs including any return in flight. Hold exposed requests stable until granted under either policy. Never mask an accepted response. Require exactly one response one edge after each grant. Check the actual data, addresses, strobes, order, queue occupancy, occupancy plus reservations and every write at the bank. A response pulse alone cannot prove a commit.

This isolates input data prefetch, with a common output path and hardware allocation. It does not compare two chips or remove streaming address arithmetic. With uncontended service and a single-edge response, ideal setup prefetch saves only one refill edge per group. Whole-job savings could be much smaller than the threshold. Report the measured result even when it is small, zero or negative.

## Matched workload and clock

Generate the first canonical 256 × 256 signed ternary fixture and 256 INT8 activations from EXP-068, seed 20261227. Verify all four [region hashes](protocol.json). Feed the unconverted host image to the model. Four trits per row-major byte, least significant pair first. Codes 00, 01 and 10 encode zero, positive and negative. Reject 11. All regions start on 64-byte boundaries. Both runs see identical bytes except the one policy bit. Separate the ELF, descriptor, completion sentinel, DMA buffers, scratch, stacks and runtime data. Check the final memory image independently.

Start at the first registered core 0 observable transition to 0x51 after boot, before the descriptor read and any payload preparation or movement. Synchronize the DMA hart behind that marker. Include all of the following work.

1. Read the mode and transfer 16,384 weight and 256 activation bytes into scratch by DMA. Wait and synchronize.
2. The same RV32 code converts every weight byte to two sign masks. Form 64 group-major records. Each has one zero-extended 64-bit header of four activations followed by 32 64-bit words of eight rows. Verify every one of the 16,896 packed bytes. Fence before programming the common reader and writer. Count all configuration, launch, synchronization, polling and wait edges.
3. Accept exactly 2,112 inputs, build all 64 tables of 16 entries and drain 256 results. Sign-extend 18-bit results to 64 bits. Wait for all writes and returns, empty queues and idle movers. DMA 2,048 bytes out. Wait and synchronize both harts.
4. Stop at the committed narrow external write of the dedicated success tag after output commitment. Subtract the start edge index from this edge index. Verify the 256 signed external outputs by direct integer dot products on the original input. Require a clean exit and one success tag. Do not count validation or add overlapping stalls to elapsed time.

The payload has 260 inbound and 32 outbound 64-byte beats. Account separately for fetches, control and other traffic. Both modes pay the same simulated wide memory service rule, one acceptance per gap at the shared register bus, earliest next acceptance at the previous accepted edge plus the gap. Qualify valid and ready together, including side effects. Preserve native response handling. Prove gap-one parity against the unregulated path with matched work. Leave the narrow memory path unchanged. No physical host link, pre-dispatch conversion into canonical trits, boot time, full model or silicon timing is included.

## Decision and controls

Use a fresh reset for every run. Record two repetitions of each mode at the primary gap of four edges and at the diagnostic gaps of one and sixteen. Fix all inputs, executable and design before looking at primary performance. Use exact integer elapsed cycles. The primary criterion is **100 × stream ≤ 90 × demand** on both repetitions. Neither diagnostic can rescue a miss. Require repeatable events and times per condition. No selection across modes, timers, seeds, gaps or software versions. Hold all first attempts and logs. Keep validation failures separate from scientific results.

Check all 81 legal trit groups and 175 illegal bytes, signed endpoints, stable stalls, reset and recovery, missing, duplicated or mistimed transactions, illegal prefetch, a flipped mask and a changed result. Bind the checks to the compiled software and timed model. Distinguish offline corruptions from simulated fault injection. Require bounded completion, no skipped controls and identical timing boundaries. Stop a trial after five million rising edges. A timeout, arithmetic disagreement, missing probe, mismatched configuration, incomplete coverage or nondeterminism yields no performance verdict. A valid miss falsifies this specific 10% hypothesis. Do not infer hardware speed or recommend a purchase from this model alone.
