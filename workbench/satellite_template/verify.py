#!/usr/bin/env python3
"""Stdlib-only Wingnut Workbench Satellite Oracle Template.

Evaluates a candidate Boolean gate-graph (`candidate.json`) against an
exhaustive 16-row golden truth table:
  y0 = (a ^ b) & (c | d)
  y1 = (a ^ b) | (c & d)

Naive unshared baseline = 6 gates (baseline_gates = 6.0, champion_score = 6.0).
Score = 6.0 * (baseline_gates / candidate_gates), higher is better.
Emits a schema-compliant `result_envelope.json` in the candidate directory.
"""

import argparse
import json
import sys
import time
from pathlib import Path

BASELINE_GATES = 6.0
CHAMPION_SCORE = 6.0
VALID_TIERS = {"architect", "builder", "sweeper", "specialist"}
OPS = {
    "AND": lambda xs: xs[0] & xs[1],
    "OR": lambda xs: xs[0] | xs[1],
    "XOR": lambda xs: xs[0] ^ xs[1],
    "NAND": lambda xs: 1 ^ (xs[0] & xs[1]),
    "NOR": lambda xs: 1 ^ (xs[0] | xs[1]),
    "NOT": lambda xs: 1 ^ xs[0],
}


def golden_spec(a: int, b: int, c: int, d: int) -> tuple[int, int]:
    y0 = (a ^ b) & (c | d)
    y1 = (a ^ b) | (c & d)
    return (y0, y1)


def eval_netlist(net: dict, env: dict[str, int]) -> tuple[int, int]:
    vals = dict(env)
    for gate in net["gates"]:
        op = gate["op"].upper()
        if op not in OPS:
            raise ValueError(f"Unsupported gate op: {op}")
        in_vals = [vals[w] for w in gate["in"]]
        vals[gate["id"]] = OPS[op](in_vals)
    outs = net["outputs"]
    return (vals[outs["y0"]], vals[outs["y1"]])


def main() -> int:
    parser = argparse.ArgumentParser(description="Wingnut Workbench Satellite Oracle")
    parser.add_argument("--candidate", required=True, help="Path to candidate directory containing candidate.json")
    parser.add_argument("--packet-id", default="SAT-001", help="Work packet ID (e.g., SAT-001, WP-003)")
    parser.add_argument("--tier", default="sweeper", choices=sorted(VALID_TIERS), help="Model capability tier")
    args = parser.parse_args()

    t0 = time.perf_counter()
    cand_dir = Path(args.candidate)
    cand_file = cand_dir / "candidate.json"
    run_id = cand_dir.name or "unnamed-run"

    if not cand_file.is_file():
        envelope = {
            "packet_id": args.packet_id,
            "run_id": run_id,
            "model_tier": args.tier,
            "correctness_pass": False,
            "metric_score": 0.0,
            "baseline_ratio": 0.0,
            "diff_vs_champion": -CHAMPION_SCORE,
            "wiring_proxy": {"metric": "total_wire_edges", "value": 0, "unit": "edges"},
            "compute_proxy": {"metric": "gate_count", "value": 0, "unit": "gates"},
            "wall_clock_sec": round(time.perf_counter() - t0, 6),
            "notes": f"Missing candidate file: {cand_file}",
        }
        print(json.dumps(envelope, indent=2))
        return 1

    net = json.loads(cand_file.read_text(encoding="utf-8"))
    gates = net.get("gates", [])
    gate_count = len(gates)
    wire_edges = sum(len(g.get("in", [])) for g in gates)

    mismatches = 0
    first_err = None
    for idx in range(16):
        a, b, c, d = (idx >> 3) & 1, (idx >> 2) & 1, (idx >> 1) & 1, idx & 1
        expected = golden_spec(a, b, c, d)
        try:
            got = eval_netlist(net, {"a": a, "b": b, "c": c, "d": d})
        except Exception as exc:
            mismatches = 16
            first_err = f"Evaluation error: {exc}"
            break
        if got != expected:
            mismatches += 1
            if first_err is None:
                first_err = f"Mismatch on (a={a},b={b},c={c},d={d}): got {got}, expected {expected}"

    correctness_pass = (mismatches == 0 and gate_count > 0)
    if correctness_pass:
        baseline_ratio = round(BASELINE_GATES / gate_count, 4)
        metric_score = round(CHAMPION_SCORE * baseline_ratio, 4)
        notes = f"Passed 16/16 truth-table rows ({gate_count} gates, {wire_edges} wire edges vs 6-gate baseline)."
    else:
        baseline_ratio = 0.0
        metric_score = 0.0
        notes = f"Failed {mismatches}/16 truth-table rows. {first_err or 'Invalid empty netlist.'}"

    envelope = {
        "packet_id": args.packet_id,
        "run_id": run_id,
        "model_tier": args.tier,
        "correctness_pass": correctness_pass,
        "metric_score": metric_score,
        "baseline_ratio": baseline_ratio,
        "diff_vs_champion": round(metric_score - CHAMPION_SCORE, 4),
        "wiring_proxy": {"metric": "total_wire_edges", "value": wire_edges, "unit": "edges"},
        "compute_proxy": {"metric": "gate_count", "value": gate_count, "unit": "gates"},
        "wall_clock_sec": round(time.perf_counter() - t0, 6),
        "notes": notes,
    }

    (cand_dir / "result_envelope.json").write_text(json.dumps(envelope, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(envelope, indent=2))
    return 0 if correctness_pass else 1


if __name__ == "__main__":
    sys.exit(main())
