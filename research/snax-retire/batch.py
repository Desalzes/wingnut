"""Freeze, capture or replay one EXP-071 matrix. No single-build verdict."""

import argparse
import ast
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import resource
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "snax-stream")]
import design
import observe
import host
import identity
import measure
import readout
from external.trace import require

JOBS = [("illegal", 0, 0, False)]
JOBS += [(f"trace-{g}-{m}", m, g, True) for g in (0, 16) for m in (0, 1)]
JOBS += measure.JOBS[3:]
CONTROL = ("retire.log", "diagnostics.log", "design.json", "kit.sha256", "versions.json")


def passed(folder, log):
    """Match every test method, not just the final OK or the number of lines."""
    expected = []
    for path in sorted(folder.glob("test_*.py")):
        for obj in ast.parse(path.read_bytes()).body:
            if isinstance(obj, ast.ClassDef):
                expected += [f"{fn.name} ({path.stem}.{obj.name}.{fn.name}) ... ok"
                             for fn in obj.body if isinstance(fn, ast.FunctionDef)
                             and fn.name.startswith("test_")]
    text = log.read_text()
    names = [line for line in text.splitlines() if line.startswith("test_")]
    count = re.search(r"\nRan (\d+) tests in [0-9.]+s\n\nOK\n\Z", text)
    require(count and names and len(set(names)) == len(names) == int(count[1])
            and sorted(names) == sorted(expected), f"missing or skipped controls in {log.name}")
    return len(names)


def freeze(work, checks):
    sources = design.sources()
    h = design.hardware(work)
    extra = identity.inventory(checks, CONTROL)
    require((checks / "retire.sha256").read_bytes() == identity.manifest(extra), "changed controls")
    require((checks / "kit.sha256").read_bytes() == identity.manifest(sources), "stale sources")
    require((checks / "design.json").read_bytes() == (json.dumps(h, sort_keys=True)+"\n").encode(),
            "different design or executable")
    require(h["load_sha256"] == observe.instructions.LOAD, "different load image")
    controls = identity.prerequisites(checks, h["model_sha256"])
    controls["files"].update(extra)
    controls["tests"]["retire"] = passed(HERE, checks / "retire.log")
    controls["tests"]["diagnostics"] = passed(design.KIT / "diagnostics", checks / "diagnostics.log")
    tools = json.loads((checks / "versions.json").read_bytes())
    require(len(tools) == 12 and all(type(s) is str and s for s in tools.values()), "tool inventory")
    images = [host.image(m) for m in (0, 1)]
    require(images[0][0] == 0 and images[1][0] == 1 and images[0][1:] == images[1][1:],
            "unexpected host differences")
    return dict(jobs=JOBS, registration=design.SPEC_SHA, hardware=h, sources=sources, checks=controls,
                tools=tools, batch_python=platform.python_version(),
                inputs=[sha256(x).hexdigest() for x in images])


def inventory(run, bad, traced):
    names = {"host.bin", "final.bin", "sim.txt", "status"}
    if not bad:
        names.update(("packed.bin", "expected.bin"))
    logs = observe.LOGS | (readout.HARTS if traced else set())
    require({p.name for p in (run / "logs").iterdir()} == logs, "log inventory")
    files = sorted(names | {"logs/"+name for name in logs})
    require(all((run / p).is_file() and (run / p).stat().st_nlink == 1 for p in files),
            "missing or shared raw file")
    return identity.inventory(run, files)


def trial(sx, out, job, frozen, write):
    label, mode, gap, traced = job
    run = out / label
    bad = label == "illegal"
    model, elf = measure.batch_files(sx, frozen)
    argv = [str(model), str(elf)] + ([] if traced else ["--disable-tracing"]) + [f"+wn_gap={gap}"]
    if write:
        measure.start(run, mode, bad, argv)
    before = inventory(run, bad, traced)
    require((run / "logs/.rtlbinary").read_bytes() == f"{elf}\n".encode(), "wrong program")
    if bad:
        checked = observe.rejected(run)
    else:
        require(before["host.bin"] == frozen["inputs"][mode], "wrong input")
        checked = observe.check(run, elf, mode, gap, traced)
    require(before == inventory(run, bad, traced), "changing observations")
    measure.batch_files(sx, frozen)
    record = dict(job=job, argv=argv, freeze_sha256=sha256(measure.encode(frozen)).hexdigest(),
                  files=before, result=checked)
    measure.receipt(run / "receipt.json", record, write)
    require({p.name for p in run.iterdir()} == {p.split("/")[0] for p in before} | {"receipt.json"},
            "unexpected trial files")
    return record


def check_replay(job, runs):
    name, mode, gap, traced = job
    if name == "illegal" or traced:
        return
    rep = int(name[-1])
    if rep == 2:
        measure.same_capture(runs[f"gap-{gap}-{mode}-1"], runs[name])
    if gap in (0, 16):
        measure.same_capture(runs[f"trace-{gap}-{mode}"], runs[name], traced=True)
    if gap == 1:
        measure.same_capture(runs[f"gap-0-{mode}-{rep}"], runs[name], parity=True)


def matrix(work, checks, out, action):
    require(action in ("freeze", "run", "verify"), "unknown operation")
    work, checks = work.resolve(strict=True), checks.resolve(strict=True)
    require(not out.is_symlink(), "linked capture")
    out = out.resolve()
    require(not any(out.is_relative_to(p) for p in (work, checks, HERE.parents[1])),
            "use a separate capture directory")
    frozen = freeze(work, checks)
    if action == "freeze":
        out.mkdir()
        measure.receipt(out / "frozen.json", frozen, True)
        print("frozen", identity.digest(out / "frozen.json"))
        return
    write = action == "run"
    measure.receipt(out / "frozen.json", frozen, False)
    if write:
        require({p.name for p in out.iterdir()} == {"frozen.json"}, "previous attempt")
    runs = {}
    for job in JOBS:
        runs[job[0]] = trial(work / "snax_cluster", out, job, frozen, write)
        check_replay(job, runs)
        print("verified", job[0], file=sys.stderr, flush=True)
    require(len(runs) == 21 and frozen == freeze(work, checks), "incomplete or changed build")
    measure.receipt(out / "frozen.json", frozen, False)
    digests = {}
    for label, record in runs.items():
        path = out / label / "receipt.json"
        measure.receipt(path, record, False)
        digests[label] = identity.digest(path)
    summary = dict(frozen_sha256=identity.digest(out / "frozen.json"), receipts=digests)
    measure.receipt(out / "summary.json", summary, write)
    require({p.name for p in out.iterdir()} == set(runs) | {"frozen.json", "summary.json"},
            "unexpected matrix files")
    return frozen, runs


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "run", "verify"))
    for key in ("work", "checks", "out"):
        parser.add_argument(key, type=Path)
    matrix(**vars(parser.parse_args()))
