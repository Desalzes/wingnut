"""Verify the published EXP-068 receipt and comparison using only Python 3.11+."""

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect
import flow
import report
import source_paths

ROOT = HERE.parents[1]
RECEIPT = ROOT / "results/exp068_ternary_tile_receipt.json"
SOURCES = ("protocol.json", "PROTOCOL.md", "tile.py", "tb_tile.py", "simulation.py",
           "flow.py", "mapped_bench.v", "mapped_check.py", "collect.py", "report.py")
EVIDENCE = HERE / "evidence"
SPEC = report.SPEC
RECEIPT_SHA256 = "f40bb852108e8a0fe5db0085f7262a18d164b85002c67d1bf928e2a8c18a7011"
LOCATION_FILE = EVIDENCE / "source-paths.json"
LOCATION_SHA256 = "4f06f250fde56bf7845fbc73a23bb41b36cf748ea1344db10278e3056d76d0aa"


def stable_fields(tables, checked_locations=False):
    """Exclude only the logs and the derived command record with local build paths."""
    sim, mapped, physical = deepcopy(tables)
    for name in flow.VARIANTS:
        del mapped[name]["sha256"]["synth.json"]
    for row in physical["corners"]:
        del row["sha256"]["route.log"]
        del row["synth_sha256"]["synth.log"]
        if checked_locations:
            # All three raw hashes and all non-location bytes were checked separately.
            del row["sha256"]["routed.json"], row["sha256"]["report.json"]
            del row["synth_sha256"]["mapped.json"]
    physical["corners"].sort(key=lambda r: (r["variant"], r["seed"]))
    return sim, mapped, physical


def verify_replay(tables, reference, folder=None, suite=None):
    result = report.compare_replay(tables, reference)
    if (folder is None) != (suite is None):
        raise ValueError("Supply both --flow and --suite for a relocated toolchain")
    relocated = folder is not None
    if relocated:
        report.require(flow.sha(LOCATION_FILE) == LOCATION_SHA256, "Source manifest changed")
        observed = source_paths.manifest(folder, suite, tables[2])
        collect.same(observed, collect.load(LOCATION_FILE), "relocated products")
    collect.same(stable_fields(tables, relocated), stable_fields(reference, relocated),
                 "design and placement products")
    return result


def validate(receipt):
    # Derive every path from this experiment. Never open a path supplied by a receipt.
    fixed = [HERE / s for s in SOURCES] + [EVIDENCE / s for s in (*report.FILES, "comparison.json")]
    inventory = [dict(path=f.relative_to(ROOT).as_posix(), sha256=flow.sha(f), bytes=f.stat().st_size)
                 for f in fixed]
    collect.same(receipt["artifacts"], inventory, "artifact inventory")
    check = report.require
    check(receipt["schema_version"] == "wingnut-experiment-receipt/1"
          and receipt["evidence_tier"] == "SYNTHESIS_PNR_ESTIMATE"
          and all(receipt[k] == SPEC[k] for k in ("experiment_id", "hypothesis_id", "track")),
          "Mismatched study")
    baseline = receipt["matched_baseline"]
    settings = baseline["parameters"]
    check(baseline["name"] == SPEC["baseline"]
          and settings["registered_commit"] == "bb1ba97cba0761156bd5c205e6e59a7379d187d0"
          and settings["builds"] == 2 and settings["variants"] == list(flow.VARIANTS)
          and settings["ebram_cost"] == SPEC["ebram_cost"]
          and settings["pins"] == "automatic, no LPF or external I/O timing constraints",
          "Unexpected conditions")
    for k in ("target", "seeds"):
        collect.same(settings[k], SPEC[k], k)
    environment = receipt["environment"]
    toolchain = environment["toolchain"]
    check(environment["deterministic_seed"] == SPEC["fixture_seed"]
          and toolchain["amaranth"] == SPEC["amaranth"]
          and toolchain["toolchain_archive_sha256"] == SPEC["toolchain_archive_sha256"]
          and toolchain["verilator"] == collect.VERILATOR and toolchain["cocotb"] == collect.COCOTB
          and all(toolchain[k] == v for k, v in collect.TOOLS.items()), "Toolchain mismatch")
    inputs = report.read_tables(EVIDENCE)
    result = report.summarize(*inputs)
    check(flow.sha(LOCATION_FILE) == LOCATION_SHA256 and collect.load(LOCATION_FILE).keys()
          == source_paths.identities(inputs[2]).keys(), "Supplementary source manifest mismatch")
    collect.same(collect.load(EVIDENCE / "comparison.json"), result, "published comparison")
    designs = result["designs"]
    metrics = dict(baseline=designs["tree"], candidate=designs[SPEC["primary"]],
                   comparison=dict(secondary=designs[SPEC["secondary"]],
                                   placements_per_build=len(inputs[2]["corners"]),
                                   all_meet_target=True,
                                   decision="strict decrease of both cycle-area products"))
    collect.same(receipt["metrics"], metrics, "receipt metrics")
    summary = receipt["falsification_evaluation"]
    check(summary["criterion"] == SPEC["falsification_criterion"]
          and summary["outcome"] == result["outcome"], "Decision mismatch")
    controls = receipt["negative_controls"]
    check(len(controls) >= 2 and controls[0] == report.oracle()["negative_controls"][0]
          and controls[1]["detail"] == inputs[1][SPEC["primary"]]["detected_error"]
          and all(c["name"] and c["detail"] and c["expected_failure_detected"] is True for c in controls),
          "Incomplete negative controls")
    # Also bind the historical identity, provenance and complete control descriptions.
    # This is a consistency check on the published record, not a digital signature.
    canonical = json.dumps(receipt, indent=2, sort_keys=True, allow_nan=False) + "\n"
    check(hashlib.sha256(canonical.encode()).hexdigest() == RECEIPT_SHA256,
          "Published receipt changed")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, help="Compare a fresh collected build to the publication")
    parser.add_argument("--flow", type=Path, help="Raw implementation products for a relocated replay")
    parser.add_argument("--suite", type=Path, help="OSS CAD Suite used to generate those products")
    args = parser.parse_args()
    if (args.flow or args.suite) and not args.replay:
        parser.error("Use --replay to check the implementation")
    try:
        result = validate(collect.load(RECEIPT))
        if args.replay:
            verify_replay(report.read_tables(args.replay), report.read_tables(EVIDENCE),
                          args.flow, args.suite)
    except (ValueError, KeyError, TypeError, OSError, AttributeError, OverflowError) as exc:
        parser.error(f"INCONCLUSIVE: {exc}")
    print(json.dumps(result, sort_keys=True, indent=2))
