"""Baseline greedy 4-input AIG cone-packer for CAP-006 (EPFL combinational control)."""

from __future__ import annotations

from typing import Dict, List, Tuple


def _reindex_mask(
    leaves: Tuple[int, ...],
    mask16: int,
    merged: Tuple[int, ...],
) -> int:
    pos = [merged.index(v) for v in leaves]
    out = 0
    for m_idx in range(16):
        sub_idx = 0
        for k, p in enumerate(pos):
            if (m_idx >> p) & 1:
                sub_idx |= 1 << k
        if (mask16 >> sub_idx) & 1:
            out |= 1 << m_idx
    return out


def map_aig_to_lut4(
    num_inputs: int,
    and_gates: List[Tuple[int, int]],
    output_lits: List[int],
) -> Tuple[List[Tuple[int, int, int, int, int]], List[int]]:
    """Map a combinational AIGER circuit into 4-input LUT4 gates (same wire encoding as CAP-003)."""
    const0 = num_inputs
    num_gates = len(and_gates)
    total_vars = num_inputs + 1 + num_gates
    fanout = [0] * total_vars
    is_out = [False] * total_vars
    for r0, r1 in and_gates:
        fanout[r0 >> 1] += 1
        fanout[r1 >> 1] += 1
    for olit in output_lits:
        fanout[olit >> 1] += 1
        is_out[olit >> 1] = True

    luts: List[Tuple[int, int, int, int, int]] = []
    lut_cache: Dict[Tuple[Tuple[int, int, int, int], int], int] = {}
    wire_of: Dict[int, int] = {0: const0}
    for i in range(1, num_inputs + 1):
        wire_of[i] = i - 1

    cones: Dict[int, Tuple[Tuple[int, ...], int]] = {0: ((), 0x0000)}
    for i in range(1, num_inputs + 1):
        cones[i] = ((i,), 0xAAAA)

    def _intern_lut(pins: Tuple[int, int, int, int], eff_mask: int) -> int:
        key = (pins, eff_mask)
        if key in lut_cache:
            return lut_cache[key]
        w = num_inputs + 1 + len(luts)
        luts.append((pins[0], pins[1], pins[2], pins[3], eff_mask))
        lut_cache[key] = w
        return w

    def _invert_wire(w: int) -> int:
        return _intern_lut((w, const0, const0, const0), 0x1)

    def _emit_cone(leaves: Tuple[int, ...], mask16: int) -> Tuple[int, bool]:
        if mask16 == 0:
            return const0, False
        if mask16 == 0xFFFF:
            return const0, True
        if len(leaves) == 1:
            if (mask16 & 0x3) == 0x2:
                return wire_of[leaves[0]], False
            if (mask16 & 0x3) == 0x1:
                return wire_of[leaves[0]], True
        pins_list = [wire_of[v] for v in leaves]
        while len(pins_list) < 4:
            pins_list.append(const0)
        eff_mask = mask16 & ((1 << (1 << len(leaves))) - 1)
        pins = (pins_list[0], pins_list[1], pins_list[2], pins_list[3])
        return _intern_lut(pins, eff_mask), False

    def _get_operand(lit: int) -> Tuple[Tuple[int, ...], int]:
        v = lit >> 1
        pol = lit & 1
        if v in wire_of:
            if v == 0:
                return (), 0xFFFF if pol else 0x0000
            return (v,), 0x5555 if pol else 0xAAAA
        leaves, mask = cones[v]
        return leaves, (mask ^ 0xFFFF) if pol else mask

    def _force_var(v: int) -> None:
        if v in wire_of:
            return
        leaves, mask = cones[v]
        w, inv = _emit_cone(leaves, mask)
        if inv:
            w = _invert_wire(w)
        wire_of[v] = w

    for g_idx, (r0, r1) in enumerate(and_gates):
        v = num_inputs + 1 + g_idx
        v0, v1 = r0 >> 1, r1 >> 1
        c0_abs = (v0 > num_inputs) and (v0 not in wire_of) and (fanout[v0] == 1) and (not is_out[v0])
        c1_abs = (v1 > num_inputs) and (v1 not in wire_of) and (fanout[v1] == 1) and (not is_out[v1])

        l0, m0 = _get_operand(r0)
        l1, m1 = _get_operand(r1)
        merged_both = tuple(sorted(set(l0) | set(l1)))

        if len(merged_both) <= 4:
            chosen_leaves = merged_both
        else:
            opts: List[Tuple[int, int, Tuple[int, ...]]] = []
            if c0_abs:
                cand1 = tuple(sorted(set(l0) | (set() if v1 == 0 else {v1})))
                if len(cand1) <= 4:
                    opts.append((len(cand1), 1, cand1))
            if c1_abs:
                cand0 = tuple(sorted((set() if v0 == 0 else {v0}) | set(l1)))
                if len(cand0) <= 4:
                    opts.append((len(cand0), 0, cand0))
            if opts:
                opts.sort()
                _, force_which, chosen_leaves = opts[0]
                _force_var(v1 if force_which == 1 else v0)
            else:
                if v0 not in wire_of:
                    _force_var(v0)
                if v1 not in wire_of:
                    _force_var(v1)
                chosen_leaves = tuple(sorted(set(_get_operand(r0)[0]) | set(_get_operand(r1)[0])))
            l0, m0 = _get_operand(r0)
            l1, m1 = _get_operand(r1)

        new_m0 = _reindex_mask(l0, m0, chosen_leaves)
        new_m1 = _reindex_mask(l1, m1, chosen_leaves)
        cones[v] = (chosen_leaves, new_m0 & new_m1)
        if fanout[v] > 1 or is_out[v]:
            _force_var(v)

    out_wires: List[int] = []
    for olit in output_lits:
        ov, op = olit >> 1, olit & 1
        if ov == 0:
            out_wires.append(const0 if op == 0 else _invert_wire(const0))
        else:
            w = wire_of[ov]
            out_wires.append(w if op == 0 else _invert_wire(w))
    return luts, out_wires
