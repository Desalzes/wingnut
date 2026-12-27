"""Small synthetic DASM and control fragments. No build or simulation."""

from io import BytesIO
from pathlib import Path
import tempfile
import unittest

import issued


def line(edge, pc, op, nxt, **extra):
    values = dict.fromkeys(issued.FIELDS.split(), 0)
    values.update(pc_d=nxt, **extra)
    body = "".join(f"'{k}': {v:#x}, " for k, v in values.items())
    return f"{1000*edge} {edge-3} 3 {pc:#010x} DASM({op:08x}) #; {{{body}}}\n"


def controls(mode):
    events, returns, loads, log, markers = [], [], [], [], []
    config = iter((0x10004100, 0, 8, 2112, 8, 0x10008300, 0, 8, 256, 8, mode, 1))
    answers = iter((0, 0, mode*8+1, mode*8+3, 0))
    sites = list(issued.CPU)
    sites.insert(sites.index(0x590), 0x590)
    for index, site in enumerate(sites, 1):
        edge = index*20
        row = {}
        events.append((site, edge, row))
        if site == 0x384:
            loads.append((edge+4, mode))
            row.update(is_load=b"1", alu_result=b"81000000", ls_size=b"2")
        if site in (0x638, 0x2afc):
            address, data = (b"81000040", b"51a70001") if site == 0x638 else (b"80002e00", b"1")
            row.update(is_store=b"1", alu_result=address, ls_size=b"2", gpr_rdata_1=data)
        if site not in issued.verify_elf.CONTROL:
            continue
        op = issued.verify_elf.CONTROL[site]
        addr, rd = op >> 20, (op >> 7) & 31
        if addr == 1989:
            row["opa"] = f"{81+len(markers):x}".encode()
            markers.append(edge+1)
            continue
        value = 0 if rd else next(config)
        row.update(opa=f"{value:x}".encode(), opb=f"{addr:x}".encode())
        log.append(f"Q {edge+1} {addr} {int(not rd)} {value:08x}\n")
        if rd:
            reply, result = edge+1+(addr == 974), next(answers)
            log.append(f"R {reply} {result:08x}\n")
            returns.append((reply+1, rd, result))
    return events, returns, loads, log, markers


class Issued(unittest.TestCase):
    def test_stream(self):
        end = 0x800001d8
        words = {0x1000: 0xf1402573, 0x1004: 0x280e7, end: 0x10500073}
        rows = [line(10, 0x1000, words[0x1000], 0x1004),
                line(12, 0x1004, 0, 0x1004, stall=1, exception=1, retire_load=1),
                line(13, 0x1004, words[0x1004], end), line(15, end, words[end], end+4)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "hart.dasm"

            def read(lines):
                path.write_text("".join(lines))
                return issued.scan(path, words, 0, 20)[-1]["issued"]

            self.assertEqual(read(rows), 3)
            for wrong in [rows[:-1], rows+rows[-1:], rows[2:], rows[:2]+rows[3:],
                          [rows[0].replace("f1402573", "f1402577")]+rows[1:],
                          [rows[0].replace("10000 ", "11000 ")]+rows[1:],
                          [rows[0].replace("'exception': 0x0", "'exception': 0x1")]+rows[1:],
                          rows[:-1]+[rows[-1][:-1]]]:
                with self.assertRaises(ValueError):
                    read(wrong)

    def test_cpu(self):
        for mode in (0, 1):
            events, returns, loads, log, markers = controls(mode)

            def read(events=events, ret=returns, rows=log, obs=markers):
                stream = BytesIO(("".join(rows) + "END 999\n").encode())
                return issued.cpu(events, ret, loads, stream, mode, obs, 999)

            self.assertEqual(len(read()[0x590]), 2)
            for site, field in ((0x374, "opa"), (0x384, "alu_result"), (0x534, "opa"),
                                (0x578, "opb"), (0x638, "gpr_rdata_1"), (0x2afc, "gpr_rdata_1")):
                bad = [(s, e, dict(r, **{field: b"ff"}) if s == site else r) for s, e, r in events]
                with self.subTest(site=site), self.assertRaises(ValueError):
                    read(events=bad)
            for change in (dict(ret=returns[:-1]), dict(obs=markers[::-1]), dict(events=events[1:]),
                           dict(rows=log[:16]+log[18:]), dict(rows=log+log[-2:])):
                with self.assertRaises(ValueError):
                    read(**change)

    def test_dma(self):
        values = iter((0x81001000, 0x10000000, 16384, 0x81005000, 0x10004000, 256,
                       0x10008300, 0x81006000, 2048))
        events, replies = [], []
        for i, site in enumerate(issued.DM):
            row = {}
            if site in issued.verify_elf.DMA:
                if site in (0x3e8, 0x608):
                    replies.append((i*10+3, 5, 0))
                else:
                    row.update(opa=f"{next(values):x}".encode(), opb=b"0")
                    if site in (0x3cc, 0x3e4, 0x600):
                        replies.append((i*10+3, 10, i))
            events.append((site, i*10, row))
        issued.dma(events, replies)
        for bad in [replies[:-1], replies[:-1]+[(replies[-1][0], 5, 1)], replies[::-1]]:
            with self.assertRaises(ValueError):
                issued.dma(events, bad)
        for site, field in ((0x3bc, "opb"), (0x3e4, "opa"), (0x5fc, "opa")):
            bad = [(s, e, dict(r, **{field: b"1"}) if s == site else r) for s, e, r in events]
            with self.assertRaises(ValueError):
                issued.dma(bad, replies)
