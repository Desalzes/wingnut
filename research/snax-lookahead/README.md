# Converting a ternary matrix before streaming

**EXP-074 · H2.11 · CYCLE_ACCURATE_RTL_SIM · SUPPORTED_IN_TIER**

For one 256 × 256 ternary matrix and one vector, using the fixed hardware packer reduced the complete measured job from **56,028 to 13,366 cycles** at service gap four. That saves **42,662 cycles (76.1441%)** against the two-hart software implementation. All four primary pairs passed the [registered](PROTOCOL.md) integer test, 100 × 13,366 ≤ 80 × 56,028.

The same simulated cluster contains the packer in both paths. Only the mode bit changes. Software assigns disjoint stripes to two RV32 harts. Hardware stages an 8 × 8 block of bytes and writes full words. Both start with the same row-major weights and vector in host memory. Both produce the same 16,896 packed bytes for the same eight-credit mover and serial lookup tile. The comparison does not measure the area or clock cost of adding this hardware.

## What changed the cycle count

Charge from the first 0x51 job marker after boot to the committed success tag. At gap four the marker is at edge 1,037 and the tags are at 57,065 and 14,403. Each row is the difference between consecutive event edges.

| Interval ending at | Software cycles | Hardware cycles | Cycles saved |
|---|---:|---:|---:|
| Inbound DMA completion reply | 1,123 | 1,123 | 0 |
| Packed-data marker after synchronization | 51,179 | 8,530 | 42,649 |
| Mover start following configuration | 56 | 43 | 13 |
| Mover done, including 1,024 setup edges | 3,400 | 3,400 | 0 |
| Drain marker after polling | 44 | 44 | 0 |
| Committed tag after output retirement | 226 | 226 | 0 |
| **Total** | **56,028** | **13,366** | **42,662** |

Conversion and synchronization account for 42,649 saved cycles. Counting accepted scratchpad operations during conversion, software made 4,160 reads and 16,512 writes, hardware 2,080 and 2,112. Neither converter saw a denied request. The mathematical input and output sizes stay fixed.

Each legal path has 260 incoming and 32 outgoing 64-byte payload beats and 870 payload stall edges at gap four. Other traffic differs. For instance, the charged wide image-read count was 37 with software and 21 with hardware. The interval includes any associated waits.

| Service gap | Software | Hardware | Cycles saved | Reduction |
|---|---:|---:|---:|---:|
| 0 (bypass) | 55,153 | 12,491 | 42,662 | 77.3521% |
| 1 | 55,153 | 12,491 | 42,662 | 77.3521% |
| **4 (primary)** | **56,028** | **13,366** | **42,662** | **76.1441%** |
| 16 | 59,569 | 16,887 | 42,682 | 71.6514% |

Each row reproduced on both resets in two fresh builds. Only gap four determines the verdict. These repetitions test determinism. They provide no estimate of variation across workloads.

## Checks and limits

* The [earlier stop](../snax-pack/README.md) remains inconclusive. Each fresh lab reproduced all 11 portable files of its first illegal-input control and checked its own ELF path. The new [reader](image_bus.py) validates the full 64 bytes at the additional permitted image read. All 48 captures show one such commit at `0x80002d40` one edge after the host exit store. The bus cannot identify an executing instruction or a particular requester.
* Each build ran four illegal controls, four traced legal controls and 16 untraced legal jobs in the fixed order. Both converters rejected the first and last invalid trits. Across both builds all 40 legal captures agreed on 256 signed dot products each, giving 10,240 output checks. Tracing at bypass and gap 16 preserved the observations. The two monitors for hart instruction issue apply to the traced jobs only.
* The checks include DMA retirement, owner and bank responses, masked writes, setup and output order. The extra 100 edges after the host poll are outside the measured job. The minimum quiet suffix was 90 edges. A separate local reader derived the primary comparison from the raw captures before comparing it to the published result.
* This one fixture, software implementation and simulated design cannot establish a general speedup, optimal software, silicon timing, area, energy, throughput on a board or a purchasing case. See [prior work and scope](../snax-pack/BACKGROUND.md).

## Verify the record

From this directory, Python 3.11 needs only its standard library for the portable checks.

```bash
python3 -IB evidence/check.py
python3 -IB evidence/test_check.py -v
```

[verified.json](evidence/verified.json) is the exact output of `replicate.py verify`. It includes all 24 normalized job commitments, 16 distinct observations and 16 reset pairs across both labs. [files.json](evidence/files.json) records 208 file digests across those observations. Repeated resets and builds must match. The only excluded file within a capture inventory is the checked absolute ELF pointer. Each job's own name enters its commitment.

The portable checker recomputes job hashes, phase sums, the decision and selected controls. It cannot establish launch history or evaluate raw traces absent from the repository. The [full reproduction guide](BUILD.md) covers clean builds and a fresh trace audit. The original registration is [a356c43](https://github.com/Desalzes/wingnut/commit/a356c43ccd2486cb782ff3084313df4ac50ab942) and the measurement code is [f5dbf5d](https://github.com/Desalzes/wingnut/commit/f5dbf5d339e2b1227b40e36740eca7dc90411fd5).
