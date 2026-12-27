"""Offline EXP-072 campaign checks. No simulator is invoked."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import campaign as c
import shutdown
import test_batch


def synthetic(primary):
    plans, runs = {}, {}
    history = c.prefix.historical()
    for i in c.INDEX:
        plan, data = test_batch.fixture(i, primary)
        plans[i] = dict(base=plan)
        for name, r in data.items():
            r["historical"] = dict(sha256=history[name]) if name in history else None
            r["result"]["shutdown"] = dict(stores=dict(bank=53, narrow=21, sha256="A"))
        runs[i] = data
    return plans, runs


class Campaign(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_decision_after_two_builds(self):
        for n, status in ((90, "SUPPORTED_IN_TIER"), (91, "FALSIFIED")):
            p, r = synthetic(n)
            result = c.verdict(p, r)
            self.assertEqual(result["outcome"], status)
            self.assertEqual(len(result["historical"]), 14)
            self.assertEqual(len(result["shutdown"]), 21)

    def test_missing_or_changed_prefix(self):
        for n in ("illegal", "trace-16-0", "gap-4-0-1", "gap-16-1-2"):
            p, r = synthetic(90)
            for data in r.values():
                data[n]["historical"] = dict(sha256="changed")
            with self.subTest(name=n), self.assertRaises(ValueError):
                c.verdict(p, r)

    def test_unexplained_writes(self):
        for key, change in (("bank", 54), ("narrow", 20), ("sha256", "altered")):
            p, r = synthetic(90)
            for data in r.values():
                for name in ("gap-4-1-1", "gap-4-1-2"):
                    data[name]["result"]["shutdown"]["stores"][key] = change
            with self.subTest(key=key), self.assertRaises(ValueError):
                c.verdict(p, r)

    def test_runtime_store_bytes_and_multiplicity(self):
        b = self.root/"wn_banks.trace"
        n = self.root/"wn_narrow.trace"
        row = b"B 20 3 510 1 f0 abcdef0122222222\n"
        other = b"REQ 56 1 1 1 000080002e00 0f 0000000000000001 0000000000000000\n"
        b.write_bytes(row)
        n.write_bytes(other)
        expected = shutdown.stores(self.root)
        b.write_bytes(row.replace(b"22222222", b"11111111").replace(b"20 ", b"19 "))
        self.assertEqual(shutdown.stores(self.root), expected)
        for mutation in (row+row, row.replace(b"510", b"511"), row.replace(b"abcd", b"0000"),
                         row.replace(b"f0 ", b"0f ")):
            b.write_bytes(mutation)
            self.assertNotEqual(shutdown.stores(self.root), expected)
        b.write_bytes(row)
        n.write_bytes(other.replace(b"2e00", b"2e08"))
        self.assertNotEqual(shutdown.stores(self.root), expected)

    def test_two_build_order(self):
        plans = {i: i for i in c.INDEX}
        def dispatch(root, i, plan, pair, write):
            calls.append((i, write))
            return {}
        with patch.object(c.plans, "bind", return_value=(plans, {})), \
                patch.object(c, "matrix", side_effect=dispatch), patch.object(c, "verdict") as finish:
            for action, want in (("first", [("01", True)]),
                                 ("second", [("01", False), ("02", True)]),
                                 ("verify", [("01", False), ("02", False)])):
                calls = []
                c.campaign(self.root, action)
                self.assertEqual(calls, want)
                self.assertEqual(finish.called, action == "verify")
            finish.assert_called_once()
        with patch.object(c.plans, "bind", return_value=(plans, {})), \
                patch.object(c, "matrix", side_effect=ValueError("incomplete")) as rejected:
            with self.assertRaisesRegex(ValueError, "incomplete"):
                c.campaign(self.root, "second")
            rejected.assert_called_once_with(self.root, "01", "01", {}, False)

    def test_start_marker_and_changed_pair(self):
        for i in c.INDEX:
            (self.root/("design-"+i)).mkdir()
            out = self.root/("batch-"+i)
            out.mkdir()
            (out/"frozen.json").write_text("{}")
        c.claim(self.root, "01", {}, True)
        c.claim(self.root, "01", {}, False)
        with self.assertRaises(FileExistsError):
            c.claim(self.root, "01", {}, True)
        with self.assertRaises(ValueError):
            c.claim(self.root, "01", {"changed": True}, False)
        (self.root/"batch-02/illegal").mkdir()
        for i in c.INDEX:
            with self.assertRaises(ValueError):
                c.claim(self.root, i, {}, True)

    def test_launch_only_frozen_executable(self):
        binary = self.root/"driver-01"/c.driver.MODEL
        binary.parent.mkdir()
        binary.write_bytes(b"first")
        plan = {"base": {}, "driver": {"model_sha256": c.identity.digest(binary)}}
        with patch.object(c.measure, "batch_files", return_value=("unused", "elf")):
            self.assertEqual(c.binaries(self.root, "01", plan), (binary, "elf"))
            binary.write_bytes(b"second")
            with self.assertRaises(ValueError):
                c.binaries(self.root, "01", plan)
