"""Bind shared installation controls and all six executables before any job."""
from hashlib import sha256
import os
from pathlib import Path
import platform
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from designs import (ARMS, HERE, INDEX, JOBS, SPEC, binding, compare, design, identity,
                     measure, portable, release, require, separate, sources, work)
import component

SUITES = {"structure": HERE / "structure", "reader": HERE / "reader", "common": HERE}


def blank(root):
    for a in ARMS:
        binding.blank(root / a)
    require(all(not p.exists() and not p.is_symlink() for p in
                [root / "demand-plans"] + [root / ("batch-" + i) for i in INDEX]),
            "existing plan or batch")


def proof(root, i, kit):
    folder = root / ("demand-tests-" + i)
    require(folder.resolve() == folder, "linked control folder")
    logs = {k: folder / (k + ".log") for k in SUITES}
    tests = {k: release.batch.passed(p, logs[k]) for k, p in SUITES.items()}
    return dict(sources=sha256(identity.manifest(kit)).hexdigest(), tests=tests,
                logs={k: identity.digest(p) for k, p in logs.items()})


def test(root):
    blank(root)
    separate(root)
    component.read(root)
    before = sources()
    counts = {}
    for i in INDEX:
        env = dict(os.environ, **{"WN_DEMAND_" + a: str(work(root, a, i) / "snax_cluster")
                                  for a in ("D", "C")})
        out = root / ("demand-tests-" + i)
        out.mkdir()
        for name, folder in SUITES.items():
            with (out / (name + ".log")).open("xb") as stream:
                subprocess.run([sys.executable, "-IB", "-m", "unittest", "discover", "-s", ".", "-v"],
                               cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=stream,
                               stderr=subprocess.STDOUT, timeout=180, check=True)
        require(before == sources(), "reader changed while testing")
        record = proof(root, i, before)
        measure.receipt(out / "receipt.json", record, True)
        counts[i] = record["tests"]
    return counts


def freeze(root, i):
    kit = sources()
    checks = proof(root, i, kit)
    measure.receipt(root / ("demand-tests-" + i) / "receipt.json", checks, False)
    require({p.name for p in (root / ("demand-tests-" + i)).iterdir()} ==
            {k + ".log" for k in SUITES} | {"receipt.json"}, "test inventory")
    arms = {a: design(root, a, i) for a in ARMS}
    compare(root, i, arms)
    for a in ("D", "C"):
        folder = root / a / ("base-" + i)
        require(identity.digest(folder / "relinked") == arms[a]["hardware"]["model_sha256"] and
                (folder / "versions.json").read_bytes() ==
                (root / "S" / ("preflight-" + i) / "versions.json").read_bytes(),
                "base relink or toolchain changed")
    return dict(registration=SPEC, jobs=JOBS, sources=kit, designs=arms, checked=checks,
                python=platform.python_version(), component=component.read(root),
                inherited=binding.tested(root / "S", i, binding.sources()))


def shared(plan):
    return measure.encode(dict(plan, designs=portable(plan["designs"]), checked=plan["checked"]["tests"],
                               inherited=plan["inherited"]["tests"]))


def bind(root, create=False):
    if create:
        blank(root)
    separate(root)
    plans = {i: freeze(root, i) for i in INDEX}
    first, second = (shared(plans[i]) for i in INDEX)
    require(first == second, "lab controls or model inputs differ")
    pair = dict(shared=sha256(first).hexdigest(), jobs=len(JOBS),
                hashes={i: sha256(measure.encode(p)).hexdigest() for i, p in plans.items()})
    folder = root / "demand-plans"
    require(folder.resolve() == folder, "linked plan directory")
    if create:
        folder.mkdir()
    for name, record in {**plans, "pair": pair}.items():
        measure.receipt(folder / (name + ".json"), record, create)
    require({p.name for p in folder.iterdir()} == {"01.json", "02.json", "pair.json"}, "plan inventory")
    return plans, pair
