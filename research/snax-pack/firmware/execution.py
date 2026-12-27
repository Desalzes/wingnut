"""EXP-073 traced legal jobs. PC offsets are relative to the reviewed RV32 entry.

Only nonstalled DASM rows issue instructions. A stalled row may still carry
a result. A hart's copy ID is not evidence of a downstream DMA completion.
Use the separate protocol and owner checks for transfers and bank commits.
"""

from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.extend([str(HERE), str(HERE.parents[1] / "snax-stream")])
import elf
from diagnostics import dma
from external.trace import bus, require
from sw import issued, csr


BASE = elf.ENTRY
SPM = 0x10000000
BARRIER = 0x7c202073
FLAGS = (0x3d0, 0x3dc, 0x3e4, 0x3ac, 0x3f0, 0x458, 0x6d8, 0x6e8, 0x6ec, 0x718, 0x724, 0x798, 0x2d1c)
WAIT_OPS = (0x438, 0x440, 0x764, 0x76c)
DEPENDENT = (0x6d0, 0x7b8, 0x70c, 0x714, 0x840, 0x874)


@dataclass
class Hart:
    controls: list = field(default_factory=list)
    replies: list = field(default_factory=list)
    barriers: list = field(default_factory=list)
    flags: dict = field(default_factory=dict)
    exit: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)


def next_pc(pc, op, a, b):
    # Same B/J immediates as the prior EXP-071 issue reader.
    if op & 127 == 0x63:
        sa, sb = a ^ 0x80000000, b ^ 0x80000000
        take = {0: a == b, 1: a != b, 4: sa < sb, 5: sa >= sb, 6: a < b, 7: a >= b}
        delta = (-(op >> 31)*4096 + (op >> 7 & 1)*2048 +
                 (op >> 25 & 63)*32 + (op >> 8 & 15)*2)
        return pc + (delta if take[op >> 12 & 7] else 4)
    if op & 127 == 0x6f:
        return pc - (op >> 31)*1048576 + (op & 0xff000) + (op >> 20 & 1)*2048 + (op >> 21 & 1023)*2
    if op & 127 == 0x67:
        return (a+b) & 0xfffffffe
    return pc+4


def stripe(hart, host, packed):
    """Expected issued loads and stores in the linked four-row unrolling."""
    def word(buf, index):
        return int.from_bytes(buf[index:index+4], "little")

    for start in (16*hart, 32+16*hart):
        for g in range(start, start+16, 4):
            for j, pc in enumerate((0x4dc, 0x4f4, 0x500, 0x50c)):
                k = g+j
                value = word(host, 0x5000 + 4*k)
                yield pc, SPM+0x4000+4*k, value
                store = 0x4ec if not j else pc+4
                yield store, SPM+0x4100+264*k, value
                yield store+4, SPM+0x4104+264*k, 0
            for r in range(0, 256, 4):
                def load(i):
                    w = 64*(r+i)+g
                    return (0x520, 0x524, 0x5c4, 0x5d8)[i], SPM+w, word(host, 0x1000+w)

                def mask(pc, i, j):
                    m = 264*(g+j)+8+r+i
                    return pc, SPM+0x4100+m, packed[m]

                yield load(0)
                yield load(1)
                for j, pc in enumerate((0x59c, 0x5b8, 0x5bc, 0x5c0)):
                    yield mask(pc, 0, j)
                yield load(2)
                for j in range(4):
                    yield mask(0x5c8+4*j, 1, j)
                yield load(3)
                for j, pc in enumerate((0x65c, 0x670, 0x678, 0x680)):
                    yield mask(pc, 2, j)
                    yield mask(pc+4, 3, j)


def accesses(hart, mode, host, packed):
    if not hart:
        yield 0x3d0, 0x81000000, mode
        yield 0x3dc, BASE+0x3070, mode
        yield 0x3e4, BASE+0x3074, 0
    yield 0x3ac if hart else 0x3f0, BASE+0x3070, mode
    if not mode:
        yield from stripe(hart, host, packed)
    yield 0x458 if hart and mode else 0x6d8, BASE+0x3078+4*hart, 0
    if not hart:
        yield 0x6e8, BASE+0x3078, 0
        yield 0x6ec, BASE+0x307c, 0
        yield 0x718, BASE+0x3074, 0
    yield 0x724, BASE+0x3074, 0
    if not hart:
        yield 0x798, 0x81000040, 0x51a70001
        yield 0x2d1c, BASE+0x3000, 1


def val(row, key):
    return int(row[key], 16)


def memory(out, pending, expected, off, edge, op, row):
    want = next(expected, None)
    addr = val(row, "alu_result")
    size = op >> 12 & 7
    load = op & 127 == 3
    require(want and (off, addr) == want[:2] and size in (0, 2) and
            (val(row, "is_load"), val(row, "is_store"), val(row, "ls_size")) ==
            (load, not load, size) and (val(row, "opa")+val(row, "opb")) & 0xffffffff == addr,
            "wrong issued memory access")
    if off in FLAGS:
        out.flags[off] = [edge]
    else:
        out.stats.setdefault("first_scratch", edge)
        out.stats["last_scratch"] = edge
        kind = ("w" if addr < SPM+0x4000 else "x") if load else ("header" if size else "mask")
        out.stats[kind] += 1
    if load:
        rd = op >> 7 & 31
        require(rd == val(row, "rd") and rd not in pending, "load register collision")
        pending[rd] = (off, edge, want[2])
    else:
        require(val(row, "gpr_rdata_1") & (0xffffffff if size else 255) == want[2], "wrong issued store")


def scan(path, words, hart, end, expected):
    out, digest = Hart(), sha256()
    out.stats = dict(w=0, x=0, header=0, mask=0)
    prev, previous, count, pc = 0, None, 0, 0x1000
    returned, pending = False, {}
    with path.open("rb") as stream:
        while line := stream.readline(2048):
            digest.update(line)
            row = issued.LINE.fullmatch(line)
            require(row and row["source"] == b"0", "malformed DASM row")
            edge, op = int(row[2])+3, int(row[4], 16)
            off = pc-BASE
            require(previous != 0x10500073 and prev < edge <= end and int(row[1]) == edge*1000
                    and int(row[3], 16) == pc, "DASM time or PC discontinuity")
            prev = edge
            require(all(row[k] in (b"0", b"1") for k in ("stall", "retire_load", "retire_acc"))
                    and not (row["retire_load"] == row["retire_acc"] == b"1"), "DASM flags")
            # The boot MUL also uses the offload result port.
            if row["retire_acc"] == b"1" and 0x1e0 <= off < 0x890:
                out.replies.append((edge, val(row, "acc_pid"), val(row, "acc_pdata_32")))
            if row["retire_load"] == b"1" and 0x390 <= off < 0x890:
                load = pending.pop(val(row, "lsu_rd"), None)
                require(load and load[1] < edge and load[2] == val(row, "ld_result_32"), "wrong load result")
                if load[0] in FLAGS:
                    out.flags[load[0]].append(edge)
            if row["stall"] == b"1":
                require(row["retire_load"] == b"1" or row["retire_acc"] == b"1", "empty stall")
                continue
            require(row["exception"] == b"0" and op == words.get(pc), "exception or ELF disagreement")
            if not count:
                require(val(row, "writeback") == hart, "wrong boot hart")
            count += 1
            pc = next_pc(pc, op, val(row, "opa"), val(row, "opb"))
            require(pc == val(row, "pc_d"), "wrong branch or next PC")
            if out.barriers and len(out.barriers[-1]) == 2:
                out.barriers[-1].append(edge)
            if returned:
                out.exit.append(off)
            if off == 0x344:
                require(not returned and not pending, "unexpected main return")
                returned = True
            if op == BARRIER and (returned or 0x1e0 <= off < 0x890):
                if not returned:
                    require(previous == 0x0330000f, "missing barrier fence")
                out.barriers.append([off, edge])
            if 0x1e0 <= off < 0x890:
                require((val(row, "is_load"), val(row, "is_store")) ==
                        (op & 127 == 3, op & 127 == 35), "wrong memory decode")
            if op & 127 in (3, 35, 47):
                addr = val(row, "alu_result")
                if 0x390 <= off < 0x890 or off == 0x2d1c:
                    memory(out, pending, expected, off, edge, op, row)
                else:
                    require(not SPM <= addr < SPM+0x8b00 and addr not in (0x81000000, 0x81000040,
                            BASE+0x3000), "unexpected outside access")
            if op & 127 == 0x2b or off in WAIT_OPS:
                require(hart == 1, "wrong DMA hart")
                out.controls.append((off, edge, op, row))
            if off in DEPENDENT or op & 127 == 0x73 and (960 <= op >> 20 <= 976 or op >> 20 == 1989):
                require(not hart, "wrong CSR hart")
                out.controls.append((off, edge, op, row))
            previous = op
    require(returned and previous == 0x10500073 and next(expected, None) is None, "incomplete trace or WFI")
    out.stats.update(issued=count, last_event=prev, wfi=prev, sha256=digest.hexdigest())
    return out


def synchronize(cpu, dm, mode):
    """Each barrier is followed by a real issue from each hart after both arrivals."""
    for i, h in enumerate((cpu, dm)):
        prefix = (0x26c, 0x2b0, 0x2d4, 0x394) + ((0x3a0, 0x3a8) if i else (0x3cc, 0x3ec))
        main = prefix + (0x448, 0x460 if i and mode else 0x6e0, 0x720, 0x774)
        if i:
            tail = [*range(0x2ca0, 0x2cc4, 4), *range(0x2cf4, 0x2d10, 4), *range(0x2cdc, 0x2cf4, 4)]
            after = (0x2ca0, 0x2ca8, 0x2d00)
        else:
            tail = [*range(0x2ad0, 0x2ae4, 4), *range(0x2ccc, 0x2cdc, 4), *range(0x2d10, 0x2d38, 4)]
            after = (0x2ad0, 0x2ad8, 0x2ccc)
        require(h.exit == tail+[0x1d8], "changed runtime exit or WFI")
        require(all(len(b) == 3 for b in h.barriers) and
                tuple(b[0] for b in h.barriers) == main+after, "wrong barrier sequence")
        h.stats.update(barriers=h.barriers, flags={hex(pc): v for pc, v in h.flags.items()})
    for a, b in zip(cpu.barriers, dm.barriers, strict=True):
        require(max(a[1], b[1]) < min(a[2], b[2]), "premature barrier release")


def dma_control(hart, events):
    controls = hart.controls
    counts = [sum(pc == site for pc, *_ in controls) for site, _ in elf.WAITS]
    want = [0x40c, 0x414, 0x41c, 0x424, 0x42c, 0x434, 0x438]
    want += [0x43c, 0x440]*counts[0] + [0x744, 0x758, 0x75c, 0x764] + [0x768, 0x76c]*counts[1]
    require(all(counts) and want == [c[0] for c in controls], "wrong DMA sequence")
    requests, responses, results = iter(events["Q"]), iter(events["R"]), iter(hart.replies)
    waits, copies, digest = [], [], sha256()
    for i, (pc, edge, op, row) in enumerate(controls):
        if pc in (0x438, 0x764):
            require(row["write_rd"] == b"1" and val(row, "rd") == 6 and
                    val(row, "writeback") == (3 if pc == 0x438 else 4), "wrong wait setup")
        if pc not in elf.DMA:
            continue
        rd, a = op >> 7 & 31, val(row, "opa")
        ext = a | (0xffffffff00000000 if a >> 31 else 0)
        require(op == elf.DMA[pc] and val(row, "opb") == 0 and val(row, "rd") == rd and
                next(requests, None) == (edge+1, op, rd, ext, 0), "DMA issue vs request")
        digest.update(struct.pack("<III", pc, edge, a))
        if not rd:
            continue
        reply, result = next(responses, None), next(results, None)
        require(reply and reply[0] > edge+1 and reply[1] == rd and reply[3] == 0 and result and
                result[0] > reply[0] and result[1:] == (rd, reply[2]), "DMA return mismatch")
        value = reply[2]
        digest.update(struct.pack("<III", reply[0], result[0], value))
        if pc in (0x41c, 0x434, 0x75c):
            copies.append(edge)
            require(value == len(copies)+1 and result[0] < controls[i+3][1], "wrong or late copy ID")
            continue
        phase = int(pc == 0x768)
        goal = phase+3
        _, branch, word, test = controls[i+1]
        final = i+2 == len(controls) or controls[i+2][0] != pc
        require(val(row, "rd") == 5 and word == 0xfe629ee3 and test["is_branch"] == b"1" and
                (val(test, "rs1"), val(test, "rs2")) == (5, 6) and result[0] < branch and
                (val(test, "opa"), val(test, "opb")) == (value, goal), "wrong wait dependency")
        require(1 <= value <= goal and (value == goal) == final and
                val(test, "pc_d") == BASE+pc+(8 if final else 0), "not first completed-ID match")
        if final:
            waits.append(dict(polls=counts[phase], issue=edge, request=edge+1, reply=reply[0],
                              hart_result=result[0], completed=value, branch=branch))
    require(all(next(it, None) is None for it in (requests, responses, results)), "extra DMA event")
    return copies, waits, digest.hexdigest()


def cpu_control(cpu, path, mode, markers, end):
    controls = cpu.controls
    pack, tile = [sum(pc == site for pc, *_ in controls) for site in (0x7b4, 0x83c)]
    want = [0x3c4]
    if mode:
        want += [0x6cc, 0x6d0, 0x7a4] + [0x7b4, 0x7b8]*pack
    want += [0x700, 0x704, 0x70c, 0x710, 0x714, 0x7f0, 0x7fc, 0x800, 0x804, 0x810, 0x814,
             0x820, 0x824, 0x828, 0x82c, 0x830, 0x834] + [0x83c, 0x840]*tile + [0x870, 0x874, 0x888]
    require(0 < tile <= 100000 and (0 < pack <= 100000 if mode else pack == 0)
            and want == [c[0] for c in controls], "wrong CSR sequence")
    replies, digest, at = iter(cpu.replies), sha256(), {}
    writes = dict(enumerate(csr.CONFIG, 960)) | {973: 1, 970: 1, 975: 1}
    with path.open("rb") as f:
        for i, (pc, edge, op, row) in enumerate(controls):
            at[pc] = edge
            if pc in DEPENDENT:
                continue
            if pc in elf.MARKERS:
                j = elf.MARKERS.index(pc)
                require(markers[j] == edge+1 and val(row, "opa") == 0x51+j, "wrong marker")
                continue
            reg, rd = op >> 20, op >> 7 & 31
            q = csr.Q.fullmatch(f.readline(64))
            require(q and int(q[1]) == edge+1 and int(q[2]) == val(row, "opb") == reg and
                    int(q[3]) == (rd == 0) and int(q[4], 16) == val(row, "opa") == writes.get(reg, 0),
                    "CSR issue mismatch")
            digest.update(struct.pack("<III", pc, edge, val(row, "opa")))
            if not rd:
                continue
            r, result = csr.R.fullmatch(f.readline(64)), next(replies, None)
            require(r and result and edge < int(r[1]) < result[0] and
                    result[1:] == (rd, int(r[2], 16)), "CSR return mismatch")
            _, use, _, use_row = controls[i+1]
            last = controls[i+2][0] != pc
            expected = {0x7b4: 3 if last else 1, 0x83c: 11 if last else 9}.get(pc, 0)
            require(result[0] < use and val(use_row, "opa") == result[2] == expected,
                    "wrong CSR status or consumer")
            digest.update(struct.pack("<III", int(r[1]), result[0], expected))
        require(next(replies, None) is None and f.read(64) == f"END {end}\n".encode()
                and not f.read(1), "extra CSR event")
    return dict(marker_issues=[at[p] for p in elf.MARKERS], polls=tile, packer_polls=pack,
                csr_reads=len(cpu.replies), csr_sha256=digest.hexdigest())


def witnesses(run, mode, poll, end):
    require(type(poll) is int and type(end) is int and 3 < poll and poll % 100 == 99 and
            end == poll+100 <= 5000000, "wrong poll or drain interval")
    logs = run / "logs"
    trailer = f"WN_EXIT 0 TIME {2*poll+2}\nWN_DRAIN 200 TIME {2*end+2}\n".encode()
    require((run / "status").read_bytes() == b"0\n" and (run / "sim.txt").read_bytes().endswith(trailer),
            "wrong exit or drain")
    with (logs / "wn_wide.trace").open("rb") as f:
        require(f.readline() in (b"CONFIG 512 0\n", b"CONFIG 512 16\n"), "wrong traced gap")
    markers = []
    with (logs / "wn_banks.trace").open("rb") as f:
        require([f.readline() for _ in range(3)] == [b"RESET 1\n", b"RESET 2\n", b"RESET 3\n"], "bank reset")
        for line in f:
            if line.startswith(b"M"):
                m = re.fullmatch(rb"M ([1-9][0-9]{0,6}) 5([123])\n", line)
                require(m and int(m[2]) == len(markers)+1 and
                        (markers[-1] if markers else 3) < int(m[1]) < poll, "bad marker")
                markers.append(int(m[1]))
            elif line.startswith(b"END"):
                require(line == f"END {end}\n".encode() and len(markers) == 3 and not f.read(1), "bank end")
                break
        else:
            raise ValueError("missing bank end")
    watched = []

    def observe(e):
        if e.addr & ~7 in (0x81000000, 0x81000040, BASE+0x3000):
            require(e.commit and (not e.write or e.mask == 15), "host access")
            watched.append((e.edge, e.addr, e.write, e.wdata & 0xffffffff if e.write else e.rdata))

    stats = bus(logs / "wn_narrow.trace", 64, 0, observe)
    require(stats["reset_edges"] == [1, 2, 3] and stats["last_event"] <= end and
            [row[1:] for row in watched] == [(0x81000000, 0, 0xa5a5a5a500000000 | mode),
                                             (0x81000040, 1, 0x51a70001), (BASE+0x3000, 1, 1)],
            "descriptor, tag or tohost")
    require(watched[2][0] <= poll < watched[2][0]+100, "not the first host poll")
    return markers, [row[0] for row in watched]


def check(run: Path, elf_path: Path, mode: int, poll: int, end: int) -> dict:
    require(type(mode) is int and mode in (0, 1), "invalid mode")
    markers, (descriptor, tag, tohost) = witnesses(run, mode, poll, end)
    data = elf_path.read_bytes()
    app = elf.inspect(data)
    offset, addr, size, _ = app["loads"][0]
    words = {addr+4*i: op for i, (op,) in enumerate(struct.iter_unpack("<I", data[offset:offset+size]))}
    words.update({0x1000+4*i: op for i, op in enumerate(issued.BOOT)})
    logs = run / "logs"
    events, last = dma.read_dma(logs / "wn_dma.trace")
    require(last == end, "wrong DMA end")
    dma.commands(events)
    paths = sorted(logs.glob("*.dasm"))
    require([p.name for p in paths] == [f"trace_chip_00_hart_{i:05d}.dasm" for i in range(2)],
            "missing or extra trace")
    host, packed = (run / "host.bin").read_bytes(), (run / "packed.bin").read_bytes()
    require(len(host) == 0x6800 and int.from_bytes(host[:4], "little") == mode and
            len(packed) == 16896, "input lengths or mode")
    cpu, dm = [scan(path, words, i, end, accesses(i, mode, host, packed)) for i, path in enumerate(paths)]
    synchronize(cpu, dm, mode)
    control = cpu_control(cpu, logs / "wn_csr.trace", mode, markers, end)
    copies, waits, digest = dma_control(dm, events)
    flags = cpu.flags
    require(markers[0] < flags[0x3d0][0] < descriptor < flags[0x3d0][1] < flags[0x3dc][0]
            and dm.flags[0x3ac][1] < copies[0] and waits[0]["branch"] < dm.barriers[6][1]
            < flags[0x6e8][0] < markers[1] < markers[2] < flags[0x718][0]
            and dm.flags[0x724][1] < copies[2] and waits[1]["branch"] < dm.barriers[9][1]
            < flags[0x798][0] < tag < flags[0x2d1c][0] < tohost,
            "inconsistent issue, wait, host or marker order")
    return dict(elf_sha256=app["elf_sha256"], load_sha256=app["load_sha256"], mode=mode,
                markers=markers, tag_issue=flags[0x798][0], tohost_issue=flags[0x2d1c][0],
                dma_issues=copies, waits=waits, wait_polls=[w["polls"] for w in waits],
                dma_sha256=digest, harts=[cpu.stats, dm.stats], **control)
