"""Build a separate testbench from the stock Verilator source list."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from port import generate


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(source, out, depth, jobs, observer=None):
    protocol = json.loads(Path(__file__).with_name("protocol.json").read_text())
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    if head != protocol["source"] or digest(source / "cfg/default.json") != protocol["config_sha256"]:
        raise ValueError("Use the registered Snitch checkout and default configuration")
    subprocess.run(["git", "diff", "--exit-code", "HEAD", "--", "hw", "cfg", "target/sim",
                    "make", "Bender.lock", "Bender.yml", "Makefile"], cwd=source, check=True)
    sim = source / "target/sim"
    tb = sim / "tb"
    work = sim / "build/work"
    source_list = sim / "build/work-vlt/verilator.f"
    if (source / "cfg/lru.json").resolve() != source / "cfg/default.json":
        raise ValueError("Build the stock model with CFG_OVERRIDE=cfg/default.json first")
    paths = source_list.read_text().splitlines()
    original = tb / "tb_memory_axi.sv"
    if paths.count(str(original)) != 1:
        raise ValueError("Expected exactly one backing store in the Verilator source list")
    out.mkdir(parents=True)
    overlay = out / original.name
    generate(original, overlay, depth)
    paths[paths.index(str(original))] = str(overlay)
    if observer is not None:
        # Use a separate build for passive observation. Keep the recorded
        # source beside the executable, independent of later working edits.
        probe = out / "observe.sv"
        probe.write_bytes(observer.read_bytes())
        paths.append(str(probe))
    filelist = out / "verilator.f"
    filelist.write_text("\n".join(paths) + "\n")

    # Match the upstream simulation build, including its warning policy.
    binary = out / "snitch_cluster_bin.vlt"
    command = [
        "verilator", "-f", filelist, "--timing", "--timescale", "1ns/1ps", "--no-assert-case",
        "-Wno-BLKANDNBLK", "-Wno-LITENDIAN", "-Wno-CASEINCOMPLETE", "-Wno-CMPCONST",
        "-Wno-WIDTH", "-Wno-WIDTHCONCAT", "-Wno-UNSIGNED", "-Wno-UNOPTFLAT", "-Wno-fatal",
        "--unroll-count", "1024", "--threads", "1", "--Mdir", out,
        "-CFLAGS", "-std=c++20", "-CFLAGS", f"-I{work}/include", "-CFLAGS", f"-I{tb}",
        "-j", str(jobs), "-o", binary, "--cc", "--exe", "--build", "--top-module", "testharness",
        tb / "ipc.cc", tb / "common_lib.cc", source / "hw/generated/bootdata.cc",
        tb / "verilator_lib.cc", tb / "tb_bin.cc", work / "lib/libfesvr.a",
    ]
    (out / "command.json").write_text(json.dumps(list(map(str, command)), indent=2) + "\n")
    with (out / "compile.log").open("x") as log:
        subprocess.run(command, cwd=source, stdout=log, stderr=subprocess.STDOUT, check=True)
    record = {"depth": depth, "revision": head, "overlay_sha256": digest(overlay),
              "binary_sha256": digest(binary), "base_list_sha256": digest(source_list),
              "verilator": subprocess.check_output(["verilator", "--version"], text=True).strip()}
    if observer is not None:
        record["observer_sha256"] = digest(probe)
    (out / "model.json").write_text(json.dumps(record, indent=2) + "\n")
    print(record, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--depth", type=int, choices=(1, 32), required=True)
    parser.add_argument("--jobs", type=int, choices=(1, 2), default=2)
    parser.add_argument("--observer", type=Path, help="Add observe.sv to a separate diagnostic build")
    args = parser.parse_args()
    build(args.source.resolve(), args.out.resolve(), args.depth, args.jobs, args.observer)
