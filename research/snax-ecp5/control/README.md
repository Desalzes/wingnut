# Logical scratchpad controls

From `research/snax-ecp5`, use the pinned Linux OSS CAD Suite 20261216 and an absent external output directory. Provide a C++ compiler and Make.

```bash
python3 -IB control/check.py --suite "$SUITE" --out "$NEW"
```

This standalone Verilator bench drives the two logical device ports and host memory interface directly. It rejects 20 malformed combinations, checks sticky fault and reset, then reads all 4,448 words after each case. It also checks concurrent legal grants, independent stalls and next-edge replies. The address ranges for legal simultaneous accesses are disjoint. A same-word request therefore also violates the permitted ranges.

The runner builds the unmodified store and two disposable copies. One copy incorrectly gates a pending reply with the current write enable. The other writes memory on a denied misaligned request. Require a clean baseline and the designated assertion failure from each copy. Keep the per-case logs, statuses and `control.json`. These controls cover the logical store separately from the mapped RAM and integrated host tests.
