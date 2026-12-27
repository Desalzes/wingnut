"""Capture or independently replay the single registered EXP-070 matrix."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import resource
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import host
import identity
import readout
from external.trace import require
from sw import fault

GAPS = (0, 1, 4, 16)
MODES = (0, 1)
REPS = (1, 2)
JOBS = [("illegal", 0, 0, False)]
JOBS += [(f"trace-{m}", m, 0, True) for m in MODES]
JOBS += [(f"gap-{g}-{m}-{r}", m, g, False) for g in GAPS for r in REPS
         for m in (MODES if r == 1 else MODES[::-1])]


def encode(data):
    return (json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def receipt(path, data, write):
    payload = encode(data)
    if write:
        with path.open("xb") as target:
            target.write(payload)
    else:
        require(not path.is_symlink() and path.stat().st_nlink == 1 and path.read_bytes() == payload,
                f"receipt mismatch {path}")


def freeze(work, checks):
    spec = host.SPEC
    require(tuple(spec["diagnostic_gaps"]) == (1, 16) and spec["primary_gap"] == 4 and
            spec["trials"] == 2 and spec["modes"] == {"demand": 0, "stream": 1},
            "unexpected protocol matrix")
    return dict(jobs=JOBS, **identity.freeze(work, checks))


def batch_files(sx, frozen):
    model = sx / identity.MODEL
    elf = sx / identity.ELF
    h = frozen["hardware"]
    require(identity.digest(model) == h["model_sha256"] and identity.digest(elf) == h["elf_sha256"],
            "executable changed")
    return model, elf


def start(run, mode, bad, argv):
    run.mkdir()
    (run / "logs").mkdir()
    if bad:
        with (run / "host.bin").open("xb") as f:
            f.write(fault.inputs(host.image(mode)))
    else:
        host.stage(run, mode)
    with (run / "sim.txt").open("xb") as log, (run / "status").open("x") as status:
        try:
            rc = subprocess.run(argv, cwd=run, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, timeout=180,
                                env={"HOME": str(run), "PATH": "/usr/bin:/bin",
                                     "LANG": "C.UTF-8"}).returncode
        except subprocess.TimeoutExpired:
            status.write("timeout\n")
            raise
        status.write(f"{rc}\n")
    require(rc == (fault.BAD_TRIT if bad else 0), f"unexpected status {rc} in {run}")


def raw_files(run, bad, traced):
    names = {"host.bin", "final.bin", "sim.txt", "status"}
    if not bad:
        names |= {"packed.bin", "expected.bin"}
    logs = readout.LOGS | (readout.HARTS if traced else set())
    require({p.name for p in (run / "logs").iterdir()} == logs, "wrong log inventory")
    files = sorted(names | {"logs/" + name for name in logs})
    require(all((run / p).stat().st_nlink == 1 for p in files), "shared raw observations")
    return identity.inventory(run, files)


def trial(sx, out, job, frozen, write):
    label, mode, gap, traced = job
    run = out / label
    bad = label == "illegal"
    model, elf = batch_files(sx, frozen)
    argv = [str(model), str(elf)] + ([] if traced else ["--disable-tracing"]) + [f"+wn_gap={gap}"]
    if write:
        start(run, mode, bad, argv)
    require((run / "logs/.rtlbinary").read_bytes() == f"{elf}\n".encode(), "wrong program")
    hashes = raw_files(run, bad, traced)
    if bad:
        checked = fault.check(run, host.image(0))
    else:
        require(hashes["host.bin"] == frozen["inputs"][mode], "unexpected host job")
        checked = readout.check(run, elf, mode, gap, traced)
    require(hashes == raw_files(run, bad, traced), "raw observations changed during verification")
    batch_files(sx, frozen)
    evidence = dict(job=job, argv=argv, freeze_sha256=sha256(encode(frozen)).hexdigest(),
                    files=hashes, result=checked)
    receipt(run / "receipt.json", evidence, write)
    roots = {p.split("/")[0] for p in hashes} | {"receipt.json"}
    require({p.name for p in run.iterdir()} == roots, "unexpected run files")
    return evidence


def same_capture(first, second, *, traced=False, parity=False):
    """Ignore only the intended CONFIG field or the separate hart logger."""
    def normalized(evidence):
        result = dict(evidence["result"])
        files = dict(evidence["files"])
        if traced:
            result.pop("issue", None)
            for name in readout.HARTS:
                files.pop("logs/" + name, None)
            # The exact normal transcript with or without two tracer notices
            # was checked separately, including the common end edge.
            files.pop("sim.txt")
        if parity:
            result.pop("gap")
            bus = dict(result["external"])
            bus.pop("gap")
            result["external"] = bus
            # trace.bus hashes every byte except the wide gap field.
            files["logs/wn_wide.trace"] = bus["wide"]["trace_sha256"]
        return files, result
    require(normalized(first) == normalized(second), "timing, observation or replay disagreement")


def decide(rows):
    require(set(rows) == {(g, m, r) for g in GAPS for m in MODES for r in REPS},
            "incomplete matrix")
    require(all(type(value) is int and 0 < value < host.SPEC["watchdog_edges"]
                for value in rows.values()), "invalid elapsed time")
    for g in GAPS:
        for m in MODES:
            require(rows[g, m, 1] == rows[g, m, 2], "reset disagreement")
    for m in MODES:
        require(rows[0, m, 1] == rows[1, m, 1], "bypass disagreement")
    passes = [100 * rows[4, 1, r] <= 90 * rows[4, 0, r] for r in REPS]
    return "SUPPORTED_IN_TIER" if all(passes) else "FALSIFIED"


def matrix(work, checks, out, action):
    work, checks, out = work.resolve(strict=True), checks.resolve(strict=True), out.resolve()
    frozen = freeze(work, checks)
    if action == "freeze":
        require(not out.is_relative_to(HERE.parents[1]) and not out.is_relative_to(work) and
                not out.is_relative_to(checks), "use a separate external capture directory")
        out.mkdir()
        receipt(out / "frozen.json", frozen, True)
        print("frozen", identity.digest(out / "frozen.json"))
        return
    require(action in ("run", "verify"), "invalid action")
    write = action == "run"
    receipt(out / "frozen.json", frozen, False)
    if write:
        require({p.name for p in out.iterdir()} == {"frozen.json"}, "prior attempt exists")
    sx = work / "snax_cluster"
    runs, times = {}, {}
    for job in JOBS:
        label, mode, gap, traced = job
        runs[label] = entry = trial(sx, out, job, frozen, write)
        print("verified", label, flush=True)
        if traced or label == "illegal":
            continue
        rep = int(label[-1])
        times[gap, mode, rep] = entry["result"]["elapsed"]
        if rep == 2:
            same_capture(runs[f"gap-{gap}-{mode}-1"], entry)
        if gap == 0:
            same_capture(runs[f"trace-{mode}"], entry, traced=True)
        if gap == 1:
            same_capture(runs[f"gap-0-{mode}-{rep}"], entry, parity=True)
    require(frozen == freeze(work, checks), "build, controls or source changed")
    require(len(runs) == 19, "unexpected run count")
    expected = set(runs) | {"frozen.json"} | (set() if write else {"summary.json"})
    require({p.name for p in out.iterdir()} == expected, "unexpected trial directories")
    summary = dict(outcome=decide(times), frozen_sha256=identity.digest(out / "frozen.json"),
                   receipts={label: identity.digest(out / label / "receipt.json") for label in runs},
                   cycles=[dict(gap=g, repeat=r, demand=times[g, 0, r], stream=times[g, 1, r])
                           for g in GAPS for r in REPS])
    receipt(out / "summary.json", summary, write)
    print(summary["outcome"], summary["cycles"])


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "run", "verify"))
    for key in ("work", "checks", "out"):
        parser.add_argument(key, type=Path)
    matrix(**vars(parser.parse_args()))
