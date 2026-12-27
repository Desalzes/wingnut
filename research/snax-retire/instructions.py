"""EXP-071 traced controls. Pair hart issue with DMA and CSR handshakes.

Offsets and instructions below refer to the H2.8 load image only. This checks
the two selected control paths, not every RV32 register or a DMA bank commit.
The corresponding memory, retirement and raw receipt checks are separate.
"""

from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "snax-stream")]
from diagnostics import dma
from sw import issued, csr
from external.trace import bus, require

BASE = 0x80000000
LOAD = "77bebd85822186d25616452299b94035b1e6bd16c3623ac3396ad2c413ea4693"
POLL = 0x080002ab   # DMSTATI t0, completed (channel 0)
BRANCH = 0xfe629ee3  # bne t0,t1,-4
FENCE = 0x0330000f
BARRIER = 0x7c202073
WAITS = ((0x3ec, 3), (0x610, 4))
BARRIERS = (0x240, 0x284, 0x2a8, 0x348)
CPU = (*BARRIERS, 0x37c, 0x39c, 0x3f8, 0x5c8, 0x61c)
DM = (*BARRIERS, 0x354, 0x360, 0x3f8, 0x5c8, 0x61c)
MARKERS = (0x374, 0x518, 0x670)
HOST = (0x384, 0x640, 0x2b04)
SPECIAL = set(HOST + MARKERS + (0x3e8, 0x3f0, 0x60c, 0x614))


@dataclass
class Hart:
    controls: list = field(default_factory=list)
    replies: list = field(default_factory=list)
    barriers: list = field(default_factory=list)
    loads: list = field(default_factory=list)
    exit: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)


def target(pc, op, a, b):
    """Reconstruct the next PC from the RV32 word and sampled operands."""
    code = op & 127
    if code == 0x63:
        sa, sb = a ^ 0x80000000, b ^ 0x80000000
        take = {0: a == b, 1: a != b, 4: sa < sb, 5: sa >= sb, 6: a < b, 7: a >= b}
        delta = (-(op >> 31)*4096 + (op >> 7 & 1)*2048 +
                 (op >> 25 & 63)*32 + (op >> 8 & 15)*2)
        return pc + (delta if take[op >> 12 & 7] else 4)
    if code == 0x6f:
        return pc - (op >> 31)*1048576 + (op & 0xff000) + (op >> 20 & 1)*2048 + (op >> 21 & 1023)*2
    if code == 0x67:
        return (a+b) & 0xfffffffe
    return pc+4


def scan(path, words, hart, end):
    out, digest = Hart(), sha256()
    prev, previous, count, next_pc = 0, None, 0, 0x1000
    returned = False
    with path.open("rb") as f:
        while line := f.readline(2048):
            digest.update(line)
            row = issued.LINE.fullmatch(line)
            require(row and row["source"] == b"0", "malformed DASM record")
            edge, pc, op = int(row[2])+3, int(row[3], 16), int(row[4], 16)
            off = pc-BASE
            require(previous != 0x10500073 and prev < edge <= end and int(row[1]) == edge*1000 and pc == next_pc,
                    "DASM edge or PC discontinuity")
            prev = edge
            require(all(row[k] in (b"0", b"1") for k in ("stall", "retire_acc", "retire_load")),
                    "malformed DASM flags")
            if row["retire_acc"] == b"1" and 0x1e0 <= off < 0x678:
                out.replies.append((edge, int(row["acc_pid"], 16), int(row["acc_pdata_32"], 16)))
            if row["retire_load"] == b"1" and row["lsu_rd"] == b"11" and 0x384 <= off <= 0x39c:
                out.loads.append((edge, int(row["ld_result_32"], 16)))
            if row["stall"] == b"1":
                require(row["retire_load"] == b"1" or row["retire_acc"] == b"1", "empty stall")
                continue
            require(row["exception"] == b"0" and op == words.get(pc), "exception or ELF disagreement")
            if not count:
                require(int(row["writeback"], 16) == hart, "wrong boot hart")
            count += 1
            next_pc = target(pc, op, int(row["opa"], 16), int(row["opb"], 16))
            require(next_pc == int(row["pc_d"], 16), "wrong taken branch or next PC")
            if out.barriers and len(out.barriers[-1]) == 2:
                out.barriers[-1].append(edge)
            if op == BARRIER:
                if 0x1e0 <= off < 0x678:
                    require(previous == FENCE, "missing pre-barrier fence")
                if returned or 0x1e0 <= off < 0x678:
                    out.barriers.append([off, edge])
            previous = op
            if returned:
                out.exit.append((off, edge))
            if off in (0x2d0, 0x654):
                require(not returned and off == (0x2d0 if hart else 0x654), "wrong main return")
                returned = True
            if op & 127 == 0x2b:
                require(hart == 1, "unexpected DMA hart")
                out.controls.append((off, edge, op, row))
            elif op & 127 == 0x73 and (960 <= op >> 20 <= 974 or op >> 20 == 1989):
                require(hart == 0, "unexpected CSR hart")
                out.controls.append((off, edge, op, row))
            elif off in SPECIAL:
                out.controls.append((off, edge, op, row))
            if row["is_store"] == b"1" and int(row["alu_result"], 16) in (0x81000040, 0x80002e00):
                require(not hart and off in HOST[1:], "unexpected completion or exit store")
    require(returned, "missing return from main")
    out.stats = dict(issued=count, last_event=prev, sha256=digest.hexdigest())
    return out


def dma_control(hart, events):
    """Q is one edge from issue. R is one edge before the hart result."""
    controls = hart.controls
    counts = [sum(off == pc for off, *_ in controls) for pc, _ in WAITS]
    expected = [0x3bc, 0x3c4, 0x3cc, 0x3d4, 0x3dc, 0x3e4, 0x3e8]
    expected += [0x3ec, 0x3f0]*counts[0] + [0x5ec, 0x600, 0x604, 0x60c] + [0x610, 0x614]*counts[1]
    require(all(counts) and not hart.loads and expected == [c[0] for c in controls],
            "missing or reordered DMA operation")
    requests = iter(events["Q"])
    responses = iter(events["R"])
    results = iter(hart.replies)
    waits, copies = [], []
    for i, (off, edge, op, row) in enumerate(controls):
        if op & 127 != 0x2b:
            continue
        rd = op >> 7 & 31
        a = int(row["opa"], 16)
        extended = a | (0xffffffff00000000 if a >> 31 else 0)
        require(int(row["opb"], 16) == 0 and next(requests, None) == (edge+1, op, rd, extended, 0),
                "DMA issue and request disagree")
        if not rd:
            continue
        reply = next(responses, None)
        require(reply and reply[0] == edge+2 and reply[1] == rd and reply[3] == 0 and
                next(results, None) == (edge+3, rd, reply[2]), "DMA reply or hart result")
        value = reply[2]
        if off in (0x3cc, 0x3e4, 0x604):
            copies.append(edge)
            require(value == len(copies)+1, "wrong DMCPYI ID")
            continue
        phase = int(off == 0x610)
        pc, want = WAITS[phase]
        if controls[i-1][0] == pc-4:
            _, _, load, setup = controls[i-1]
            require(load == (want << 20 | 0x313) and setup["write_rd"] == b"1" and setup["rd"] == b"6" and
                    int(setup["writeback"], 16) == want, "wrong wait constant")
        _, branch_edge, branch, test = controls[i+1]
        require(row["rd"] == b"5" and test["is_branch"] == b"1" and
                test["rs1"] == b"5" and test["rs2"] == b"6", "wrong wait registers")
        require(off == pc and op == POLL and branch == BRANCH and branch_edge > edge+3 and
                int(test["opa"], 16) == value and int(test["opb"], 16) == want,
                "wrong wait selector, dependency or branch")
        final = i+2 == len(controls) or controls[i+2][0] != pc
        require(1 <= value <= want and (value == want) == final and
                int(test["pc_d"], 16) == BASE+pc+(8 if final else 0), "not first completed-ID match")
        if final:
            waits.append(dict(polls=counts[phase], issue=edge, request=edge+1, reply=edge+2,
                              hart_result=edge+3, completed=value, branch=branch_edge))
    require(all(next(it, None) is None for it in (requests, responses, results)), "extra DMA event")
    return copies, waits


def cpu_control(hart, path, mode, markers, end):
    # The passive reader verifies the exact config, STATUS values and poll sequence.
    dma.csr(path, mode, end)
    polls = sum(off == 0x594 for off, *_ in hart.controls)
    want = [0x374, 0x384, 0x518, 0x51c, 0x528, 0x538, 0x544, 0x548, 0x54c,
            0x558, 0x55c, 0x564, 0x568, 0x56c, 0x574, 0x578, 0x57c]
    want += [0x594]*polls + [0x658, 0x670, 0x640, 0x2b04]
    require(polls and want == [e[0] for e in hart.controls], "missing or reordered CPU controls")
    results, at = iter(hart.replies), {}
    with path.open("rb") as f:
        for off, edge, op, row in hart.controls:
            at[off] = edge
            if off in HOST:
                address, value = ((0x81000000, None), (0x81000040, 0x51a70001), (0x80002e00, 1))[HOST.index(off)]
                require(row["is_load" if value is None else "is_store"] == b"1" and row["ls_size"] == b"2"
                        and int(row["alu_result"], 16) == address
                        and (value is None or int(row["gpr_rdata_1"], 16) == value), "wrong host access")
            elif off in MARKERS:
                i = MARKERS.index(off)
                require(markers[i] == edge+1 and int(row["opa"], 16) == 0x51+i, "marker mismatch")
            else:
                reg, rd = op >> 20, op >> 7 & 31
                q = csr.Q.fullmatch(f.readline(64))
                require(q and int(q[1]) == edge+1 and int(q[2]) == reg == int(row["opb"], 16)
                        and int(q[3]) == (rd == 0) and int(q[4], 16) == int(row["opa"], 16), "CSR issue")
                if rd:
                    r = csr.R.fullmatch(f.readline(64))
                    require(r and next(results, None) == (int(r[1])+1, rd, int(r[2], 16)), "CSR hart result")
        require(next(results, None) is None and f.read() == f"END {end}\n".encode(), "extra CSR event")
    require(len(hart.loads) == 1 and hart.loads[0][1] == mode and
            at[0x384] < hart.loads[0][0] < hart.barriers[5][1], "descriptor result")
    return polls, at


def barriers(cpu, dm):
    for h, want in ((cpu, CPU), (dm, DM)):
        require(len(h.barriers) == 12 and all(len(b) == 3 for b in h.barriers)
                and tuple(b[0] for b in h.barriers[:9]) == want, "missing rendezvous")
    for a, b in zip(cpu.barriers, dm.barriers, strict=True):
        require(max(a[1], b[1]) < min(a[2], b[2]), "instruction crossed barrier early")


def epilogue(hart, index):
    """Require the exit anchor, then only a loaded prefix of the seven final ops.

    The first clean host poll can end simulation before WFI. Sparse DASM cannot
    distinguish a dropped final suffix from a pending fetch. Seal the raw bytes.
    """
    last = 0x2ae8 if index else 0x2ab4
    start = next((n for n, (pc, _) in enumerate(hart.exit) if pc == last), None)
    require(start is not None, "missing final runtime barrier")
    pcs = [off for off, _ in hart.exit[start:]]
    required = list(range(last, last+16, 4))
    if not index:
        required += list(range(0x2af8, 0x2b08, 4))
    tail = list(range(0x2ac4, 0x2adc, 4) if index else range(0x2b08, 0x2b20, 4)) + [0x1d8]
    n = len(pcs)-len(required)
    require(0 <= n <= 7 and pcs == required+tail[:n], "truncated exit anchor or changed epilogue")
    return dict(**hart.stats, tail_length=n, wfi=hart.exit[-1][1] if n == 7 else None)


def program(elf):
    import firmware

    app = firmware.verify(elf)
    data = elf.read_bytes()
    require(app["load_sha256"] == LOAD and sha256(data).hexdigest() == app["elf_sha256"],
            "wrong or changed EXP-071 ELF")
    offset, address, size, _ = app["loads"][0]
    words = {address+i*4: op for i, (op,) in enumerate(struct.iter_unpack("<I", data[offset:offset+size]))}
    words.update({0x1000+4*i: op for i, op in enumerate(issued.BOOT)})
    for poll, value in WAITS:
        require([words[BASE+poll+i] for i in (-4, 0, 4, 8, 12)] ==
                [value << 20 | 0x313, POLL, BRANCH, FENCE, BARRIER], "ELF wait mismatch")
    return app, words


def witnesses(logs, end, mode):
    with (logs / "wn_wide.trace").open("rb") as f:
        require(f.readline() in (b"CONFIG 512 0\n", b"CONFIG 512 16\n"), "wrong trace gap")
    with (logs / "wn_banks.trace").open("rb") as f:
        require([f.readline() for _ in range(3)] == [b"RESET 1\n", b"RESET 2\n", b"RESET 3\n"], "reset")
        markers = []
        for row in f:
            if row.startswith(b"M "):
                _, edge, val = row.split()
                require(int(val, 16) == 81+len(markers), "marker value")
                markers.append(int(edge))
            elif row.startswith(b"END "):
                require(row == f"END {end}\n".encode() and len(markers) == 3 and not f.read(), "bank end")
                break
        else:
            raise ValueError("missing bank end")

    accesses = []

    def observe(e):
        if e.addr & ~7 in (0x81000000, 0x81000040, 0x80002e00):
            if e.write:
                require(e.mask == 15, "incomplete external write")
            accesses.append((e.edge, e.addr, e.write, (e.wdata if e.write else e.rdata) & 0xffffffff))

    stats = bus(logs / "wn_narrow.trace", 64, 0, observe)
    require(stats["reset_edges"] == [1, 2, 3], "wrong host reset")
    require([a[1:] for a in accesses] == [(0x81000000, 0, mode), (0x81000040, 1, 0x51a70001),
                                          (0x80002e00, 1, 1)], "mode, tag or exit")
    tohost = accesses[-1][0]
    require(tohost == stats["last_event"] <= end < tohost+100 and end % 100 == 99, "wrong host poll")
    return markers, [a[0] for a in accesses]


def check(run: Path, elf: Path, mode: int) -> dict:
    require(type(mode) is int and mode in (0, 1), "invalid mode")
    app, words = program(elf)
    logs = run / "logs"
    events, end = dma.read_dma(logs / "wn_dma.trace")
    dma.commands(events)  # Match the pre-edge counters, transfer descriptors and result values.
    markers, (descriptor, tag, tohost) = witnesses(logs, end, mode)
    require((run / "status").read_bytes() == b"0\n" and
            (run / "sim.txt").read_bytes().endswith(f"WN_EXIT 0 TIME {2+2*end}\n".encode()),
            "missing clean host exit")
    paths = [logs / f"trace_chip_00_hart_{i:05d}.dasm" for i in range(2)]
    require(sorted(logs.glob("*.dasm")) == paths, "missing or extra hart trace")
    cpu, dm = [scan(path, words, i, end) for i, path in enumerate(paths)]
    barriers(cpu, dm)
    polls, at = cpu_control(cpu, logs / "wn_csr.trace", mode, markers, end)
    copies, waits = dma_control(dm, events)
    require(at[0x384] < descriptor < cpu.loads[0][0] and dm.barriers[5][2] <= copies[0]
            and waits[0]["branch"] < dm.barriers[6][1] < markers[1] < markers[2]
            and markers[2] < copies[2] and waits[1]["branch"] < dm.barriers[8][1]
            < at[0x640] < tag < at[0x2b04] < tohost, "wrong cross-hart order")
    return dict(elf_sha256=app["elf_sha256"], load_sha256=LOAD, mode=mode, markers=markers,
                polls=polls, csr_reads=len(cpu.replies), tag_issue=at[0x640], tohost_issue=at[0x2b04],
                dma_issues=copies, waits=waits, wait_polls=[w["polls"] for w in waits],
                harts=[epilogue(cpu, 0), epilogue(dm, 1)])
