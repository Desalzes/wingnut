"""Require two complete independent EXP-071 captures before applying H2.8."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import resource
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import batch
import identity
import measure
from external.trace import require


def portable_plan(plan):
    # Build directories enter the link, and DWARF can name a private source.
    # The loader image, instructions, inputs and hardware structure must match.
    h = dict(plan["hardware"])
    for key in ("model_sha256", "objects", "elf_sha256"):
        h.pop(key)
    return dict(plan, hardware=h, checks=plan["checks"]["tests"])


def normalized(record, plan):
    label, mode, gap, traced = record["job"]
    files = dict(record["files"])
    # batch.trial requires this file to contain that build's exact absolute ELF path.
    files.pop("logs/.rtlbinary")
    result = dict(record["result"])
    if traced:
        issue = dict(result["issue"])
        require(issue.pop("elf_sha256") == plan["hardware"]["elf_sha256"], "incorrect ELF identity")
        result["issue"] = issue
    return dict(job=(label, mode, gap, traced), files=files, result=result)


def common(first, second):
    require(measure.encode(portable_plan(first[0])) == measure.encode(portable_plan(second[0])),
            "different designs, software, controls or tools")
    required = {row[0] for row in batch.JOBS}
    require(set(first[1]) == set(second[1]) == required and len(required) == 21, "missing jobs")
    hashes, times, rows = {}, {}, []
    for job in batch.JOBS:
        name, m, g, traced = job
        for _, data in (first, second):
            batch.check_replay(job, data)
        a, b = [normalized(data[name], plan) for plan, data in (first, second)]
        payload = measure.encode(a)
        require(a["job"] == job and payload == measure.encode(b), f"inconsistent build replay {name}")
        hashes[name] = sha256(payload).hexdigest()
        if traced or name == "illegal":
            continue
        r = a["result"]
        rep = int(name[-1])
        times[g, m, rep] = r["elapsed"]
        if rep == 1:
            ack = r["retirement"]
            output = ack["transfers"][-1]
            rows.append(dict(gap=g, mode=m, cycles=r["elapsed"], phases=r["phases"],
                             max_owed=r["accelerator"]["max_owed"], reads=r["reads"],
                             payload=r["external"]["payload"], charged=r["traffic"]["charged"],
                             outbound=dict(last_w=output["last_w"], last_commit=output["last_commit"],
                                           response=output["last_b"], completed=output["completed"],
                                           poll=ack["outbound"], tag=ack["tag"]),
                             inbound=ack["inbound"]))
    pairs = [dict(gap=g, rep=r, demand=times[g, 0, r], stream=times[g, 1, r])
             for g in measure.GAPS for r in measure.REPS]
    return dict(outcome=measure.decide(times), jobs=hashes, cycles=pairs, observations=rows)


def independent(first, second):
    paths = [path.resolve(strict=True) for path in (*first, *second)]
    require(len(set(paths)) == 6 and not any(p in q.parents for p in paths for q in paths),
            "use two separate labs, control folders and captures")
    for key in (identity.MODEL, identity.ELF):
        models = [p[0] / "snax_cluster" / key for p in (first, second)]
        require(not models[0].samefile(models[1]), "shared build artifact")


def bind(first, second, freeze=False):
    # Claim the exact builds and control directories. A failed run cannot
    # acquire a fresh sibling output by changing the capture name.
    if freeze:
        for row in (first, second):
            batch.matrix(*row, "freeze")
    independent(first, second)
    expected = {}
    common_plan = None
    for name, row in zip(("first", "second"), (first, second)):
        work, checks, out = (p.resolve(strict=True) for p in row)
        plan = batch.freeze(work, checks)
        measure.receipt(out/"frozen.json", plan, False)
        portable = measure.encode(portable_plan(plan))
        require(common_plan is None or portable == common_plan, "different pretrial plans")
        common_plan = portable
        expected[name] = dict(work=str(work), checks=str(checks), out=str(out),
                              frozen_sha256=identity.digest(out/"frozen.json"))
    for work, checks, _ in (first, second):
        for folder in (work, checks):
            measure.receipt(folder/"retire-pair.json", expected, freeze)
    return expected


def launch(first, second, name):
    require(name in ("first", "second"), "unknown build")
    pair = bind(first, second)
    row = first if name == "first" else second
    measure.receipt(row[0]/"retire-started.json", pair[name], True)
    batch.matrix(*row, "run")


def compare(first, second):
    pair = bind(first, second)
    for name, row in zip(("first", "second"), (first, second)):
        measure.receipt(row[0]/"retire-started.json", pair[name], False)
    result = common(batch.matrix(*first, "verify"), batch.matrix(*second, "verify"))
    result["summaries"] = [identity.digest(row[2].resolve() / "summary.json") for row in (first, second)]
    return result


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_mutually_exclusive_group()
    command.add_argument("--freeze", action="store_true")
    command.add_argument("--run", choices=("first", "second"))
    for flag in ("--first", "--second"):
        parser.add_argument(flag, type=Path, nargs=3, metavar=("WORK", "CHECKS", "OUT"), required=True)
    args = parser.parse_args()
    if args.freeze:
        sys.stdout.buffer.write(measure.encode(bind(args.first, args.second, True)))
    elif args.run:
        launch(args.first, args.second, args.run)
    else:
        sys.stdout.buffer.write(measure.encode(compare(args.first, args.second)))
