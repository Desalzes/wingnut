"""Offline memory-only test. Run with the pinned Verilator, register_interface and C++ tools.

python3 -IB test_overlay.py --snax SNAX_CHECKOUT --out FRESH_DIRECTORY
Only copies of the two stock sources under --out are edited. No model build.
"""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import overlay


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def rejected(fn):
    try:
        fn()
    except ValueError:
        return
    raise ValueError("negative control accepted")


def patch_copy(snax, out):
    folder = Path("target/common/test")
    (out / folder).mkdir(parents=True)
    for name in overlay.PINS:
        shutil.copyfile(snax / folder / name, out / folder / name)
    axi = out / folder / "tb_memory_axi.sv"
    mem = out / folder / "tb_memory_regbus.sv"
    original = axi.read_bytes()
    mem.write_bytes(mem.read_bytes() + b"\n")
    rejected(lambda: overlay.apply(out))
    check(axi.read_bytes() == original, "partial overlay after bad input")
    shutil.copyfile(snax / folder / mem.name, mem)
    overlay.apply(out)
    check(axi.read_text().count(".WnWide    (AxiDataWidth == 512)") == 1, "wrong gate selection")
    rejected(lambda: overlay.apply(out))
    return mem


def verify(folder, gap):
    distance = max(1, gap)
    reset, end = 4 + 2*distance, 22 + 2*distance
    result = []
    for port, bits in (("wide", 512), ("narrow", 64)):
        rows = (folder / "logs" / f"wn_{port}.trace").read_text().splitlines()
        check(rows[0] == f"CONFIG {bits} {gap if port == 'wide' else 0}", "configuration")
        result.append(rows[1:])
        if port == "wide":
            commits = [2, 2+distance, 2+2*distance, reset+1, end]
            edges = [*range(1, reset-1), *([reset-1] if distance > 1 else []), reset, reset+1, end]
        else:
            edges = list(range(1, end+1))
            commits = [i for i in edges if i not in (1, reset)]
        for t, row in zip(edges, rows[1:], strict=True):
            if t in (1, reset):
                check(row == f"RESET {t}", "reset edge")
                continue
            kind, edge, write, ready, accepted, address, strobes, data, reply = row.split()
            check(kind == "REQ" and int(edge) == t, "request edge")
            check(ready == accepted == str(int(t in commits)), "grant mismatch")
            check(len(strobes) == bits//32 and len(data) == len(reply) == bits//4, "lost bits")
            addr, mask, payload, rdata = (int(x, 16) for x in (address, strobes, data, reply))
            if port == "narrow":
                check(addr == 0x100 and mask == 255 and payload == 0x1000+t-1, "narrow payload")
                check(int(write) == (t != end) and rdata == (payload-1 if t == end else 0), "narrow")
            else:
                read = 2+distance < t <= 2+2*distance or t == end
                check(int(write) == int(not read) and addr == (0x21 if t < reset else 0x40), "wide")
                if t <= 2+distance:
                    check(mask == (0x8000000000000001 if t == 2 else 0x4000000000000002),
                          "unstable strobe")
                    check(data == ("f3" if t == 2 else "6c")*64, "unstable write data")
                expected = (0xf36c << 496 | 0x6cf3) if t == 2+2*distance else 0
                check(rdata == ((1 << 512)-1 if t == end else expected), "wide read data")
    return result


def run(snax, out):
    out.mkdir(parents=True)
    mem = patch_copy(snax, out)
    reg, = (snax / ".bender/git/checkouts").glob("register_interface-*")
    version = subprocess.check_output(["verilator", "--version"], text=True)
    check(version.startswith("Verilator 5.034 "), f"unexpected Verilator {version}")
    with (out / "build.log").open("x") as log:
        subprocess.run(["verilator", "--binary", "--timing", "-j", "2", "-Wno-fatal", "-Wno-WIDTH",
                        "--top-module", "memory_test", "-I" + str(reg / "include"),
                        reg / "src/reg_intf.sv", mem, HERE / "memory_test.sv", HERE / "memory_test.cpp"],
                       cwd=out, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=180)

    def execute(name, args, error=None):
        folder = out / name
        (folder / "logs").mkdir(parents=True)
        output = folder / "test.log"
        with output.open("x") as log:
            rc = subprocess.run([out / "obj_dir/Vmemory_test", *args], cwd=folder,
                                stdout=log, stderr=subprocess.STDOUT, timeout=10).returncode
        if error:
            check(rc != 0 and error in output.read_text(), f"expected {error} in {output}")
        else:
            check(rc == 0 and "external port test passed" in output.read_text(), f"see {output}")
        return folder

    traces = {}
    for gap in (0, 1, 4, 16):
        folder = execute(f"gap-{gap}", [f"+wn_gap={gap}"])
        traces[gap] = verify(folder, gap)
    check(traces[0] == traces[1], "gap one differs from bypass")
    execute("missing", [], "Missing +wn_gap")
    execute("invalid", ["+wn_gap=2"], "Invalid +wn_gap")
    execute("malformed", ["+wn_gap=4junk"], "Invalid +wn_gap")
    for fault in ("bad_hold", "drop_valid"):
        execute(fault, ["+wn_gap=4", "+" + fault], "External memory request changed under stall")
    print("PASS: source guards, gaps 0/1/4/16, parity, DPI writes, traces, reset, five rejected runs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snax", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.snax.resolve(strict=True), args.out.resolve())
