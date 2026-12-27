# Overlapping the two-mask table build on ECP5

**EXP-069 · H2.6 · FALSIFIED · SYNTHESIS_PNR_ESTIMATE**

The paired tables hid most of the setup time but used more logic than the direct signed tree. At a shared 50 MHz, the registered cost rose **26.46% using raw LUT4s** and **26.83% using packed sites**. The reciprocal efficiencies fell 20.93% and 21.15%. Both comparisons include the initial fill, all builds, every input, the full drain and every replica.

| Unstalled 256 × 256 frame | Tree | Overlapped pairs |
|---|---:|---:|
| Cycles | 2,370 | 2,378 |
| LUT4 | 722 | 910 |
| TRELLIS_COMB | 1,818 | 2,298 |
| FF | 346 | 345 |
| DPR16X4 | 80 | 144 |
| EBR and DSP | 0 | 0 |
| Cycles × (LUT4 + 120 × EBR) | 1,711,140 | 2,163,980 |
| Cycles × (TRELLIS_COMB + 120 × EBR) | 4,308,660 | 5,464,644 |
| Internal Fmax, min / median / max MHz | 106.090 / 107.342 / 113.533 | 102.987 / 104.482 / 110.011 |

[Protocol](PROTOCOL.md) · [Exact comparison](evidence/comparison.json) · [All ten placements](evidence/physical.json) · [Receipt](../../results/exp069_ternary_overlap_receipt.json)

## Where the area went

The [EXP-068](../ternary-tile/README.md) serial table used 3,394 cycles. This design changes the encoding and overlaps table construction with input. On each continuous frame, the source monitor saw 512 build edges, 441 of them concurrent with an issue, a maximum of eight pending beats and the final issue at edge 2,120. Each of the three frames finished on the predicted edge 2,378. This comparison cannot isolate the effect of the schedule from the encoding change.

The mapped tree has 80 distributed memory primitives for accumulators. The new design adds 48 for the tables and 16 for the weight queue. Each accounts for four DPRAM sites and two RAMW_BLOCK sites. The **480** extra packed sites break down into **384** memory sites plus **188** logic sites less **92** carry sites. The separate RAMW resource is counted in the inventory. Do not add another memory charge to TRELLIS_COMB.

All five placements per arm on the ECP5-25F, CABGA381, speed 6 cleared the internal target. The same automatic pin policy produced different physical I/O assignments. No LPF, board I/O timing, host conversion cost, external transfer cost or power measurement is included. The gains needed for a win at 2,378 cycles would require at most 719 raw and 1,811 packed units. Retain the tree as the control for this interface.

## Correctness and repeatability

Both designs accepted 2,112 words and emitted 256 signed outputs on each complete frame. Two seeded backpressure frames took 3,420 and 3,450 cycles for the tree, 3,421 and 3,452 for pairs. These frames test correctness and do not select a design. Five additional partial frames per arm exercised resets. The overlap, queue and bank labels denote internal states only on the paired design.

The Amaranth simulation, generated RTL under Verilator and Icarus, and mapped Icarus model agreed on all **40,811** sampled edges per build, including **1,280 accepted results per arm**. Output corruption, a wrong bank and a repeated issue were injected in observed traces. The internal faults exercise the source monitor. They do not establish hardware fault tolerance or formal equivalence. See [simulation](evidence/simulation.json) and [mapped results](evidence/mapped.json).

The design, protocol and fixtures were frozen before placement. A second clean checkout and a relocated copy of the pinned tool suite reproduced the result. The 22 placement and synthesis JSON products per build matched after checking raw hashes and replacing only the tool directory in 43,789 source-location references. Tool logs and command receipts carry local details. All seed-specific clock values, netlists and configurations agreed.

## Verify the record

From the Wingnut root with Python 3.11 or newer, no EDA installation is needed for these checks.

```bash
set -euo pipefail
cd research/ternary-overlap
python3 -IB record_check.py | cmp - evidence/comparison.json
python3 -B -m unittest -v test_measure test_record
```

The compact reader binds 28 artifacts to the recorded result and recalculates both costs. It checks the stored measurements. Regenerate raw traces and routed files to verify their contents.

## Rebuild and compare

Use Linux x86-64 and Bash. Review the [EXP-068 tools and prerequisites](../ternary-tile/REPLAY.md) and [workstation limits](../../REPRODUCIBILITY.md). Set `ARCHIVE` to the absolute path of the [2026-12-16 Linux x64 archive](https://github.com/YosysHQ/oss-cad-suite-build/releases/tag/2026-12-16). Use a new lab outside the checkout. Keep all absolute paths free of spaces. Start in `research/ternary-overlap`.

```bash
set -euo pipefail
umask 077
LAB=$(realpath "$(mktemp -d)")
echo "$LAB"
git rev-parse HEAD > "$LAB/revision"
echo "52d40f6797973d3a07b9f3575e3298188a917503537171ba45fbaa7349e757dc  $ARCHIVE" | sha256sum -c -
tar -xzf "$ARCHIVE" -C "$LAB"
export OSS_CAD_SUITE="$LAB/oss-cad-suite"
uv venv --python 3.11.16 "$LAB/venv"
uv pip install --no-deps --python "$LAB/venv/bin/python3" --only-binary :all: -r ../ternary-tile/requirements.txt
uv pip check --python "$LAB/venv/bin/python3"
export PYTHONDONTWRITEBYTECODE=1 MAKEFLAGS=-j2
export PATH="$LAB/venv/bin:$OSS_CAD_SUITE/bin:$PATH"
python3 -IB register.py "$LAB/prior.sqlite"
sha256sum protocol.json PROTOCOL.md "$LAB/prior.sqlite" > "$LAB/registration.sha256"
python3 -IB -m unittest discover -s . -v
python3 -B design.py --out "$LAB/build"
python3 -B source_check.py --out "$LAB/source"
inputs=(--suite "$OSS_CAD_SUITE" --build "$LAB/build")
python3 -IB rtl_check.py "${inputs[@]}" --source "$LAB/source" --out "$LAB/simulation"
python3 -IB implementation.py "${inputs[@]}" --out "$LAB/flow"
python3 -IB mapped.py "${inputs[@]}" --source "$LAB/source" --flow "$LAB/flow" --out "$LAB/mapped"
sha256sum -c "$LAB/registration.sha256"
```

Recheck the retained raw run in its **generating checkout** at its original absolute path. The command checks the Icarus bench path and full compiler arguments before comparing portable products. A new checkout can generate a new lab. Pointing it at the old lab will fail the command identity check.

```bash
python3 -IB measure.py "${inputs[@]}" --source "$LAB/source" \
  --simulation "$LAB/simulation" --physical "$LAB/flow" --ic "$LAB/mapped" \
  > "$LAB/verified.log"
tail -n +5 "$LAB/verified.log" | cmp - evidence/comparison.json
```

The log starts with four lines of frame counts. Each of the three tool drivers also supports `--recheck` on its own retained arguments. Keep failed runs and use fresh directories for new attempts. A missing or failed control is inconclusive.
