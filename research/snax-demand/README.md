# One pending read was enough to stay within 0.5% of the streamer

**EXP-077 · H2.14 · SUPPORTED_IN_TIER · CYCLE_ACCURATE_RTL_SIM**

At the primary service gap of four cycles, the chained direct adapter took **13,432 cycles** for the complete job. That saved 2,046 cycles (13.22%) relative to blocking reads and cost 66 cycles (0.49%) relative to the full streamer. All four matched triplets met the [registered limits](PROTOCOL.md). The full streamer had the lowest cycle count at every gap.

This comparison addresses [issue 67](https://github.com/Desalzes/wingnut/issues/67) on a fixed 256 × 256 ternary matrix and one signed input vector. **D** issues a direct scratchpad read only when no reply is pending. **C** can replace a retiring read in the same cycle when the tile will need the next word. **S** retains the generated SNAX reader and buffered writer with the original eight-credit configuration. D and C hold no operand FIFO. They specialize to an exact traversal and a one-edge reply.

## Results

All figures include ingress, hardware conversion, table construction, tile execution, polling and writeback. Each row occurred twice per build in two independent builds. The four repeats check determinism. They do not estimate workload variance. Gap zero bypasses spacing. Gap one permits service on consecutive edges.

| External service gap | D cycles | C cycles | S cycles | S minus D | S minus C | External payload stalls |
|---|---:|---:|---:|---:|---:|---:|
| 0 | 14,603 | 12,557 | 12,491 | −2,112 | −66 | 0 |
| 1 | 14,603 | 12,557 | 12,491 | −2,112 | −66 | 0 |
| **4** | **15,478** | **13,432** | **13,366** | **−2,112** | **−66** | **870** |
| 16 | 18,999 | 16,942 | 16,887 | −2,112 | −55 | 4,363 |

For each primary triplet, `100 × C = 1,343,200`. The limits were `102 × S = 1,363,332` and `90 × D = 1,393,020`. The integer margins were 20,132 and 49,820. No diagnostic gap entered this decision.

| Gap four, charged phase | D | C | S |
|---|---:|---:|---:|
| Ingress through inbound completion reply | 1,123 | 1,123 | 1,123 |
| Conversion and synchronization | 8,530 | 8,530 | 8,530 |
| Configuration | 43 | 43 | 43 |
| Operand movement and tile | 5,508 | 3,461 | 3,400 |
| Polling and synchronization after the tile | 48 | 49 | 44 |
| Egress and success store | 226 | 226 | 226 |

The start marker occurred at edge 1,037. The committed success stores occurred at 16,515, 14,469 and 14,403 for D, C and S. The final 100-edge observation window after the host poll is outside the timing interval.

## Where the cycles went

Every legal job performed 2,080 packer reads, 2,112 packer writes, 2,112 tile reads, 1,024 table setup edges and 256 stores. C replaced 2,047 reads as their replies were consumed. It skipped the 64 headers that start table setup and the final word. That removed 2,047 cycles from the mover phase. One more polling cycle reduced the complete-job gain to 2,046. S finished the mover phase 61 cycles sooner than C and used five fewer polling cycles at the primary gap.

D and C each reached one granted but unconsumed read and zero queued stores. S reached eight and one. All integrated physical tile requests were granted without stalls. At gap four, the 870 stalls were on the external payload path, 777 reading and 93 writing. The [standalone bench](direct/README.md) forced 12 read denials and nine write denials per direct adapter. The integrated run supplies no measurement of performance under local contention.

## What this establishes

The three arms use the same SNAX revision, two harts, linked program, descriptor 1, canonical input, hardware packer, table tile and two physical ports. D and C differ by one compile-time bit. The [structural checks](structure/README.md) validate the generated CSR manager and distinguish the elaborated data paths. Firmware mode alone cannot identify the hardware. The verified S captures matched the [prior hardware path](../snax-lookahead/README.md) after checking and removing the local ELF path. All jobs were generated and run anew.

The 72 jobs comprise 12 illegal controls, 12 legal traces and 48 timed runs. All 15,360 signed output words in the 60 legal jobs matched integer dot products. Both illegal endpoints stopped before tile launch. Each build passed 111 inherited component and host tests, 17 image-reader tests and 25 direct-path and campaign tests. A separate raw reader checked the markers, transfers, replies, outputs and phase totals. Two read-only replays produced the same report. Simulation uses one pinned problem and deterministic service. General strided access, multiple clients and variable response time remain open. No silicon performance, area, energy or clock inference follows.

The [measurement record](evidence/verified.json) and [capture inventory](evidence/files.json) support an offline consistency check. From `research/snax-demand`, use Python 3.11 or newer.

```bash
set -euo pipefail
python3 -IB evidence/check.py
python3 -IB -m unittest discover -s evidence -p test_check.py -v
```

The checker validates 72 ordered commitments, 24 distinct inventories and the paired decision. The full [reproduction](BUILD.md) also checks actual trace semantics and local binaries. Neither file hashes nor receipt timestamps independently authenticate launch order.
