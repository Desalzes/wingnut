"""Read one completed stock ALU run. Requires the outer command to return normally."""

import argparse
import hashlib
from pathlib import Path
import re
import sys

# -I omits the script directory. Import only the sibling reader.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import linked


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
    return dict(A=a, B=b, OUT=out, MODE=[0], DATA_LEN=[100], LOOP_ITER=[25])


def report(run, model, elf):
    require((run / "status").read_text() == "0\n", "failed or incomplete command")
    expected = (f"Run test {elf}\n$ {model} {elf}\n{elf} test passed\n"
                "==== Test summary  ====\nAll tests passed!\n")
    require((run / "wrapper.txt").read_text() == expected, "unexpected wrapper transcript")
    require((run / "logs/.rtlbinary").read_text() == f"{elf}\n", "ELF path mismatch")
    log = (run / "sim.txt").read_text()
    require(log.endswith("\n"), "truncated simulator output")
    fatal = r"\[FAILURE\]|%Error|%Fatal|Assertion failed|^Error:|^Fatal:|Traceback |Segmentation fault"
    fatal += r"|\b(?:timeout|timed out|interrupt(?:ed|ion)?|killed|aborted|terminated)\b"
    fatal += r"|\b(?:SIG(?:INT|TERM|KILL|ABRT|SEGV|BUS|ILL|FPE)|signal\s+\d+)\b"
    require(not re.search(fatal, log, re.I | re.M), "simulator error or interruption")
    lines = [s.strip() for s in log.splitlines()
             if s.strip().startswith(("Accelerator", "Number of errors"))]
    require(len(lines) == 3 and lines[0] == "Accelerator Done!" and
            lines[2] == "Number of errors: 0", "missing, duplicate or failed ALU check")
    counter = re.fullmatch(r"Accelerator Cycles: ([1-9][0-9]*)", lines[1])
    require(counter and 25 <= int(counter[1]) < 2**31, "unexpected ALU counter")


def inventory(root, paths):
    for path in paths:
        with path.open("rb") as stream:
            print(hashlib.file_digest(stream, "sha256").hexdigest(), "  ", path.relative_to(root), sep="")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("--build-id", action="store_true", help="print the exact pre-run build inventory")
    args = parser.parse_args()
    lab = args.lab.resolve(strict=True)
    target = lab / "snax_cluster/target/snitch_cluster"
    model = target / "bin/snitch_cluster.vlt"
    app = target / "sw/apps/snax-alu"
    elf = app / "build/snax-alu.elf"
    header = app / "data/data.h"
    if args.build_id:
        inventory(lab / "snax_cluster", [model, target / "work-vlt/files", header, elf])
        return
    run = lab / "run"
    report(run, model, elf)
    inputs = vectors(header.read_text())
    harts = [run / f"logs/trace_chip_00_hart_{i:05d}.dasm" for i in range(2)]
    require(sorted((run / "logs").glob("trace_chip*_hart*.dasm")) == harts and
            all(p.stat().st_size for p in harts), "unexpected hart traces")
    linked.check(elf, inputs, harts)
    inventory(lab, [model, elf, header, run / "sim.txt", run / "wrapper.txt", *harts,
                    run / "status", run / "logs/.rtlbinary"])


if __name__ == "__main__":
    main()
