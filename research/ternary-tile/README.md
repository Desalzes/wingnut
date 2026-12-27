# Serial table setup outweighs the savings in packed logic

**EXP-068 · H2.5 · SYNTHESIS_PNR_ESTIMATE · FALSIFIED**

At 50 MHz, building a 16-entry table for every group of four activations took **1,024 extra cycles per frame**. The table used 37.40% fewer raw LUT4 cells than the direct signed tree, but only 6.60% fewer packed combinational sites. Throughput per raw LUT4 rose 11.54%. Throughput per packed site **fell 25.24%**. The [registered comparison](PROTOCOL.md) requires an improvement on both measures.

This is one component of the [low-bit accelerator investigation](https://github.com/Desalzes/wingnut/issues/67). The interface accepts already packed data. It excludes weight conversion, external memory, controllers and host I/O. Keep the tree as the reference for this interface. A system comparison needs to charge those missing costs.

## What each cycle buys

Each design accepts 64 groups of one activation beat and 32 weight beats on a 64-bit stream. Every weight beat updates eight rows. Two pipeline edges and 256 serialized output transfers complete the frame. With continuous input and a ready sink, that takes 2,370 edges. The serial lookup version adds 16 build edges to every group. The separate parallel control computes all 16 entries at once.

| Design | Frame cycles | GOPS at 50 MHz | LUT4 | Packed sites | Efficiency per LUT4 | Efficiency per packed site |
|---|---:|---:|---:|---:|---:|---:|
| Direct signed tree | 2,370 | 2.7652 | 722 | 1,818 | 1.0000× | 1.0000× |
| Serial table, primary | 3,394 | 1.9309 | 452 | 1,698 | 1.1154× | 0.7476× |
| Parallel table, diagnostic | 2,370 | 2.7652 | 2,218 | 3,188 | 0.3255× | 0.5703× |

The convention counts two equivalent operations per matrix entry, including zero weights. Multiply cycles by area plus 120 per embedded RAM block. Divide the tree's product by the design's product for relative efficiency. Lower integer products win. The serial table reduced the raw product from 1,711,140 to 1,534,088 and raised the packed product from 4,308,660 to 5,763,012. No selection across designs or placement seeds enters the decision.

### Why the cell counts differ

Four ternary weights have 81 canonical encodings. A four-bit address alone cannot select every pattern. Each lane reads the positive and negative subset sums separately and subtracts them. All 16 reads have independent addresses. A broadcast write updates 16 copies of the table. Each 16-bit copy uses four 16×4 distributed memory primitives. The accumulator uses another 80 primitives in every variant.

| Design | Distributed 16×4 | FF | Logic sites | Carry sites | Distributed RAM sites | Write reservations | Internal Fmax in MHz, median (range) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Tree | 80 | 346 | 722 | 616 | 320 | 160 | 107.34 (106.09 to 113.53) |
| Serial | 144 | 458 | 452 | 382 | 576 | 288 | 104.33 (103.23 to 108.32) |
| Parallel | 80 | 466 | 2,218 | 490 | 320 | 160 | 110.64 (107.98 to 113.68) |

The last four area columns partition `TRELLIS_COMB`. The 384 additional occupied sites for the 64 table primitives are already included. All 15 placements met the internal clock constraint with zero DSP and zero embedded block RAM. The five fixed seeds describe placer variability on the chosen ECP5 target. Automatic package pin placement and unconstrained external I/O give no board timing guarantee.

## Checks and limitations

- [The Amaranth tile](tile.py) was simulated in Verilator with cocotb. All 768 outputs per design matched signed integer dots across three frames, including all 81 canonical patterns, all 256 byte values, overlapping mask cancellation and the ±32,768 endpoints. Only the unstalled frames set the measured cycles. Random stalls exercise stability. Input waits change random number consumption, so those stressed timings have different schedules.
- [The separate mapped check](mapped_check.py) uses Icarus and ECP5 primitive models. It compared 16,817 samples across all three pairs of RTL and mapped traces. All 1,536 accepted results matched, including a second frame with 64 input gaps and 48 held output edges per design. Reset aborts and stalled outputs were checked. The negative controls flipped observed results and required comparator errors. They did not inject faults inside the design.
- An initial export had anonymous handshake names and was discarded from measurement. A first build stopped on warnings. The recorded flow uses explicit port names and `-Wno-fatal` for every variant. Generated Verilog still reports width and overlapping-case diagnostics. The tests and mapped controls provide finite coverage. There is no formal equivalence, power or board result here.
- A second checkout rebuilt all three variants and reproduced every seed's timing, area and transfer counters. A further replay of the guide with the same archive extracted elsewhere changed the recorded installation path in 33 JSON products. After checking each raw hash, all 33 files matched when only that path was normalized. An independent reader rederived the cell modes and arithmetic and decoded the retained mapped traces. Portability to a different tool version is untested.

## Evidence

From the Wingnut root, run `python3 -IB research/ternary-tile/verify.py` with Python 3.11 or newer. This checks the [receipt](../../results/exp068_ternary_tile_receipt.json), the artifact hashes and the [decision](evidence/comparison.json). The [simulation counters](evidence/simulation.json), [mapped control hashes](evidence/mapped.json) and [per-seed implementation data](evidence/physical.json) are portable. Full traces and tool products remain outside Git. [Rebuild from source](REPLAY.md) to reproduce them.

The [protocol](protocol.json) was registered at `bb1ba97`. The v1 receipt covers source and evidence at `f04efaa` and was recorded in a copy of the original study database with [toolchain metadata support](https://github.com/Desalzes/wingnut/pull/73). Its verification needs no database. The repository's earlier benchmark registry and champions are unchanged.
