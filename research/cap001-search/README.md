# CAP-001: no 2% gain from splits or shared additions

Negative result, 2026-12-28. Evidence tier: `SOFTWARE_TRACE_SIM`.
No submission or scorer changes.

CAP-001 has to beat 11,616.1 by 2%, so it must cost at most 11,383.8. The
champion uses 92 MUL18, 112 narrow adds and 221 wide adds. At 92 multipliers
the adds may cost at most 343.8, against the champion's 576.1. At 91
multipliers they may cost at most 463.8. Two searches below show neither target
is reachable by the routes tested.

## Multipliers

`split_search.py` searches products of two polynomials whose coefficients each
carry a signed limb weight `(positive, negative)`. Every MUL18 operand must stay
within `(2, 2)`. The search allows binary splits at any point, additive or
subtractive middles with either orientation on each side, and pairwise k-way
Karatsuba with equal blocks for k up to 4. Schoolbook is used when nothing else
fits.

```
python3 research/cap001-search/split_search.py 4
```

| Limbs | 3 | 4 | 5 | 6 | 8 | 12 | 16 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Minimum MUL18 | 6 | 9 | 15 | 18 | 28 | 57 | 92 |

At 16 limbs it finds no algorithm with fewer than 92 multipliers. The search
does not cover Toom-style interpolation, which needs division, unequal k-way
blocks, or algorithms outside the Karatsuba family.

## Additions

`reconstruction_sharing.py` rebuilds each output as a ±1 combination of the
champion's 92 products, then shares common pairs greedily (Paar's method).

```
python3 research/cap001-search/reconstruction_sharing.py
```

The flat combinations need 577 wide adds. Greedy sharing reaches 207, against
the champion's 221. That saves 29.4, and 232.3 is needed. The 112 narrow adds are
already one for each of the 112 distinct non-limb operands, which is the minimum
for this product set.

## Next options

A 2% gain needs a different bilinear algorithm with at most 91 multipliers, or a
change to the cost model or operand window. The second is a maintainer decision.
