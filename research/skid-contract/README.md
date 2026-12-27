# When a two-credit FIFO must refuse an input

This is a standalone safety example for reviewing the proposed CAP-005 interface. It has no capsule loader, reward or area score. It never opens a submission. The [reference count investigation](../skid-stat/README.md) is separate.

## The shortest example

Let `n` count accepted bytes still owed downstream, including the previous edge's acceptance `p`. The stored count is `n − p`. Available credits are `2 − n`. Read both handshakes from the old state. A pop from full makes room for an input on the **next** cycle.

Hold downstream ready low. Sample 0 is the initial reset in the formal model. The table shows signals before the following rising edges.

| Sample | Offered byte | Live bytes, oldest first | Stored | p | Credits | Correct ready | Ready if p omitted |
| ---: | --- | --- | ---: | ---: | ---: | --- | --- |
| 1 | A5 | empty | 0 | 0 | 2 | yes | yes |
| 2 | 36 | A5 | 0 | 1 | 1 | yes | yes |
| 3 | any | A5, 36 | 1 | 1 | 0 | **no** | **yes** |

Only sample 2 stalls a valid head before the discrepancy. At sample 3 the incorrect design offers a third acceptance because it counts just the stored byte. No third transfer is needed to observe the error. The [abstract model](contract.py) searches for this first difference. It also enumerates all 20 combinations of five reachable control states and four input-valid and output-ready pairs. Its reset flushes the queue and suppresses transfers, leaving the combinational outputs unspecified. The concrete RTL additionally drives ready and valid low during reset.

## Replay

Use Python 3.11 from the repository root. The following part has no EDA dependencies.

```bash
python3 -IB -m unittest discover -s research/skid-contract -v
python3 -IB research/skid-contract/contract.py
```

For the RTL checks use the [native OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build/releases/tag/2026-12-16) for Linux x86-64. The tested release was 20261216, Yosys 0.72+19 at `d7ebcc3a7` and Boolector 3.2.4. The simulation checks the Icarus wrapper and executable hashes. The proof records tool versions. Both drivers require fresh output directories.

```bash
set -euo pipefail
SUITE="$HOME/.cache/wingnut-eda/oss-cad-suite"
OUT=$(mktemp -d)
echo "$OUT"
python3 -IB research/skid-contract/simulate.py "$OUT/sim" --suite "$SUITE"
python3 -IB research/skid-contract/symbolic.py "$OUT/proof" --suite "$SUITE"
cmp "$OUT/sim/expected.txt" "$OUT/sim/actual.txt"
```

- [Icarus replay](simulate.py) drives the actual circular queue through its ports and compares 480 samples. Each of the 20 cases runs with either head position, equal and distinct payloads, and ordinary and reset edges. It ignores unoccupied cell values. This is a finite comparison between Python and RTL.
- [Yosys and Boolector](symbolic.py) compare that same [fixed 8-bit queue](symbolic.sv) with a shifting reference. The positive model assumes an initial synchronous reset. Later reset, valid, data and backpressure inputs are unconstrained. Base checks cover samples 0 through 11. Temporal induction checks ten named safety assertions including byte order, stability during stalls, credits and reset behavior.
- Only the negative model drops the previous acceptance in its ready calculation. The directed input constraint applies only to the counterexample search. Require exactly `ready_exact` at step 3, parse the VCD and replay the native witness. The same input must pass on the correct queue. For the omission, the separate `--check-witness` run must show that the witness forces a failure. Its log contains both `BMC failed!` and a passing witness status.

Inspect `proof/controls.json`, `proof/failure.vcd`, `proof/failure.yw` and the individual logs. An exit of 1 indicates disagreement with a required control. Exit 2 indicates a tool, invocation or I/O problem. A missing solver, another failed assertion or an absent witness cannot establish the intended rejection.

This checks safety for a single fixed model. It establishes no progress under persistent backpressure, performance, or equivalence for a different design. It does not adopt a judge or grade [#24](https://github.com/Desalzes/wingnut/pull/24) or [#58](https://github.com/Desalzes/wingnut/pull/58).
