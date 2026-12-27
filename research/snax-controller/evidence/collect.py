"""Export path-independent timing arcs alongside the original local manifests.

Use only after the original campaign.py verify. No tool is launched here.
"""

import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(p):
    require(p.is_file() and p.resolve() == p, "expected ordinary file")
    with p.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def compact(entries):
    """Keep the start, then the type, delay, destination and optional net per arc."""
    paths = []
    for c in entries:
        chain = c["path"]
        first = point = chain[0]["from"]
        steps = []
        for step in chain:
            require(point == step["from"], "discontinuous path")
            point = step["to"]
            require(set(point) == {"cell", "port", "loc"}, "unexpected endpoint")
            row = [step["type"], step["delay"], point["cell"], point["port"], *point["loc"]]
            if row[0] == "routing":
                row.append(step["net"])
                del step["sources"]  # Same normalization as the registered timing reader.
            steps.append(row)
        paths.append([c["from"], c["to"], first, steps])
    return paths


def export(pre, out, dest):
    require(not any(dest.resolve().is_relative_to(source.resolve()) for source in (pre, out)),
            "keep exports outside both sealed directories")
    seal = json.loads((out / "sealed.json").read_bytes())
    require(not any(p.is_symlink() for p in out.rglob("*")), "linked output")
    expected = {str(p.relative_to(out)): digest(p) for p in out.rglob("*")
                if p.is_file() and p != out / "sealed.json"}
    require(seal == expected, "local measurement seal")
    require(digest(pre / "preflight.json") ==
            json.loads((out / "freeze.json").read_bytes())["preflight"], "wrong controls")
    controls = json.loads((pre / "preflight.json").read_bytes())
    require(all(digest(pre / k) == h for k, h in controls["files"].items()), "control bytes")
    record = json.loads((out / "results.json").read_bytes())
    paths = {}
    for arm in "AB":
        for seed in range(1, 6):
            key = f"{arm}/seed-{seed}/report.json"
            require(seal["01/" + key] == seal["02/" + key], "report drift")
            raw = json.loads((out / "01" / key).read_bytes())
            paths[arm + str(seed)] = compact(raw["critical_paths"])
            require(sha256(canonical(raw["critical_paths"])).hexdigest() ==
                    record["routes"]["01"][arm][seed-1]["paths_sha256"], "path digest mismatch")
    # One keyed entry per placement, shared only after comparing both raw reports.
    encoded = b"{\n" + b",\n".join(b"  " + canonical(k) + b": " + canonical(v)
                                   for k, v in paths.items()) + b"\n}\n"
    data = {p.name: p.read_bytes() for p in [pre / "preflight.json", out / "maps.json",
                                             out / "sealed.json", out / "results.json"]}
    data["paths.json"] = encoded
    require(not any(b"/home/" in b or b"/tmp/" in b for b in data.values()), "absolute path")
    dest.mkdir()
    for name, body in data.items():
        with (dest / name).open("xb") as f:
            f.write(body)
        print(digest(dest / name), name)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("preflight", type=Path)
    cli.add_argument("measurements", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    export(args.preflight.resolve(), args.measurements.resolve(), args.output.resolve())
