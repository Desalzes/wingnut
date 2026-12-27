"""Standalone synthetic control. Read one packed wrapper and its generated CSR source."""
import argparse
from pathlib import Path
import random
import re
import resource
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import install


def vectors(path):
    rng = random.Random(77)
    words = []
    sums = [0] * 256
    for _ in range(64):
        xs = [rng.randrange(-128, 128) for _ in range(4)]
        words.append(int.from_bytes(bytes(x & 255 for x in xs), "little"))
        masks = bytearray()
        for row in range(256):
            mask = 0
            for i, x in enumerate(xs):
                trit = rng.randrange(-1, 2)
                sums[row] += x * trit
                if trit:
                    mask |= 1 << (i if trit > 0 else 4+i)
            masks.append(mask)
        words.extend(int.from_bytes(masks[i:i+8], "little") for i in range(0, 256, 8))
    for name, values in (("expected", sums), ("operands", words)):
        (path / (name+".hex")).write_text("".join(f"{x % 2**64:016x}\n" for x in values))


def component(top, manager, suite, out, arm):
    out.mkdir()
    (out / "wrapper.sv").write_bytes(install.convert(top, arm))
    (out / "manager.sv").write_bytes(manager)
    cmd = [suite / "bin/verilator", "--binary", "--timing", "-Wno-fatal", "--top-module", "tb_direct",
           "-j", "1", HERE / "tb_direct.sv", "wrapper.sv", "manager.sv"]
    with (out / "build.log").open("wb") as log:
        subprocess.run(cmd, cwd=out, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=180)
    # Retain width and case diagnostics only inside the pinned generated tile.
    lines = (out / "wrapper.sv").read_text().splitlines()
    first = next(i for i, l in enumerate(lines, 1) if l.startswith("module ternary_tile("))
    last = lines.index("endmodule", first) + 1
    for line in (out / "build.log").read_text().splitlines():
        if line.startswith("%Warning"):
            warning = re.match(r"%Warning-(?:WIDTHEXPAND|WIDTHTRUNC|CASEOVERLAP): wrapper.sv:(\d+):", line)
            if not warning or not first < int(warning[1]) < last:
                raise RuntimeError(line)
    faults = ["spatial", "count", "address", "stride", "mode", "early", "missing", "ack"]
    for fault in ["none", "payload", *faults]:
        run = out / fault
        (run / "logs").mkdir(parents=True)
        vectors(run)
        proc = subprocess.run([out / "obj_dir/Vtb_direct", "+fault="+fault, f"+chain={int(arm=='C')}"],
                              cwd=run, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20)
        (run / "run.log").write_bytes(proc.stdout)
        (run / "exit").write_text(str(proc.returncode)+"\n")
        want = {"none": b"PASS direct component", "payload": b"input reply"}.get(
            fault, b"invalid mode, status or reconfiguration")
        if (proc.returncode == 0) != (fault == "none") or want not in proc.stdout:
            raise RuntimeError(f"unexpected outcome in {run}")
        print(arm, fault, "accepted" if fault == "none" else "rejected", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packed", type=Path, help="EXP-074 lab after packer installation")
    parser.add_argument("suite", type=Path)
    parser.add_argument("output", type=Path, help="fresh output directory")
    args = parser.parse_args()
    suite, output = args.suite.resolve(), args.output.resolve()
    install.require((suite / "VERSION").read_text().strip() == "20261216", "suite")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    top = (args.packed / install.TOP).read_bytes()
    manager = (args.packed / install.MANAGER).read_bytes()
    install.require(install.digest(manager) == install.RETAIN[install.MANAGER], "manager")
    output.mkdir()
    for arm in ("D", "C"):
        component(top, manager, suite, output / arm, arm)
