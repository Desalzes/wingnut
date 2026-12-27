"""Tie the stock SNAX ALU vectors to its ELF32 load image and both hart traces.

The instruction patterns describe the pinned compiler's scalar comparison loop
and DMA setup. A different lowering requires review, even if it passes in C.
"""

from dataclasses import dataclass
from itertools import groupby
import re
import struct
import subprocess


TCDM = 0x10000000
# main compares high then low halves of local_o[i] and OUT[i] via XOR.
COMPARE = (0x00442703, 0x00462783, 0x00062803, 0x00042883, 0x00E7C733,
           0x00A5B7B3, 0x00860613, 0x00840413, 0x00D7E7B3, 0x01184833,
           0x00E86733, 0x00E03733, 0x00E484B3, 0x00158593, 0xFC0794E3)
# Two source, destination and length triplets with intervening address setup.
DMA = (0x00D6002B, 0x33090613, 0x02B5002B, 0x0407052B,
       0x00D6002B, 0x00048513, 0x02B5002B, 0x0407052B)


def require(ok, message):
    if not ok:
        raise ValueError(message)


@dataclass(frozen=True)
class Layout:
    a: int
    b: int
    out: int
    tohost: int
    compare: int
    dma: int


def image(raw, symbols, vectors):
    require(len(raw) >= 52 and raw[:7] == b"\x7fELF\1\1\1" and
            struct.unpack_from("<HHI", raw, 16) == (2, 243, 1), "expected RISC-V ELF32 executable")
    phoff, = struct.unpack_from("<I", raw, 28)
    size, count = struct.unpack_from("<HH", raw, 42)
    require(size == 32 and phoff + size*count <= len(raw), "invalid program headers")
    loads = []
    for i in range(count):
        kind, offset, va, pa, filesz, memsz, flags, _ = struct.unpack_from("<8I", raw, phoff+size*i)
        if kind != 1:
            continue
        end = va + memsz
        require(va == pa and end <= 2**32 and filesz <= memsz < 2**20 and offset+filesz <= len(raw),
                "invalid stock PT_LOAD")
        require(all(end <= start or va >= stop for start, stop, _, _ in loads), "overlapping PT_LOAD")
        loads.append((va, end, flags, raw[offset:offset+filesz] + bytes(memsz-filesz)))

    def symbol(name, kind, flags, size=None):
        rows = [s.split() for s in symbols.splitlines() if s.endswith(" " + name)]
        require(len(rows) == 1, f"expected unique {name}")
        row = rows[0]
        addr, n = int(row[1], 16), int(row[2])
        require(row[3:5] == [kind, "GLOBAL"] and row[6].isdigit() and
                (size is None or n == size) and addr % (8 if kind == "OBJECT" else 4) == 0,
                f"invalid symbol {name}")
        for base, end, mode, blob in loads:
            if base <= addr and addr+max(n, 4) <= end and mode == flags:
                return addr, blob[addr-base:addr-base+n]
        raise ValueError(f"{name} outside expected PT_LOAD")

    addresses = {}
    extents = []
    for key in ("MODE", "DATA_LEN", "LOOP_ITER", "A", "B", "OUT"):
        n = 100 if key in ("A", "B", "OUT") else 1
        addr, data = symbol(key, "OBJECT", 6, 8*n)
        require(struct.pack(f"<{n}Q", *vectors[key]) == data, f"header/ELF mismatch for {key}")
        addresses[key] = addr
        extents.append((addr, addr + len(data)))
    host, _ = symbol("tohost", "NOTYPE", 6, 0)
    extents.append((host, host + 4))
    extents.sort()
    require(all(stop <= start for (_, stop), (start, _) in zip(extents, extents[1:])),
            "overlapping stock symbols")
    main, code = symbol("main", "FUNC", 5)

    def locate(instructions):
        pattern = struct.pack(f"<{len(instructions)}I", *instructions)
        pos = code.find(pattern)
        require(pos >= 0 and pos % 4 == 0 and pos == code.rfind(pattern), "unexpected main code")
        return main + pos

    return Layout(addresses["A"], addresses["B"], addresses["OUT"], host, locate(COMPARE), locate(DMA))


LINE = re.compile(r"\s*\d+\s+(\d+)\s+\d+\s+(0x[0-9a-f]+) DASM\(([0-9a-f]{8})\) #; \{(.*)\}\n")
FIELD = re.compile(r"'([a-z0-9_]+)': (0x[0-9a-f]+), ")


REQUIRED = {"source", "pc_d", "stall", "exception", "is_load", "is_store", "alu_result",
            "gpr_rdata_1", "opa", "opb", "writeback"}


def issued(lines):
    previous = -1
    expected_pc = None
    for line in lines:
        match = LINE.fullmatch(line)
        require(match, "malformed or truncated hart trace")
        cycle = int(match[1])
        require(cycle > previous, "unordered hart trace")
        previous = cycle
        body = match[4]
        pairs = FIELD.findall(body)
        row = {k: int(v, 16) for k, v in pairs}
        require(len(pairs) == len(row) and not FIELD.sub("", body), "malformed hart fields")
        require(REQUIRED <= row.keys(), "missing hart fields")
        require(row["source"] == 0, "unexpected trace source")
        require(row["stall"] in (0, 1), "invalid stall")
        if not row["stall"]:
            # Refill bubbles can assert exception. An issued instruction may not.
            pc = int(match[2], 16)
            require(not row["exception"], "hart exception")
            require(expected_pc in (None, pc), "discontinuous hart trace")
            expected_pc = row["pc_d"]
            yield cycle, pc, int(match[3], 16), row


def block(trace, start, instructions, repeats):
    events = [e for e in trace if start <= e[1] < start + 4*len(instructions)]
    require(len(events) == repeats*len(instructions), f"wrong issue count at {start:#x}")
    for j, (_, pc, insn, _) in enumerate(events):
        i = j % len(instructions)
        require(pc == start + 4*i and insn == instructions[i], f"unexpected instruction at {pc:#x}")
    return events


def exit_store(trace, address, after):
    """Require a single successful exit issued after the checked comparisons."""
    writes = []
    for cycle, _, insn, row in trace:
        if row["is_store"] and row["alu_result"] == address:
            require(insn & 0x707f == 0x2023, "unexpected tohost access")
            writes.append((cycle, row["gpr_rdata_1"]))
    require(writes and writes[-1][0] > after and writes[-1][1] == 1 and
            all(value % 2 == 0 for _, value in writes[:-1]), "missing, duplicate or nonzero exit")


def controls(compute, mover, setup, checks):
    # The pinned DMA helper issues two transfers, polls DMSTATI, then synchronizes.
    commands = [e for e in mover if e[2] & 127 == 0x2b]
    polls = commands[6:]
    require(commands[:6] == [setup[i] for i in (0, 2, 3, 4, 6, 7)] and polls and
            all(e[2] == 0x082002ab for e in polls), "unexpected DMA commands or wait")
    require(not any(e[2] & 127 == 0x2b for e in compute), "DMA on compute hart")

    # CSR numbers follow streamer_csr_addr_map.h and snax-alu-lib.h. The trace
    # shows requests, not the eventual return values of offloaded reads.
    def accesses(trace):
        return [e for e in trace if e[2] & 127 == 0x73 and 960 <= e[2] >> 20 <= 982]

    require(not accesses(mover), "accelerator control on DMA hart")
    config = [v for i in range(3) for v in (TCDM+800*i, 0, 8, 25, 32)]
    writes = [*enumerate(config, 960), (978, 0), (979, 25), (975, 1), (980, 1)]
    events = accesses(compute)
    reads = events[len(writes):]
    require(reads, "missing accelerator controls")
    for (_, _, op, row), (csr, value) in zip(events, writes):
        require(op >> 20 == row["opb"] == csr and row["opa"] == value and
                (op & 0x7fff == 0x1073 or op & 0xfffff == 0xd073 and value == 1),
                f"wrong accelerator write at CSR {csr}")
    require(all(op & 0xff07f == 0x2073 and op >> 20 == row["opb"] and not row["opa"]
                for _, _, op, row in reads), "wrong accelerator read")
    require([csr for csr, _ in groupby(e[2] >> 20 for e in reads[:-1])] == [981, 976] and
            reads[-1][2] >> 20 == 982, "missing busy polls or performance read")
    require(any(polls[-1][0] < cycle < events[0][0] and op == 0x7c202073
                for cycle, _, op, _ in mover), "missing DMA barrier before setup")
    require(reads[-2][0] < checks[0][0] and checks[-1][0] < reads[-1][0],
            "out-of-order accelerator checks")
    return reads[-1][0]


def observed(layout, golden, hart0, hart1):
    compute, mover = list(issued(hart0)), list(issued(hart1))
    for trace in (compute, mover):
        # Stock CRT reads mhartid on entry and parks both harts with WFI.
        require(trace and trace[0][2] == 0xf1402573 and trace[-1][2] == 0x10500073,
                "incomplete stock hart trace")
    require(not any(r["is_store"] and r["alu_result"] == layout.tohost for _, _, _, r in mover),
            "unexpected tohost write on DMA hart")
    setup = block(mover, layout.dma, DMA, 1)
    require(all(setup[i][3]["opb"] == 0 for i in (0, 2, 4, 6)), "unexpected DMA high address")
    args = [setup[j][3]["opa"] for j in (0, 2, 3, 4, 6, 7)]
    require(args == [layout.a, TCDM, 800, layout.b, TCDM+800, 800], "unexpected DMA arguments")
    checks = block(compute, layout.compare, COMPARE, 100)
    last_read = controls(compute, mover, setup, checks)
    require(len(golden) == 100, "wrong output count")
    for i, expected in enumerate(golden):
        offset = i * len(COMPARE)
        rows = [e[3] for e in checks[offset:offset+len(COMPARE)]]
        local, out = TCDM + 1600 + 8*i, layout.out + 8*i
        require(all(r["is_load"] for r in rows[:4]) and
                [r["alu_result"] for r in rows[:4]] == [local+4, out+4, out, local],
                f"wrong comparison loads at {i}")
        for j, value in ((4, expected >> 32), (9, expected & 0xffffffff)):
            r = rows[j]
            require(r["opa"] == r["opb"] == value and r["alu_result"] == 0,
                    f"wrong comparison operands at {i}")
        require(rows[12]["writeback"] == 0, f"nonzero error accumulator at {i}")
    exit_store(compute, layout.tohost, last_read)


def check(elf, vectors, harts):
    symbols = subprocess.check_output(["readelf", "-Ws", elf], text=True)
    layout = image(elf.read_bytes(), symbols, vectors)
    with harts[0].open() as hart0, harts[1].open() as hart1:
        observed(layout, vectors["OUT"], hart0, hart1)
