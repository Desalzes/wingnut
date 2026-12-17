"""CAP-001 Baseline Submission: 1-Level Subtractive Block Karatsuba (192 MUL18 DSPs).

Goal for contributors & AI coding agents:
Reduce `120 * dsp18_muls + add_sub_ops` while proving exact degree-30 polynomial
multiplication C(x) = A(x) * B(x) for 16-limb (16-bit unsigned `[0, 65535]`) inputs,
subject to the physical Lattice ECP5 `MULT18X18D` signed 18-bit input constraint:
every wire fed into `MUL18` MUST remain strictly within `[-131072, +131071]`.

Hint: Naive 2-level additive Karatsuba `(a0+a1)+(a2+a3)` reaches `4 * 65535 = 262140`
and FAILS the 18-bit DSP range check! Can your agent discover multi-level subtractive
Karatsuba `(u - v)*(w - z)` + common-subexpression sharing that fits <= 144 DSPs
(below an ECP5-85F's 156 physical DSP blocks) without overflowing 18 bits?
"""

from __future__ import annotations

from typing import Dict, List, Tuple


def build_mul16_circuit() -> Tuple[List[Tuple[str, int, int]], List[int]]:
    """Return `(nodes, output_wires_c0_to_c30)`.

    Initial wires:
      `0..15`  : A-limbs `a_0 .. a_15`
      `16..31` : B-limbs `b_0 .. b_15`
    """
    nodes: List[Tuple[str, int, int]] = []

    def emit(op: str, u: int, v: int) -> int:
        nodes.append((op, u, v))
        return 32 + len(nodes) - 1

    def schoolbook_8x8(a_wires: List[int], b_wires: List[int]) -> List[int]:
        buckets: Dict[int, List[int]] = {k: [] for k in range(15)}
        for i in range(8):
            for j in range(8):
                p = emit("MUL18", a_wires[i], b_wires[j])
                buckets[i + j].append(p)
        out: List[int] = []
        for k in range(15):
            terms = buckets[k]
            acc = terms[0]
            for nxt in terms[1:]:
                acc = emit("ADD_P", acc, nxt)
            out.append(acc)
        return out

    a_lo = list(range(0, 8))
    a_hi = list(range(8, 16))
    b_lo = list(range(16, 24))
    b_hi = list(range(24, 32))

    # 1-level subtractive Karatsuba:
    # P0 = A_lo * B_lo (64 muls)
    # P1 = A_hi * B_hi (64 muls)
    # D_A = A_lo - A_hi (range [-65535, +65535] -> fits signed 18-bit DSP!)
    # D_B = B_hi - B_lo (range [-65535, +65535] -> fits signed 18-bit DSP!)
    # P_mid = P0 + P1 + D_A * D_B (64 muls -> total 192 MUL18 ops vs 256 schoolbook)
    p0 = schoolbook_8x8(a_lo, b_lo)
    p1 = schoolbook_8x8(a_hi, b_hi)
    da = [emit("SUB_A", a_lo[i], a_hi[i]) for i in range(8)]
    db = [emit("SUB_B", b_hi[i], b_lo[i]) for i in range(8)]
    pd = schoolbook_8x8(da, db)

    pmid: List[int] = []
    for k in range(15):
        s01 = emit("ADD_P", p0[k], p1[k])
        pmid.append(emit("ADD_P", s01, pd[k]))

    c_buckets: Dict[int, List[int]] = {k: [] for k in range(31)}
    for k in range(15):
        c_buckets[k].append(p0[k])
        c_buckets[k + 8].append(pmid[k])
        c_buckets[k + 16].append(p1[k])

    outputs: List[int] = []
    for k in range(31):
        terms = c_buckets[k]
        acc = terms[0]
        for nxt in terms[1:]:
            acc = emit("ADD_P", acc, nxt)
        outputs.append(acc)

    return nodes, outputs
