"""Negative controls for the stopped evidence only."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check


class Stop(unittest.TestCase):
    def setUp(self):
        self.data = check.read(check.FOLDER/"record.json")
        self.log = (check.FOLDER/"synthesis.txt").read_bytes()

    def test_control(self):
        self.assertEqual(check.check(self.data, self.log)["outcome"], "INCONCLUSIVE")

    def test_wrong_log(self):
        for text in (self.log.replace(b"ERROR:", b"INFO:"), self.log + self.log,
                     self.log.replace(b"kernel/consteval.h:136", b"kernel/consteval.h:135"),
                     self.log.replace(b"wn_shell", b"another", 1)):
            with self.assertRaises(ValueError):
                check.check(self.data, text)

    def test_wrong_inventory(self):
        for edit, reason in ((lambda d: d.update(status=0), "synthesis status"),
                             (lambda d: d["command"].append("--force"), "first command"),
                             (lambda d: d["files"].update({"01/B/synth.exit": "x"}), "work after stop"),
                             (lambda d: d["files"].update({"02/A/shell.sv": "x"}), "staged source"),
                             (lambda d: d["mutations"].pop(), "mutations"),
                             (lambda d: d["preflight"]["files"].clear(), "preflight digest"),
                             (lambda d: d["files"].update({"01/A/synth.log": "0"}), "record digest")):
            sample = deepcopy(self.data)
            edit(sample)
            with self.assertRaisesRegex(ValueError, reason):
                check.check(sample, self.log)


if __name__ == "__main__":
    unittest.main()
