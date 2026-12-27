"""EXP-073 single-attempt dispatch. Only verify emits the two-build decision."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import resource
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release
import trial
from release import INDEX, GAPS, JOBS, driver, identity, measure, require


def inventory(run, fault, traced):
    names = {"host.bin","final.bin","sim.txt","status"}
    if fault is None:
        names.update(("packed.bin","expected.bin"))
    logs = trial.readout.LOGS | {"wn_dma.trace","wn_owners.trace"}
    if traced:
        logs |= trial.readout.HARTS
    require({p.name for p in (run/"logs").iterdir()} == logs, "log inventory")
    files = sorted(names | {"logs/"+p for p in logs})
    require(all((run/p).stat().st_nlink == 1 for p in files), "shared raw file")
    return identity.inventory(run, files)


def start(run, mode, fault, argv):
    if fault is None:
        measure.start(run, mode, False, argv)
        return
    run.mkdir()
    (run/"logs").mkdir()
    with (run/"host.bin").open("xb") as f:
        f.write(trial.packio.image(mode, fault))
    with (run/"sim.txt").open("xb") as log, (run/"status").open("x") as status:
        try:
            rc = subprocess.run(argv, cwd=run, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, timeout=180,
                                env={"HOME":str(run), "PATH":"/usr/bin:/bin",
                                     "LANG":"C.UTF-8"}).returncode
        except subprocess.TimeoutExpired:
            status.write("timeout\n")
            raise
        status.write(f"{rc}\n")
    require(rc == 3, "expected error 3")


def binaries(root, i, plan):
    sx = root/("design-"+i)/"snax_cluster"
    model, elf = root/("driver-"+i)/driver.MODEL, sx/identity.ELF
    require(identity.digest(model) == plan["driver"]["model_sha256"] and
            identity.digest(elf) == plan["hardware"]["linked"]["elf_sha256"], "binary drift")
    return model, elf


def job(root, i, plan, row, write):
    name, mode, gap, traced, fault = row
    run = root/("batch-"+i)/name
    model, elf = binaries(root,i,plan)
    argv = [str(model),str(elf)] + ([] if traced else ["--disable-tracing"]) + [f"+wn_gap={gap}"]
    if write:
        start(run,mode,fault,argv)
    files = inventory(run,fault,traced)
    require((run/"logs/.rtlbinary").read_bytes() == f"{elf}\n".encode(), "wrong program")
    require(files["host.bin"] == plan["inputs"][fault or "legal"][mode], "different input")
    result = trial.check(run,elf,mode,gap,traced,fault)
    require(inventory(run,fault,traced) == files, "raw observations changed")
    binaries(root,i,plan)
    record = dict(job=row, argv=argv, files=files, result=result,
                  freeze_sha256=sha256(measure.encode(plan)).hexdigest())
    measure.receipt(run/"receipt.json",record,write)
    require({p.name for p in run.iterdir()} ==
            {p.partition("/")[0] for p in files} | {"receipt.json"}, "extra files")
    return record


def common(record):
    files = dict(record["files"])
    # Its complete path has already been checked against this lab.
    files.pop("logs/.rtlbinary")
    data = dict(job=record["job"], files=files, result=record["result"])
    return sha256(measure.encode(data)).hexdigest()


def controls(row, runs, other=None):
    name, mode, gap, traced, fault = row
    current = runs[name]
    result = current["result"]
    require(current["job"] == row and (result["mode"],result["gap"],result["fault"]) ==
            (mode,gap,fault) and ("issue" in result) == traced, "mislabeled observation")
    if other is not None:
        require(common(current) == common(other[name]), "different observations between labs")
    if fault or traced:
        return
    rep = int(name[-1])
    if rep == 1:
        measure.same_capture(runs[f"gap-{gap}-{mode}-0"],current)
    if gap in (0,16):
        measure.same_capture(runs[f"trace-{gap}-{mode}"],current,traced=True)
    if gap == 1:
        measure.same_capture(runs[f"gap-0-{mode}-{rep}"],current,parity=True)


def claim(root, i, pair, write):
    out = root/("batch-"+i)
    if write:
        if i == "01":
            second = root/"batch-02"
            require(not second.exists() and not second.is_symlink() and
                    not (root/"design-02/pack-started.json").exists(), "second build attempted")
        out.mkdir()
    require(out == out.resolve(), "linked output directory")
    marker = root/("design-"+i)/"pack-started.json"
    measure.receipt(marker,dict(index=i,pair=pair),write)
    return out


def matrix(root, i, plan, pair, write, other):
    require((i == "01") == (other is None), "launch order")
    out = claim(root,i,pair,write)
    runs = {}
    for row in JOBS:
        name = row[0]
        if write:
            require(plan["sources"] == release.sources(), "changed reader")
        runs[name] = job(root,i,plan,row,write)
        controls(row,runs,other)
        print("verified",i,name,file=sys.stderr,flush=True)
    require(len(runs) == 24 and plan == release.freeze(root,i), "incomplete or changed build")
    hashes = {}
    for name, record in runs.items():
        path = out/name/"receipt.json"
        measure.receipt(path,record,False)
        require(inventory(out/name,record["job"][4],record["job"][3]) == record["files"],
                "matrix inventory drift")
        hashes[name] = identity.digest(path)
    measure.receipt(out/"summary.json",dict(plan=pair["hashes"][i],receipts=hashes),write)
    require({p.name for p in out.iterdir()} == set(runs) | {"summary.json"}, "unexpected jobs")
    return runs


def decision(times):
    require(set(times) == {(i,g,m,r) for i in INDEX for g in GAPS for m,r in release.RESETS},
            "incomplete timing matrix")
    require(all(type(t) is int and 0 < t < 5_000_000 for t in times.values()), "invalid cycles")
    for g in GAPS:
        for m in (0,1):
            require(len({times[i,g,m,r] for i in INDEX for r in (0,1)}) == 1, "reset or lab drift")
            if g == 1:
                require(times["01",0,m,0] == times["01",1,m,0], "bypass drift")
    pairs = [dict(lab=i,gap=g,rep=r,software=times[i,g,0,r],hardware=times[i,g,1,r])
             for i in INDEX for g in GAPS for r in (0,1)]
    passes = [100*p["hardware"] <= 80*p["software"] for p in pairs if p["gap"] == 4]
    return dict(outcome="SUPPORTED_IN_TIER" if all(passes) else "FALSIFIED", cycles=pairs)


def report(labs, pair):
    require(set(labs) == set(INDEX) and all(set(r) == {row[0] for row in JOBS}
            for r in labs.values()), "missing laboratory or job")
    times, hashes, observations = {}, {}, {}
    for row in JOBS:
        name, mode, gap, traced, fault = row
        for i in INDEX:
            controls(row,labs[i],labs["01"] if i == "02" else None)
            if fault is None and not traced:
                times[i,gap,mode,int(name[-1])] = labs[i][name]["result"]["elapsed"]
        first = labs["01"][name]
        hashes[name] = common(first)
        if fault or traced or name.endswith("-0"):
            observations[name] = first["result"]
    return dict(pair=pair, jobs=hashes, observations=observations, **decision(times))


def campaign(action, root):
    root = release.plans.location(root)
    require(action in ("freeze","first","second","verify"), "action")
    plans,pair = release.bind(root,action == "freeze")
    if action == "freeze":
        return pair
    labs = {}
    for i, stage in zip(INDEX, ("first","second"), strict=True):
        labs[i] = matrix(root,i,plans[i],pair,action == stage,labs.get("01"))
        require((plans,pair) == release.bind(root), "changed build or binding")
        if action == stage:
            return dict(verified=i,jobs=len(labs[i]))
    return report(labs,pair)


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("freeze","first","second","verify"))
    parser.add_argument("root",type=Path)
    args = parser.parse_args()
    sys.stdout.buffer.write(measure.encode(campaign(args.action,args.root)))
