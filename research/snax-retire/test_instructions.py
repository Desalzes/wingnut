"""Synthetic issue fragments only. No simulator or integrated trial."""

from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

import instructions as ins


def hexbytes(v):
    return f"{v:x}".encode()


def wait_fixture(first=(1, 2, 3), last=(3, 4), poll=0x080002ab):
    h = ins.Hart()
    e = {"Q": [], "R": []}

    def send(pc, op, a, answer=None):
        t = 20+10*len(h.controls)
        h.controls.append((pc, t, op, dict(opa=hexbytes(a), opb=b"0", rd=hexbytes(op >> 7 & 31))))
        rd = op >> 7 & 31
        ext = a + (0xffffffff00000000 if a >= 2**31 else 0)
        e["Q"].append((t+1, op, rd, ext, 0))
        if answer is not None:
            e["R"].append((t+2, rd, answer, 0))
            h.replies.append((t+3, rd, answer))

    for i, (src, dst, size) in enumerate(ins.dma.TRANSFERS):
        a, b, c = ((0x3bc, 0x3c4, 0x3cc), (0x3d4, 0x3dc, 0x3e4), (0x5ec, 0x600, 0x604))[i]
        send(a, 0x00d6002b, src)
        send(b, 0x02b5002b, dst)
        send(c, 0x0407052b, size, i+2)
        if i:
            pc, want = ((0x3ec, 3), (0x610, 4))[i-1]
            h.controls.append((pc-4, h.controls[-1][1]+1, (want << 20) + 0x313,
                               dict(write_rd=b"1", rd=b"6", writeback=hexbytes(want))))
            for v in first if i == 1 else last:
                send(pc, poll, 0, v)
                row = dict(opa=hexbytes(v), opb=hexbytes(want), is_branch=b"1", rs1=b"5", rs2=b"6",
                           pc_d=hexbytes(ins.BASE+pc+(8 if v == want else 0)))
                h.controls.append((pc+4, h.controls[-1][1]+4, 0xfe629ee3, row))
    return h, e


def line(t, pc, op, nxt, **fields):
    values = dict.fromkeys(ins.issued.FIELDS.split(), 0)
    values.update(pc_d=nxt, **fields)
    text = "".join(f"'{k}': {v:#x}, " for k, v in values.items())
    return f"{t*1000} {t-3} 3 {pc:#010x} DASM({op:08x}) #; {{{text}}}\n"


class Instructions(unittest.TestCase):
    def test_first_match(self):
        _, waits = ins.dma_control(*wait_fixture())
        self.assertEqual([(w["polls"], w["completed"]) for w in waits], [(3, 3), (2, 4)])
        for altered in [dict(first=(1, 2)), dict(last=()), dict(first=(3, 3)),
                        dict(last=(4, 4)), dict(poll=0x082002ab), dict(poll=0x0800002b)]:
            with self.subTest(altered=altered), self.assertRaises(ValueError):
                ins.dma_control(*wait_fixture(**altered))

    def test_operands_and_replies(self):
        h, events = wait_fixture()
        for pc, name in ((0x3e8, "writeback"), (0x3f0, "opa"), (0x614, "opb"),
                         (0x614, "pc_d"), (0x60c, "write_rd"), (0x600, "opa"),
                         (0x3f0, "rs1"), (0x614, "rs2"), (0x610, "rd")):
            altered = deepcopy(h)
            next(row for s, _, _, row in altered.controls if s == pc)[name] = b"0"
            with self.subTest(pc=pc), self.assertRaises(ValueError):
                ins.dma_control(altered, events)
        for records in (events["Q"], events["R"], h.replies):
            orig = records[-1]
            for i in range(len(orig)):
                records[-1] = (*orig[:i], orig[i] ^ 1, *orig[i+1:])
                with self.assertRaises(ValueError):
                    ins.dma_control(h, events)
            records.pop()
            with self.assertRaises(ValueError):
                ins.dma_control(h, events)
            records.append(orig)

    def test_control_flow(self):
        pc = ins.BASE+0x614
        self.assertEqual(ins.target(pc, 0xfe629ee3, 3, 4), pc-4)
        self.assertEqual(ins.target(pc, 0xfe629ee3, 4, 4), pc+4)
        # A tiny synthetic jump to a main return, with one intervening stall.
        ret = ins.BASE+0x654
        words = {0x1000: 0xf1402573, 0x1004: 0x280e7, ret: 0x8067}
        rows = [line(8, 0x1000, words[0x1000], 0x1004),
                line(9, 0x1004, 0, 0x1004, stall=1, retire_load=1),
                line(10, 0x1004, words[0x1004], ret, opa=ret), line(11, ret, words[ret], 0)]
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/"hart"
            p.write_text("".join(rows))
            self.assertEqual(ins.scan(p, words, 0, 11).stats["issued"], 3)
            for bad in [rows[:-1], rows[1:], rows[:2]+rows[3:],
                        [rows[0].replace("f1402573", "f1402577")]+rows[1:],
                        rows[:2]+[rows[2].replace("'opa': 0x80000654", "'opa': 0x80000600")]+rows[3:]]:
                p.write_text("".join(bad))
                with self.assertRaises(ValueError):
                    ins.scan(p, words, 0, 11)

    def test_barrier_and_epilogue(self):
        a, b = ins.Hart(), ins.Hart()
        for h, sites in ((a, ins.CPU), (b, ins.DM)):
            h.barriers = [[pc, i*10, i*10+2] for i, pc in enumerate((*sites, 1, 2, 3))]
        ins.barriers(a, b)
        b.barriers[6][1] += 2
        with self.assertRaises(ValueError):
            ins.barriers(a, b)
        for i, start, tail in ((0, 0x2ab4, 0x2b08), (1, 0x2ae8, 0x2ac4)):
            path = list(range(start, start+16, 4))
            if not i:
                path += list(range(0x2af8, 0x2b08, 4))
            ops = list(range(tail, tail+24, 4)) + [0x1d8]
            for n in range(8):
                a.exit = [(pc, t) for t, pc in enumerate(path+ops[:n])]
                result = ins.epilogue(a, i)
                self.assertEqual(result["tail_length"], n)
                self.assertEqual(result["wfi"] is not None, n == 7)
            for bad in (path[:-1], path+ops[1:], path+ops+[0x1dc]):
                a.exit = [(pc, t) for t, pc in enumerate(bad)]
                with self.assertRaises(ValueError):
                    ins.epilogue(a, i)

    def test_cpu_requests(self):
        h = ins.Hart(loads=[(24, 1)], barriers=[[0, 30, 35]]*6)
        log = []
        def emit(pc, op=0, **row):
            t = 10*(1+len(h.controls))
            h.controls.append((pc, t, op, {k: hexbytes(v) for k, v in row.items()}))
            return t

        def request(pc, reg, data=0, reply=None):
            rd = (11 if pc in (0x51c, 0x528) else 10) if reply is not None else 0
            t = emit(pc, (reg << 20) | (rd << 7) | 0x73, opa=data, opb=reg)
            log.append(f"Q {t+1} {reg} {int(not rd)} {data:08x}\n")
            if rd:
                r = t+1+int(reg == 974)
                log.append(f"R {r} {reply:08x}\n")
                h.replies.append((r+1, rd, reply))

        markers = [emit(0x374, opa=81)+1]
        emit(0x384, is_load=1, ls_size=2, alu_result=0x81000000)
        markers.append(emit(0x518, opa=82)+1)
        request(0x51c, 974, reply=0)
        request(0x528, 971, reply=0)
        sites = (0x538, 0x544, 0x548, 0x54c, 0x558, 0x55c, 0x564, 0x568, 0x56c, 0x574)
        for i, pc in enumerate(sites):
            request(pc, 960+i, ins.csr.CONFIG[i])
        request(0x578, 973, 1)
        request(0x57c, 970, 1)
        request(0x594, 974, reply=9)
        request(0x594, 974, reply=11)
        request(0x658, 971, reply=0)
        markers.append(emit(0x670, opa=83)+1)
        emit(0x640, is_store=1, ls_size=2, alu_result=0x81000040, gpr_rdata_1=0x51a70001)
        emit(0x2b04, is_store=1, ls_size=2, alu_result=0x80002e00, gpr_rdata_1=1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"csr"
            path.write_text("".join(log)+"END 999\n")
            self.assertEqual(ins.cpu_control(h, path, 1, markers, 999)[0], 2)
            for pc, key in ((0x374, "opa"), (0x384, "alu_result"), (0x594, "opb"),
                            (0x640, "gpr_rdata_1"), (0x2b04, "ls_size")):
                altered = deepcopy(h)
                next(row for s, _, _, row in altered.controls if s == pc)[key] = b"0"
                with self.assertRaises(ValueError):
                    ins.cpu_control(altered, path, 1, markers, 999)
            h.replies.pop()
            with self.assertRaises(ValueError):
                ins.cpu_control(h, path, 1, markers, 999)
