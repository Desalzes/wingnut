"""Run the registered EXP-072 pair once, or verify both captures without launching."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import resource
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/"snax-retire"), str(HERE.parent/"snax-stream")]
import job
import plans
from plans import INDEX, batch, compare, driver, identity, measure, prefix, require


def binaries(root, i, plan):
    work = root/("design-"+i)
    _, elf = measure.batch_files(work/"snax_cluster", plan["base"])
    executable = root/("driver-"+i)/driver.MODEL
    require(identity.digest(executable) == plan["driver"]["model_sha256"], "changed driver")
    return executable, elf


def trial(root, i, plan, row, write):
    name, mode, gap, traced = row
    bad = name == "illegal"
    run = root/("batch-"+i)/name
    model, elf = binaries(root, i, plan)
    argv = [str(model), str(elf)]+([] if traced else ["--disable-tracing"])+[f"+wn_gap={gap}"]
    if write:
        measure.start(run, mode, bad, argv)
    hashes = batch.inventory(run, bad, traced)
    require((run/"logs/.rtlbinary").read_bytes() == f"{elf}\n".encode(), "wrong ELF")
    if not bad:
        require(hashes["host.bin"] == plan["base"]["inputs"][mode], "changed input")
    checked = job.check(run, elf, mode, gap, traced, bad)
    clocks = checked["shutdown"]
    old = None
    if name in prefix.historical():
        old = prefix.check(run, name, clocks["poll"], clocks["end"])
    require(batch.inventory(run, bad, traced) == hashes, "changing observations")
    binaries(root, i, plan)
    evidence = dict(job=row, argv=argv, files=hashes, result=checked, historical=old,
                    freeze_sha256=sha256(measure.encode(plan)).hexdigest())
    measure.receipt(run/"receipt.json", evidence, write)
    require({p.name for p in run.iterdir()} == {p.partition("/")[0] for p in hashes} | {"receipt.json"},
            "unexpected run files")
    return evidence


def control(row, runs):
    name = row[0]
    current = runs[name]
    require(current["job"] == row, "different row")
    historical = prefix.historical()
    if name in historical:
        require(current["historical"] and current["historical"]["sha256"] == historical[name],
                "missing historical match")
    else:
        require(current["historical"] is None, "unregistered historical row")
    # The first legal trace is anchored byte-for-byte through its HTIF poll.
    # No post-exit write is allowed. Compare independent of inter-hart timing.
    stores = current["result"]["shutdown"]["stores"]
    require(stores["bank"] == 53 and stores["narrow"] == 21, "unexpected runtime write count")
    if name != "illegal":
        reference = runs["trace-0-0"]["result"]["shutdown"]["stores"]
        require(stores == reference, "different runtime write address, mask, values or multiplicity")
    batch.check_replay(row, runs)


def claim(root, i, pair, write):
    out = root/("batch-"+i)
    marker = root/("design-"+i)/"drain-started.json"
    if write:
        require({p.name for p in out.iterdir()} == {"frozen.json"}, "previous attempt")
        if i == "01":
            other = root/"design-02/drain-started.json"
            require(not other.exists() and not other.is_symlink() and
                    {p.name for p in (root/"batch-02").iterdir()} == {"frozen.json"},
                    "second build already attempted")
    measure.receipt(marker, dict(index=i, pair=pair), write)


def matrix(root, i, plan, pair, write):
    claim(root, i, pair, write)
    out = root/("batch-"+i)
    runs = {}
    for row in batch.JOBS:
        name = row[0]
        runs[name] = trial(root, i, plan, row, write)
        control(row, runs)
        print("verified", i, name, file=sys.stderr, flush=True)
    require(len(runs) == 21 and plans.freeze(root, i) == plan, "changed or incomplete build")
    measure.receipt(out/"frozen.json", plan, False)
    hashes = {}
    for name, record in runs.items():
        path = out/name/"receipt.json"
        measure.receipt(path, record, False)
        hashes[name] = identity.digest(path)
    summary = dict(receipts=hashes, frozen_sha256=identity.digest(out/"frozen.json"))
    measure.receipt(out/"summary.json", summary, write)
    require({p.name for p in out.iterdir()} == set(runs) | {"frozen.json", "summary.json"},
            "unexpected matrix files")
    return runs


def verdict(plans_by_id, runs):
    witnesses = {}
    for i in INDEX:
        for row in batch.JOBS:
            control(row, runs[i])
        witnesses[i] = {k: r["historical"] for k,r in runs[i].items() if r["historical"] is not None}
    require(witnesses["01"] == witnesses["02"] and len(witnesses["01"]) == 14,
            "historical agreement")
    result = compare.common(*[(plans_by_id[i]["base"], runs[i]) for i in INDEX])
    result["historical"] = witnesses["01"]
    result["shutdown"] = {k:r["result"]["shutdown"] for k,r in runs["01"].items()}
    return result


def campaign(root, action):
    root = plans.location(root)
    require(action in ("preflight", "freeze", "first", "second", "verify"), "unknown action")
    if action == "preflight":
        return {i: plans.preflight(root, i) for i in INDEX}
    frozen, pair = plans.bind(root, action == "freeze")
    if action == "freeze":
        return pair["hashes"]
    runs = {}
    for i, stage in zip(INDEX, ("first", "second"), strict=True):
        runs[i] = matrix(root, i, frozen[i], pair, action == stage)
        require((frozen, pair) == plans.bind(root), "changed build or binding")
        if action == stage:
            return dict(verified=i, jobs=len(runs[i]))
    return verdict(frozen, runs)


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preflight", "freeze", "first", "second", "verify"))
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    sys.stdout.buffer.write(measure.encode(campaign(args.root, args.action)))
