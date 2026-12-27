"""Read one completed stock ALU run. Requires the outer command to return normally."""

import argparse
import hashlib
from pathlib import Path
import re
import subprocess


def require(ok, message):
    if not ok:
        raise ValueError(message)


def vectors(text):
    settings = re.findall(r"uint64_t\s+(\w+)\s*=\s*(\d+);", text)
    require(settings == [("MODE", "0"), ("DATA_LEN", "100"), ("LOOP_ITER", "25")],
            "wrong stock settings")
    arrays = re.findall(r"uint64_t\s+(\w+)\[100\]\s*=\s*\{([^{}]+)\};", text)
    require([k for k, _ in arrays] == ["A", "B", "OUT"], "unexpected arrays")
    values = []
    for key, body in arrays:
        require(re.fullmatch(r"(?:\s*\d+\s*,){100}\s*", body), f"invalid {key}")
        values.append([int(x) for x in body.strip().rstrip(",").split(",")])
    a, b, out = values
    require(all(0 <= x < 100 for x in a + b), "out-of-range inputs")
    require(out == [x + y for x, y in zip(a, b, strict=True)], "incorrect golden sums")


def report(run, model, elf):
    require((run / "status").read_text() == "0\n", "failed or incomplete command")
    expected = (f"Run test {elf}\n$ {model} {elf}\n{elf} test passed\n"
                "==== Test summary  ====\nAll tests passed!\n")
    require((run / "wrapper.txt").read_text() == expected, "unexpected wrapper transcript")
    require((run / "logs/.rtlbinary").read_text() == f"{elf}\n", "ELF path mismatch")
    log = (run / "sim.txt").read_text()
    require(log.endswith("\n"), "truncated simulator output")
    fatal = r"\[FAILURE\]|%Error|%Fatal|Assertion failed|^Error:|^Fatal:|Traceback |Segmentation fault"
    require(not re.search(fatal, log, re.I | re.M), "simulator error")
    lines = [s.strip() for s in log.splitlines()
             if s.strip().startswith(("Accelerator", "Number of errors"))]
    require(len(lines) == 3 and lines[0] == "Accelerator Done!" and
            lines[2] == "Number of errors: 0", "missing, duplicate or failed ALU check")
    counter = re.fullmatch(r"Accelerator Cycles: ([1-9][0-9]*)", lines[1])
    require(counter and 25 <= int(counter[1]) < 2**31, "unexpected ALU counter")


def exit_store(lines, address):
    """The last retired tohost store must report success, even if the wrapper exited 0."""
    require(address > 0 and address % 4 == 0, "invalid tohost address")
    writes = []
    for line in lines:
        require(line.endswith("\n"), "truncated hart trace")
        if "'is_store': 0x1," not in line:
            continue
        pairs = re.findall(r"'([a-z0-9_]+)': (0x[0-9a-f]+)", line)
        row = {k: int(v, 16) for k, v in pairs}
        require(len(row) == len(pairs), "duplicate trace fields")
        if row["source"] or row["stall"] or row["exception"] or row["alu_result"] != address:
            continue
        insn = re.search(r" DASM\(([0-9a-f]+)\)", line)
        require(insn and int(insn[1], 16) & 0x707f == 0x2023, "unexpected tohost access")
        writes.append(row["gpr_rdata_1"])
    require(writes and writes[-1] == 1 and all(x % 2 == 0 for x in writes[:-1]),
            "missing, duplicate or nonzero exit")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    lab = parser.parse_args().lab.resolve(strict=True)
    target = lab / "snax_cluster/target/snitch_cluster"
    model = target / "bin/snitch_cluster.vlt"
    app = target / "sw/apps/snax-alu"
    elf = app / "build/snax-alu.elf"
    header = app / "data/data.h"
    run = lab / "run"
    report(run, model, elf)
    vectors(header.read_text())
    harts = [run / f"logs/trace_chip_00_hart_{i:05d}.dasm" for i in range(2)]
    require(sorted((run / "logs").glob("trace_chip*_hart*.dasm")) == harts and
            all(p.stat().st_size for p in harts), "unexpected hart traces")
    symbols = subprocess.check_output(["readelf", "-Ws", elf], text=True)
    address, = [int(row.split()[1], 16) for row in symbols.splitlines()
                if row.endswith(" tohost") and " UND " not in row]
    with harts[0].open() as stream:
        exit_store(stream, address)
    for path in [model, elf, header, run / "sim.txt", run / "wrapper.txt", *harts]:
        with path.open("rb") as stream:
            print(hashlib.file_digest(stream, "sha256").hexdigest(), " ", path.relative_to(lab), sep="")


if __name__ == "__main__":
    main()
