"""Isolated EXP-073 packer check. No application, cluster or benchmark data."""
import argparse
from pathlib import Path
import random
import resource
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
RTL = HERE.parents[1] / "snax-stream/rtl"


def decode(code):
    """Keep both mask bits on 11. Report invalidity independently."""
    trits = [(code // (4**i)) % 4 for i in range(4)]
    mask = sum(1 << i for i, t in enumerate(trits) if t in (1, 3))
    mask += sum(16 << i for i, t in enumerate(trits) if t in (2, 3))
    return mask | (256 if 3 in trits else 0)


def vectors(work):
    codes = [decode(i) for i in range(256)]
    (work / "codes.hex").write_text("".join(f"{v:03x}\n" for v in codes))
    legal = [i for i, v in enumerate(codes) if v < 256]
    if len(legal) != 81:
        raise ValueError("legal code count")
    rng = random.Random(731)
    w = bytearray(rng.choice(legal) for _ in range(16384))
    w[0] = w[-1] = 0  # testbench substitutes individual codes at these positions
    x = rng.randbytes(256)
    packed = bytearray()
    for g in range(64):
        packed += x[4*g:4*g+4] + bytes(4)
        packed += bytes(codes[b] for b in w[g::64])

    plan = []

    def word(wr, addr, buf, offset):
        data = int.from_bytes(buf[offset:offset+8], "little")
        plan.append((wr, addr, data))

    for r in range(0, 256, 8):
        for g in range(0, 64, 8):
            for i in range(r, r+8):
                word(0, 64*i+g, w, 64*i+g)
            for j in range(g, g+8):
                off = 264*j+8+r
                word(1, 0x4100+off, packed, off)
    for k in range(32):
        word(0, 0x4000+8*k, x, 8*k)
        for j in (2*k, 2*k+1):
            word(1, 0x4100+264*j, packed, 264*j)
    if len(plan) != 4192 or sorted(a for wr, a, _ in plan if wr) != list(range(0x4100, 0x8300, 8)):
        raise ValueError("incomplete test vectors")
    (work / "plan.hex").write_text("".join(
        f"{(wr << 81) | (a << 64) | v:021x}\n" for wr, a, v in plan))
    return [f"00000001 {wr} {a:05x} {v:016x}" for wr, a, v in plan] + ["END 00000003"]


def sample(lines, expected):
    if lines != expected:
        raise ValueError("changed transaction or status")


def run(work, exe):
    expected = vectors(work)
    faults = {
        "none": "PASS 256 first bytes and illegal final byte",
        "missing": "packer protocol error",
        "duplicate": "packer protocol error",
        "wrong_port": "packer protocol error",
        "preflight": "unexpected CSR",
        "restart": "unexpected CSR",
        "early": "unexpected CSR",
        "late_start": "unexpected CSR",
        "after_bad": "unexpected CSR",
    }
    for name, marker in faults.items():
        case = work / name
        (case / "logs").mkdir(parents=True)
        for file in ("codes.hex", "plan.hex"):
            shutil.copyfile(work / file, case / file)
        p = subprocess.run([exe, f"+fault={name}"], cwd=case, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=60)
        (case / "sim.log").write_bytes(p.stdout)
        if (p.returncode == 0) != (name == "none") or marker.encode() not in p.stdout:
            raise RuntimeError(f"unexpected simulator result, see {case}/sim.log")
        print(name, marker)
    # Two interrupted starts, then 257 complete schedules. Check the real
    # wrapper snapshots as well as the on-edge assertions in the testbench.
    log = (work / "none/logs/wn_csr.trace").read_text().splitlines()
    snapshots = [int(row.split()[2], 16) for row in log if row.startswith("R ")]
    expected_status = [0, 0]
    for code in (*range(256), 0xc0):
        expected_status.extend((0, 1, 7 if decode(code) >= 256 else 3))
    if snapshots != expected_status or not log[-1].startswith("END "):
        raise ValueError("incomplete CSR snapshots")
    print("CSR terminal snapshots", snapshots.count(3), "legal", snapshots.count(7), "illegal")
    lines = (work / "none/sample.log").read_text().splitlines()
    sample(lines, expected)
    for name, index, value in (
        ("wrong source", 0, lines[0].replace(" 00000 ", " 00040 ")),
        ("flipped mask", 8, lines[8][:-1] + "1"),
        ("stale status", -1, "END 00000001"),
        ("truncated", -1, None),
    ):
        altered = lines.copy()
        if value is None:
            altered.pop(index)
        else:
            altered[index] = value
        try:
            sample(altered, expected)
        except ValueError:
            print(name, "rejected")
        else:
            raise RuntimeError("missed " + name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="fresh evidence directory")
    work = parser.parse_args().output.resolve()
    work.mkdir()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    obj = work / "obj"
    with (work / "build.log").open("wb") as log:
        subprocess.run(["verilator", "--binary", "--timing", "-j", "1", "--top-module",
                        "tb_packer", "-I.", f"-I{RTL}", "tb_packer.sv", "wn_packer.sv",
                        RTL / "wn_attachment.sv", "--Mdir", obj],
                       cwd=HERE, stdout=log, stderr=subprocess.STDOUT, check=True)
    run(work, obj / "Vtb_packer")


if __name__ == "__main__":
    main()
