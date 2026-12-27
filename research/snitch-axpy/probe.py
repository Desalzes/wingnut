"""Replay each matrix point once in a separately built observation model."""

import argparse
import csv
import json
from pathlib import Path

import bus
import dma
import grid
import harts
import observe
from simulate import run, sha256


def compare(capture, diagnostic, app):
    """The diagnostic must reproduce all recorded execution and bus traffic."""
    for filename in [f"logs/trace_hart_{i:05d}.dasm" for i in range(9)] + [
            dma.FILE, "x.bin", "y.bin", "z.bin", "completed.json"]:
        if sha256(capture / filename) != sha256(diagnostic / filename):
            raise ValueError(f"Observer changed {filename} in {capture.name}")
    if bus.analyze(diagnostic, app) != bus.analyze(capture, app):
        raise ValueError(f"Observer changed backing traffic in {capture.name}")
    grid.verify_vectors(diagnostic)
    job = harts.analyze(capture, app)
    summary = observe.analyze(diagnostic, job["start_ps"], job["stop_ps"])
    if summary["cycles"] != job["job_cycles"]:
        raise ValueError("Inconsistent counting window")
    return dict(name=capture.name, **summary, log=sha256(diagnostic / "wingnut-tcdm.log"))


def is_primary(case):
    return all(getattr(case, k) == v for k, v in grid.PROTOCOL["primary"].items())


def probe(model, instrumented, apps, captures, out, scope):
    binary = instrumented / "snitch_cluster_bin.vlt"
    program = model / "snitch_cluster_bin.vlt"
    original = json.loads((model / "model.json").read_text())
    record = json.loads((instrumented / "model.json").read_text())
    original_hash = grid.check_model(program, "matrix")
    if not (record["binary_sha256"] == sha256(binary) != original_hash
            and record["observer_sha256"] == sha256(Path(__file__).with_name("observe.sv"))
            == sha256(instrumented / "observe.sv")
            and record["overlay_sha256"] == sha256(instrumented / "tb_memory_axi.sv")
            and all(record[k] == original[k] for k in
                    ("depth", "revision", "overlay_sha256", "base_list_sha256", "verilator"))):
        raise ValueError("Mismatched observation model")
    out.mkdir(parents=True)
    rows = []
    for case in grid.cases("matrix"):
        if case.replay != 1 or is_primary(case) != (scope == "primary"):
            continue
        print(case.name, flush=True)
        capture = captures / case.name
        diagnostic = out / case.name
        application = apps / case.variant
        if json.loads((capture / "request.json").read_text()) != {
                "binary_sha256": original_hash, "elf_sha256": sha256(application / "axpy.elf"),
                "stock": False, "gap": case.gap, "latency": case.latency}:
            raise ValueError("Unexpected original capture")
        run(binary, application, diagnostic, case.gap, case.latency)
        rows.append(compare(capture, diagnostic, application))
    with (out / "bank-counts.csv").open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope", choices=("primary", "remaining"))
    for key in ("model", "instrumented", "apps", "captures", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    probe(**vars(parser.parse_args()))
