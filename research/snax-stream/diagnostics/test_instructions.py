"""Synthetic tests for the gap-16 diagnostic. No simulation or real ELF needed."""

from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from diagnostics import instructions as ins


def row(t, off, dest, a=0):
    fields = dict.fromkeys(ins.issued.FIELDS.split(), 0)
    fields.update(opa=a, pc_d=0x80000000+dest)
    meta = "".join(f"'{k}': {v:#x}, " for k, v in fields.items())
    # The full reader validates the instruction against PT_LOAD before this pass.
    return f"{1000*t} {t-3} 3 {0x80000000+off:#010x} DASM(00000000) #; {{{meta}}}\n"


class Diagnostics(unittest.TestCase):
    def test_parity(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = (Path(tmp)/i for i in ("run", "original"))
            for root in a, b:
                (root/"logs").mkdir(parents=True)
                for name in ins.FILES:
                    (root/name).write_bytes(b"/build/wingnut-stream.elf\n")
            self.assertEqual(len(ins.parity(a, b)), 11)
            for name in ins.FILES:
                with self.subTest(name=name), self.assertRaises(ValueError):
                    (a/name).write_bytes(b"changed")
                    ins.parity(a, b)
                (a/name).write_bytes((b/name).read_bytes())
            with self.assertRaises(ValueError):
                ins.parity(a, a)

    def test_dmcpyi_and_busy(self):
        issued = {0x600: [120312], 0x608: [120317+5*i for i in range(71)]}
        replies = [(120315, 10, 4)] + [(120320+5*i, 5, int(i < 70)) for i in range(71)]
        self.assertEqual(ins.outbound(issued, replies)["last_poll_return"], 120670)
        for altered in (replies[:-1], replies+replies[-1:], replies[:-1]+[(120670, 5, 1)],
                        replies[:-1]+[(120669, 5, 0)], [(120315, 10, 3)]+replies[1:]):
            with self.assertRaises(ValueError):
                ins.outbound(issued, altered)
        with self.assertRaises(ValueError):
            ins.outbound({**issued, 0x608: issued[0x608][1:]}, replies)

    def test_branches(self):
        lines = [row(120286, 0x5c8, 0x5cc)]
        lines += [row(120321+5*i, 0x60c, 0x608, 1) for i in range(70)]
        lines += [row(120671, 0x60c, 0x610), row(120672, 0x610, 0x614), row(120675, 0x618, 0x2c0, 1)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"hart.dasm"

            def check(rows):
                data = "".join(rows).encode()
                path.write_bytes(data)
                return ins.landmarks(path, 1, sha256(data).hexdigest())

            self.assertEqual(check(lines), (120672, 120675))
            for wrong in [lines[:-1], lines[:1]+lines[2:], lines[:-3]+lines[-2:],
                          lines[:-3]+[row(120671, 0x60c, 0x608, 1)]+lines[-2:],
                          lines[:-1]+[row(120675, 0x618, 0x61c, 1)]]:
                with self.assertRaises(ValueError):
                    check(wrong)

    def test_finish(self):
        cpu = {0x5c4: [120284], 0x614: [120303], 0x638: [120737], 0x2afc: [120945]}
        dma = {0x5c4: [5452], 0x614: [120673]}
        harts = [dict(last_issue_or_retire=e) for e in (120974, 120958)]
        memory = dict(tag_edge=120744, first_pending_request=120759,
                      late_commit_edges=[120902], tohost_edge=120952)
        self.assertEqual(ins.completion(cpu, dma, harts, memory)["tag_commit"], 120744)
        for obj, change in [(harts[0], dict(last_issue_or_retire=120975)), (dma, {0x614: [120671]}),
                            (cpu, {0x638: [120745]}), (memory, dict(late_commit_edges=[120948]))]:
            with patch.dict(obj, change), self.assertRaises(ValueError):
                ins.completion(cpu, dma, harts, memory)
