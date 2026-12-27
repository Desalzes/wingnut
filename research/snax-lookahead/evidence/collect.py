"""Export path-free capture digests after replicate.py verify. Never launch a job."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys


def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    require(path.is_file() and not path.is_symlink(), f"not a regular file: {path}")
    return sha256(path.read_bytes()).hexdigest()


def read(path, expected):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == expected, f"manifest mismatch: {path}")
    value = json.loads(data)
    require(encode(value) == data, f"noncanonical receipt: {path}")
    return value


def captures(root, lab, plan_hash, verified):
    plan = read(root / "lookahead-plans" / f"{lab}.json", plan_hash)
    batch = root / f"batch-{lab}"
    app = (root / f"design-{lab}" / "snax_cluster/target/snitch_cluster/sw/apps"
           / "wingnut-stream/build/wingnut-stream.elf")
    model = root / f"driver-{lab}" / "snitch-drain.vlt"
    spec = json.loads((Path(__file__).resolve().parents[1] / "protocol.json").read_bytes())
    require(digest(app) == spec["elf_sha256"], "wrong ELF")
    summary = json.loads((batch / "summary.json").read_bytes())
    rows = plan["parent"]["jobs"]
    names = {row[0] for row in rows}
    require(len(names) == len(rows) == 24 and names == set(verified["jobs"]) ==
            set(summary["receipts"]) and summary["plan"] == plan_hash and
            {p.name for p in batch.iterdir()} == names | {"summary.json"}, "wrong matrix")
    files = {}
    for job in rows:
        name, mode, gap, traced, fault = job
        folder = batch / name
        rec = read(folder / "receipt.json", summary["receipts"][name])
        argv = [str(model), str(app)] + ([] if traced else ["--disable-tracing"]) + [f"+wn_gap={gap}"]
        require(rec["job"] == job and rec["argv"] == argv and
                rec["freeze_sha256"] == plan_hash, f"plan mismatch: {name}")
        inventory = {p.relative_to(folder).as_posix(): digest(p)
                     for p in folder.rglob("*") if p != folder / "receipt.json" and not p.is_dir()}
        require(inventory == rec["files"] and inventory["host.bin"] ==
                plan["parent"]["inputs"][fault or "legal"][mode], f"raw capture mismatch: {name}")
        require((folder / "logs/.rtlbinary").read_bytes() == f"{app}\n".encode(), "ELF path")
        del inventory["logs/.rtlbinary"]
        item = dict(files=inventory, job=job, result=rec["result"])
        require(sha256(encode(item)).hexdigest() == verified["jobs"][name], f"job digest: {name}")
        key = f"gap-{gap}-{mode}-0" if name.startswith("gap-") else name
        require(encode(rec["result"]) == encode(verified["observations"][key]) and
                files.setdefault(key, inventory) == inventory, f"reset drift: {name}")
    return files


def collect(root, verified):
    pair = json.loads((root / "lookahead-plans/pair.json").read_bytes())
    first, second = [captures(root, i, pair["hashes"][i], verified) for i in ("01", "02")]
    require(first == second and len(first) == 16, "different builds")
    return first


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("verified", type=Path, help="stdout from replicate.py verify")
    args = parser.parse_args()
    sys.stdout.buffer.write(encode(collect(args.root.resolve(), json.loads(args.verified.read_bytes()))))
