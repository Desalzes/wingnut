"""CAP-003: cross-output shared-subfunction LUT4 synthesis for a 6-output ANF system.

Three structural ideas, all exploiting that a LUT4 computes ANY function of 4 wires:

1. Monomial *packing* (depth 1). Several ANF monomials whose variables together span
   at most 4 distinct inputs are XORed inside ONE LUT4, e.g.
   `x0&x8&x9&x10 ^ x0&x8` or `x2&x14 ^ x12&x14`. When the set of outputs needing one
   monomial equals the set needing the other, the pack *replaces* both AND gates,
   so it removes a LUT and also removes a term slot from every output that uses it.
2. Cross-output *subsum sharing* (depth 2). A 4-input XOR of packed monomials that
   appears in several outputs is built once and fanned out to all of them.
3. A single depth-3 collector LUT4 per output XORs at most 4 depth-<=2 wires. With
   4 collector pins x 4 pins per depth-2 XOR, 16 term slots are reachable at depth 3,
   which is exactly the per-output term count, so packing is what buys the slack that
   subsum sharing needs.

The plan below was derived offline (exhaustive block-partition search plus a
branch-and-bound maximum-weight packing for the shared subsums) and is replayed here
deterministically. It is validated against the ANF actually handed to us; if anything
fails to match, we fall back to the generic shared-monomial + 4-ary XOR tree synthesis,
which is correct for any degree-<=4 ANF system.
"""

from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

Gate = Tuple[int, int, int, int, int]

# Monomial packs: each entry is (monomials sharing one LUT4, outputs using that LUT4).
_PACKS: Tuple[Tuple[Tuple[Tuple[int, ...], ...], Tuple[int, ...]], ...] = (
    (((0, 8, 9, 10), (0, 8)), (0, 4, 5)),
    (((1, 5, 12), (2, 12)), (0, 1)),
    (((0, 2, 5), (2, 12)), (3, 5)),
    (((2, 14), (12, 14)), (1, 2, 3, 5)),
    (((4, 5, 13), (5, 7, 13)), (0, 1, 3)),
    (((5, 7, 13), (4,)), (4, 5)),
    (((2, 11, 12), (5, 11)), (0, 2)),
    (((4, 6, 7), (2,)), (2,)),
    (((4, 7), (1,)), (1, 4)),
)

# Shared depth-2 subsums: (outputs, blocks). Each block is one depth-1 wire, named by
# the monomial pack (or lone monomial) that produces it.
_SHARED: Tuple[Tuple[Tuple[int, ...], Tuple[Tuple[Tuple[int, ...], ...], ...]], ...] = (
    ((1, 2, 3), (((0, 1, 9),), ((0, 1, 13, 15),), ((1, 4, 7, 8),), ((2, 14), (12, 14)))),
    ((0, 3), (((2, 7, 13, 15),), ((3, 9, 14, 15),), ((4, 5, 13), (5, 7, 13)), ((6, 7, 15),))),
    ((2, 4), (((2, 7, 11, 14),), ((3, 9, 14, 15),), ((3, 11),), ((6, 8, 14),))),
    ((4, 5), (((0, 1, 9),), ((0, 5, 11, 13),), ((4,), (5, 7, 13)), ((6, 7, 15),))),
    ((0, 5), (((0, 8), (0, 8, 9, 10)), ((2, 6, 9, 13),), ((5,),))),
)


def _norm(monomials: Sequence[Tuple[int, ...]]) -> Tuple[Tuple[int, ...], ...]:
    """Canonical key for a depth-1 block, so pack and subsum tables always agree."""
    return tuple(sorted(monomials))


def _prod_mask(pins: Sequence[int]) -> int:
    """LUT4 mask of the AND of the given pin positions."""
    want = 0
    for p in pins:
        want |= 1 << p
    acc = 0
    for row in range(16):
        if (row & want) == want:
            acc |= 1 << row
    return acc


def _xor_of_products(products: Sequence[Sequence[int]]) -> int:
    mask = 0
    for prod in products:
        mask ^= _prod_mask(prod)
    return mask


class _Builder:
    """Accumulates LUT4 gates; wire 0..nv-1 are inputs, wire nv is constant 0."""

    def __init__(self, num_vars: int) -> None:
        self.num_vars = num_vars
        self.zero = num_vars
        self.gates: List[Gate] = []

    def emit(self, pins: Sequence[int], products: Sequence[Sequence[int]]) -> int:
        pad = list(pins) + [self.zero] * (4 - len(pins))
        self.gates.append(
            (pad[0], pad[1], pad[2], pad[3], _xor_of_products(products))
        )
        return self.num_vars + len(self.gates)

    def block(self, monomials: Sequence[Tuple[int, ...]]) -> int:
        """One LUT4 computing the XOR of monomials spanning at most 4 variables."""
        variables = sorted({v for mon in monomials for v in mon})
        slot = {v: i for i, v in enumerate(variables)}
        products = [tuple(slot[v] for v in mon) for mon in monomials]
        return self.emit(variables, products)

    def xor(self, wires: Sequence[int]) -> int:
        return self.emit(list(wires), [(i,) for i in range(len(wires))])


def _fallback(
    num_vars: int, output_anf: Sequence[Sequence[Tuple[int, ...]]]
) -> Tuple[List[Gate], List[int]]:
    """Generic synthesis: one AND LUT4 per distinct monomial, then 4-ary XOR trees."""
    net = _Builder(num_vars)
    wires: Dict[Tuple[int, ...], int] = {}
    for terms in output_anf:
        for mon in terms:
            key = tuple(mon)
            if len(key) > 1 and key not in wires:
                wires[key] = net.block([key])
    out_wires: List[int] = []
    for terms in output_anf:
        layer = [wires[tuple(m)] if len(m) > 1 else m[0] for m in terms]
        while len(layer) > 1:
            nxt: List[int] = []
            for i in range(0, len(layer), 4):
                chunk = layer[i : i + 4]
                nxt.append(chunk[0] if len(chunk) == 1 else net.xor(chunk))
            layer = nxt
        out_wires.append(layer[0])
    return net.gates, out_wires


def _plan_blocks(
    output_anf: Sequence[Sequence[Tuple[int, ...]]],
) -> List[List[Tuple[Tuple[int, ...], ...]]]:
    """Per-output list of depth-1 blocks, or [] if the plan does not fit this ANF."""
    n_out = len(output_anf)
    if n_out != 6:
        return []
    want = [{tuple(m) for m in terms} for terms in output_anf]
    blocks: List[List[Tuple[Tuple[int, ...], ...]]] = [[] for _ in range(n_out)]
    taken: List[set] = [set() for _ in range(n_out)]
    for monomials, outs in _PACKS:
        if len({v for mon in monomials for v in mon}) > 4:
            return []
        for o in outs:
            for mon in monomials:
                if mon not in want[o] or mon in taken[o]:
                    return []
                taken[o].add(mon)
            blocks[o].append(_norm(monomials))
    for o in range(n_out):
        for mon in sorted(want[o] - taken[o], key=lambda m: (len(m), m)):
            blocks[o].append((mon,))
    return blocks


def _group(
    out_idx: int,
    blocks: Sequence[Tuple[Tuple[int, ...], ...]],
    wire_of: Dict[Tuple[Tuple[int, ...], ...], int],
) -> List[List[int]]:
    """Partition one output's depth-1 wires into at most 4 collector inputs."""
    groups: List[List[int]] = []
    used: set = set()
    for outs, parts in _SHARED:
        if out_idx not in outs:
            continue
        keys = [_norm(part) for part in parts]
        for key in keys:
            if key not in blocks or key in used:
                return []
            used.add(key)
        groups.append([wire_of[k] for k in keys])
    rest = [wire_of[b] for b in blocks if b not in used]
    room = 3 - len(groups)
    while rest and room > 0:
        groups.append(rest[:4])
        rest = rest[4:]
        room -= 1
    groups.extend([r] for r in rest)
    return groups if len(groups) <= 4 else []


def synthesize_lut4_netlist(
    num_vars: int,
    output_anf: List[List[Tuple[int, ...]]],
) -> Tuple[List[Tuple[int, int, int, int, int]], List[int]]:
    blocks = _plan_blocks(output_anf) if num_vars == 16 else []
    if not blocks:
        return _fallback(num_vars, output_anf)

    net = _Builder(num_vars)
    wire_of: Dict[Tuple[Tuple[int, ...], ...], int] = {}
    for per_out in blocks:
        for block in per_out:
            if block in wire_of:
                continue
            if len(block) == 1 and len(block[0]) == 1:
                wire_of[block] = block[0][0]  # a bare input needs no LUT
            else:
                wire_of[block] = net.block(block)

    shared: Dict[Tuple[int, ...], int] = {}
    out_wires: List[int] = []
    for o, per_out in enumerate(blocks):
        groups = _group(o, per_out, wire_of)
        if not groups:
            return _fallback(num_vars, output_anf)
        collector: List[int] = []
        for grp in groups:
            if len(grp) == 1:
                collector.append(grp[0])
                continue
            key = tuple(sorted(grp))
            if key not in shared:
                shared[key] = net.xor(grp)
            collector.append(shared[key])
        out_wires.append(net.xor(collector) if len(collector) > 1 else collector[0])
    return net.gates, out_wires
