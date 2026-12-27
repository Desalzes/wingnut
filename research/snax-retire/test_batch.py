"""Unit controls on synthetic receipts. These never run an integrated model."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import batch
import compare
import identity
import observe
import readout


def fixture(tag, primary=90):
    h = dict(model_sha256=tag, objects=tag, elf_sha256=tag, load_sha256="common")
    plan = dict(hardware=h, checks=dict(tests={"example": 1}, files=tag), tools={"cc": "test"})
    runs = {}
    for job in batch.JOBS:
        name, m, g, traced = job
        files = {"logs/.rtlbinary": tag, "sim.txt": str(traced), "logs/wn_dma.trace": str(m),
                 "logs/wn_wide.trace": f"gap {g}"}
        if name == "illegal":
            result = {"status": 3}
        else:
            result = dict(gap=g, elapsed=primary if g == 4 and m else 100, phases={},
                          accelerator=dict(max_owed=1 if not m else 8), reads={}, traffic=dict(charged={}),
                          external=dict(gap=g, payload={}, wide=dict(trace_sha256="normalized")),
                          retirement=dict(inbound={}, outbound={}, tag=90, transfers=[
                              dict(last_w=70, last_commit=75, last_b=80, completed=81)]))
        if traced:
            result["issue"] = dict(elf_sha256=tag, branch=50)
            files.update({"logs/" + key: "hart" for key in readout.HARTS})
        runs[name] = dict(job=job, result=result, files=files)
    return plan, runs


class Replay(unittest.TestCase):
    def test_order(self):
        expected = ["illegal", "trace-0-0", "trace-0-1", "trace-16-0", "trace-16-1"]
        for gap in (0, 1, 4, 16):
            for m, rep in ((0, 1), (1, 1), (1, 2), (0, 2)):
                expected.append(f"gap-{gap}-{m}-{rep}")
        self.assertEqual([job[0] for job in batch.JOBS], expected)
        _, runs = fixture("A")
        for job in batch.JOBS:
            batch.check_replay(job, runs)

    def test_trace_and_parity(self):
        for changed, checked in (("trace-0-0", "gap-0-0-1"), ("trace-16-1", "gap-16-1-2"),
                                 ("gap-0-1-2", "gap-1-1-2"), ("gap-4-0-1", "gap-4-0-2")):
            for field, key in (("files", "logs/wn_dma.trace"), ("result", "retirement")):
                _, runs = fixture("A")
                runs[changed][field][key] = "altered"
                with self.subTest(changed=changed, field=field), self.assertRaises(ValueError):
                    batch.check_replay(runs[checked]["job"], runs)

    def test_both_builds_and_exact_threshold(self):
        for count, outcome in ((89, "SUPPORTED_IN_TIER"), (90, "SUPPORTED_IN_TIER"), (91, "FALSIFIED")):
            r = compare.common(fixture("A", count), fixture("B", count))
            self.assertEqual(r["outcome"], outcome)
            self.assertEqual((len(r["cycles"]), len(r["observations"]), len(r["jobs"])), (8, 8, 21))
        with self.assertRaises(ValueError):
            compare.common(fixture("A", 89), fixture("B", 90))

    def test_complete_equal_evidence(self):
        a = fixture("A")
        for row in (("illegal", "files", "logs/wn_dma.trace"), ("trace-16-1", "result", "issue", "branch"),
                    ("trace-0-0", "result", "issue", "elf_sha256"), ("gap-4-0-1", "result", "elapsed"),
                    ("gap-1-0-1", "files", "sim.txt"), ("gap-16-1-2", "result", "retirement", "tag")):
            b = fixture("B")
            item = b[1]
            for key in row[:-1]:
                item = item[key]
            item[row[-1]] = "changed"
            with self.subTest(row=row), self.assertRaises(ValueError):
                compare.common(a, b)
        for action in (lambda b: b[0]["hardware"].update(load_sha256="bad"),
                       lambda b: b[0]["checks"]["tests"].update(example=0),
                       lambda b: b[0]["tools"].update(cc="different"),
                       lambda b: b[1].pop("illegal"),
                       lambda b: b[1].pop("trace-16-0"),
                       lambda b: b[1].update(extra={})):
            b = fixture("B")
            action(b)
            with self.assertRaises(ValueError):
                compare.common(a, b)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve()

    def test_distinct_builds(self):
        paths = [self.path / str(i) for i in range(6)]
        for p in paths:
            p.mkdir()
        a, b = paths[:3], paths[3:]
        for base in (a[0], b[0]):
            for key in (identity.MODEL, identity.ELF):
                p = base/"snax_cluster"/key
                p.parent.mkdir(parents=True)
                p.write_bytes(b"executable")
        compare.independent(a, b)
        with self.assertRaises(ValueError):
            compare.independent(a, a)
        new = self.path/"copy"
        new.mkdir()
        for key in (identity.MODEL, identity.ELF):
            p = new/"snax_cluster"/key
            p.parent.mkdir(parents=True)
            os.link(a[0]/"snax_cluster"/key, p)
        with self.assertRaises(ValueError):
            compare.independent(a, [new, *b[1:]])

    def test_inventory(self):
        raw = self.path
        logs = raw/"logs"
        logs.mkdir()
        for p in observe.LOGS:
            (logs/p).write_bytes(b"data")
        for p in ("host.bin", "final.bin", "sim.txt", "status"):
            (raw/p).write_bytes(b"test")
        batch.inventory(raw, True, False)
        for bad, traced in ((False, False), (True, True)):
            with self.assertRaises(ValueError):
                batch.inventory(raw, bad, traced)
        with tempfile.TemporaryDirectory(dir=self.path) as tmp:
            os.link(raw/"host.bin", Path(tmp)/"copy")
            with self.assertRaises(ValueError):
                batch.inventory(raw, True, False)
        (logs/"extra").write_bytes(b"")
        with self.assertRaises(ValueError):
            batch.inventory(raw, True, False)

    def test_bind_both_before_launch(self):
        a, b = ([self.path/f"{tag}-{k}" for k in ("work", "checks", "out")] for tag in "ab")
        for row in (a, b):
            for p in row[:2]:
                p.mkdir()
        with patch.object(batch, "freeze", return_value=fixture("a")[0]), \
                patch.object(compare, "independent"), patch("builtins.print"):
            compare.bind(a, b, True)
            self.assertEqual(compare.bind(a, b)["second"]["out"], str(b[2]))
            with self.assertRaises(ValueError):
                compare.bind(b, a)
            alternate = [*a[:2], self.path/"retry"]
            batch.matrix(*alternate, "freeze")
            with self.assertRaises(ValueError):
                compare.bind(alternate, b)
            with patch.object(batch, "trial", side_effect=ValueError("bad job")) as invoke:
                with self.assertRaisesRegex(ValueError, "bad job"):
                    compare.launch(a, b, "first")
                with self.assertRaises(FileExistsError):
                    compare.launch(a, b, "first")
                invoke.assert_called_once()
            (a[1]/"retire-pair.json").write_bytes(b"{}")
            with self.assertRaises(ValueError):
                compare.launch(a, b, "second")
            self.assertFalse((b[0]/"retire-started.json").exists())

    def test_identical_repetition_drift(self):
        a, b = fixture("A"), fixture("B")
        for _, runs in (a, b):
            runs["gap-4-0-2"]["files"]["logs/wn_dma.trace"] = "common drift"
        with self.assertRaises(ValueError):
            compare.common(a, b)

    def test_no_resumption_or_changed_freeze(self):
        work, checks, out = (self.path/k for k in ("work", "checks", "out"))
        work.mkdir()
        checks.mkdir()
        with patch.object(batch, "freeze", return_value={"plan": 1}), patch.object(batch, "trial") as trial:
            with patch("builtins.print") as announce:
                batch.matrix(work, checks, out, "freeze")
                announce.assert_called_once_with("frozen", identity.digest(out/"frozen.json"))
            with self.assertRaises(FileExistsError):
                batch.matrix(work, checks, out, "freeze")
            with patch.object(batch, "freeze", return_value={"plan": 2}), self.assertRaises(ValueError):
                batch.matrix(work, checks, out, "run")
            (out/"illegal").mkdir()
            with self.assertRaises(ValueError):
                batch.matrix(work, checks, out, "run")
            trial.assert_not_called()

    def test_skips_or_missing_methods(self):
        (self.path/"test_one.py").write_text("class C:\n    def test_method(self): pass\n")
        log = self.path/"cases.log"
        case = "test_method (test_one.C.test_method) ... ok\n"
        end = "\nRan 1 tests in 0.02s\n\nOK\n"
        log.write_text(case+end)
        self.assertEqual(batch.passed(self.path, log), 1)
        for text in (case+case+end, case.replace("ok", "skipped")+end, case.replace("C.", "B.")+end):
            log.write_text(text)
            with self.assertRaises(ValueError):
                batch.passed(self.path, log)
