"""Recompute the EXP-067 decision, check bank diagnostics and verify the receipt."""

import argparse
import hashlib
import json
from pathlib import Path
import re

from grid import PROTOCOL, cases
from observe import FIELDS
from summarize import read, summarize

HERE = Path(__file__).resolve().parent
BUNDLE = ("runs.csv", "comparison.json", "banks-primary.csv", "banks-remaining.csv")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_banks(rows, expected):
    require(len(rows) == len(expected) and {r["name"] for r in rows} == expected.keys(),
            "Missing or unexpected bank diagnostic")
    for row in rows:
        require(re.fullmatch("[0-9a-f]{64}", row["log"]), "Missing observer log hash")
        counters = {k: int(v) for k, v in row.items() if k not in ("name", "log")}
        require(all(v >= 0 for v in counters.values()), "Negative bank count")
        cycles = counters["cycles"]
        require(cycles == expected[row["name"]], "Diagnostic timing mismatch")
        valid, granted, denied, lost, wide, closed, mixed = (
            counters[key + "_port_cycles"] for key in FIELDS)
        require(denied == lost + wide + closed and valid == granted + denied
                and mixed <= wide + closed and valid <= 25*cycles, "Invalid denial partition")
        require(counters["same_bank_loss_cycles"] <= min(lost, cycles)
                and counters["dma_active_cycles"] <= cycles
                and counters["soc_denied_port_cycles"] <= counters["soc_valid_port_cycles"] <= cycles,
                "Invalid edge count")


def verify_tables(directory):
    rows = read(directory / "runs.csv")
    comparison = summarize(rows)
    require(comparison == json.loads((directory / "comparison.json").read_text()),
            "Comparison does not match the runs")
    by_name = {r["name"]: int(r["cycles"]) for r in rows}
    for scope in ("primary", "remaining"):
        expected = {}
        for case in cases("matrix"):
            primary = all(getattr(case, k) == v for k, v in PROTOCOL["primary"].items())
            if case.replay == 1 and primary == (scope == "primary"):
                expected[case.name] = by_name[case.name]
        validate_banks(read(directory / f"banks-{scope}.csv"), expected)
    return comparison


def verify_receipt(directory, comparison):
    receipt = json.loads((directory / "receipt.json").read_text())
    for key in ("experiment_id", "hypothesis_id", "track", "evidence_tier"):
        require(receipt[key] == PROTOCOL[key], f"Wrong {key}")
    require(receipt["matched_baseline"]["parameters"]["primary"] == PROTOCOL["primary"]
            and receipt["environment"]["toolchain"]["snitch"] == PROTOCOL["source"]
            and receipt["environment"]["toolchain"]["default_config_sha256"] == PROTOCOL["config_sha256"],
            "Mismatched primary or Snitch configuration")
    verdict = receipt["falsification_evaluation"]
    require(verdict["criterion"] == PROTOCOL["falsification_criterion"]
            and verdict["outcome"] == comparison["outcome"], "Decision drift")
    metrics = receipt["metrics"]
    saved_pct = round(100 * comparison["cycles_saved"] / comparison["fma_cycles"][0], 6)
    require(metrics["baseline"]["cycles"] == comparison["fma_cycles"]
            and metrics["candidate"]["cycles"] == comparison["opt_cycles"]
            and metrics["comparison"]["cycle_reduction_percent"] == saved_pct
            and metrics["comparison"]["observations"] == comparison["observations"]
            and metrics["comparison"]["cycles_saved"] == comparison["cycles_saved"],
            "Receipt counters differ")
    require(receipt["negative_controls"] and all(
        nc["expected_failure_detected"] is True and nc["name"] and nc["detail"]
        for nc in receipt["negative_controls"]), "Insufficient controls")
    # Never resolve arbitrary paths from a receipt. Bind this bundle to
    # the fixed study layout, even when checking a copy of the data.
    files = {f"research/snitch-axpy/evidence/{name}": directory / name for name in BUNDLE}
    files.update({f"research/snitch-axpy/{name}": HERE / name
                  for name in ("protocol.json", "PROTOCOL.md")})
    artifacts = receipt["artifacts"]
    require(len(artifacts) == len(files) and {a["path"] for a in artifacts} == files.keys(),
            "Unexpected receipt inventory")
    for item in artifacts:
        raw = files[item["path"]].read_bytes()
        require(item["bytes"] == len(raw) and item["sha256"] == hashlib.sha256(raw).hexdigest(),
                f"Receipt mismatch for {item['path']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=HERE / "evidence")
    args = parser.parse_args()
    result = verify_tables(args.directory)
    verify_receipt(args.directory, result)
    print(json.dumps(result, indent=2))
