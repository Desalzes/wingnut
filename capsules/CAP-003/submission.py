"""CAP-003 Baseline Submission: Direct Unshared Monomial LUT4 Tree Lowering.

Goal for contributors & AI coding agents:
Given `num_vars = 16` primary inputs (wires `0..15`, plus constant-0 wire `16`) and
6 Algebraic Normal Form (ANF) outputs (lists of sorted variable-index tuples whose
AND-monomials are XORed together over GF(2)), return `(luts, out_wires)` minimizing
`len(luts) * (10 + critical_path_lut_depth)`.

Each gate in `luts` is `(in0, in1, in2, in3, mask16)` producing wire `17 + gate_idx`,
where bit `(b0 + 2*b1 + 4*b2 + 8*b3)` of `mask16` gives the gate output!

Hint: A single 4-input LUT4 can compute ANY arbitrary Boolean function of 4 wires --
such as `(x0 & x1) ^ (x2 & x3)` or `x0 ^ x1 ^ x2 ^ x3` in ONE gate instead of
separate AND + XOR gates, AND many monomials/sub-cubes are shared across the 6 outputs!
"""

from __future__ import annotations

from typing import List, Tuple


def _lut4_and_mask(arity: int) -> int:
    # Inputs 0..arity-1 must all be 1; unused inputs tied to wire 16 (const 0)
    target = (1 << arity) - 1
    return 1 << target


def _lut4_xor_mask(arity: int) -> int:
    mask = 0
    for idx in range(16):
        # Only low `arity` pins can be non-zero when unused pins are tied to const-0 wire 16
        parity = bin(idx & ((1 << arity) - 1)).count("1") & 1
        if parity:
            mask |= 1 << idx
    return mask


def synthesize_lut4_netlist(
    num_vars: int,
    output_anf: List[List[Tuple[int, ...]]],
) -> Tuple[List[Tuple[int, int, int, int, int]], List[int]]:
    const_zero = num_vars  # wire 16
    luts: List[Tuple[int, int, int, int, int]] = []

    def emit_lut(p0: int, p1: int, p2: int, p3: int, mask16: int) -> int:
        luts.append((p0, p1, p2, p3, mask16))
        return num_vars + 1 + len(luts) - 1

    out_wires: List[int] = []
    for terms in output_anf:
        term_wires: List[int] = []
        for mon in terms:
            if len(mon) == 1:
                term_wires.append(mon[0])
            else:
                # Degree 2..4 fits in a single AND LUT4, but without cross-output sharing!
                pins = list(mon) + [const_zero] * (4 - len(mon))
                term_wires.append(emit_lut(pins[0], pins[1], pins[2], pins[3], _lut4_and_mask(len(mon))))

        # Balanced 4-ary XOR tree across term_wires
        layer = term_wires
        while len(layer) > 1:
            nxt_layer: List[int] = []
            for idx in range(0, len(layer), 4):
                chunk = layer[idx : idx + 4]
                if len(chunk) == 1:
                    nxt_layer.append(chunk[0])
                else:
                    pins = chunk + [const_zero] * (4 - len(chunk))
                    nxt_layer.append(emit_lut(pins[0], pins[1], pins[2], pins[3], _lut4_xor_mask(len(chunk))))
            layer = nxt_layer
        out_wires.append(layer[0])

    return luts, out_wires
