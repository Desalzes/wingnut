# The first FPGA map stopped in controller extraction

**EXP-075 · H2.12 · SYNTHESIS_PNR_ESTIMATE · INCONCLUSIVE**

Yosys exited 1 while extracting the host state machine of the first reference build. **Zero mapped designs and zero placements** were completed. We have no device fit, cell count, frequency, timing miss or board recommendation from this experiment. The fixed 50 MHz comparison remains unanswered.

The [registration](PROTOCOL.md) came first, at `e486f8b`. The [apparatus](campaign.py) was frozen at `d88ee96`. A contains the real generated SNAX streamer, serial lookup tile, eight-credit wrapper, 35,584-byte one-read/one-write store and registered host interface. B also includes a converter from canonical ternary bytes to packed masks. Both have the same [137 pins](pins.csv). These are reduced single-job designs. The CPU cluster and external transfers in [EXP-074](../snax-lookahead/README.md) are outside this clock question.

## What ran

Two source recoveries produced the same three checked SNAX inputs. The serial tile matched the [EXP-068 export](../snax-stream/TABLE.md) twice. The four fresh RTL runs agreed across builds. The table describes one build.

| Design | Scripts | Host commands | Word readbacks | Expected errors | Testbench edges |
| --- | --- | ---: | ---: | ---: | ---: |
| A | Prepacked, with and without stalls | 27,722 | 17,792 | 34 | 207,589 |
| B | Same bypass, two conversions, two illegal inputs | 91,447 | 57,600 | 112 | 684,280 |

The scripts differ. Their lengths include workload initialization, complete memory readback, injected stalls and rejected commands. They cannot measure speedup. All six successful tile jobs per build used 1,024 setup edges, 2,112 reads and 256 writes each. The two error jobs per build checked opposite ends of the input and never launched the tile. The bypass internal observations agreed byte for byte across A and B. Each RTL compile produced the same 42 diagnostics from the unchanged serial table (36 width expansions, five truncations and one case overlap).

A separate store test checked 20 malformed transactions. Deliberately losing a reply during a stall and writing to a denied address both failed. Twelve additional [trace mutations](faults.py) per build were caught, including a corrupted answer, early completion and a read offered at full credit. The [RAM](ram/README.md), [route reader](route/test_route.py) and [testbench](test_campaign.py) have their own component controls. None replaces the missing mapped replay.

## Where the run ended

The [captured console](evidence/synthesis.txt#L1243-L1296) shows the phase and bus state registers detected, then extraction of `wn_shell.state`. A [constant-evaluator assertion](https://github.com/YosysHQ/yosys/blob/d7ebcc3a7/kernel/consteval.h#L136) interrupts the transition listing on line 1292. Buffered output follows the error. Searching only for a line beginning with `ERROR:` would miss it. The log does not establish which cell or source construct triggered the assertion.

The first process was `01/A/synth`. It never emitted `mapped.json`. No other synthesis, replay or placement command ran. We stopped without modifying or resuming that campaign.

An independent reader verified the 45 measurement inputs, all 210 preflight artifacts, 47 frozen files and 53 files in the stopped campaign. It checked 238,338 host replies against the programs and recomputed 3,072 signed outputs across 12 successful jobs. Four additional jobs tested illegal trits.

## Check the record

From `research/snax-ecp5` with Python 3.11 or newer, run

```bash
python3 -IB evidence/check.py
python3 -IB evidence/test_check.py -v
```

The [record](evidence/record.json) binds the full file inventories, observed RTL counts, command, exit status and mutation diagnoses. The verifier checks those against the pinned study code, program bytes, normalized log and fixed digests. It rejects changed evidence, extra launches and missing failure markers. The log and command replace only the local suite directory with `$OSS_CAD_SUITE`. Binary build products, private tool paths and full local traces remain outside Git. Checking this record cannot re-execute a simulation or independently recover missing raw bytes. See the [build instructions](BUILD.md) to reproduce the controls or inspect a separately generated capture.
