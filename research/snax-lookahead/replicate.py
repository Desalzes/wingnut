"""Freeze, dispatch once per build or check EXP-074 without running the model."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import resource
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import binding
import observation
from binding import INDEX, JOBS, identity, measure, release, require, run_pair


def record(root, i, plan, row, write):
    name, mode, gap, traced, fault = row
    folder = root/("batch-"+i)/name
    model, app = run_pair.binaries(root,i,plan["parent"])
    argv = [str(model),str(app)] + ([] if traced else ["--disable-tracing"]) + [f"+wn_gap={gap}"]
    if write:
        run_pair.start(folder,mode,fault,argv)
    files = run_pair.inventory(folder,fault,traced)
    require((folder/"logs/.rtlbinary").read_bytes() == f"{app}\n".encode(), "wrong ELF path")
    require(files["host.bin"] == plan["parent"]["inputs"][fault or "legal"][mode], "wrong input")
    result = observation.check(folder,app,mode,gap,traced,fault)
    binding.first_control(name,files,result)
    require(run_pair.inventory(folder,fault,traced) == files, "raw observation changed")
    run_pair.binaries(root,i,plan["parent"])
    evidence = dict(job=row, argv=argv, files=files, result=result,
                    freeze_sha256=sha256(measure.encode(plan)).hexdigest())
    measure.receipt(folder/"receipt.json",evidence,write)
    require({p.name for p in folder.iterdir()} ==
            {p.partition("/")[0] for p in files} | {"receipt.json"}, "trial inventory")
    return evidence


def matrix(root,i,plan,pair,write,first):
    require((i == "01") == (first is None), "wrong build order")
    out = run_pair.claim(root,i,pair,write)
    runs = {}
    for row in JOBS:
        if write:
            require(binding.sources() == plan["sources"], "changed reader")
        runs[row[0]] = record(root,i,plan,row,write)
        run_pair.controls(row,runs,first)
        print("verified",i,row[0],file=sys.stderr,flush=True)
    require(len(runs) == 24 and plan == binding.freeze(root,i), "build changed or incomplete")
    receipts = {}
    for name,r in runs.items():
        path = out/name/"receipt.json"
        measure.receipt(path,r,False)
        require(run_pair.inventory(out/name,r["job"][4],r["job"][3]) == r["files"], "raw drift")
        receipts[name] = identity.digest(path)
    measure.receipt(out/"summary.json",dict(plan=pair["hashes"][i],receipts=receipts),write)
    require({p.name for p in out.iterdir()} == set(runs) | {"summary.json"}, "matrix inventory")
    return runs


def campaign(action,root):
    root = release.plans.location(root)
    require(action in ("test","freeze","first","second","verify"), "unknown action")
    if action == "test":
        return {i:binding.test(root,i) for i in INDEX}
    plans,pair = binding.bind(root,action == "freeze")
    if action == "freeze":
        return pair
    labs = {}
    for i,stage in zip(INDEX,("first","second"),strict=True):
        labs[i] = matrix(root,i,plans[i],pair,action == stage,labs.get("01"))
        require((plans,pair) == binding.bind(root), "plan drift")
        if action == stage:
            return dict(verified=i,jobs=len(labs[i]))
    # Path-dependent build and control digests stay in the verified local
    # manifest. A third party can compare this report across different paths.
    public = dict(registration=binding.SPEC,jobs=pair["jobs"],
                  history=binding.registration()[0]["prior_report_sha256"])
    return run_pair.report(labs,public)


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("test","freeze","first","second","verify"))
    parser.add_argument("root",type=Path)
    args = parser.parse_args()
    sys.stdout.buffer.write(measure.encode(campaign(args.action,args.root)))
