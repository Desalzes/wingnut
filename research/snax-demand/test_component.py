"""Ambiguous simulator errors cannot replace the physical control witnesses."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import component


class Witnesses(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        base = """Q 4 974 0 00000000
R 5 00000000
Q 6 971 0 00000000
R 6 00000000
Q 7 960 1 10004100
Q 8 961 1 00000000
Q 9 962 1 00000008
Q 10 963 1 00000840
Q 11 964 1 00000008
Q 12 965 1 10008300
Q 13 966 1 00000000
Q 14 967 1 00000008
Q 15 968 1 00000100
Q 16 969 1 00000008
Q 17 973 1 00000001
Q 18 970 1 00000001
"""
        for case in component.CASES:
            logs = self.root / case / "logs"
            logs.mkdir(parents=True)
            writes = base.splitlines()
            if case == "none":
                writes += ["Q 25 974 0 00000000", "R 26 0000000b", "Q 27 971 0 00000000",
                           "R 27 00000000", "END 31"]
            elif case == "spatial":
                writes = writes[:6] + ["Q 9 962 1 00000004"]
            elif case == "mode":
                writes = writes[:14]
            elif case in ("address", "count", "stride"):
                line, word = {"address": (9, "20008300"), "count": (7, "0000083f"),
                              "stride": (13, "00000010")}[case]
                writes = writes[:15]
                writes[line] = writes[line][:-8] + word
            (logs / "wn_csr.trace").write_text("\n".join(writes) + "\n")
            (logs / "wn.trace").write_text(case + "\n")

    def test_changed_write(self):
        component.witnesses(self.root)
        bad = self.root / "count/logs/wn_csr.trace"
        bad.write_text((self.root / "address/logs/wn_csr.trace").read_text())
        with self.assertRaisesRegex(ValueError, "CSR witness"):
            component.witnesses(self.root)

    def test_duplicate(self):
        (self.root / "ack/logs/wn.trace").write_text("early\n")
        with self.assertRaisesRegex(ValueError, "duplicate component case"):
            component.witnesses(self.root)


if __name__ == "__main__":
    unittest.main()
