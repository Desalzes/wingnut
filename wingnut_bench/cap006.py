"""Trusted preparation, submission call and scoring for the EPFL LUT4 mapping baseline.

Adapted from the CAP-006 verifier at 5aa5b76. Only the AIGs cross into the
worker. The parent retains the originals for independent exhaustive scoring.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, List, Tuple

from .epfl_aiger import (
    build_primary_truth_tables,
    eval_aig_truth_tables,
    load_binary_aig,
    permute_aig_npn,
)

CIRCUITS = ("ctrl", "int2float", "cavlc")
MAX_LUTS = 2000
MAP_SECONDS = 5.0


def prepare(offset: int) -> list:
    directory = Path(__file__).resolve().parent / "data" / "epfl"
    graphs = []
    for index, name in enumerate(CIRCUITS):
        graph = load_binary_aig(directory / f"{name}.aig")
        if offset:
            graph = permute_aig_npn(*graph, seed=20261216 + offset * 131 + index)
        graphs.append(graph)
    return graphs


def _int_or_none(value):
    return value if type(value) is int else None


def run(module, graphs: list) -> dict:
    """Map all three graphs under one cumulative budget. Runs inside the worker."""
    if not hasattr(module, "map_aig_to_lut4"):
        raise ValueError("submission.py must define map_aig_to_lut4(num_inputs, and_gates, output_lits)")
    elapsed = 0.0
    nets = []
    for n_in, gates, outputs in graphs:
        # Restore the AIGER parser's tuple pairs after JSON transport.
        pairs = [tuple(g) for g in gates]
        output_count = len(outputs)
        start = time.perf_counter()
        luts, wires = module.map_aig_to_lut4(n_in, pairs, list(outputs))
        elapsed += time.perf_counter() - start
        if elapsed > MAP_SECONDS:
            raise TimeoutError("map_aig_to_lut4() exceeded 5.0s cumulative limit")
        if type(luts) is not list or type(wires) is not list or len(wires) != output_count:
            raise ValueError("Expected LUT list and one output wire per AIG output")
        if len(luts) > MAX_LUTS:
            raise ValueError("Too many LUT4 gates")
        plain = []
        for gate in luts:
            if type(gate) is not tuple or len(gate) != 5:
                raise ValueError("Expected a five-integer LUT4 tuple")
            plain.append([_int_or_none(pin) for pin in gate])
        nets.append({"luts": plain, "out_wires": [_int_or_none(w) for w in wires]})
    return {"netlists": nets, "elapsed_s": elapsed}


def _verify_lut4_netlist(
    num_vars: int,
    golden_tt: List[int],
    luts: Any,
    out_wires: Any,
) -> Tuple[int, int]:
    """Verify a LUT4 DAG exhaustively over all 2^num_vars inputs and return (lut4_count, max_depth)."""
    if not isinstance(luts, list) or not isinstance(out_wires, list) or len(out_wires) != len(golden_tt):
        raise ValueError("Must return (luts: list, out_wires: list matching number of outputs)")
    if len(luts) > MAX_LUTS:
        raise ValueError(f"Too many LUT4 gates: {len(luts)} > {MAX_LUTS}")

    nrows = 1 << num_vars
    full_mask = (1 << nrows) - 1
    base_tt = build_primary_truth_tables(num_vars)

    # Wire 0..num_vars-1 = x_0..x_{num_vars-1}; Wire num_vars = constant 0; Wire num_vars+1.. = LUT4 outputs
    wire_tt: List[int] = list(base_tt) + [0]
    wire_depth: List[int] = [0] * (num_vars + 1)

    for g_idx, gate in enumerate(luts):
        if not isinstance(gate, list) or len(gate) != 5:
            raise ValueError(f"LUT4 gate {g_idx} must be (in0, in1, in2, in3, mask16)")
        i0, i1, i2, i3, mask16 = gate
        cur_w = len(wire_tt)
        for pin in (i0, i1, i2, i3):
            if not (type(pin) is int and 0 <= pin < cur_w):
                raise ValueError(f"LUT4 gate {g_idx} references invalid wire {pin} >= {cur_w}")
        if not (type(mask16) is int and 0 <= mask16 <= 0xFFFF):
            raise ValueError(f"LUT4 gate {g_idx} mask16 out of [0, 0xFFFF]: {mask16}")

        t0_w, t1_w, t2_w, t3_w = wire_tt[i0], wire_tt[i1], wire_tt[i2], wire_tt[i3]
        nt0, nt1, nt2, nt3 = full_mask ^ t0_w, full_mask ^ t1_w, full_mask ^ t2_w, full_mask ^ t3_w

        out_val = 0
        for idx16 in range(16):
            if (mask16 >> idx16) & 1:
                m = t0_w if (idx16 & 1) else nt0
                m &= t1_w if (idx16 & 2) else nt1
                m &= t2_w if (idx16 & 4) else nt2
                m &= t3_w if (idx16 & 8) else nt3
                out_val |= m

        wire_tt.append(out_val)
        d = 1 + max(wire_depth[i0], wire_depth[i1], wire_depth[i2], wire_depth[i3])
        wire_depth.append(d)

    max_depth = 0
    for out_i, w_idx in enumerate(out_wires):
        if not (type(w_idx) is int and 0 <= w_idx < len(wire_tt)):
            raise ValueError(f"Invalid output wire {w_idx} for output {out_i}")
        if wire_tt[w_idx] != golden_tt[out_i]:
            diff_bit = wire_tt[w_idx] ^ golden_tt[out_i]
            first_bad = (diff_bit & -diff_bit).bit_length() - 1
            raise ValueError(
                f"Formal 2^{num_vars} equivalence FAILED on output {out_i} at input vector 0x{first_bad:04x}"
            )
        max_depth = max(max_depth, wire_depth[w_idx])

    return len(luts), max_depth


def score(graphs: list, payload: dict) -> dict:
    """Validate one complete batch of plain JSON data from the worker."""
    if not isinstance(payload, dict):
        raise ValueError("Expected a CAP-006 result object")
    elapsed = payload.get("elapsed_s")
    if type(elapsed) not in (int, float) or not 0 <= elapsed <= MAP_SECONDS:
        raise TimeoutError("Invalid or excessive cumulative mapping time")
    nets = payload.get("netlists")
    if not isinstance(nets, list) or len(nets) != len(CIRCUITS) or len(graphs) != len(CIRCUITS):
        raise ValueError("Expected one LUT4 netlist per EPFL circuit")

    per_circuit = {}
    total = 0
    for name, graph, net in zip(CIRCUITS, graphs, nets):
        if not isinstance(net, dict):
            raise ValueError(f"Invalid netlist for {name}")
        n_in, gates, outputs = graph
        count, depth = _verify_lut4_netlist(
            n_in, eval_aig_truth_tables(*graph), net.get("luts"), net.get("out_wires")
        )
        cost = count * (10 + depth)
        per_circuit[name] = {
            "inputs": n_in,
            "outputs": len(outputs),
            "and_gates": len(gates),
            "lut4_count": count,
            "critical_path_lut_depth": depth,
            "area_delay_score": cost,
        }
        total += cost
    return {
        "primary_metric_name": "epfl_lut4_area_delay_sum",
        "score": float(total),
        "lower_is_better": True,
        "details": {
            "circuits": per_circuit,
            "exhaustive_all_truth_tables_verified": True,
            "eval_wall_ms": round(elapsed * 1000, 2),
        },
    }
