"""Synthetic bank traces for EXP-070. No simulator or generated cluster required."""

from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from external import banks
from external.test_trace import sample
from external.trace import check as check_external


def fixture(folder):
    host, _, wide, narrow = sample(folder, mode=1, gap=1)
    # Insert a software interval before output. Preserve the external payload.
    for path in (wide, narrow):
        lines = []
        for line in path.read_text().splitlines():
            fields = line.split()
            if fields[0] == "REQ" and int(fields[1]) > 300:
                fields[1] = str(int(fields[1])+25000)
            lines.append(" ".join(fields) + "\n")
        path.write_text("".join(lines))
    external = check_external(folder, 1, host, 10)

    def mask(value):
        return sum((0, 1, 16)[value >> (2*j) & 3] << j for j in range(4))

    packed = b"".join(host[0x5000+4*g:0x5004+4*g] + bytes(4) +
                      bytes(map(mask, host[0x1000+g:0x5000:64])) for g in range(64))
    y = (folder / "final.bin").read_bytes()[0x6000:]
    data = host[0x1000:0x5100] + packed + y
    acc = dict(reads=[], writes=[], mode=1, mode_we=21605, start=21608, done=25018, last_edge=25500)
    records = {(1, 0): "RESET 1", (2, 0): "RESET 2", (10, -1): "M 10 51",
               (21600, -1): "M 21600 52", (25020, -1): "M 25020 53", (25500, 64): "END 25500"}

    def event(t, address, write, enable):
        bank = (address//8) % 32
        row = address//256
        value = int.from_bytes(data[address:address+8], "little")
        records[t, 2*bank+1] = f"B {t} {bank} {row} {write} {enable:02x} {value if write else 0:016x}"
        if not write:
            records[t+1, 2*bank] = f"D {t+1} {bank} {value:016x}"
        return (t, address, enable, value)

    event(5, 0x1fff8, 1, 240)
    event(6, 0x1fff8, 0, 240)
    for address in range(0, 0x4100, 8):
        event(45+address//64, address, 1, 255)
    for i in range(4160):
        event(400+i, 8*(i//2), 0, 240 if i % 2 else 15)
    t = 5000
    for g in range(64):
        a = 0x4100 + 264*g
        for be in (15, 240):
            event(t, a, 1, be)
            t += 1
        for lane in range(256):
            event(t, a + 8 + lane//8*8, 1, 1 << (lane % 8))
            t += 1
    for i in range(2112):
        acc["reads"].append(event(21620+i+16*((i+32)//33), 0x4100+8*i, 0, 255))
    for i in range(256):
        acc["writes"].append(event(24760+i, 0x8300+8*i, 1, 255))
        event(25040+i//8, 0x8300+8*i, 0, 0)
    return (host, packed, y, acc, external), records


class Banks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        root = Path(cls.tmp.name)
        cls.args, cls.records = fixture(root)
        cls.path = root / "logs/wn_banks.trace"

    def read(self, records, args=None):
        self.path.write_text("".join(records[k]+"\n" for k in sorted(records)))
        return banks.check(self.path, *(args or self.args))

    def test_complete(self):
        result = self.read(self.records)
        self.assertEqual(result["packed_bytes"], 16896)
        self.assertEqual(result["runtime_reads"], 1)
        self.assertEqual(result["runtime_writes"], 1)
        self.assertEqual({k:v["accesses"] for k,v in result["phases"].items()},
                         dict(dma_in=2080, pack_read=4160, pack_write=16512,
                              accelerator_read=2112, accelerator_write=256, dma_out=256))

    def test_trace_faults(self):
        for key, replacement in [
            ((1, 0), None), ((10, -1), "M 10 54"), ((21600, -1), "M 21600 53"),
            ((9, 1), "B 9 0 0 1 ff 0000000000000000"), ((11, 4), "RESET 11"),
            ((45, 1), None), ((45, 1), "B 45 0 0 1 7f 0000000000000000"),
            ((400, 1), "B 400 0 0 0 00 0000000000000000"),
            ((401, 0), "D 401 0 0000000000000000"), ((401, 0), None),
            ((5000, 1), None), ((5001, 1), "B 5001 0 65 1 f0 0000000100000000"),
            ((5002, 3), "B 5002 1 65 1 01 0000000000000000"),
            ((21620, 1), "B 21620 0 66 0 ff 0000000000000000"),
            ((21621, 0), None), ((24760, 1), None),
            ((24760, 1), "B 24760 0 131 1 ff 0000000000000001"),
            ((25040, 1), None), ((25041, 0), "D 25041 0 0000000000000000"),
            ((25500, 64), None), ((25500, 64), "END 25501"),
            ((25090, 1), "B 25090 0 512 1 ff 0000000000000000"),
            ((25090, 1), "B 25090 0 131 1 ff 0000000000000001"),
        ]:
            edited = self.records.copy()
            if replacement is None:
                del edited[key]
            else:
                edited[key] = replacement
            with self.subTest(key=key, line=replacement), self.assertRaises(ValueError):
                self.read(edited)

    def test_timestamp_only_faults(self):
        # Keep all addresses, words and masks intact. Move just a lane, a full
        # beat with its D returns, a packing store or an accelerator commit.
        for old, new, ranks, reason in [
            (45, 44, [1], "split or repeated"),
            (45, 40, range(1, 16, 2), "bad DMA input"),
            (5002, 399, [3], "packed before source"),
            (24760, 24759, [1], "unmatched accelerator"),
            (25040, 25019, range(1, 16, 2), "marker or DMA timing"),
            (25040, 25332, range(1, 16, 2), "premature external"),
        ]:
            records = self.records.copy()
            for rank in ranks:
                for delay in range(2 if old == 25040 else 1):
                    fields = records.pop((old+delay, rank-delay)).split()
                    fields[1] = str(new+delay)
                    records[new+delay, rank-delay] = " ".join(fields)
            with self.subTest(old=old, new=new), self.assertRaisesRegex(ValueError, reason):
                self.read(records)

    def test_wrong_witnesses(self):
        for name, key, value in [("acc", "done", 25021), ("acc", "mode", 0),
                                 ("external", "start", 9), ("external", "gap", 4),
                                 ("external", "first_input", 41), ("external", "last_output", 25370)]:
            args = deepcopy(self.args)
            args[3 if name == "acc" else 4][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.read(self.records, args)
        for index in range(4):
            args = deepcopy(self.args)
            read = list(args[3]["reads"][0])
            read[index] += 1
            args[3]["reads"][0] = read
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.read(self.records, args)
