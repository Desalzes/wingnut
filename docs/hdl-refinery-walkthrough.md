# HDL refinery walkthrough: from a CAP-001 schedule to ECP5 silicon

This is the reproduction guide for issue #11. It shows how a schedule discovered
by a capsule agent becomes synthesizable hardware with a signed receipt, and how
to reproduce every number on an ordinary Linux machine.

No board is required. Everything below runs on a CPU with open-source tools.

## Three commands

```bash
./scripts/install_formal_eda.sh install
```

```bash
python3 -m unittest tests.test_cap001_bridge tests.test_track3_rtl tests.test_wingnut_formal_seed -v
```

```bash
eval "$(./scripts/install_formal_eda.sh env)" && python3 -m rtl.refinery_receipt \
  --targets fe_mul256 cios_montgomery256 divsteps256 \
  --pnr-targets cios_montgomery256 divsteps256 --seeds 1 2 3 4 5 --write
```

The first installs the one pinned toolchain and verifies it by SHA-256. The
second proves the design in simulation. The third synthesizes it, places and
routes it on an `LFE5U-85F`, and writes `results/exp003_rtl_receipt.json`.

Amaranth and Z3 come from `pip install amaranth==0.5.10 z3-solver==5.5.0.0`;
the capsule layer itself needs nothing but the standard library.

## Why one pinned toolchain

A cell count is a claim about a specific compiler. `apt yosys`, `yowasp-yosys`
and an `oss-cad-suite` release disagree, and the YoWASP build's `/yosys-abc`
path fails outright inside `synth_ecp5`. That drift is what made CAP-005's
recorded champion unreproducible (issue #19).

So there is exactly one: **YosysHQ oss-cad-suite 2026-12-16**, Yosys
`0.72+19 (git sha1 d7ebcc3a7)` and `nextpnr-0.11.1-181-gd8576b42`, pinned with
its SHA-256 in `scripts/install_formal_eda.sh` and named in every receipt.
`./scripts/install_formal_eda.sh check` asserts the exact version strings.

## Stage 1 -> Stage 3: one schedule, not two copies

`capsules/CAP-001/submission.py` is a bilinear DAG over `MUL18`, `ADD_A/SUB_A`,
`ADD_B/SUB_B` and `ADD_P/SUB_P`. `rtl/track3/fe_mul256.py` is the datapath. The
tempting mistake is to transcribe the winning schedule into the RTL by hand,
after which the two silently diverge the next time a contributor improves the
capsule.

Instead `rtl/track3/cap001_bridge.py` is the only path between them:

```bash
python3 -m rtl.track3.cap001_bridge
```

```json
{
  "source": "capsules/CAP-001/submission.py",
  "dsp18_muls": 92,
  "narrow_add_sub_ops": 112,
  "wide_add_sub_ops": 221,
  "composite_cost": 11373.0,
  "max_adder_width_bits": 41,
  "max_dsp_operand_magnitude": 131070
}
```

Before a single gate is emitted the bridge:

1. runs the submission in `wingnut_bench`'s worker subprocess, so the RTL build
   never imports contributor code, and gets plain integers back;
2. re-derives all 256 bilinear coefficients of every output and refuses the DAG
   unless `c_k == sum_{i+j=k} a_i * b_j` exactly, which is equivalence over all
   `2^512` input pairs rather than over a sample;
3. evaluates the DAG on concrete limb vectors (zero, one, all-ones, alternating
   patterns, the secp256k1 prime, and seeded random values) and compares against
   Python's own `a * b`, which catches a limb-order or output-index error that
   an algebraic identity alone would not;
4. computes exact interval bounds per wire, so every `MUL18` operand is inside
   `[-131072, 131071]` and every adder width is known before elaboration.

The DSP count is reported, never asserted. A contributor who beats 92 `MUL18`
gets working hardware, not an assertion failure.

## What gets built

| Block | Source | Role |
| :--- | :--- | :--- |
| `CreditSkidBuffer` | `wingnut_formal/rtl_lib/credit_skid_buffer.py` | Credit-returning skid buffer, proved by unbounded Z3 k-induction (CAP-005) |
| `fe_mul256` | `rtl/track3/fe_mul256.py` | `II=1` 256-bit field multiplier, lowered from the CAP-001 schedule |
| `cios_montgomery256` | `rtl/track3/cios_montgomery256.py` | CIOS Montgomery multiplier |
| `divsteps256` | `rtl/track3/divsteps256.py` | Bernstein-Yang `divsteps` modular inverse |
| `montgomery_batch_ring` | `rtl/track3/montgomery_batch_ring.py` | `B=256` batch-inversion ring |

Issue #11 is satisfied with these, not with a textbook 8-bit adder: the point of
the smoke test is that Wingnut's own hardware builds and is proved.

## Measured results

All figures below are from the pinned toolchain on `LFE5U-85F-6`
(`CABGA381`, `router2_tmg`, 135 MHz target). Reproduce them with the third
command above; `results/exp003_rtl_receipt.json` carries the same numbers with
the tool version strings and artifact hashes attached.

### Stage 2, formally verified (`CYCLE_ACCURATE_RTL_SIM` + synthesis)

| Block | Proof | ECP5 cells | Cost |
| :--- | :--- | :--- | ---: |
| `CreditSkidBuffer` | BMC depth 10, k-induction depth 6 | 57 `LUT4` + 31 `TRELLIS_FF` | `119` |

The proof is only worth something if it can fail: the same run re-proves a
1-bit mutant of the design and requires that it be **rejected** (caught at
`PROTOCOL_BMC`). A suite that accepts the mutant proves nothing.

### Stage 3, synthesis (`SYNTHESIS_PNR_ESTIMATE`)

| Target | `LUT4` | `CCU2C` | `TRELLIS_FF` | `MULT18X18D` | `DP16KD` | DSP use |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `divsteps256` | 3059 | 1001 | 3128 | 0 | 0 | 0% |
| `cios_montgomery256` | 2470 | 339 | 3759 | 16 | 0 | 10.3% |
| `fe_mul256` | 4665 | 6806 | 22450 | 92 | 0 | 59.0% |
| `montgomery_batch_ring` | 10535 | 7807 | 27973 | 92 | 24 | 59.0% |

The 92 `MULT18X18D` in the netlist is the capsule's 92 `MUL18`, which is the
whole claim of the refinery: the discovered schedule survives lowering.

### Place and route (`LFE5U-85F-6`, `CABGA381`, `router2_tmg`, 135 MHz target)

| Target | Seeds | Fmax median | min | max | `II` | `H3.1` verdict |
| :--- | ---: | ---: | ---: | ---: | ---: | :--- |
| `divsteps256` | 5 | 109.83 MHz | 99.96 | 115.96 | 1549 | `FALSIFIED` |
| `cios_montgomery256` | 5 | 93.41 MHz | 91.13 | 98.72 | 549 | `FALSIFIED` |
| `fe_mul256` | 0 | not placed | | | 1 | `INCONCLUSIVE` |

### The pre-registered gate is missed

`H3.1` is stated at `docs/90-day-roadmap.md:37` and as the `H3.2` falsification
condition at `docs/architecture-tracks.md:104`: fit inside an `LFE5U-85F` at
**`II <= 4`** and a **5-seed median `Fmax >= 110 MHz`**. The measured data does
not clear it, and `results/exp003_rtl_receipt.json` records
`"outcome": "FALSIFIED"`, computed by `evaluate_roadmap_gate` from the figures
above rather than asserted:

- `divsteps256` misses the frequency bar by **0.17 MHz**. `cios_montgomery256`
  misses it outright. All ten seeds missed their 135 MHz target.
- The initiation intervals of 1549 and 549 cycles are roughly **387x and 137x**
  over the `II <= 4` bar. **This, not the frequency, is what decides the gate.**
  The headline `II=1` belongs to the bare `fe_mul256` field multiplier in
  simulation; the cores that were actually placed wrap it in a 32-bit stream
  shell handling one operation at a time.
- `fe_mul256` meets `II <= 4` but was never placed, so it has no median `Fmax`
  and is `INCONCLUSIVE` rather than supported.

A falsified `H3.1` is a real result. Per `docs/90-day-roadmap.md:38`, clearing
this gate is the precondition for authorizing a physical ECP5 board purchase, so
**that purchase is not authorized by this receipt.**

An earlier revision of this receipt reported `SUPPORTED_IN_TIER` against a
lowering-only criterion substituted for the pre-registered one. That claim was
wrong and is retracted.

`fe_mul256` is **synthesis only**, and the receipt says so rather than leaving
the field out. At 92 `MULT18X18D` (59% of the device's 156) and 22450 flops,
`router2` was still working when the run was **stopped by the operator** at
iteration 5: routing overuse fell from 29236 to 9675 over four iterations and
then rose at the fifth, at roughly ten minutes per iteration. Calling that
non-convergence would overstate it. It is an **interrupted run**, and the only
honest reading is that this core has no Fmax figure yet and that congestion is
the suspected reason, not a demonstrated one.

Reproducing it, or showing it converges with more time or a lower target
frequency, is open work:

```bash
python3 -m rtl.refinery_receipt --targets fe_mul256 --seeds 1 --freq 100 --router router2
```

### Cost model calibration

`fe_mul256` synthesizes to **6806 `CCU2C`** against the **5761** predicted from
the capsule's own operation counts (112 narrow + 221 wide adds at the measured
10 and 21 `CCU2C`, `docs/cost-model-validation.md`). The proxy under-predicts
carry logic by about 18%, which is the honest calibration figure, and it is why
CAP-001's flat adder weight is documented as a DSP-scarcity choice rather than
presented as a silicon model.

## Reproducing a single piece

```bash
# Stage 1 only: validate and print the schedule
python3 -m rtl.track3.cap001_bridge

# Stage 2 only: proof, mutant canary and capsule scores
eval "$(./scripts/install_formal_eda.sh env)"
python3 -m wingnut_formal verify-seed
python3 -m wingnut_formal evaluate --all

# Stage 3 synthesis without place and route (seconds, not minutes)
python3 -m rtl.refinery_receipt --synth-only
```

Place and route is the slow part: budget a few minutes per seed for
`fe_mul256`. On a shared machine, cap it:

```bash
systemd-run --user --scope -p MemoryMax=18G -p MemorySwapMax=0 nice -n 15 \
  python3 -m rtl.refinery_receipt --seeds 1 2 3 4 5 --write
```

## Evidence tiers

Every claim in this repository carries one, and they are never mixed:

- `SOFTWARE_TRACE_SIM` -- a trace-driven simulator (CAP-002's MoE model).
- `CYCLE_ACCURATE_RTL_SIM` -- Amaranth simulation against a Python reference,
  bit-exact per cycle (`tests/test_track3_rtl.py`).
- `SYNTHESIS_PNR_ESTIMATE` -- real `synth_ecp5` cell counts and `nextpnr-ecp5`
  timing from the pinned toolchain, as in the tables above.

An `Fmax` from static timing analysis is an estimate from the vendor timing
model, not a measurement from a board. No figure here comes from physical
hardware, and none is presented as if it did.
