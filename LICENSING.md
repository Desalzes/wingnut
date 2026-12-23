# Licensing

Wingnut holds three kinds of work: software, hardware designs, and research
writing. Those are not licensed the same way, so this file says which licence
covers which path. The full text of every licence named here is in
[`LICENSES/`](LICENSES/). The repository's primary licence file, `LICENSE`, is
the Apache License 2.0 in full.

If you only want the short answer: the code is Apache-2.0, the gateware will be
Solderpad, and the writing is CC-BY-4.0.

## What applies to what

| Path | Licence | Full text |
| --- | --- | --- |
| `wingnut_bench/`, `wingnut_registry/`, `experiments/`, `scripts/`, `tests/`, `schemas/` | `Apache-2.0` | [Apache-2.0.txt](LICENSES/Apache-2.0.txt) |
| `capsules/`, including submission code and capsule metadata | `Apache-2.0` | [Apache-2.0.txt](LICENSES/Apache-2.0.txt) |
| `docs/`, and the written reports and recorded measurements in `research/` and `results/` | `CC-BY-4.0` | [CC-BY-4.0.txt](LICENSES/CC-BY-4.0.txt) |
| Source code inside `research/` | `Apache-2.0` | [Apache-2.0.txt](LICENSES/Apache-2.0.txt) |
| `rtl/`, `hw/`: synthesisable RTL, gateware and board designs, once they are added | `SHL-2.1` | [SHL-2.1.txt](LICENSES/SHL-2.1.txt) |
| PCB schematics, once they are added | `CERN-OHL-P-2.0` | [CERN-OHL-P-2.0.txt](LICENSES/CERN-OHL-P-2.0.txt) |

`rtl/` and `hw/` do not exist in this repository yet. Their licences are stated
in advance so that the first hardware contribution does not have to settle the
question.

## Why gateware is not simply Apache-2.0

The Apache License was written for software, and its patent and contribution
terms speak about source code rather than about a circuit. The Solderpad
Hardware License is an Apache-2.0 wraparound that keeps the same structure while
making it apply cleanly to silicon and to open-source RTL. It is what lowRISC,
OpenTitan and CORE-V use, so a contributor coming from those projects meets a
licence they already know. Solderpad also lets you treat the work as plain
Apache-2.0 if you would rather, so choosing it takes nothing away.

For PCB schematics the CERN Open Hardware Licence, permissive variant, fits
better than either, because it was drafted for board-level designs.

## Contributing

By opening a pull request you license your contribution under whichever of the
licences above covers the files you touched. See
[CONTRIBUTING.md](CONTRIBUTING.md).

## Citing this work

See [CITATION.cff](CITATION.cff).
