"""CAP-001 referee: 16-limb (256-bit) -> signed 18x18 DSP bilinear circuit.

Trusted maintainer code, not a submission. The referee contract is described in
wingnut_bench/runner.py: `run` executes inside the sandboxed worker and returns
plain data; `score` runs in the trusted parent and does all of the verification.
"""

from __future__ import annotations

import random
import time
from collections import OrderedDict
from typing import Any, Dict, List, Set, Tuple

INTERACTIVE = False
CAP001_MAX_NODES = 4000

# Cost weights. A wide product add (ADD_P/SUB_P, ~40-bit) is priced at 2.1x a narrow limb add
# (ADD_A/SUB_A/ADD_B/SUB_B, ~18-bit). The 2.1 is 21 CCU2C / 10 CCU2C from
# docs/cost-model-validation.md and was NOT re-measured; it needs the pinned synthesis toolchain.
CAP001_DSP_WEIGHT = 120.0
CAP001_NARROW_ADD_WEIGHT = 1.0
CAP001_WIDE_ADD_WEIGHT = 2.1


def _score_cap001_circuit(nodes: Any, outputs: Any, elapsed_s: float) -> Dict[str, Any]:
    """Verify and score a CAP-001 bilinear DAG given as plain data (no submission code runs here)."""
    if elapsed_s > 5.0:
        raise TimeoutError(f"build_mul16_circuit() took {elapsed_s:.2f}s > 5.0s limit")

    if not isinstance(nodes, list) or not isinstance(outputs, list) or len(outputs) != 31:
        raise ValueError("Must return (nodes: list, outputs: list of 31 wire indices for c_0..c_30)")
    if len(nodes) > CAP001_MAX_NODES:
        raise ValueError(f"Circuit too large: {len(nodes)} nodes > {CAP001_MAX_NODES} max")

    # Wire representation:
    # - A-linear wire: ("A", tuple of 16 integer coefficients alpha_0..alpha_15)
    # - B-linear wire: ("B", tuple of 16 integer coefficients beta_0..beta_15)
    # - P-bilinear wire: ("P", tuple of 256 integer coefficients M[i*16 + j] for a_i * b_j)
    wires: List[Tuple[str, Tuple[int, ...]]] = []
    for i in range(16):
        vec = [0] * 16
        vec[i] = 1
        wires.append(("A", tuple(vec)))
    for j in range(16):
        vec = [0] * 16
        vec[j] = 1
        wires.append(("B", tuple(vec)))

    dsp18_muls = 0
    add_sub_ops = 0
    narrow_add_ops = 0
    wide_add_ops = 0
    max_dsp_input_mag = 0

    for idx, node in enumerate(nodes):
        if not isinstance(node, tuple) or len(node) != 3:
            raise ValueError(f"Node {idx} malformed: {node}")
        op, u, v = node
        cur_len = len(wires)
        if not (isinstance(u, int) and isinstance(v, int) and 0 <= u < cur_len and 0 <= v < cur_len):
            raise ValueError(f"Node {idx} ({op}) references invalid wire index ({u}, {v}) >= {cur_len}")

        ku, vu = wires[u]
        kv, vv = wires[v]

        if op in ("ADD_A", "SUB_A"):
            if ku != "A" or kv != "A":
                raise ValueError(f"Node {idx} ({op}) requires two A-linear wires")
            sgn = 1 if op == "ADD_A" else -1
            wires.append(("A", tuple(vu[k] + sgn * vv[k] for k in range(16))))
            add_sub_ops += 1
            narrow_add_ops += 1
        elif op in ("ADD_B", "SUB_B"):
            if ku != "B" or kv != "B":
                raise ValueError(f"Node {idx} ({op}) requires two B-linear wires")
            sgn = 1 if op == "ADD_B" else -1
            wires.append(("B", tuple(vu[k] + sgn * vv[k] for k in range(16))))
            add_sub_ops += 1
            narrow_add_ops += 1
        elif op == "MUL18":
            if ku != "A" or kv != "B":
                raise ValueError(f"Node {idx} (MUL18) requires (A-wire, B-wire), got ({ku}, {kv})")
            # Exact worst-case signed range over a_i, b_j in [0, 65535] for ECP5 MULT18X18D [-131072, 131071]
            a_max = sum(c * 65535 for c in vu if c > 0)
            a_min = sum(c * 65535 for c in vu if c < 0)
            b_max = sum(c * 65535 for c in vv if c > 0)
            b_min = sum(c * 65535 for c in vv if c < 0)
            if a_max > 131071 or a_min < -131072 or b_max > 131071 or b_min < -131072:
                raise ValueError(
                    f"Node {idx} (MUL18) overflows signed 18-bit MULT18X18D [-131072, 131071]: "
                    f"A_range=[{a_min}, {a_max}], B_range=[{b_min}, {b_max}]"
                )
            max_dsp_input_mag = max(max_dsp_input_mag, abs(a_max), abs(a_min), abs(b_max), abs(b_min))
            mat = [0] * 256
            for i in range(16):
                ai = vu[i]
                if ai:
                    base = i * 16
                    for j in range(16):
                        if vv[j]:
                            mat[base + j] = ai * vv[j]
            wires.append(("P", tuple(mat)))
            dsp18_muls += 1
        elif op in ("ADD_P", "SUB_P"):
            if ku != "P" or kv != "P":
                raise ValueError(f"Node {idx} ({op}) requires two P-bilinear wires")
            sgn = 1 if op == "ADD_P" else -1
            wires.append(("P", tuple(vu[k] + sgn * vv[k] for k in range(256))))
            add_sub_ops += 1
            wide_add_ops += 1
        else:
            raise ValueError(f"Unsupported op '{op}' at node {idx}")

    # Formal algebraic check: output k in 0..30 MUST equal sum_{i+j == k} 1 * a_i * b_j and 0 elsewhere!
    for deg_k, out_idx in enumerate(outputs):
        if not (isinstance(out_idx, int) and 0 <= out_idx < len(wires)):
            raise ValueError(f"Invalid output wire index {out_idx} for degree {deg_k}")
        kind, mat = wires[out_idx]
        if kind != "P":
            raise ValueError(f"Output c_{deg_k} is not a P-bilinear wire")
        for i in range(16):
            for j in range(16):
                expected = 1 if (i + j == deg_k) else 0
                actual = mat[i * 16 + j]
                if actual != expected:
                    raise ValueError(
                        f"Algebraic mismatch on c_{deg_k} for term a_{i}*b_{j}: "
                        f"expected {expected}, got {actual}"
                    )

    composite_cost = (
        CAP001_DSP_WEIGHT * dsp18_muls
        + CAP001_NARROW_ADD_WEIGHT * narrow_add_ops
        + CAP001_WIDE_ADD_WEIGHT * wide_add_ops
    )
    return {
        "primary_metric_name": "composite_dsp_lut_cost",
        "score": round(composite_cost, 4),
        "lower_is_better": True,
        "details": {
            "dsp18_muls": dsp18_muls,
            "add_sub_ops": add_sub_ops,
            "narrow_add_ops": narrow_add_ops,
            "wide_add_ops": wide_add_ops,
            "max_dsp_input_magnitude": max_dsp_input_mag,
            "formal_512bit_identity_proved": True,
            "eval_wall_ms": round(elapsed_s * 1e3, 2),
        },
    }


def prepare(meta: Dict[str, Any], seed_base: int) -> Dict[str, Any]:
    """CAP-001 has one fixed instance: nothing to generate."""
    return {}


def _int_or_none(value):
    return value if type(value) is int else None


def run(module: Any, instance: Dict[str, Any]) -> Dict[str, Any]:
    """Call the submission and return its circuit as plain data. Runs inside the worker."""
    if not hasattr(module, "build_mul16_circuit"):
        raise ValueError("submission.py must define build_mul16_circuit()")
    t0 = time.perf_counter()
    nodes, outputs = module.build_mul16_circuit()
    elapsed_s = time.perf_counter() - t0
    if elapsed_s > 5.0:
        raise TimeoutError(f"build_mul16_circuit() took {elapsed_s:.2f}s > 5.0s limit")
    if type(nodes) is not list or type(outputs) is not list or len(outputs) != 31:
        raise ValueError("Must return (nodes: list, outputs: list of 31 wire indices for c_0..c_30)")
    if len(nodes) > CAP001_MAX_NODES:
        raise ValueError(f"Circuit too large: {len(nodes)} nodes > {CAP001_MAX_NODES} max")
    plain_nodes = []
    for node in nodes:
        if type(node) is tuple and len(node) == 3:
            op, u, v = node
            plain_nodes.append([op if type(op) is str else None, _int_or_none(u), _int_or_none(v)])
        else:
            plain_nodes.append(None)  # score() reports "Node i malformed"
    return {"nodes": plain_nodes, "outputs": [_int_or_none(o) for o in outputs], "elapsed_s": elapsed_s}


def score(instance: Dict[str, Any], output: Dict[str, Any]) -> Dict[str, Any]:
    """Verify and price the circuit. Runs in the trusted parent; no submission code is imported here."""
    nodes = [tuple(n) if isinstance(n, list) else n for n in output["nodes"]]
    return _score_cap001_circuit(nodes, list(output["outputs"]), float(output["elapsed_s"]))
