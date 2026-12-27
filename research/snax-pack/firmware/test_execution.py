"""Synthetic DASM, CSR and DMA fragments. No model or integrated trials."""

from copy import deepcopy
import os
from pathlib import Path
import struct
import tempfile
import unittest

import execution as ex


def hx(n):
    return f"{n:x}".encode()


def line(edge, pc, op, nxt, **fields):
    values = dict.fromkeys(ex.issued.FIELDS.split(), 0)
    values.update(pc_d=nxt, **fields)
    text = "".join(f"'{k}': {v:#x}, " for k, v in values.items())
    return f"{edge*1000} {edge-3} 3 {pc:#010x} DASM({op:08x}) #; {{{text}}}\n"


def transfers(first=(1, 2, 3), last=(3, 4)):
    h = ex.Hart()
    e = {"Q": [], "R": []}

    def send(pc, a, value=None):
        t = 20+10*len(h.controls)
        op = ex.elf.DMA[pc]
        rd = op >> 7 & 31
        h.controls.append((pc, t, op, dict(opa=hx(a), opb=b"0", rd=hx(rd))))
        ext = a | (0xffffffff00000000 if a >> 31 else 0)
        e["Q"].append((t+1, op, rd, ext, 0))
        if value is not None:
            e["R"].append((t+2, rd, value, 0))
            h.replies.append((t+3, rd, value))

    for i, (src, dst, n) in enumerate(ex.dma.TRANSFERS):
        a, b, c = ((0x40c, 0x414, 0x41c), (0x424, 0x42c, 0x434), (0x744, 0x758, 0x75c))[i]
        send(a, src)
        send(b, dst)
        send(c, n, i+2)
        if i:
            pc, want = ex.elf.WAITS[i-1]
            h.controls.append((pc-4, h.controls[-1][1]+1, want << 20 | 0x313,
                               dict(write_rd=b"1", rd=b"6", writeback=hx(want))))
            for v in first if i == 1 else last:
                send(pc, 0, v)
                row = dict(opa=hx(v), opb=hx(want), is_branch=b"1", rs1=b"5", rs2=b"6",
                           pc_d=hx(ex.BASE+pc+(8 if v == want else 0)))
                h.controls.append((pc+4, h.controls[-1][1]+4, 0xfe629ee3, row))
    return h, e


def controls(path, mode):
    h, markers, lines = ex.Hart(), [], []
    args = dict(enumerate(ex.csr.CONFIG, 960)) | {973: 1, 970: 1, 975: 1}
    pcs = [0x3c4]
    if mode:
        pcs += [0x6cc, 0x7a4, 0x7b4, 0x7b4]
    pcs += [0x700, 0x704, 0x710, *range(0x7f0, 0x838, 4), 0x83c, 0x83c, 0x870, 0x888]
    for i, pc in enumerate(pcs):
        if pc not in ex.elf.CONTROL:
            continue
        t = 100+10*i
        word = ex.elf.CONTROL[pc]
        reg, rd = word >> 20, word >> 7 & 31
        a = args.get(reg, 0)
        if pc in ex.elf.MARKERS:
            a = 0x51+len(markers)
            markers.append(t+1)
        h.controls.append((pc, t, word, dict(opa=hx(a), opb=hx(reg))))
        if reg == 1989:
            continue
        lines.append(f"Q {t+1} {reg} {int(rd == 0)} {a:08x}\n")
        if rd:
            expected = {0x7b4: 1 if pcs[i+1] == pc else 3, 0x83c: 9 if pcs[i+1] == pc else 11}.get(pc, 0)
            lines.append(f"R {t+2} {expected:08x}\n")
            h.replies.append((t+3, rd, expected))
            h.controls.append((pc+(8 if pc == 0x704 else 4), t+4, 0, dict(opa=hx(expected))))
    path.write_text("".join(lines)+"END 999\n")
    return h, path, mode, markers, 999


class Replay(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "trace"

    def test_dma_first_match_and_operand(self):
        h, e = transfers()
        _, waits, _ = ex.dma_control(h, e)
        self.assertEqual([(w["polls"], w["completed"]) for w in waits], [(3, 3), (2, 4)])
        for changed in [dict(first=(1, 2)), dict(last=()), dict(first=(3, 3)), dict(last=(4, 4))]:
            with self.assertRaises(ValueError):
                ex.dma_control(*transfers(**changed))
        for pc, field in ((0x438, "writeback"), (0x768, "rd"), (0x76c, "opa"), (0x440, "pc_d")):
            bad = deepcopy(h)
            next(row for off, _, _, row in bad.controls if off == pc)[field] = b"0"
            with self.assertRaises(ValueError):
                ex.dma_control(bad, e)
        for records in (e["Q"], e["R"], h.replies):
            last = records.pop()
            with self.assertRaises(ValueError):
                ex.dma_control(h, e)
            records.append(last)

    def test_csr_hart_result_and_order(self):
        for mode in (0, 1):
            args = controls(self.path, mode)
            result = ex.cpu_control(*args)
            self.assertEqual((result["polls"], result["packer_polls"]), (2, 2*mode))
            for records in (args[0].controls, args[0].replies):
                last = records.pop()
                with self.assertRaises(ValueError):
                    ex.cpu_control(*args)
                records.append(last)
            args[3][1] += 1
            with self.assertRaisesRegex(ValueError, "marker"):
                ex.cpu_control(*args)
            args[3][1] -= 1
            self.path.write_text(self.path.read_text().replace(" 973 1 00000001", " 973 1 00000000"))
            with self.assertRaisesRegex(ValueError, "CSR issue"):
                ex.cpu_control(*args)
        args = controls(self.path, 1)
        args[0].replies[2] = (*args[0].replies[2][:2], 7)
        self.path.write_text(self.path.read_text().replace("00000003\n", "00000007\n"))
        with self.assertRaisesRegex(ValueError, "status"):
            ex.cpu_control(*args)

    def test_boot_offload_and_stalled_return(self):
        ret, wfi = ex.BASE+0x344, ex.BASE+0x1d8
        words = {0x1000: 0xf1402573, 0x1004: 0x280e7, ret: 0x8067, wfi: 0x10500073}
        rows = [line(8, 0x1000, words[0x1000], 0x1004), line(9, 0x1004, 0, 0, stall=1, retire_acc=1),
                line(10, 0x1004, words[0x1004], ret, opa=ret), line(11, ret, words[ret], wfi, opa=wfi),
                line(13, wfi, words[wfi], wfi+4)]
        self.path.write_text("".join(rows))
        result = ex.scan(self.path, words, 0, 14, iter(()))
        self.assertEqual((result.stats["issued"], result.stats["wfi"], result.replies), (4, 13, []))
        for bad in [rows[:-1], rows[1:], rows+rows[-1:], [rows[0].replace("f1402573", "f1402577")]+rows[1:],
                    rows[:2]+[rows[2].replace("0x80000344", "0x80000340", 1)]+rows[3:]]:
            self.path.write_text("".join(bad))
            with self.assertRaises(ValueError):
                ex.scan(self.path, words, 0, 14, iter(()))

    def test_shared_flag_retirement(self):
        pc, ret, wfi = [ex.BASE+i for i in (0x724, 0x344, 0x1d8)]
        words = {0x1000: 0x280e7, pc: 0x00482503, pc+4: 0x8067, ret: 0x8067, wfi: 0x10500073}
        rows = [line(8, 0x1000, words[0x1000], pc, opa=pc),
                line(9, pc, words[pc], pc+4, is_load=1, ls_size=2, rd=10, opa=ex.BASE+0x3070,
                     opb=4, alu_result=ex.BASE+0x3074),
                line(10, pc+4, 0, 0, stall=1, retire_load=1, lsu_rd=10),
                line(11, pc+4, 0x8067, ret, opa=ret), line(12, ret, 0x8067, wfi, opa=wfi),
                line(13, wfi, words[wfi], wfi+4)]
        def scan(lines):
            self.path.write_text("".join(lines))
            return ex.scan(self.path, words, 0, 14, iter([(0x724, ex.BASE+0x3074, 0)]))
        self.assertEqual(scan(rows).flags[0x724], [9, 10])
        for bad in [rows[:2]+rows[3:], rows[:2]+[rows[2].replace("ld_result_32': 0x0", "ld_result_32': 0x3")]+rows[3:]]:
            with self.assertRaises(ValueError):
                scan(bad)

    def test_barrier_and_exit_routes(self):
        for mode in (0, 1):
            cpu, dm = ex.Hart(), ex.Hart()
            for i, h in enumerate((cpu, dm)):
                common = [0x26c, 0x2b0, 0x2d4, 0x394]
                if i:
                    sites = [0x3a0, 0x3a8, 0x448, 0x460 if mode else 0x6e0, 0x720, 0x774,
                             0x2ca0, 0x2ca8, 0x2d00]
                    h.exit = [*range(0x2ca0, 0x2cc4, 4), *range(0x2cf4, 0x2d10, 4),
                              *range(0x2cdc, 0x2cf4, 4), 0x1d8]
                else:
                    sites = [0x3cc, 0x3ec, 0x448, 0x6e0, 0x720, 0x774, 0x2ad0, 0x2ad8, 0x2ccc]
                    h.exit = [*range(0x2ad0, 0x2ae4, 4), *range(0x2ccc, 0x2cdc, 4),
                              *range(0x2d10, 0x2d38, 4), 0x1d8]
                h.barriers = [[pc, 10*j+i, 10*j+3] for j, pc in enumerate(common+sites)]
            ex.synchronize(cpu, dm, mode)
            with self.assertRaisesRegex(ValueError, "barrier sequence"):
                ex.synchronize(cpu, dm, 1-mode)
            dm.barriers[6][1] += 2
            with self.assertRaisesRegex(ValueError, "premature"):
                ex.synchronize(cpu, dm, mode)
            cpu.exit.pop()
            with self.assertRaisesRegex(ValueError, "WFI"):
                ex.synchronize(cpu, dm, mode)

    def test_first_poll_and_observables(self):
        root = self.path.parent
        logs = root / "logs"
        logs.mkdir()
        (root / "status").write_bytes(b"0\n")
        (root / "sim.txt").write_bytes(b"WN_EXIT 0 TIME 400\nWN_DRAIN 200 TIME 600\n")
        (logs / "wn_banks.trace").write_bytes(b"RESET 1\nRESET 2\nRESET 3\nM 10 51\nM 50 52\nM 65 53\nEND 299\n")
        (logs / "wn_wide.trace").write_bytes(b"CONFIG 512 16\n")
        narrow = logs / "wn_narrow.trace"
        data = (b"CONFIG 64 0\nRESET 1\nRESET 2\nRESET 3\n"
                b"REQ 20 0 1 1 000081000000 00 0000000000000000 a5a5a5a500000001\n"
                b"REQ 80 1 1 1 000081000040 0f 0000000051a70001 0000000000000000\n"
                b"REQ 100 1 1 1 000080003000 0f 0000000000000001 0000000000000000\n")
        narrow.write_bytes(data)
        self.assertEqual(ex.witnesses(root, 1, 199, 299), ([10, 50, 65], [20, 80, 100]))
        for old, new in ((b"003000", b"002e00"), (b"REQ 100", b"REQ 99"), (b"0f", b"07"), (b"51a70001", b"e0000003")):
            narrow.write_bytes(data.replace(old, new))
            with self.assertRaises(ValueError):
                ex.witnesses(root, 1, 199, 299)
        with self.assertRaisesRegex(ValueError, "interval"):
            ex.witnesses(root, 1, 199, 298)

    @unittest.skipUnless(os.environ.get("WN_PACK_ELF"), "linked application needed for the stripe sites")
    def test_linked_stripes_and_inactive_arm(self):
        data = Path(os.environ["WN_PACK_ELF"]).read_bytes()
        ex.elf.inspect(data)
        host = bytes(range(256))*104
        packed = bytes(range(256))*66
        addresses = set()
        for hart in (0, 1):
            idle = list(ex.accesses(hart, 1, host, packed))
            self.assertFalse(any(ex.SPM <= addr < ex.SPM+0x8b00 for _, addr, _ in idle))
            seq = list(ex.stripe(hart, host, packed))
            self.assertEqual(len(seq), 2048+32+64+8192)
            h = ex.Hart(stats=dict(w=0, x=0, header=0, mask=0))
            ordered = {pc for pc, _, _ in seq}
            selected = [pc for pc in range(0x4d0, 0x68c, 4) if data[0x1000+pc] & 127 in (3, 35)]
            self.assertEqual(sorted(ordered), selected)
            self.assertEqual([pc for pc, _, _ in seq], (selected[:12] + selected[12:]*64)*8)
            for pc, addr, value in seq:
                self.assertNotIn(addr, addresses)
                addresses.add(addr)
                op, = struct.unpack_from("<I", data, 0x1000+pc)
                load = op & 127 == 3
                size = op >> 12 & 7
                base = ex.SPM+0x4100 if not load else ex.SPM+0x4000 if addr >= ex.SPM+0x4000 else ex.SPM
                stride = 264 if not load else 4 if base != ex.SPM else 1
                self.assertEqual(((addr-base)//stride//16)%2, hart)
                row = dict(alu_result=hx(addr), opa=hx(addr), opb=b"0", is_load=hx(int(load)),
                           is_store=hx(int(not load)), rd=hx(op >> 7 & 31), gpr_rdata_1=hx(value),
                           ls_size=hx(size))
                ex.memory(h, {}, iter([(pc, addr, value)]), pc, 123, op, row)
            self.assertEqual([h.stats[k] for k in ("w", "x", "header", "mask")], [2048, 32, 64, 8192])
            for expected in (iter(idle), iter([(*seq[-1][:2], value ^ 1)])):
                with self.assertRaises(ValueError):
                    ex.memory(h, {}, expected, pc, 123, op, row)
