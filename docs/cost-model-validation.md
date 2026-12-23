# Measured validation of the CAP-001 cost model

**Status**: `SYNTHESIS_PNR_ESTIMATE` (Yosys `synth_ecp5`, no place-and-route for the probe cells)
**Date**: 2026-12-17
**Target**: `LFE5U-85F` (156 `MULT18X18D`, 83640 LUT4-equivalent slice positions)
**Tool**: Yosys 0.72+19 (`d7ebcc3a7`), `oss-cad-suite`

## Why this exists

`CAP-001` scores a multiplier schedule as:

```
composite_dsp_lut_cost = 120 * dsp18_muls + 1 * add_sub_ops
```

> **Update, 2026-12-23:** this describes the model as it stood when it was measured. The scorer now
> prices a wide add (`ADD_P` / `SUB_P`) at `2.1` and a narrow add at `1` (issue #17). The `2.1` is the
> 21 / 10 `CCU2C` ratio below and was not re-measured. The findings below are left as written.

The weight `120` and the flat price of `1` per addition were asserted when the capsule
was written. Neither had been checked against a synthesis tool, so a 51% capsule win
could in principle have been an artifact of the scoring rather than a real area saving.
This note measures both terms.

## Method

Three probe modules were synthesised with `synth_ecp5` on the real toolchain. Each is
the smallest circuit that isolates one term of the cost model.

| Probe | Source | Result |
| --- | --- | --- |
| `18x18` signed multiply, DSP allowed | `assign p = a * b;` | 1 `MULT18X18D` |
| `18x18` signed multiply, `-nodsp` | same, DSP inference disabled | 1739 LUT4 + 18 `CCU2C` |
| 18-bit signed add | `assign s = a + b;` | 10 `CCU2C` |
| 40-bit signed add | same, wider operands | 21 `CCU2C` |

A `CCU2C` occupies two LUT4 positions in a slice, so costs are quoted below in LUT4
positions: one `MULT18X18D` substitutes for **1775 LUT4 positions** of logic, a narrow
add costs **20**, and a wide add costs **42**.

The operation mix of the current champion was counted directly from
`capsules/CAP-001/submission.py`:

| Operation | Count | Operand width | Measured cost |
| --- | ---: | --- | ---: |
| `MUL18` | 92 | 18-bit x 18-bit | 1 DSP each |
| `SUB_A` / `SUB_B` | 112 | ~18-bit limb combinations | 20 LUT4 pos each |
| `ADD_P` | 221 | ~40-bit product accumulations | 42 LUT4 pos each |

## Finding 1: the additions are not all the same price, and the model says they are

`ADD_P` adds two bilinear product wires. Those carry roughly 40 bits, against roughly 18
bits for the `ADD_A` / `ADD_B` limb combinations. Silicon prices the wide one at **2.10x**
the narrow one. The cost model prices both at `1`.

This matters for incentives rather than for the score. Karatsuba recombination produces
mostly wide adds: **221 of the champion's 333 additions, 66%, are the under-priced kind.**
An optimiser following this metric is told that product recombination is as cheap as limb
preparation, when it costs twice as much.

## Finding 2: the additions barely affect the score at all

At a DSP weight of 120, the DSP term is `120 * 92 = 11040` of the champion's score of
`11373`, which is **97.1%**. The entire 333-operation adder network accounts for 2.9%.
Repricing every wide add at its true 2.1x would move the score by about 2%.

So `CAP-001` is, in practice, a competition to minimise `MUL18` count. The add term is
close to decorative. That should be stated plainly in the capsule rather than implied to
be a balanced area model.

## Finding 3: the weight of 120 is high, but defensible for the regime that actually holds

Two independent readings of what a DSP "should" cost:

| Reading | Implied weight |
| --- | ---: |
| Substitution: LUT4 positions needed to do the multiply in logic (1775, divided by the schedule's 34.6 average add) | **51** |
| Chip balance: equal fraction of each resource, 83640 / 156 = 536 LUT4 per DSP | **15.5** |
| As written in the capsule | **120** |

Both principled readings land below 120, so the weight over-prices DSPs on an
area-equivalence basis. It is nevertheless the right direction, because this design is
DSP-limited rather than LUT-limited. The synthesised 256-bit multiplier
(`fe_mul256`, from the Track 3 RTL work) uses **92 of 156 DSPs, 59%**, against roughly
22% of the logic. When one resource is near exhaustion and the other is not, its shadow
price is correctly above the balance point. A weight of 120 encodes "DSPs are the scarce
resource here", which the measurement confirms.

The honest conclusion is that `120` was a lucky guess rather than a derived figure. It
should be documented as a deliberate DSP-scarcity weighting, with this measurement cited,
or re-derived once a second design changes which resource binds.

## Finding 4: the 51% capsule win survives contact with silicon

The schedule trades 100 multiplies (192 schoolbook down to 92) for 333 additions. Priced
with the measured numbers:

- **Saved**: 100 DSPs, which is 64% of the entire `LFE5U-85F` DSP budget.
- **Paid**: `112 * 10 + 221 * 21 = 5761` `CCU2C`, about 11522 LUT4 positions, which is
  13.8% of the chip's logic.

Spending 14% of the logic to recover 64% of the DSPs is a clearly favourable trade on this
part, and it is a trade the schoolbook schedule cannot make at all: 192 multiplies exceed
the 156 DSPs available, so the baseline does not fit the device in one core.

The predicted adder cost is also a check on whether the capsule's abstract schedule
matches the hardware that was actually built. The Track 3 `fe_mul256` synthesis reports
**6806 `CCU2C`**, against **5761** predicted here from the capsule's operation counts, so
the capsule's adder network accounts for **85%** of the measured carry logic. The
remainder is reasonably attributed to the surrounding pipeline, reduction and I/O that the
capsule does not model. The capsule abstraction and the RTL agree.

## Reproducing this

The probe sources and the counting script are intentionally not committed, since they are
four lines of Verilog each. To regenerate:

```
yosys -p "read_verilog mul18.v; synth_ecp5 -nodsp -top mul18; stat"
```

with `mul18.v` containing a single `assign p = a * b;` over `signed [17:0]` inputs, and
likewise for 18-bit and 40-bit adders. Operation counts come from calling
`build_mul16_circuit()` in `capsules/CAP-001/submission.py` and tallying the node tags.

## What this does not establish

No place-and-route was run on the probe cells, so the LUT4 figures are post-synthesis and
ignore packing and routing. Yosys `-nodsp` multiplier mapping is naive, so 1775 LUT4
positions is an upper bound on substitution cost. A hand-built Booth or Wallace multiplier
would be smaller, which would lower the implied weight of 51 further. Every number here is
`SYNTHESIS_PNR_ESTIMATE` at best and none of it is measured on a board.
