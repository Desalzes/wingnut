"""Pure-Python stdlib binary AIGER parser, bit-parallel evaluator, and NPN holdout permuter."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Dict, List, Tuple


def load_binary_aig(path: Path | str) -> Tuple[int, List[Tuple[int, int]], List[int]]:
    """Parse a combinational binary AIGER (.aig) file into (num_inputs, and_gates, output_lits)."""
    raw = Path(path).read_bytes()
    nl = raw.index(b"\n")
    hdr = raw[:nl].decode("ascii").split()
    if len(hdr) < 6 or hdr[0] != "aig":
        raise ValueError(f"Invalid binary AIGER header in {path}: {hdr!r}")
    max_var, num_inputs, num_latches, num_outputs, num_ands = map(int, hdr[1:6])
    if min(max_var, num_inputs, num_latches, num_outputs, num_ands) < 0:
        raise ValueError(f"Invalid negative AIGER header count in {path}")
    if num_latches != 0:
        raise ValueError(f"Expected combinational AIG (L=0), got L={num_latches} in {path}")
    if max_var != num_inputs + num_ands:
        raise ValueError(f"Expected M=I+A ({num_inputs + num_ands}), got M={max_var} in {path}")

    pos = nl + 1
    output_lits: List[int] = []
    for _ in range(num_outputs):
        nl_out = raw.index(b"\n", pos)
        literal = int(raw[pos:nl_out].decode("ascii"))
        if not 0 <= literal <= 2 * max_var + 1:
            raise ValueError(f"Invalid AIG output literal {literal} in {path}")
        output_lits.append(literal)
        pos = nl_out + 1

    def _read_uleb128(buf: bytes, idx: int) -> Tuple[int, int]:
        val = 0
        shift = 0
        while True:
            if idx >= len(buf):
                raise ValueError(f"Truncated AIG gate delta in {path}")
            b = buf[idx]
            idx += 1
            val |= (b & 0x7F) << shift
            if not (b & 0x80):
                return val, idx
            shift += 7

    and_gates: List[Tuple[int, int]] = []
    for gate_idx in range(num_ands):
        lhs = 2 * (num_inputs + 1 + gate_idx)
        d0, pos = _read_uleb128(raw, pos)
        d1, pos = _read_uleb128(raw, pos)
        rhs0 = lhs - d0
        rhs1 = rhs0 - d1
        if not (0 <= rhs1 <= rhs0 < lhs):
            raise ValueError(f"Invalid AIG gate deltas at index {gate_idx}: ({rhs0}, {rhs1}) vs lhs={lhs}")
        and_gates.append((rhs0, rhs1))

    return num_inputs, and_gates, output_lits


def build_primary_truth_tables(num_vars: int) -> List[int]:
    """Construct exhaustive 2^num_vars-bit truth tables for primary inputs x_0..x_{num_vars-1}."""
    nrows = 1 << num_vars
    full_mask = (1 << nrows) - 1
    tables: List[int] = []
    for var_i in range(num_vars):
        block = 1 << var_i
        period = block << 1
        pat = ((1 << block) - 1) << block
        cur_len = period
        while cur_len < nrows:
            pat |= pat << cur_len
            cur_len <<= 1
        tables.append(pat & full_mask)
    return tables


def eval_aig_truth_tables(
    num_inputs: int,
    and_gates: List[Tuple[int, int]],
    output_lits: List[int],
) -> List[int]:
    """Evaluate exact 2^num_inputs-bit output truth tables for a combinational AIG."""
    nrows = 1 << num_inputs
    full_mask = (1 << nrows) - 1
    node_tt: List[int] = [0] + build_primary_truth_tables(num_inputs)

    def _lit_val(lit: int) -> int:
        base = node_tt[lit >> 1]
        return (full_mask ^ base) if (lit & 1) else base

    for rhs0, rhs1 in and_gates:
        node_tt.append(_lit_val(rhs0) & _lit_val(rhs1))

    return [_lit_val(out_lit) for out_lit in output_lits]


def permute_aig_npn(
    num_inputs: int,
    and_gates: List[Tuple[int, int]],
    output_lits: List[int],
    seed: int,
) -> Tuple[int, List[Tuple[int, int]], List[int]]:
    """Apply a deterministic NPN symmetry + level-preserving gate permutation to an AIG."""
    rng = random.Random(seed)
    in_perm = list(range(1, num_inputs + 1))
    rng.shuffle(in_perm)
    in_inv = [rng.randint(0, 1) for _ in range(num_inputs)]

    depth: List[int] = [0] * (num_inputs + 1 + len(and_gates))
    by_depth: Dict[int, List[int]] = {}
    for g_idx, (rhs0, rhs1) in enumerate(and_gates):
        var_id = num_inputs + 1 + g_idx
        d = 1 + max(depth[rhs0 >> 1], depth[rhs1 >> 1])
        depth[var_id] = d
        by_depth.setdefault(d, []).append(g_idx)

    ordered_old_gates: List[int] = []
    for d in sorted(by_depth):
        level = list(by_depth[d])
        rng.shuffle(level)
        ordered_old_gates.extend(level)

    lit_map: Dict[int, int] = {0: 0}
    for old_v in range(1, num_inputs + 1):
        lit_map[old_v] = (2 * in_perm[old_v - 1]) ^ in_inv[old_v - 1]

    def _remap(old_lit: int) -> int:
        if old_lit <= 1:
            return old_lit
        return lit_map[old_lit >> 1] ^ (old_lit & 1)

    new_gates: List[Tuple[int, int]] = []
    for new_idx, old_g_idx in enumerate(ordered_old_gates):
        old_v = num_inputs + 1 + old_g_idx
        new_v = num_inputs + 1 + new_idx
        old_r0, old_r1 = and_gates[old_g_idx]
        nr0 = _remap(old_r0)
        nr1 = _remap(old_r1)
        assert (nr0 >> 1) < new_v and (nr1 >> 1) < new_v
        if rng.randint(0, 1):
            nr0, nr1 = nr1, nr0
        new_gates.append((nr0, nr1))
        lit_map[old_v] = 2 * new_v

    new_outs = [_remap(out_lit) ^ rng.randint(0, 1) for out_lit in output_lits]
    return num_inputs, new_gates, new_outs
