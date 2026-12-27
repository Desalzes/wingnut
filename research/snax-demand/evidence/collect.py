"""Export portable EXP-077 file commitments after campaign.py verify. Never dispatch.

Read the original lab in place to verify absolute executable paths and .rtlbinary.
Only the emitted JSON is relocatable. Its order follows the checked launch plan.
These commitments identify recorded jobs without attesting wall-clock chronology.
"""

import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
LABS = ("01", "02")
ARMS = ("D", "C", "S")
GAPS = (0, 1, 4, 16)
TOP = "snax_cluster/target/snitch_cluster/generated/snax_alu/snax_alu_wrapper.sv"
ELF = "snax_cluster/target/snitch_cluster/sw/apps/wingnut-stream/build/wingnut-stream.elf"


def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def commitment(value):
    return sha256(encode(value)).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def regular(path):
    require(path.is_file() and path.resolve() == path and path.stat().st_nlink == 1,
            f"not an independent regular file: {path}")


def digest(path):
    regular(path)
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read(path, expected=None):
    regular(path)
    raw = path.read_bytes()
    require(expected is None or sha256(raw).hexdigest() == expected, f"receipt mismatch: {path}")
    value = json.loads(raw)
    require(raw == encode(value), f"noncanonical receipt: {path}")
    return value


def rows():
    for fault in ("first", "last"):
        for arm in ARMS:
            yield [f"illegal-{fault}-{arm}", arm, 0, False, fault]
    for gap in (0, 16):
        for arm in ARMS:
            yield [f"trace-{gap}-{arm}", arm, gap, True, None]
    for gap in GAPS:
        for rep, order in enumerate(("DCS", "SCD")):
            for arm in order:
                yield [f"gap-{gap}-{arm}-{rep}", arm, gap, False, None]


def reference(job):
    name, arm, gap, traced, fault = job
    return name if traced or fault else f"gap-{gap}-{arm}-0"


def binding(root, lab, plan, pair, spec):
    """Check path-dependent executables locally. Export selected stable inputs only."""
    models, arms = set(), {}
    for a in ARMS:
        design = plan["designs"][a]
        h = design["hardware"]
        work = root / a / f"design-{lab}"
        require(read(work / "pack-started.json") == dict(arm=a, index=lab, pair=pair), "start marker")
        model = root / a / f"driver-{lab}/snitch-drain.vlt"
        require(digest(model) == design["driver"]["model_sha256"], "driver")
        models.add(design["driver"]["model_sha256"])
        require(h["snax"] == spec["snax_revision"] and
                digest(work / ELF) == h["linked"]["elf_sha256"] == spec["elf_sha256"] and
                h["linked"]["load_sha256"] == spec["load_sha256"], "program")
        s = h["structure"]
        top = digest(work / TOP)
        expected = (s["attachment"]["installed"][TOP] if a == "S" else
                    design["installation"]["installed"])
        require(top == expected, "installed top")
        arms[a] = dict(top=top, queues=s["verilator"]["queues"],
                       tile=s["attachment"]["tile_sha256"], geometry=s["geometry"])
        if a != "S":
            require(s["arm"] == design["installation"]["arm"] == a and
                    s["attachment"]["chain"] is (a == "C"), "wrong direct arm")
            arms[a]["installation"] = design["installation"]
    require(len(models) == 3, "duplicate driver")
    bench = plan["component"]
    return dict(arms=arms, tests=plan["checked"]["tests"], inherited=plan["inherited"]["tests"],
                component={k: bench[k] for k in ("accepted", "faults", "installer_rejections")},
                sources=plan["sources"])


def inventory(folder):
    files = {}
    for p in folder.rglob("*"):
        if p == folder / "receipt.json" or p == folder / "logs":
            continue
        files[p.relative_to(folder).as_posix()] = digest(p)
    return files


def captures(root, lab, pair, verified, spec):
    pin = pair["hashes"][lab]
    plan = read(root / f"demand-plans/{lab}.json", pin)
    batch = root / f"batch-{lab}"
    summary = read(batch / "summary.json")
    jobs = list(rows())
    names = {r[0] for r in jobs}
    require(encode(plan["jobs"]) == encode(jobs) and plan["registration"] ==
            verified["registration"] == digest(HERE.parent / "protocol.json") and
            set(verified["observations"]) == {reference(r) for r in jobs} and
            summary["plan"] == pin and set(summary["receipts"]) == names == set(verified["jobs"])
            and {p.name for p in batch.iterdir()} == names | {"summary.json"}, "plan or jobs")
    stable = binding(root, lab, plan, pair, spec)
    runs, inventories = [], {}
    for job in jobs:
        name, a, gap, traced, fault = job
        folder = batch / name
        rec = read(folder / "receipt.json", summary["receipts"][name])
        require(set(rec) == {"job", "argv", "files", "result", "ports", "freeze_sha256"},
                f"receipt fields: {name}")
        model = root / a / f"driver-{lab}/snitch-drain.vlt"
        app = root / a / f"design-{lab}" / ELF
        argv = [str(model), str(app)] + ([] if traced else ["--disable-tracing"]) + [f"+wn_gap={gap}"]
        require(encode(rec["job"]) == encode(job) and rec["argv"] == argv and
                rec["freeze_sha256"] == pin, f"dispatch: {name}")
        files = inventory(folder)
        require(files == rec["files"] and files["host.bin"] ==
                plan["designs"]["S"]["inputs"][fault or "legal"][1], f"raw capture: {name}")
        require(files.pop("logs/.rtlbinary") == sha256(f"{app}\n".encode()).hexdigest(), "ELF pointer")
        item = dict(job=job, files=files, result=rec["result"])
        ref = reference(job)
        obs = dict(result=rec["result"], ports=rec["ports"])
        require(commitment(item) == verified["jobs"][name] and
                encode(obs) == encode(verified["observations"][ref]) and
                inventories.setdefault(ref, files) == files, f"capture or reset drift: {name}")
        runs.append(dict(lab=lab, name=name, sha256=commitment(dict(item, lab=lab, ports=rec["ports"]))))
    return stable, inventories, runs


def collect(root, verified):
    require(encode(verified) == (HERE / "verified.json").read_bytes(), "different verify output")
    pair = read(root / "demand-plans/pair.json")
    require(pair["jobs"] == 36 and set(pair["hashes"]) == set(LABS), "missing build")
    spec = json.loads((HERE.parent / "protocol.json").read_bytes())
    first, second = [captures(root, lab, pair, verified, spec) for lab in LABS]
    require(encode(first[:2]) == encode(second[:2]), "build mismatch")
    return dict(inputs=first[0], files=first[1], runs=first[2] + second[2])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("verified", type=Path, help="canonical stdout of campaign.py verify")
    args = parser.parse_args()
    sys.stdout.buffer.write(encode(collect(args.root.resolve(), read(args.verified.resolve()))))
