"""Negative controls on the public excerpt. No model or capture is required."""

import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import terminal


class Excerpt(unittest.TestCase):
    def read(self):
        folder = Path(__file__).resolve().parents[1] / "evidence"
        return [json.loads((folder/f"{name}.json").read_bytes()) for name in ("stopped", "terminal")]

    def test_portable_witness(self):
        terminal.inspect(*self.read())

    def test_no_promotion_or_repaired_tail(self):
        for field, change in (
            ("status", lambda a,b: a.update(outcome="SUPPORTED_IN_TIER")),
            ("launch", lambda a,b: a.update(second_launched=True)),
            ("prefix", lambda a,b: a["verified"].pop()),
            ("hash", lambda a,b: b["files"].pop("logs/wn.trace")),
            ("response", lambda a,b: b["returns"].__setitem__(0, 22)),
            ("footer", lambda a,b: b["last_bank_rows"].append("END 117300")),
            ("address", lambda a,b: b.update(last_address="0x10008000")),
            ("error", lambda a,b: b["last_dma"]["B"].__setitem__(2, 1)),
            ("selector", lambda a,b: b["last_dma"]["Q"].__setitem__(1, 0x082002ab)),
            ("tag", lambda a,b: b["terminal"].update(tag=117108)),
            ("output", lambda a,b: b["outputs"][8].__setitem__(1, "00"*64)),
            ("commit", lambda a,b: b["outputs"][-1].__setitem__(0, 117115)),
        ):
            with self.subTest(field=field):
                a, b = self.read()
                change(a, b)
                with self.assertRaises(ValueError):
                    terminal.inspect(a, b)
