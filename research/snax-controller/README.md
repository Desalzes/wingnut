# The reference missed 50 MHz on every placement

**EXP-076 · H2.13 · INCONCLUSIVE · SYNTHESIS_PNR_ESTIMATE**

The reduced single-clock SNAX design routed in all 20 trials on the ECP5-25F, CABGA381, speed 6. Both variants missed the registered 50 MHz internal clock every time. The [decision rule](PROTOCOL.md) asks whether the converter retains a target the reference meets. With ten reference misses, the comparison is inconclusive. It does establish that neither implementation met this target with these settings.

The [earlier stopped synthesis](../snax-ecp5/README.md) remains a separate experiment. The [only hardware source change](stage.py) here was an attribute on the host bus state register in both variants. Yosys extracted the job phase controller in every map and left the bus state in ordinary logic. There is no earlier successful map from which to estimate the effect of that attribute.

## Timing

A has the generated mover, eight-credit attachment, serial tile and shared 4,448 × 64-bit store. B adds the converter. The two clean builds gave identical mapped circuits, configuration files, routed netlists and per-seed timing reports. Each row below occurred twice. Columns show MHz and the critical endpoint after `store.mem.0.`. Display rounding plays no part in grading.

| Seed | A | B | B minus A | A sink | B sink |
|---|---:|---:|---:|---|---|
| 1 | 48.863914 | 45.175282 | −3.688633 | 15.ADA2 | 6.ADA3 |
| 2 | 48.475449 | 46.244911 | −2.230537 | 2.CEB | 0.ADA2 |
| 3 | 47.666714 | 48.447262 | +0.780548 | 17.ADA3 | 9.CEB |
| 4 | 48.522491 | 44.357700 | −4.164791 | 7.ADA2 | 17.CEB |
| 5 | 48.030739 | 44.111160 | −3.919579 | 3.ADA3 | 9.ADA3 |

| Build | Arm | Minimum MHz | Median MHz | Maximum MHz | Misses |
|---|---|---:|---:|---:|---:|
| 01 | A | 47.666714 | 48.475449 | 48.863914 | 5 |
| 02 | A | 47.666714 | 48.475449 | 48.863914 | 5 |
| 01 | B | 44.111160 | 45.175282 | 48.447262 | 5 |
| 02 | B | 44.111160 | 45.175282 | 48.447262 | 5 |

Every internal critical path ended on a block RAM address or enable. Routing accounted for 13.102 to 14.333 ns of A's 20.465 to 20.979 ns periods and 14.473 to 16.292 ns of B's 20.641 to 22.670 ns periods. B had a higher estimated clock than A only on seed 3. The paired variation and the shared endpoints warrant checking the scratchpad interface before attributing a timing limit to the converter alone.

## Area and functional controls

| Stage | Cell or mode | A | B | B minus A |
|---|---|---:|---:|---:|
| Yosys | LUT4 | 2,936 | 3,569 | +633 |
| Yosys | CCU2C | 365 | 397 | +32 |
| Yosys | TRELLIS_FF | 1,446 | 1,979 | +533 |
| Yosys | PFUMX | 477 | 543 | +66 |
| Yosys | L6MUX21 | 177 | 103 | −74 |
| Yosys | TRELLIS_DPR16X4 | 186 | 186 | 0 |
| Packed | TRELLIS_COMB total | 4,994 | 5,711 | +717 |
| Packed | LOGIC within COMB | 2,936 | 3,569 | +633 |
| Packed | CCU2 within COMB | 942 | 1,026 | +84 |
| Packed | DPRAM within COMB | 744 | 744 | 0 |
| Packed | RAMW_BLOCK within COMB | 372 | 372 | 0 |
| Packed | TRELLIS_RAMW | 186 | 186 | 0 |
| Packed | TRELLIS_FF | 1,446 | 1,979 | +533 |
| Both | DP16KD | 18 | 18 | 0 |
| Both | MULT18X18D and ALU54B | 0 | 0 | 0 |
| Packed | TRELLIS_IO | 137 | 137 | 0 |
| Packed | DCCA | 1 | 1 | 0 |

The four mode rows partition the packed COMB count. Adding the mode rows to the total would double-count those resources. Every placement had the same resource inventory within its arm.

Per build, A matched 27,722 host commands over 207,589 edges, B matched 91,447 over 684,280. Both RTL transcripts matched their EXP-075 controls. Four mapped host replays then matched those responses, including 34 expected errors for A and 112 for B per build. Across the two builds there were 12 legal tile jobs, 3,072 signed output words and four rejected illegal-input jobs. Mapped replay used the pinned functional RAM model. Internal handshakes were observed at RTL.

## Check the record

From `research/snax-controller`, run the following offline with Python 3.11 or later.

```bash
set -euo pipefail
python3 -IB evidence/check.py
python3 -IB evidence/test_check.py -v
```

[All timing rows and deltas](evidence/results.json) retain the unrounded data. [Timing arcs](evidence/paths.json) retain all three path classes per seed and design as start and end domains, the first vertex and ordered steps. Each step contains kind, delay in ns, destination cell, port, x, y and a net for routing arcs. The two builds share entries only after byte comparison. Source locations are excluded from path hashes as in the [original timing reader](../snax-ecp5/route/inspect_route.py). The offline checker reconstructs and hashes all paths, recomputes delays, validates the functional controls and recounts the 20 placements.

[Preflight](evidence/preflight.json), [mapping](evidence/maps.json) and the [264-file measurement inventory](evidence/sealed.json) bind the archived raw data. Their digests identify this run. Replaying the [full build](BUILD.md) also checks the netlists, RAM contents, physical pins, routed connections and tool transcripts themselves. Published hashes alone cannot verify raw bytes absent from a checkout.

## Hardware decision for [issue 67](https://github.com/Desalzes/wingnut/issues/67)

Continue in simulation. Test whether a change at the memory boundary can preserve each accepted read, write and reply while meeting the same target. Before using a board, require closure on both variants, an actual connector and bank assignment, host and reset timing constraints, and integrated transfer measurements. The 137 fixed pins are a routing proxy. This shell excludes CPU cores, other memory clients, iDMA, external memory and enclosure wiring. Static timing here cannot convert a full-cluster cycle result into jobs per second. These measurements do not support a purchase.
