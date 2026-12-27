"""Build and validate the RTL controls for a fresh EXP-075 campaign."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import resource
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import faults
import jobs
import readback
import source
from source import HERE, SPEC, digest, encode, pin, require, write

SUITE = "7ad57b99015f9c48d2171e55bb6c1bb3466ae52ee653f62c142fef4434c79d7e"
WARNINGS = "75e1e3d96d56cc27eff82f7033dc512e2901fc6cbc1a7acccd3696c06c2419de"
GUARD = "0f916f295b5577697129dc4b83d6abbf97919cf73df9310560b5983429e22b55"
RECOVERY = "16c621ebe224356b0c095557a120e6698aea44edfd9893555926f929bbfd5eea"
LABS = SPEC["builds"]
VARIANTS = SPEC["designs"]


def tools(suite):
    pins = json.loads(pin(HERE / "suite.json", SUITE))
    for item, expected in pins.items():
        path = suite / item
        if item.endswith("/"):
            files = {str(p.relative_to(suite)): digest(p) for p in path.rglob("*")
                     if p.is_file() and not p.is_symlink()}
            actual = sha256(encode(files)).hexdigest()
        else:
            actual = digest(path)
        require(actual == expected, "tool change: " + item)
    require(pins["share/yosys/plugins/slang.so"] == SPEC["slang_sha256"], "slang plugin")
    return SUITE


def kit():
    """Measurement sources only. Public reports and Markdown guides may follow."""
    paths = [p for p in HERE.rglob("*") if p.is_file() and
             not set(p.relative_to(HERE).parts) & {"__pycache__", "evidence"} and
             (p.name == "PROTOCOL.md" or p.suffix != ".md")]
    paths += [source.STREAM / k for k in ("protocol.json", "host.py", "rtl/wn_attachment.sv",
                                         "rtl/wrapper_body.svh")]
    paths += [source.PACK / k for k in ("protocol.json", "packer/wn_packer.sv",
                                       "packer/wrapper_body.svh")]
    for line in (HERE / "recover/kit.sha256").read_text().splitlines():
        h, k = line.split()
        p = (source.STREAM / k).resolve()
        require(p.is_relative_to(source.STREAM) and digest(p) == h, "recovery dependency")
        paths.append(p)
    return {str(p.relative_to(HERE.parent)): digest(p) for p in sorted(set(paths))}


def command(folder, stem, argv, timeout, allowed=(0,)):
    """Keep argv, output and exit status, including failed launches."""
    argv = list(map(str, argv))
    write(folder / (stem + ".argv"), encode(argv))
    with (folder / (stem + ".log")).open("xb") as log:
        proc = subprocess.run(argv, cwd=folder, stdin=subprocess.DEVNULL,
                              stdout=log, stderr=subprocess.STDOUT, timeout=timeout,
                              env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "TZ": "UTC",
                                   "HOME": str(folder.resolve())})
    write(folder / (stem + ".exit"), f"{proc.returncode}\n".encode())
    require(proc.returncode in allowed, f"{folder}/{stem}.log (exit {proc.returncode})")
    return proc.returncode


def guard(directory):
    report = json.loads(pin(directory / "control.json", GUARD))
    for filename, h in report["sha256"].items():
        pin((HERE if filename == "types.sv" else HERE / "control") / filename, h)
    for name, case in report["cases"].items():
        d = directory / name
        pin(d / "scratch.sv", case["scratch_sha256"])
        lines = (d / "run.log").read_text().splitlines()
        expected = case["observed"]
        require((d / "build.status").read_text() == "0\n" and
                (d / "run.status").read_text() == str(case["status"]) + "\n", "guard status")
        if name == "clean":
            require(lines[0] == expected and digest(HERE / "scratch.sv") ==
                    case["scratch_sha256"], "wrong clean store")
        else:
            require(lines[0].endswith(": " + expected) and "%Fatal:" in lines[0] and
                    not any("PASS" in s for s in lines), "wrong guard failure")
    return GUARD


def compile_rtl(folder, suite, record):
    flags = ["-DWN_PACKER"] if record["variant"] == "B" else []
    command(folder, "slang", [suite / "bin/slang", "--top", "wn_shell", "--single-unit",
                               "-DSYNTHESIS", *flags, *record["sources"]], 60)
    require("Build succeeded: 0 errors, 0 warnings" in (folder / "slang.log").read_text(), "lint")
    for name in ("tb.sv", "observe.svh"):
        write(folder / name, (HERE / name).read_bytes())
    write(folder / "program.txt", jobs.program(record["variant"]))
    command(folder, "build", [suite / "bin/verilator", "--binary", "-j", "2", "--top-module",
                              "tb", "-sv", "--timing", "-Wno-fatal", "-DWN_MONITOR",
                              *flags, *record["sources"], "tb.sv"], 240)
    messages = [s for s in (folder / "build.log").read_bytes().splitlines(keepends=True)
                if s.startswith((b"%Warning", b"%Error"))]
    require(len(messages) == 42 and sha256(b"".join(messages)).hexdigest() == WARNINGS,
            "unexpected RTL diagnostics")
    command(folder, "sim", ["obj_dir/Vtb"], 180)


def rtl(folder, variant):
    obs = readback.verify(folder, variant, True)
    edges = obs["host"]["edges"]
    require((folder / "sim.log").read_text().splitlines()[0] ==
            f"PASS host script ({edges} edges)" and (folder / "sim.exit").read_bytes() == b"0\n",
            "RTL simulator exit")
    return obs


def file_set(folder):
    return {str(p.relative_to(folder)): digest(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def preflight(out, suite, guards, labs):
    require(len(labs) == 2 and not out.exists() and not out.is_relative_to(HERE.parents[1])
            and not out.is_relative_to(suite), "use a fresh external directory")
    before = dict(kit=kit(), suite=tools(suite), guard=guard(guards))
    for rel in ("receipt.json", "rtl/header.svh", *("rtl/" + n for n in source.GENERATED)):
        require(not (labs[0][0] / rel).samefile(labs[1][0] / rel), "shared generator output")
    require(not labs[0][1].samefile(labs[1][1]), "shared table export")
    out.mkdir()
    reference = {}
    for idx, (generated, table) in zip(LABS, labs, strict=True):
        lab = out / idx
        lab.mkdir()
        command(lab, "recovery", [sys.executable, "-IB", HERE / "recover/check.py",
                                  "verify", generated], 90)
        pin(generated / "receipt.json", RECOVERY)
        records = {}
        for variant in VARIANTS:
            folder = lab / variant
            record = source.stage(generated, table, variant, suite, folder)
            compile_rtl(folder, suite, record)
            obs = rtl(folder, variant)
            if variant == "B":
                raw = (lab / "A/internal.log").read_bytes()
                require((folder / "internal.log").read_bytes().startswith(raw), "bypass drift")
                mutations = faults.controls(folder)
                require(len(mutations) == 12, "negative controls")
                write(lab / "mutations.json", encode(mutations))
            records[variant] = dict(inputs=record, observations=obs, program=digest(folder / "program.txt"))
            print("checked RTL", idx, variant, file=sys.stderr, flush=True)
        if not reference:
            reference = records
        require(reference == records and before["kit"] == kit(), "build drift")
    require(before["suite"] == tools(suite) and before["guard"] == guard(guards), "tool drift")
    manifest = dict(**before, builds=reference, recovery=RECOVERY, warnings=WARNINGS, files=file_set(out))
    write(out / "preflight.json", encode(manifest))
    return digest(out / "preflight.json")


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("out", "suite", "guards", "generated1", "table1", "generated2", "table2"):
        parser.add_argument(name, type=Path)
    a = parser.parse_args()
    pairs = [(g.resolve(), t.resolve()) for g, t in [(a.generated1, a.table1), (a.generated2, a.table2)]]
    print(preflight(a.out.resolve(), a.suite.resolve(), a.guards.resolve(), pairs))
