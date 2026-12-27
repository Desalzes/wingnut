"""Offline checks on accepted CSR traffic. No workload is simulated."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import controls
from sw import csr


def generate(hardware, bad):
    rows = []

    def read(t, address, value):
        rows.extend((f"Q {t} {address} 0 00000000", f"R {t+(address!=971)} {value:08x}"))

    def write(t, address, value):
        rows.append(f"Q {t} {address} 1 {value:08x}")

    if hardware:
        read(200,976,0)
        write(210,975,1)
        read(220,976,1)
        read(400,976,1)  # Final P sampled on this edge.
        read(410,976,7 if bad else 3)
    if not bad:
        read(505,974,0)
        read(514,971,0)
        for i,v in enumerate(csr.CONFIG):
            write(550+4*i,960+i,v)
        write(600,973,1)
        write(610,970,1)
        read(612,974,9)
        read(700,974,11)
        read(710,971,0)
    rows.append("END 1000")
    return "\n".join(rows)+"\n"


class CommandControls(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"wn_csr.trace"

    def parse(self, hardware, bad, rows, second=420):
        self.path.write_text(rows)
        owner = dict(last_edge=1000, start=210 if hardware else None, last_return=400,
                     stripe_errors=[3 if bad else 0,0], markers=[100] if bad else [100,500,800],
                     pack_status=(7 if bad else 3) if hardware else 0)
        app = dict(mode=1, last_edge=1000, mode_we=600, start=610, done=700)
        return controls.check(self.path, owner, {"stripes":{"0":435,"1":second}}, {"last_reply":160},
                              None if bad else app)

    def test_idle_hart_waits_for_retirement(self):
        for bad in (False,True):
            for edge in (159,160):
                with self.assertRaisesRegex(ValueError,"before inbound"):
                    self.parse(1,bad,generate(1,bad),edge)
            self.parse(1,bad,generate(1,bad),180)

    def test_both_paths_and_faults(self):
        for hw in (0,1):
            for bad in (False, True):
                r = self.parse(hw,bad,generate(hw,bad))
                self.assertEqual(r["requests"], (5 if hw else 0)+(0 if bad else 17))
                self.assertEqual(r["writes"], hw+(0 if bad else 12))
                self.assertEqual(r["reads"] + r["writes"], r["requests"])

    def test_status_at_acceptance(self):
        r = generate(1,False)
        for before, after in (("R 401 00000001", "R 401 00000003"),
                              ("R 411 00000003", "R 411 00000001"),
                              ("R 201 00000000", "R 201 00000001"),
                              ("R 701 0000000b", "R 701 00000009"),
                              ("R 221", "R 222"), ("R 514","R 515")):
            self.assertIn(before,r)
            with self.subTest(before=before), self.assertRaises(ValueError):
                self.parse(1,False,r.replace(before,after))

    def test_scoreboard_dependencies(self):
        rows = generate(1,False)
        # Each synthetic Q and R is individually valid. Leave insufficient
        # time for the intervening data-dependent instructions in the ELF.
        for old,new in ((400,227), (700,622), (710,707), (514,544)):
            if old == 700:
                # A busy reply keeps the poll live, so the fault is the gap.
                changed = rows.replace("Q 700 ", "Q 622 974 0 00000000\nR 623 00000009\nQ 700 ")
            else:
                delta = int(old == 400)
                changed = rows.replace(f"Q {old} ",f"Q {new} ").replace(
                    f"R {old+delta} ",f"R {new+delta} ")
            with self.subTest(old=old), self.assertRaisesRegex(ValueError,"request order"):
                self.parse(1,False,changed)
        with self.assertRaisesRegex(ValueError,"premature tile"):
            self.parse(1,False,rows.replace("Q 710 ","Q 795 ").replace("R 710 ","R 795 "))

    def test_wrong_policy_omission_and_late_access(self):
        r = generate(1,False)
        for before, after in (("973 1 00000001","973 1 00000000"),
                              ("Q 210 975 1 00000001\n",""),
                              ("Q 610 970","Q 611 970"),
                              ("Q 550 960","Q 550 962"),
                              ("END 1000","END 999"), ("END 1000","END 1000\nR 1010 00000000")):
            self.assertIn(before,r)
            with self.subTest(before=before), self.assertRaises(ValueError):
                self.parse(1,False,r.replace(before,after))

    def test_inactive_path(self):
        with self.assertRaisesRegex(ValueError,"trailing"):
            self.parse(0,True,generate(1,True))
        with self.assertRaisesRegex(ValueError,"trailing"):
            self.parse(1,True,generate(1,True).replace("END", "Q 600 973 1 00000001\nEND"))
        with self.assertRaisesRegex(ValueError,"pack reply"):
            self.parse(1,True,generate(1,True).replace("00000007","00000003"))
