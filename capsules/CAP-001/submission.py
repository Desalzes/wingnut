"""CAP-001: Depth-limited recursive subtractive Karatsuba (92 MUL18 DSPs, 333 add/sub).

Exact 16-limb x 16-limb bilinear product c_0..c_30 under the Lattice ECP5
`MULT18X18D` signed 18-bit operand window `[-131072, +131071]`.

Range algebra (the whole design follows from this):
  Every MUL18 operand is an integer linear combination of input limbs in
  `[0, 65535]`. The verifier's exact worst case is
  `sum(c for c > 0) * 65535 <= 131071` and `sum(c for c < 0) * 65535 >= -131072`,
  i.e. the operand may carry AT MOST 2 units of positive weight and AT MOST
  2 units of negative weight (`2 * 65535 = 131070` fits with 1-2 LSB to spare;
  `3 * 65535 = 196605` does not). So the legal operand shapes are
  `a_i`, `a_i +/- a_j`, `a_i + a_j - a_k - a_l`, `2*a_i`, ... -- never a
  3-limb sum, which is exactly why classic Toom-3 (points 2, 1/2) and naive
  additive Karatsuba above one level are both infeasible here.

Consequence for Karatsuba: a subtractive split replaces each operand
coefficient `x` by `x_lo - x_hi`, so the positive and negative weights of a
coefficient BOTH become `p + n`. Starting from `(p, n) = (1, 0)` the weight
after `k` nested difference ("middle branch") steps is `p + n = 2^k`, which
must stay `<= 4`. Hence **at most 2 difference levels may lie on any root-to-leaf
path of the recursion tree**; the lo/hi branches cost nothing.

Schedule: 4 full Karatsuba levels over `16 = 2^4`, budgeting the difference
levels per path. A subproblem whose operands already took 2 differences has no
slack left for any further linear combination, so it degrades to schoolbook:

    f(n, 2) = n^2                       f(1, m) = 1
    f(n, m) = 2 * f(n/2, m) + f(n/2, m + 1)        for m < 2

    f(2, 0..2) = 3, 3, 4        f(4, 0..2) = 9, 10, 16
    f(8, 0..2) = 28, 36, 64     f(16, 0)   = 2 * 28 + 36 = 92 MUL18

The 81-mul textbook depth-4 Karatsuba is NOT reachable: 9 of its 81 leaves sit
on paths with 3 or 4 difference levels and would present +196605 to a DSP. The
9 extra muls here are precisely the cost of flattening those leaves back into
the three schoolbook islands that the 18-bit window permits
(one 4x4 at depth 2 plus two 2x2 at depth 3).

Verified: 92 * 120 + 333 = 11373 vs champion 23247.0 (-51.08%).
"""

from __future__ import annotations

from typing import List, Tuple

Node = Tuple[str, int, int]

NUM_LIMBS = 16
# Positive / negative operand weight budget, in units of one 65535-limb.
# 2 * 65535 = 131070 <= 131071 (and >= -131072); 3 * 65535 overflows.
WEIGHT_BUDGET = 2
# Number of nested subtractive splits allowed before an operand saturates the
# budget: weight after k splits is 2^k, so 2^k <= 2 * WEIGHT_BUDGET.
MAX_DIFF_LEVELS = 2


def build_mul16_circuit() -> Tuple[List[Node], List[int]]:
    """Return `(nodes, output_wires_c0_to_c30)`.

    Initial wires:
      `0..15`  : A-limbs `a_0 .. a_15`
      `16..31` : B-limbs `b_0 .. b_15`
    """
    nodes: List[Node] = []

    def emit(op: str, u: int, v: int) -> int:
        nodes.append((op, u, v))
        return 2 * NUM_LIMBS + len(nodes) - 1

    def sum_p(terms: List[int]) -> int:
        """Reduce a bucket of P-bilinear wires with a left-leaning ADD_P chain."""
        acc = terms[0]
        for nxt in terms[1:]:
            acc = emit("ADD_P", acc, nxt)
        return acc

    def schoolbook(a_w: List[int], b_w: List[int]) -> List[int]:
        """n x n schoolbook: every DSP operand is a bare operand coefficient.

        Used wherever the operands have already spent the full 18-bit weight
        budget, so no further ADD_A/SUB_A/ADD_B/SUB_B is representable.
        """
        n = len(a_w)
        buckets: List[List[int]] = [[] for _ in range(2 * n - 1)]
        for i in range(n):
            ai = a_w[i]
            for j in range(n):
                buckets[i + j].append(emit("MUL18", ai, b_w[j]))
        return [sum_p(bucket) for bucket in buckets]

    def karatsuba(a_w: List[int], b_w: List[int], diffs: int) -> List[int]:
        """Product of two `len(a_w)`-limb operands, returning 2n-1 P-wires.

        `diffs` is how many subtractive splits the incoming operand
        coefficients already carry, i.e. their weight is `(2^diffs, 2^diffs - 1)`
        bounded componentwise by `WEIGHT_BUDGET`.
        """
        n = len(a_w)
        if n == 1:
            return [emit("MUL18", a_w[0], b_w[0])]
        if diffs >= MAX_DIFF_LEVELS:
            # Budget saturated: splitting again would need weight 2^(diffs+1) > 2.
            return schoolbook(a_w, b_w)

        h = n // 2
        a_lo, a_hi = a_w[:h], a_w[h:]
        b_lo, b_hi = b_w[:h], b_w[h:]

        # P0 = A_lo * B_lo and P1 = A_hi * B_hi keep the current weight.
        p0 = karatsuba(a_lo, b_lo, diffs)
        p1 = karatsuba(a_hi, b_hi, diffs)

        # Subtractive middle: (A_lo - A_hi) * (B_hi - B_lo)
        #   = (A_lo*B_hi + A_hi*B_lo) - P0 - P1
        # so the cross term is P0 + P1 + PD with no negation of P wires needed.
        # Doubles both weight components, hence `diffs + 1`.
        d_a = [emit("SUB_A", a_lo[i], a_hi[i]) for i in range(h)]
        d_b = [emit("SUB_B", b_hi[i], b_lo[i]) for i in range(h)]
        pd = karatsuba(d_a, d_b, diffs + 1)

        mid = [sum_p([p0[k], p1[k], pd[k]]) for k in range(2 * h - 1)]

        buckets: List[List[int]] = [[] for _ in range(2 * n - 1)]
        for k in range(2 * h - 1):
            buckets[k].append(p0[k])
            buckets[k + h].append(mid[k])
            buckets[k + 2 * h].append(p1[k])
        return [sum_p(bucket) for bucket in buckets]

    a_limbs = list(range(0, NUM_LIMBS))
    b_limbs = list(range(NUM_LIMBS, 2 * NUM_LIMBS))
    outputs = karatsuba(a_limbs, b_limbs, 0)
    return nodes, outputs
