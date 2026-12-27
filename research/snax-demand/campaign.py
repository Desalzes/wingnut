"""EXP-077. Validate, freeze or dispatch a single irreversible attempt per build."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import resource
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from designs import (ARMS, INDEX, JOBS, SPEC, direct_job, identity, measure, observation, release,
                     require, run_pair, sources, work)
from reader import port_parity
import compare_jobs
import preflight


def claim(root, i, pair, write):
    out = root / ("batch-" + i)
    require(out.resolve() == out, "linked batch")
    if write:
        if i == "01":
            other = root / "batch-02"
            require(not other.exists() and not other.is_symlink(), "earlier second attempt")
            for a in ARMS:
                path = work(root, a, "02") / "pack-started.json"
                require(not path.exists() and not path.is_symlink(), "second design attempted")
        out.mkdir()
    for a in ARMS:
        marker = work(root, a, i) / "pack-started.json"
        measure.receipt(marker, dict(arm=a, index=i, pair=pair), write)
    return out


def record(root, i, plan, row, write):
    name, arm, gap, traced, fault = row
    folder = root / ("batch-" + i) / name
    design = plan["designs"][arm]
    model, app = run_pair.binaries(root / arm, i, design)
    argv = [str(model), str(app)] + ([] if traced else ["--disable-tracing"]) + [f"+wn_gap={gap}"]
    if write:
        run_pair.start(folder, 1, fault, argv)
    files = run_pair.inventory(folder, fault, traced)
    require((folder / "logs/.rtlbinary").read_bytes() == f"{app}\n".encode(), "ELF pointer")
    require(files["host.bin"] == plan["designs"]["S"]["inputs"][fault or "legal"][1], "wrong input")
    if arm == "S":
        result = observation.check(folder, app, 1, gap, traced, fault)
    else:
        result = direct_job.check(folder, app, arm, gap, traced, fault)
    ports = port_parity.check(folder / "logs", arm, fault)
    require(run_pair.inventory(folder, fault, traced) == files, "capture changed while reading")
    run_pair.binaries(root / arm, i, design)
    data = dict(job=row, argv=argv, files=files, result=result, ports=ports,
                freeze_sha256=sha256(measure.encode(plan)).hexdigest())
    measure.receipt(folder / "receipt.json", data, write)
    require({p.name for p in folder.iterdir()} ==
            {p.partition("/")[0] for p in files} | {"receipt.json"}, "trial inventory")
    return data


def matrix(root, i, plan, pair, write, other):
    require((i == "01") == (other is None), "build order")
    out = claim(root, i, pair, write)
    runs = {}
    for row in JOBS:
        name = row[0]
        if write:
            require(plan["sources"] == sources(), "reader changed before dispatch")
            print("starting", i, name, file=sys.stderr, flush=True)
        runs[name] = record(root, i, plan, row, write)
        compare_jobs.controls(row, runs, other)
        print("verified", i, name, file=sys.stderr, flush=True)
    require(len(runs) == 36 and plan == preflight.freeze(root, i), "incomplete or changed build")
    receipts = {}
    for name, data in runs.items():
        folder = out / name
        measure.receipt(folder / "receipt.json", data, False)
        require(run_pair.inventory(folder, data["job"][4], data["job"][3]) == data["files"], "raw drift")
        receipts[name] = identity.digest(folder / "receipt.json")
    measure.receipt(out / "summary.json", dict(plan=pair["hashes"][i], receipts=receipts), write)
    require({p.name for p in out.iterdir()} == set(runs) | {"summary.json"}, "matrix inventory")
    return runs


def campaign(action, root):
    root = release.plans.location(root)
    require(action in ("test", "freeze", "first", "second", "verify"), "unknown action")
    if action == "test":
        return preflight.test(root)
    plans, pair = preflight.bind(root, action == "freeze")
    if action == "freeze":
        return pair
    labs = {}
    for i, stage in zip(INDEX, ("first", "second"), strict=True):
        labs[i] = matrix(root, i, plans[i], pair, action == stage, labs.get("01"))
        require((plans, pair) == preflight.bind(root), "plan drift")
        if action == stage:
            return dict(verified=i, jobs=len(labs[i]))
    return dict(registration=SPEC, **compare_jobs.report(labs))


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("test", "freeze", "first", "second", "verify"))
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    sys.stdout.buffer.write(measure.encode(campaign(args.action, args.root)))
