"""Freeze the EXP-075 inputs, then map, route and verify the fixed matrix once."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import resource
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import faults
import jobs
import mapping
import placement
import preflight as rtl
from ram.model import unique
import source
from source import HERE, SPEC, digest, encode, pin, require, write

CASES = [(lab, v) for lab in rtl.LABS for v in rtl.VARIANTS]


def read(path):
    data = json.loads(path.read_bytes(), object_pairs_hook=unique)
    require(encode(data) == path.read_bytes(), "noncanonical " + path.name)
    return data


def check_files(folder, expected, exact=False):
    for name in expected:
        path = folder / name
        require(name == str(path.relative_to(folder)) and ".." not in Path(name).parts
                and path.resolve().is_relative_to(folder.resolve()), "outside capture")
    if exact:
        require(rtl.file_set(folder) == expected, f"inventory {folder}")
    else:
        for name, h in expected.items():
            require(digest(folder / name) == h, f"modified {name}")


def originals(v, suite):
    pins = SPEC["pinned_rtl"]
    hashes = {"types.sv": digest(HERE / "types.sv")}
    for key in (*source.GENERATED, "ternary_tile.v", "wn_attachment.sv"):
        hashes[key] = pins[key]
    if v == "B":
        hashes["wn_packer.sv"] = pins["wn_packer.sv"]
    hashes["snax_alu_wrapper.sv"] = pins[v]
    for key in ("scratch.sv", "shell.sv"):
        hashes[key] = digest(HERE / key)
    names = list(hashes)
    hashes["pins.lpf"] = sha256(source.constraints(suite)).hexdigest()
    return dict(variant=v, protocol=source.PROTOCOL, sources=names, sha256=hashes)


def plan(pre, suite):
    """Bind the apparatus and reconstruct the checks from the captured RTL."""
    p = pre / "preflight.json"
    h = digest(p)
    data = read(p)
    check_files(pre, {**data["files"], "preflight.json": h}, exact=True)
    require(data["kit"] == rtl.kit() and data["suite"] == rtl.tools(suite)
            and data["guard"] == rtl.GUARD and data["recovery"] == rtl.RECOVERY
            and data["warnings"] == rtl.WARNINGS and sorted(data["builds"]) == rtl.VARIANTS,
            "preflight provenance")
    designs = {}
    for lab, v in CASES:
        ref, folder = data["builds"][v], pre / lab / v
        inputs = originals(v, suite)
        require(ref["inputs"] == read(folder / "sources.json") == inputs, "staged inputs")
        check_files(folder, inputs["sha256"])
        pin(folder / "tb.sv", digest(HERE / "tb.sv"))
        pin(folder / "observe.svh", digest(HERE / "observe.svh"))
        require(pin(folder / "program.txt", ref["program"]) == jobs.program(v), "program")
        for name in ("slang", "build", "sim"):
            require((folder / (name + ".exit")).read_bytes() == b"0\n", name + " status")
        require(encode(rtl.rtl(folder, v)) == encode(ref["observations"]), "RTL observation drift")
        if v == "B":
            require((folder.parent / "recovery.exit").read_bytes() == b"0\n" and
                    (folder / "internal.log").read_bytes().startswith(
                        (folder.parent / "A/internal.log").read_bytes()), "control parity")
            hits = faults.controls(folder)
            require(len(hits) == 12 and read(folder.parent / "mutations.json") == hits, "mutations")
        designs[v] = dict(reference=ref, commands=mapping.commands(suite, inputs))
    return dict(protocol=source.PROTOCOL, preflight=h, kit=data["kit"], suite=data["suite"],
                order=CASES, designs=designs, routing=[placement.argv(suite, s) for s in placement.SEEDS])


def staged(pre, out, locked, create):
    """Transfer only byte-pinned sources, constraints and the common test driver."""
    for lab, v in CASES:
        folder = out / lab / v
        if create:
            folder.mkdir(parents=True)
        ref = locked["designs"][v]["reference"]
        expected = dict(ref["inputs"]["sha256"],
                        **{"tb.sv": digest(HERE / "tb.sv"), "program.txt": ref["program"]})
        if create:
            for name, h in expected.items():
                write(folder / name, pin(pre / lab / v / name, h))
        check_files(folder, expected, create)


def maps(out, suite, locked, launch):
    records = {k: {} for k in rtl.LABS}
    for lab, v in CASES:
        folder = out / lab / v
        design = locked["designs"][v]
        if launch:
            print("starting map", lab, v, file=sys.stderr, flush=True)
            mapping.run(folder, suite, design["commands"])
        result = mapping.inspect(folder, suite, design["reference"])
        if lab == rtl.LABS[1]:
            a = records[rtl.LABS[0]][v]
            for key in ("raw", "memory", "logic_sha256", "host", "cells_sha256"):
                require(a[key] == result[key], "mapping drift " + key)
        records[lab][v] = result
        if launch:
            print("checked map", lab, v, file=sys.stderr, flush=True)
    return records


def finish(out, suite, locked, pre):
    staged(pre, out, locked, False)
    require(locked["kit"] == rtl.kit() and locked["suite"] == rtl.tools(suite)
            and digest(pre / "preflight.json") == locked["preflight"], "apparatus drift")
    require((out / "freeze.json").read_bytes() == encode(locked), "freeze drift")


def campaign(action, pre, suite, out):
    require(action in ("freeze", "map", "route", "verify"), "stage")
    require(not any(out.is_relative_to(root) for root in (HERE.parents[1], pre, suite))
            and not any(root.is_relative_to(out) for root in (HERE.parents[1], pre, suite)),
            "use a separate external directory")
    locked = plan(pre, suite)
    if action == "freeze":
        out.mkdir()
        staged(pre, out, locked, True)
        write(out / "freeze.json", encode(locked))
        finish(out, suite, locked, pre)
        write(out / "inputs.json", encode(rtl.file_set(out)))
        return digest(out / "inputs.json")

    finish(out, suite, locked, pre)
    first = read(out / "inputs.json")
    first["inputs.json"] = digest(out / "inputs.json")
    check_files(out, first, action == "map")
    if action == "map":
        write(out / "map.started", encode(first["inputs.json"]))
        records = maps(out, suite, locked, True)
        finish(out, suite, locked, pre)
        check_files(out, first)
        write(out / "maps.json", encode(dict(records=records, files=rtl.file_set(out))))
        return digest(out / "maps.json")

    require(read(out / "map.started") == first["inputs.json"], "mapping freeze")
    mapped = read(out / "maps.json")
    bound = dict(mapped["files"], **{"maps.json": digest(out / "maps.json")})
    check_files(out, bound, action == "route")
    records = maps(out, suite, locked, False)
    require(encode(records) == encode(mapped["records"]), "mapping receipt")
    if action == "route":
        write(out / "route.started", encode(bound["maps.json"]))
    require(read(out / "route.started") == bound["maps.json"], "routing freeze")
    lpf = originals("A", suite)["sha256"]["pins.lpf"]
    result = placement.matrix(out, suite, records, lpf, action == "route")
    finish(out, suite, locked, pre)
    check_files(out, bound)
    if action == "route":
        write(out / "results.json", encode(result))
        write(out / "sealed.json", encode(rtl.file_set(out)))
    require(encode(result) == (out / "results.json").read_bytes(), "decision drift")
    sealed = read(out / "sealed.json")
    check_files(out, {**sealed, "sealed.json": digest(out / "sealed.json")}, exact=True)
    return dict(outcome=result["grade"]["outcome"], results=digest(out / "results.json"),
                seal=digest(out / "sealed.json"))


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("freeze", "map", "route", "verify"))
    for name in ("preflight", "suite", "out"):
        parser.add_argument(name, type=Path)
    a = parser.parse_args()
    outcome = campaign(a.stage, a.preflight.resolve(), a.suite.resolve(), a.out.resolve())
    sys.stdout.buffer.write(encode(outcome))
