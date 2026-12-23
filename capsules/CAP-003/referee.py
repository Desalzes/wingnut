"""CAP-003 referee: 16-variable multi-output ANF -> LUT4 exhaustive synthesis.

Trusted maintainer code, not a submission. `prepare` builds the instance from
the seed, `run` (inside the sandboxed worker) calls the submission and returns
its netlist as plain data, `score` (trusted parent) checks all 2^16 rows.
"""

from __future__ import annotations

import random
import time
from collections import OrderedDict
from typing import Any, Dict, List, Set, Tuple

INTERACTIVE = False
CAP003_MAX_LUTS = 2000


def _generate_cap003_anf_target(seed_base: int = 20261216) -> Tuple[int, List[List[Tuple[int, ...]]]]:
    """Deterministic 16-variable, 6-output degree-4 algebraic ANF system (78 monomials).

    `seed_base` selects the instance. The default is the public development
    system; maintainer CI re-scores pull requests on rotated holdout seeds so a
    schedule hardcoded to one published instance cannot pass as general synthesis.
    """
    rng = random.Random(seed_base)
    num_vars = 16
    outputs: List[List[Tuple[int, ...]]] = []
    shared_quads = [tuple(sorted(rng.sample(range(num_vars), 4))) for _ in range(10)]
    shared_triples = [tuple(sorted(rng.sample(range(num_vars), 3))) for _ in range(10)]
    shared_pairs = [tuple(sorted(rng.sample(range(num_vars), 2))) for _ in range(8)]

    for out_idx in range(6):
        terms: Set[Tuple[int, ...]] = set()
        for q in rng.sample(shared_quads, 5):
            terms.add(q)
        for tr in rng.sample(shared_triples, 5):
            terms.add(tr)
        for pr in rng.sample(shared_pairs, 4):
            terms.add(pr)
        terms.add((out_idx % num_vars,))
        terms.add(((out_idx * 3 + 5) % num_vars,))
        outputs.append(sorted(terms))
    return num_vars, outputs


def _build_16var_primary_truth_tables() -> List[int]:
    """Construct 65,536-bit integer truth tables for primary inputs x_0..x_15."""
    full_mask = (1 << 65536) - 1
    tables: List[int] = []
    for var_i in range(16):
        block = 1 << var_i
        period = block << 1
        # Build 16-bit seed pattern and double up to 65,536 bits
        pat = 0
        if period <= 64:
            unit = ((1 << block) - 1) << block
            cur_len = period
            pat = unit
            while cur_len < 65536:
                pat |= pat << cur_len
                cur_len <<= 1
        else:
            unit = ((1 << block) - 1) << block
            cur_len = period
            pat = unit
            while cur_len < 65536:
                pat |= pat << cur_len
                cur_len <<= 1
        tables.append(pat & full_mask)
    return tables


def _score_cap003_netlist(
    num_vars: int,
    output_anf: List[List[Tuple[int, ...]]],
    luts: Any,
    out_wires: Any,
    elapsed_s: float,
) -> Dict[str, Any]:
    """Verify and score a CAP-003 LUT4 netlist given as plain data (no submission code runs here)."""
    if elapsed_s > 5.0:
        raise TimeoutError(f"synthesize_lut4_netlist() exceeded 5.0s limit ({elapsed_s:.2f}s)")

    if not isinstance(luts, list) or not isinstance(out_wires, list) or len(out_wires) != len(output_anf):
        raise ValueError("Must return (luts: list, out_wires: list matching number of ANF outputs)")
    if len(luts) > CAP003_MAX_LUTS:
        raise ValueError(f"Too many LUT4 gates: {len(luts)} > {CAP003_MAX_LUTS}")

    full_mask = (1 << 65536) - 1
    var_tt = _build_16var_primary_truth_tables()

    # Compute exact golden 65,536-bit truth tables from the ANF polynomial definition
    golden_tt: List[int] = []
    for terms in output_anf:
        acc = 0
        for mon in terms:
            prod = full_mask
            for v in mon:
                prod &= var_tt[v]
            acc ^= prod
        golden_tt.append(acc)

    # Wire 0..15 = x_0..x_15; Wire 16 = constant 0; Wire 17.. = LUT4 outputs
    wire_tt: List[int] = list(var_tt) + [0]
    wire_depth: List[int] = [0] * (num_vars + 1)

    for g_idx, gate in enumerate(luts):
        if not isinstance(gate, tuple) or len(gate) != 5:
            raise ValueError(f"LUT4 gate {g_idx} must be (in0, in1, in2, in3, mask16)")
        i0, i1, i2, i3, mask16 = gate
        cur_w = len(wire_tt)
        for pin in (i0, i1, i2, i3):
            if not (isinstance(pin, int) and 0 <= pin < cur_w):
                raise ValueError(f"LUT4 gate {g_idx} references invalid wire {pin} >= {cur_w}")
        if not (isinstance(mask16, int) and 0 <= mask16 <= 0xFFFF):
            raise ValueError(f"LUT4 gate {g_idx} mask16 out of [0, 0xFFFF]: {mask16}")

        t0_w, t1_w, t2_w, t3_w = wire_tt[i0], wire_tt[i1], wire_tt[i2], wire_tt[i3]
        nt0, nt1, nt2, nt3 = full_mask ^ t0_w, full_mask ^ t1_w, full_mask ^ t2_w, full_mask ^ t3_w

        out_val = 0
        for idx16 in range(16):
            if (mask16 >> idx16) & 1:
                m = (t0_w if (idx16 & 1) else nt0)
                m &= (t1_w if (idx16 & 2) else nt1)
                m &= (t2_w if (idx16 & 4) else nt2)
                m &= (t3_w if (idx16 & 8) else nt3)
                out_val |= m

        wire_tt.append(out_val)
        d = 1 + max(wire_depth[i0], wire_depth[i1], wire_depth[i2], wire_depth[i3])
        wire_depth.append(d)

    max_depth = 0
    for out_i, w_idx in enumerate(out_wires):
        if not (isinstance(w_idx, int) and 0 <= w_idx < len(wire_tt)):
            raise ValueError(f"Invalid output wire {w_idx} for output {out_i}")
        if wire_tt[w_idx] != golden_tt[out_i]:
            diff_bit = (wire_tt[w_idx] ^ golden_tt[out_i])
            first_bad = (diff_bit & -diff_bit).bit_length() - 1
            raise ValueError(
                f"Formal 2^16 equivalence FAILED on output {out_i} at input vector 0x{first_bad:04x}"
            )
        max_depth = max(max_depth, wire_depth[w_idx])

    lut_count = len(luts)
    area_delay_score = float(lut_count * (10 + max_depth))
    return {
        "primary_metric_name": "lut4_area_delay_product",
        "score": round(area_delay_score, 4),
        "lower_is_better": True,
        "details": {
            "lut4_count": lut_count,
            "critical_path_lut_depth": max_depth,
            "exhaustive_65536_vectors_verified": True,
            "eval_wall_ms": round(elapsed_s * 1e3, 2),
        },
    }


def prepare(meta: Dict[str, Any], seed_base: int) -> Dict[str, Any]:
    num_vars, output_anf = _generate_cap003_anf_target(seed_base)
    return {"num_vars": num_vars, "output_anf": [[list(m) for m in terms] for terms in output_anf]}


def _int_or_none(value):
    return value if type(value) is int else None


def run(module: Any, instance: Dict[str, Any]) -> Dict[str, Any]:
    """Call the submission and return its netlist as plain data. Runs inside the worker."""
    if not hasattr(module, "synthesize_lut4_netlist"):
        raise ValueError("submission.py must define synthesize_lut4_netlist(num_vars, output_anf)")
    # The instance may have crossed JSON, which turns tuples into lists; restore the exact
    # shapes `_generate_cap003_anf_target` produces so the submission sees what it always
    # has: a list per output, each holding monomial tuples.
    anf = [[tuple(mon) for mon in terms] for terms in instance["output_anf"]]
    t0 = time.perf_counter()
    luts, out_wires = module.synthesize_lut4_netlist(instance["num_vars"], [list(terms) for terms in anf])
    elapsed_s = time.perf_counter() - t0
    if elapsed_s > 5.0:
        raise TimeoutError(f"synthesize_lut4_netlist() exceeded 5.0s limit ({elapsed_s:.2f}s)")
    if type(luts) is not list or type(out_wires) is not list or len(out_wires) != len(anf):
        raise ValueError("Must return (luts: list, out_wires: list matching number of ANF outputs)")
    if len(luts) > CAP003_MAX_LUTS:
        raise ValueError(f"Too many LUT4 gates: {len(luts)} > {CAP003_MAX_LUTS}")
    plain_luts = []
    for gate in luts:
        if type(gate) is tuple and len(gate) == 5:
            plain_luts.append([_int_or_none(x) for x in gate])
        else:
            plain_luts.append(None)  # score() reports "LUT4 gate i must be ..."
    return {"luts": plain_luts, "out_wires": [_int_or_none(w) for w in out_wires], "elapsed_s": elapsed_s}


def score(instance: Dict[str, Any], output: Dict[str, Any]) -> Dict[str, Any]:
    """Verify and price the netlist. Runs in the trusted parent; no submission code is imported here."""
    anf = [[tuple(mon) for mon in terms] for terms in instance["output_anf"]]
    luts = [tuple(g) if isinstance(g, list) else g for g in output["luts"]]
    return _score_cap003_netlist(instance["num_vars"], anf, luts, list(output["out_wires"]), float(output["elapsed_s"]))
