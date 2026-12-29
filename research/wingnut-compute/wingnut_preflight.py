#!/usr/bin/env python3
"""Offline Wingnut Compute planning controls (Python 3.11+). No installation.

    python3 -I -B wingnut_preflight.py
    python3 -I -B wingnut_preflight.py --vectors > cases.tsv
    python3 -I -B wingnut_preflight.py --wingnut /path/to/trusted/wingnut
    python3 -I -B wingnut_preflight.py --wingnut /path/to/trusted/wingnut --evaluate

Default: CPU-only, deterministic synthetic input. Prints JSON. No network,
hardware changes, GPU work or permanent files. The --wingnut option
uses the pinned scorer on a new example circuit. The --evaluate flag also runs
one official public CAP-003 evaluation with the project's isolation intact.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import time

REVISION = "a6449c415eba5d7aa342c93688a9da52b8225fda"
PINNED = {
    "capsules/CAP-003/capsule.json": "62263c132540abf4bad02fe28e5e4830b39f2f4417d590bf1b5de3810b602773",
    "capsules/CAP-003/submission.py": "7209f2152836c44a1123c4ffde0ee94050a4a4429ad3d97cd117dce1247342ae",
    "wingnut_bench/__init__.py": "e9126296d2caf33b7cdeddf4e20e1a147ddbadd454f483b0bd9d6afa03baf0d0",
    "wingnut_bench/_seccomp.py": "56e75ee8018f74e8c3909cf5fb405e10261fad5c9895c5b90d8e9ef5d6fe902d",
    "wingnut_bench/_worker.py": "4a097797bfebfca15766f6ef8fd0dfe86a62e24f429e1f5c58fadd3875a82904",
    "wingnut_bench/errors.py": "1138af908f30a62b45a924ed20f256cf5abb70726ef5a4e3cd69869930bfacf9",
    "wingnut_bench/runner.py": "01b12b3949ac6698d8db667a8e0db9a42ee073252476b820d989e9db96df4d8d",
    "wingnut_bench/sandbox_guard.py": "d7a5e80b30b4ae6326ae8f4f2e41eb739da80113da33767e86ed6283e27f76ef"
}

# Event order: wait, enter, exit, reset. States: ready, active, locked.
# A reset ends an open interval and unlocks the machine.
IDENTITY = ((0, 0), (1, 0), (2, 0))
TRANSITION = (
    IDENTITY,
    ((1, 0), (1, 0), (2, 0)),
    ((0, 0), (2, 1), (2, 0)),
    ((0, 0), (0, 1), (0, 0)),
)


def serial(events, initial):
    """Independent branch-based reference, with no table lookups."""
    active, locked = initial == 1, initial == 2
    completed = 0
    for event in events:
        if event == 3:
            completed += int(active)
            active = locked = False
        elif event == 1 and not locked:
            active = True
        elif event == 2 and active:
            active, locked = False, True
            completed += 1
    return (2 if locked else int(active), completed)


def combine(earlier, later):
    """Preserve order. A record contains (exit state, completed count)."""
    result = []
    for state, count in earlier:
        final, extra = later[state]
        result.append((final, count + extra))
    return tuple(result)


def chunked(events, width):
    """CPU emulation of independent chunk summaries and an ordered tree."""
    if width <= 0:
        raise ValueError("Width must be positive")
    nodes = []
    for offset in range(0, len(events), width):
        summary = IDENTITY
        for event in events[offset:offset + width]:
            summary = combine(summary, TRANSITION[event])
        nodes.append(summary)
    while len(nodes) > 1:
        paired = [combine(nodes[i], nodes[i+1]) for i in range(0, len(nodes)-1, 2)]
        if len(nodes) % 2:
            paired.append(nodes[-1])
        nodes = paired
    return nodes[0] if nodes else IDENTITY


def synthetic_sequences():
    # Reproduce the original experiment's unsigned 32-bit generator.
    seed = 12072
    def draw():
        nonlocal seed
        seed = (1664525 * seed + 1013904223) & 0xffffffff
        return seed / 4294967296
    for _ in range(1_000):
        stream = []
        for _ in range(1_380):
            u = draw()
            stream.append(0 if u < .90 else 1 if u < .94 else 2 if u < .98 else 3)
        yield stream, 1 + int(draw() * 127)


def test_cases():
    for stream in itertools.product(range(4), repeat=8):
        yield "exhaustive", stream, 3
    for stream, width in synthetic_sequences():
        yield "long", stream, width
    for stream in [(), (1,), (1, 2), (2, 1), (3, 3), (1, 3, 2), (1, 2, 1, 3, 1, 2)]:
        for width in (1, 2, 3, 1024):
            yield "edge", stream, width


def export_vectors():
    """Print tab-separated inputs and CPU oracle outputs, one stream per row."""
    print("case_id", "group", "width", "events", "state0", "count0",
          "state1", "count1", "state2", "count2", sep="\t")
    for i, (category, events, width) in enumerate(test_cases()):
        expected = [value for s in range(3) for value in serial(events, s)]
        print(i, category, width, "".join(map(str, events)) or "-", *expected, sep="\t")


def check_events():
    def check(events, width):
        found = chunked(events, width)
        for initial in range(3):
            expected = serial(events, initial)
            if expected != found[initial]:
                raise RuntimeError(f"Mismatch for initial={initial}, width={width}, "
                                   f"prefix={events[:24]}: {expected} != {found[initial]}")
    counts = {"exhaustive": 0, "long": 0, "edge": 0}
    for category, events, width in test_cases():
        check(events, width)
        counts[category] += 3
    if counts != {"exhaustive": 196608, "long": 3000, "edge": 84}:
        raise RuntimeError("Unexpected number of comparisons")
    short, long = counts["exhaustive"], counts["long"]
    # An incorrect merge order must fail on this known non-commuting pair.
    bad = combine(TRANSITION[2], TRANSITION[1])[0]
    if bad == serial((1, 2), 0):
        raise RuntimeError("Failed to detect a reversed merge")
    return {"exhaustive_comparisons": short, "long_comparisons": long,
            "main_comparisons": short + long, "extra_edge_comparisons": counts["edge"],
            "mismatches": 0, "reversed_order_detected": True,
            "outputs": ["final_state", "completed_count"], "seed": 12072}


def simple_circuit(rows):
    """Construct a transparent reference circuit. No optimized submission code."""
    gates, outputs = [], []
    def gate(pins, mask):
        gates.append(tuple(pins) + (16,)*(4-len(pins)) + (mask,))
        return len(gates) + 16
    for terms in rows:
        wires = []
        for term in terms:
            if not 1 <= len(term) <= 4:
                raise ValueError("Expected monomials of degree 1 through 4")
            # Pads are tied to zero. Each AND sets just the all-active cell.
            wires.append(term[0] if len(term) == 1 else gate(term, 1 << ((1 << len(term))-1)))
        while len(wires) > 1:
            group = wires[:4]
            wires = wires[4:] + [gate(group, 0x6996)]  # odd parity of four bits
        outputs.append(wires[0])
    return gates, outputs


def check_circuit(root, evaluate):
    # Only point this option at a trusted checkout, as Python will import it.
    if os.getenv("WINGNUT_UNSAFE_NO_SANDBOX") == "1":
        raise RuntimeError("Wingnut isolation must stay enabled")
    root = root.resolve(strict=True)
    for path, expected in PINNED.items():
        if not evaluate and path.startswith("capsules/"):
            continue
        data = (root / path).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError(f"Source differs from {REVISION} in {path}. Use a matching copy.")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    from wingnut_bench import runner
    n, target = runner._generate_cap003_anf_target()
    start = time.perf_counter()
    gates, outputs = simple_circuit(target)
    build_s = time.perf_counter() - start
    def score(items):
        return runner._score_cap003_netlist(n, target, items, outputs, build_s)
    result = score(gates)
    if result["details"]["exhaustive_65536_vectors_verified"] is not True:
        raise RuntimeError("Verification missing")
    corrupted = list(gates)
    pos = outputs[0] - 17
    corrupted[pos] = gates[pos][:4] + (gates[pos][4] ^ 1,)
    try:
        score(corrupted)
    except ValueError as exc:
        if "output 0 at input vector 0x0000" not in str(exc):
            raise
        detected = str(exc)
    else:
        raise RuntimeError("One-bit fault was accepted")
    samples = []
    for _ in range(21):
        t = time.perf_counter_ns()
        row = score(gates)
        elapsed = time.perf_counter_ns() - t
        if row["score"] != result["score"]:
            raise RuntimeError("Inconsistent example score")
        samples.append(round(elapsed / 1e6, 4))
    report = {"source_revision": REVISION, "target": "CAP-003 public, independent circuit",
              "gates": len(gates), "outputs": len(outputs), "input_assignments": 1 << n,
              "fault_detected": detected, "scorer_ms": samples,
              "median_scorer_ms": statistics.median(samples)}
    if evaluate:
        t = time.perf_counter()
        try:
            ev = runner.evaluate_capsule("CAP-003", repo_root=root)
        except runner.CapsuleEvaluationError as exc:
            report["official_evaluation"] = {"ok": False, "error": str(exc)}
        else:
            if not ev["containment"]["enforced"]:
                raise RuntimeError("Official evaluation has no containment")
            report["official_evaluation"] = {"ok": True, "score": ev["candidate_score"],
                                              "status": ev["status"], "containment": True,
                                              "details": ev["evaluation"]["details"]}
        report["official_evaluation"]["wall_s"] = round(time.perf_counter()-t, 4)
    return report


def main():
    arg = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    arg.add_argument("--wingnut", type=Path, help="Trusted Wingnut source at the pinned revision")
    arg.add_argument("--evaluate", action="store_true", help="Include the isolated public evaluation")
    arg.add_argument("--vectors", action="store_true", help="Print CPU reference cases as TSV instead of running checks")
    args = arg.parse_args()
    if args.vectors:
        if args.wingnut is not None or args.evaluate:
            arg.error("--vectors runs separately from the Wingnut scorer")
        export_vectors()
        return 0
    if args.evaluate and args.wingnut is None:
        arg.error("--evaluate requires --wingnut")
    result = {"python": platform.python_version(), "architecture": platform.machine(),
              "device": "CPU only", "event_control": check_events()}
    if args.wingnut is not None:
        result["circuit_control"] = check_circuit(args.wingnut, args.evaluate)
    print(json.dumps(result, indent=2))
    if args.evaluate and not result["circuit_control"]["official_evaluation"]["ok"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
