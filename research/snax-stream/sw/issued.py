"""Optional EXP-070 tracing control. Validate hart issue, not memory commit.

Read both DASM files once. Only control operations are retained. Compare
against the accepted CSR log and observable edges independently of the
accelerator, SRAM and external memory checks. This reader requires the
complete gap-zero controls through WFI. It is not a generic FESVR exit test.
"""

from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import re
import struct

if __package__:
    from . import csr, verify_elf
else:
    import csr
    import verify_elf


require = csr.require
BASE = verify_elf.ENTRY
BOOT = (0xf1402573, 0x00000597, 0x02058593, 0x00000297, 0x0142a283, 0x000280e7)
FIELDS = ("source stall exception rs1 rs2 rd is_load is_store is_branch pc_d opa opb "
          "opa_select opb_select write_rd csr_addr writeback gpr_rdata_1 ls_size ld_result_32 "
          "lsu_rd retire_load alu_result ls_amo retire_acc acc_pid acc_pdata_32 fpu_offload is_seq_insn")
LINE = re.compile(rb" *([0-9]+) +([0-9]+) +3 0x([0-9a-f]{8}) DASM\(([0-9a-f]{8})\) #; \{" +
                  b"".join(b"'" + s.encode() + b"': 0x(?P<" + s.encode() + b">[0-9a-f]{1,8}), "
                           for s in FIELDS.split()) + rb"\}\n")
PREFIX = (0x240, 0x284, 0x2a8, 0x348)
TAIL = (0x5c4, 0x614)
CPU = (*PREFIX, 0x374, 0x37c, 0x384, 0x39c, 0x3f4, 0x514, 0x518, 0x524,
       0x534, 0x540, 0x544, 0x548, 0x554, 0x558, 0x560, 0x564, 0x568, 0x570,
       0x574, 0x578, 0x590, 0x650, 0x668, *TAIL, 0x638, 0x2afc)
DM = (*PREFIX, 0x354, 0x360, 0x3bc, 0x3c4, 0x3cc, 0x3d4, 0x3dc, 0x3e4, 0x3e8,
      0x3f4, 0x5c4, 0x5e8, 0x5fc, 0x600, 0x608, 0x614)
WATCH = set(CPU + DM) | {0x2e0, 0x5b4}


def scan(path, words, hart, limit):
    digest = sha256()
    expected = 0x1000
    previous = issued = 0
    parked = False
    controls, replies, loads = [], [], []
    with path.open("rb") as stream:
        while line := stream.readline(2048):
            digest.update(line)
            m = LINE.fullmatch(line)
            require(m and m["source"] == b"0", "invalid Snitch DASM row")
            # Three reset edges. cc.cycle counts only released edges.
            edge = int(m[2]) + 3
            require(not parked and previous < edge <= limit and int(m[1]) == 1000*edge, "invalid DASM time")
            previous = edge
            pc, op = int(m[3], 16), int(m[4], 16)
            require(pc == expected, f"hart {hart} discontinuous PC at edge {edge}")
            require(all(m[k] in (b"0", b"1") for k in ("stall", "retire_acc", "retire_load")),
                    "invalid retirement flags")
            if m["retire_acc"] == b"1" and BASE+0x1e0 <= pc < BASE+0x670:
                replies.append((edge, int(m["acc_pid"], 16), int(m["acc_pdata_32"], 16)))
            if m["retire_load"] == b"1" and int(m["lsu_rd"], 16) == 17 and BASE+0x384 <= pc <= BASE+0x39c:
                loads.append((edge, int(m["ld_result_32"], 16)))
            if m["stall"] == b"1":
                require(m["retire_load"] == b"1" or m["retire_acc"] == b"1", "empty stall row")
                continue
            require(m["exception"] == b"0" and words.get(pc) == op,
                    f"hart {hart} exception, PC or instruction at edge {edge}")
            if pc == 0x1000:
                require(not issued and int(m["writeback"], 16) == hart, "wrong boot hart")
            issued += 1
            parked = pc == BASE+0x1d8 and op == 0x10500073
            expected = int(m["pc_d"], 16)
            if op & 127 not in (0x63, 0x67, 0x6f):
                require(expected == pc+4, f"wrong next PC at edge {edge}")
            off = pc-BASE
            if op & 127 == 0x2b:
                require(hart == 1 and off in verify_elf.DMA, "unexpected DMA instruction")
            if op & 127 == 0x73 and (960 <= op >> 20 <= 974 or op >> 20 == 1989):
                require(hart == 0 and off in verify_elf.CONTROL, "unexpected control instruction")
            if off in WATCH:
                controls.append((off, edge, m))
            if m["is_store"] == b"1" and int(m["alu_result"], 16) in (0x81000040, 0x80002e00):
                require(not hart and off in (0x638, 0x2afc), "unexpected completion or exit")
    # Both reviewed gap-zero controls run through the CRT park instruction.
    require(parked, "missing CRT park")
    return controls, replies, loads, {"issued": issued, "last_issue_or_retire": previous,
                                     "sha256": digest.hexdigest()}


def order(events, want):
    seq, by_site = [], defaultdict(list)
    for off, edge, row in events:
        if off not in (0x590, 0x3e8, 0x608) or not seq or off != seq[-1]:
            seq.append(off)
        by_site[off].append(edge)
    require(tuple(seq) == want, "missing, repeated or reordered application operations")
    return by_site


def cpu(events, replies, loads, control, mode, markers, end):
    at = order(events, CPU)
    require(len(loads) == 1 and at[0x384][0] < loads[0][0] < at[0x39c][0] and loads[0][1] == mode,
            "descriptor retirement mismatch")
    writes = dict(enumerate((*csr.CONFIG, 1), 960))
    writes[973] = mode
    poll = 0
    returned = iter(replies)
    for off, edge, row in events:
        if off in (0x384, 0x638, 0x2afc):
            addr, value = {0x384: (0x81000000, None), 0x638: (0x81000040, 0x51a70001),
                           0x2afc: (0x80002e00, 1)}[off]
            flag = "is_load" if value is None else "is_store"
            require(row[flag] == b"1" and row["ls_size"] == b"2" and int(row["alu_result"], 16) == addr
                    and (value is None or int(row["gpr_rdata_1"], 16) == value), "wrong host access")
        if off not in verify_elf.CONTROL:
            continue
        op = verify_elf.CONTROL[off]
        addr, rd = op >> 20, op >> 7 & 31
        operand = int(row["opa"], 16)
        if addr == 1989:
            n = (0x374, 0x514, 0x668).index(off)
            require(operand == 0x51+n and markers[n] == edge+1, "observable mismatch")
            continue
        # The app never queues a second outstanding CSR read. Each accepted
        # request follows issue by one registered offload edge.
        q = csr.Q.fullmatch(control.readline(64))
        require(q and int(q[1]) == edge+1 and int(q[2]) == int(row["opb"], 16) == addr and
                int(q[3]) == (rd == 0) and int(q[4], 16) == operand, "CSR issue mismatch")
        if not rd:
            require(operand == writes[addr], "wrong CSR write value")
            continue
        value = 0
        if off == 0x590:
            poll += 1
            value = mode*8 + (3 if poll == len(at[off]) else 1)
        r = csr.R.fullmatch(control.readline(64))
        require(operand == 0 and r and int(r[1]) == edge+1+(addr == 974) and int(r[2], 16) == value,
                "CSR response mismatch")
        ret = next(returned, None)
        require(ret == (int(r[1])+1, rd, value), "CSR retirement mismatch")
    require(not next(returned, None) and control.readline(64) == f"END {end}\n".encode()
            and not control.read(1), "unmatched CSR event")
    return at


def dma(events, replies):
    at = order(events, DM)
    expected = dict(zip((0x3bc, 0x3c4, 0x3cc, 0x3d4, 0x3dc, 0x3e4, 0x5e8, 0x5fc, 0x600),
                        (0x81001000, 0x10000000, 16384, 0x81005000, 0x10004000, 256,
                         0x10008300, 0x81006000, 2048), strict=True))
    returns = iter(replies)
    for index, (off, edge, row) in enumerate(events):
        if off in expected:
            require(int(row["opa"], 16) == expected[off] and int(row["opb"], 16) == 0, "DMA operand")
        if off in (0x3cc, 0x3e4, 0x600):
            ret = next(returns, None)
            until = at[{0x3cc: 0x3e4, 0x3e4: 0x3f4, 0x600: 0x614}[off]][0]
            require(ret and edge < ret[0] < until and ret[1] == 10, "missing DMA transfer ID")
        if off in (0x3e8, 0x608):
            ret = next(returns, None)
            require(ret and edge < ret[0] < events[index+1][1] and ret[1:] == (5, int(edge != at[off][-1])),
                    "wrong DMA busy retirement")
    require(not next(returns, None), "extra DMA retirement")
    return at


def geometry(logs):
    with (logs / "wn_wide.trace").open("rb") as stream:
        require(stream.readline(64) == b"CONFIG 512 0\n", "expected gap zero")
    with (logs / "wn_banks.trace").open("rb") as stream:
        for i in (1, 2, 3):
            require(stream.readline(64) == f"RESET {i}\n".encode(), "unexpected reset")
        markers = []
        for line in stream:
            if line.startswith(b"M "):
                m = re.fullmatch(rb"M ([1-9][0-9]{0,6}) (5[123])\n", line)
                require(m and int(m[2], 16) == 0x51+len(markers), "bad observable order")
                markers.append(int(m[1]))
            elif line.startswith(b"END "):
                m = re.fullmatch(rb"END ([1-9][0-9]{0,6})\n", line)
                require(m and int(m[1]) <= 5_000_000 and not stream.read(1) and len(markers) == 3,
                        "bad bank footer or markers")
                return markers, int(m[1])
            else:
                require(line.startswith((b"B ", b"D ")), "unexpected bank monitor row")
    raise ValueError("missing bank footer")


def check(run: Path, elf: Path, mode: int) -> dict:
    require(type(mode) is int and mode in (0, 1), "expected demand or stream")
    raw = elf.read_bytes()
    reviewed = verify_elf.inspect_image(raw)
    offset, address, size, _ = verify_elf.LOADS[0]
    words = {address+4*i: op for i, (op,) in enumerate(struct.iter_unpack("<I", raw[offset:offset+size]))}
    words.update({0x1000+4*i: op for i, op in enumerate(BOOT)})
    logs = run / "logs"
    markers, end = geometry(logs)
    harts = [logs / f"trace_chip_00_hart_{i:05d}.dasm" for i in range(2)]
    require(sorted(logs.glob("trace_chip*_hart*.dasm")) == harts, "missing or extra harts")
    events, replies, loads, compute = scan(harts[0], words, 0, end)
    with (logs / "wn_csr.trace").open("rb") as control:
        c = cpu(events, replies, loads, control, mode, markers, end)
    reads = len(replies)
    events, replies, loads, mover = scan(harts[1], words, 1, end)
    d = dma(events, replies)
    require(not loads and d[0x348][0] < c[0x374][0] and d[0x354][0] < c[0x384][0]
            and c[0x39c][0] < d[0x3bc][0] and d[0x3f4][0] < c[0x514][0]
            and c[0x5c4][0] < d[0x5e8][0] and d[0x614][0] < c[0x638][0], "cross-hart ordering")
    return {"elf_sha256": reviewed["elf_sha256"], "mode": mode, "harts": [compute, mover],
            "markers": markers, "polls": len(c[0x590]), "csr_reads": reads,
            "dma_issues": [d[i][0] for i in (0x3cc, 0x3e4, 0x600)],
            "wait_polls": [len(d[i]) for i in (0x3e8, 0x608)],
            "tag_issue": c[0x638][0], "tohost_issue": c[0x2afc][0]}
