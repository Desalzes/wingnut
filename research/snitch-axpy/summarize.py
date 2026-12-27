"""Recheck the compact measurement table without the simulator or FPGA tools."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import re

from grid import PHASES, PROTOCOL, Case, cases, reference

IDENTITIES = ("name", "model", "elf", "traces", "wide", "output")
PORT_FIELDS = ("vector_bytes", "other_bytes", "text_reads", "job_other_bytes", "job_text_reads",
               "wide_wait", "vector_wait")
COUNTS = ("start_ps", "stop_ps", "cycles", "min_compute", "max_compute", "dma_in",
          "dma_out", "fpu_fmas", "frep", "dma_requests", "dma_payload", "dma_request_wait",
          "dma_read_wait", "dma_write_wait")
EXPECTED_OUTPUT = hashlib.sha256(reference()["z"]).hexdigest()


def normalized(case, row):
    if set(row) != set(IDENTITIES + COUNTS + PORT_FIELDS):
        raise ValueError("Unexpected fields")
    values = dict(row)
    stock = case.phase == "stock"
    for key in IDENTITIES[1:]:
        if key == "wide" and stock:
            if values[key] != "":
                raise ValueError("The stock run has no wide-port log")
        elif not re.fullmatch("[0-9a-f]{64}", values[key]):
            raise ValueError(f"Missing or corrupt digest {key}")
    for key in COUNTS + PORT_FIELDS:
        if stock and key in PORT_FIELDS:
            if values[key] != "":
                raise ValueError("Unexpected stock counters")
        else:
            if not re.fullmatch("0|[1-9][0-9]*", str(values[key])):
                raise ValueError(f"Invalid counter {key}")
            values[key] = int(values[key])
    n = PROTOCOL["n"]
    if (values["output"] != EXPECTED_OUTPUT or values["fpu_fmas"] != n
            or values["frep"] != (8 * (n // case.tile) if case.kernel == "opt" else 0)
            or values["dma_requests"] != 1 + 3 * (n // case.tile)
            or values["dma_payload"] != 40 + 24*n):
        raise ValueError("Workload mismatch")
    if (values["stop_ps"] - values["start_ps"] != 1000 * values["cycles"]
            or values["start_ps"] % 1000 or values["stop_ps"] % 1000
            or not 0 < values["min_compute"] <= values["max_compute"] <= values["cycles"]
            or not 0 < values["dma_in"] + values["dma_out"] <= values["cycles"]):
        raise ValueError("Invalid timing")
    # Even with no startup or interference there must be an argument read,
    # 960 distinct vector grants, and a response before the stop marker.
    if values["cycles"] < (24*n // 64) * case.gap + case.latency + 1:
        raise ValueError("Job shorter than its required transfers")
    if not stock and (values["vector_bytes"] != 24*n or values["vector_wait"] > values["wide_wait"]
                      or values["vector_wait"] > (24*n // 64) * (case.gap - 1)
                      or values["cycles"] <= (24*n // 64 + (values["job_other_bytes"] - 1)//64) * case.gap
                      or not 64 + values["job_text_reads"] <= values["job_other_bytes"] <= values["other_bytes"]
                      or not values["job_text_reads"] <= values["text_reads"] <= values["other_bytes"] - 64):
        raise ValueError("Invalid port accounting")
    return values


def decision(baseline, streamed):
    if len(streamed) != PROTOCOL["replays"] or len(baseline) != len(streamed):
        raise ValueError("Incomplete comparison")
    if any(type(c) is not int or c <= 0 for c in baseline + streamed):
        raise ValueError("Invalid timing")
    if len(set(baseline)) != 1 or len(set(streamed)) != 1:
        raise ValueError("Inconsistent timing")
    return "SUPPORTED_IN_TIER" if all(100*s <= 90*b for b, s in zip(baseline, streamed)) else "FALSIFIED"


def summarize(rows):
    expected = {c.name: c for phase in PHASES for c in cases(phase)}
    if len(rows) != len(expected) or {r["name"] for r in rows} != expected.keys():
        raise ValueError("Missing, duplicate or unregistered observation")
    records, models, apps = {}, {}, {}
    for row in rows:
        case = expected[row["name"]]
        data = normalized(case, row)
        if (models.setdefault(case.phase, data["model"]) != data["model"]
                or apps.setdefault(case.variant, data["elf"]) != data["elf"]):
            raise ValueError("Mismatched binary")
        records[case] = {k: v for k, v in data.items() if k != "name"}
    if len(set(models.values())) != len(models) or len(set(apps.values())) != len(apps):
        raise ValueError("Distinct builds must have distinct binary identities")
    for case, data in records.items():
        if case.replay == 2:
            if data != records[Case(**dict(vars(case), replay=1))]:
                raise ValueError(f"Replays differ for {case.name}")
        if case.phase == "control":
            stock = records[Case(**dict(vars(case), phase="stock"))]
            if any(data[k] != stock[k] for k in COUNTS + ("elf", "traces", "output")):
                raise ValueError(f"Instrumented control diverges from stock for {case.name}")

    def cycles(kernel):
        return [records[Case("matrix", kernel=kernel, replay=i, **PROTOCOL["primary"])]["cycles"]
                for i in range(1, PROTOCOL["replays"] + 1)]

    base, candidate = cycles("fma"), cycles("opt")
    return {"observations": len(rows), "primary": PROTOCOL["primary"],
            "fma_cycles": base, "opt_cycles": candidate, "cycles_saved": base[0] - candidate[0],
            "outcome": decision(base, candidate)}


def read(path):
    with path.open(newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("Invalid header")
        return list(reader)


def compare_replay(rows, reference_rows):
    """Compare all observations by name across two independently checked builds."""
    report = summarize(rows)
    summarize(reference_rows)
    expected = {row["name"]: row for row in reference_rows}
    for row in rows:
        name = row["name"]
        for key in COUNTS + PORT_FIELDS + ("output",):
            if row[key] != expected[name][key]:
                raise ValueError(f"Replay differs for {name} in {key}")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("table", type=Path)
    parser.add_argument("--compare", type=Path, help="Check every counter and output against a second table")
    args = parser.parse_args()
    data = read(args.table)
    result = compare_replay(data, read(args.compare)) if args.compare else summarize(data)
    print(json.dumps(result, indent=2))
