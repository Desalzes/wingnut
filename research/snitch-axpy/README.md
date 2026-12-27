# Streaming helps this Snitch loop most when memory can keep up

**EXP-067 · H2.4 · CYCLE_ACCURATE_RTL_SIM**

A 2,560-element FP64 AXPY job took **5,595 cycles** with the scalar fused loop and **4,752 cycles** using hardware streams and repetition. Both replays saved 843 cycles (15.07%). This cleared the [registered 10% threshold](PROTOCOL.md) for one Snitch cluster. The advantage shrank to 3.04% at one quarter of the primary grant rate.

For [#67](https://github.com/Desalzes/wingnut/issues/67), continue in simulation. A hardware decision needs an exact low-bit projection with its own matched baseline, packing costs, transfers, memory system and host I/O. Consider a physical experiment only if a reproducible gain survives those charges and a specific bandwidth or contention question remains unresolved. This FP64 test does not justify a purchase.

## Where cycles changed

Each cell is **scalar / streamed** in whole-job cycles. The column headings give tile size × buffer count. Each case ran twice from reset with identical cycles, input bytes and output bits. The primary uses 512 elements per tile, two buffers, gap 4 and response delay 1. Both timing controls use cycles. Reads and writes share a 64-byte backing port.

| Grant gap | Delay | Peak B/cycle | 128 × 1 | 256 × 1 | 512 × 1 | 128 × 2 | 256 × 2 | 512 × 2 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 64 | 6554 / 4104 | 5302 / 2802 | 4730 / 2205 | 4691 / 3166 | 4164 / 2353 | 4015 / 1957 |
| 4 | 1 | 16 | 9254 / 6804 | 8152 / 5652 | 7580 / 5055 | 6073 / 5854 | 5545 / 5116 | **5595 / 4752** |
| 16 | 1 | 4 | 20269 / 17815 | 19412 / 16909 | 18990 / 16460 | 17111 / 16987 | 16655 / 16403 | 16695 / 16187 |
| 4 | 8 | 16 | 9576 / 7131 | 8274 / 5779 | 7652 / 5132 | 6500 / 6290 | 5687 / 5262 | 5703 / 4863 |
| 4 | 32 | 16 | 10661 / 8216 | 8959 / 6464 | 8112 / 5592 | 7743 / 7553 | 6525 / 6125 | 6300 / 5486 |

For the primary tile and buffer count, increasing the delay from 1 to 32 at gap 4 reduced the savings to 12.92%. Increasing the gap from 4 to 16 at delay 1 had a much larger effect. At gap 16, even ignoring contention, the 960 vector beats plus one argument read require at least 15,362 cycles through the last response and stop marker. The streamed run took 16,187.

Both kernels use fused operations on exact binary fractions. The comparison includes setup, dispatch and scheduling. It cannot assign the difference to one instruction or predict a board clock, power draw, model speed or a 48-cluster result.

## What the primary traces show

The window starts at the earliest synchronized marker among nine harts and stops at the last after the final barrier. It includes copying arguments, loading inputs, computing outputs and writing them back. Startup and output verification fall outside the window.

| Observation | Scalar | Streamed |
|---|---:|---:|
| Accepted fused operations | 2,560 | 2,560 |
| Floating-point repeat instructions | 0 | 40 |
| Compute windows per hart, min to max cycles | 3,651 to 3,662 | 1,087 to 1,189 |
| DMA input / output windows, cycles | 2,720 / 1,470 | 2,720 / 1,470 |
| Backend read / write backpressure samples | 790 / 845 | 790 / 845 |
| Wide-port waits attributed to vector grants | 2,850 | 2,850 |
| Wide-port vector bytes | 61,440 | 61,440 |
| Other bytes granted during the job | 1,280 | 1,280 |

The in-job overhead consists of one 64-byte argument read and 1,216 bytes of reads overlapping the executable section. Across the entire simulation other traffic was 4,288 bytes per run. The DMA payload of 61,480 bytes includes the 40-byte argument and describes the same transfers at another interface. Adding those counts would double-count transfers. Compute and transfer windows can overlap.

### Separate scratchpad observation

An input-only [observer](observe.sv) sampled the 25 core ports, the additional SoC contender, 32 banks and four groups of eight banks in a separate model. Each of the 60 diagnostic runs reproduced the corresponding hart traces, DMA trace, backing transactions and vector bytes. The original timing decision uses the matrix without this observer.

| Core port-cycles during the primary job | Scalar | Streamed |
|---|---:|---:|
| Granted | 8,055 | 8,055 |
| Denied while another narrow requester won the bank | 238 | 652 |
| Denied while a wide request occupied that group of banks | 430 | 583 |
| Denied by other downstream blockage | 0 | 0 |
| Total denied | 668 | 1,235 |

In the streamed run, 150 of the 583 wide-occupied cases also had multiple narrow contenders at the bank. The observer sees the wide path without identifying the originating requester. Concurrent requests and retries mean port-cycles cannot be treated as elapsed stall time. For single-buffer cases the cluster window also includes some activity of harts that have passed their own stop. Neither primary run had this boundary effect.

## Evidence and reproduction

- [Full measurement table](evidence/runs.csv), [primary comparison](evidence/comparison.json) and [v1 receipt](evidence/receipt.json)
- [Primary bank counts](evidence/banks-primary.csv) and [other bank counts](evidence/banks-remaining.csv)
- [Pinned build](BUILD.md) and [capture, replay and failure controls](REPLAY.md)

From the repository root, a Python 3.11+ standard-library check recomputes the integer decision and checks the receipt's file inventory.

```bash
python3 research/snitch-axpy/verify.py
python3 -m unittest discover -s research/snitch-axpy -p test_evidence.py -v
```

The compact check cannot regenerate a raw trace. A second reader reconstructed the measurements independently from raw ELF data, nine hart logs per run, DMA events, wide grants and readbacks. It matched all 136 observations and the separate bank counts. Repeated measurements test deterministic replay on the pinned model. They provide no estimate of hardware variability.
