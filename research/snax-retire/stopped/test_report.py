"""Synthetic controls for the stopped EXP-071 reader. No integrated builds."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import report
from report import banks, batch, compare, measure


NARROW = (b"REQ 117137 1 1 1 000081000040 0f 0000000051a70001 0000000000000000\n"
          b"REQ 117295 1 1 1 000080002e00 0f 0000000000000001 0000000000000000\n")
READ = b"B 117299 25 507 0 0f 0000000000000000\n"
ROWS = b"RESET 1\n" + READ + b"END 117299\n"


class Stop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bank = self.root / "wn_banks.trace"
        self.narrow = self.root / "wn_narrow.trace"

    def test_terminal(self):
        self.bank.write_bytes(ROWS)
        self.narrow.write_bytes(NARROW)
        self.assertEqual(report.witness(self.root)["return_due"], 117300)
        for bad in (ROWS.replace(b"507", b"506"), ROWS.replace(b"0f", b"f0"),
                    ROWS.replace(READ, READ.replace(b"25", b"24") + READ),
                    ROWS.replace(READ, READ + READ), ROWS + b"END 117300\n"):
            self.bank.write_bytes(bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                report.witness(self.root)
        self.bank.write_bytes(ROWS)
        for bad in (NARROW.replace(b"117137", b"117136"), NARROW.replace(b"51a7", b"0000"),
                    NARROW.replace(b"117295", b"117298"), NARROW * 2, b""):
            self.narrow.write_bytes(bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                report.witness(self.root)

    def test_one_launch(self):
        first = tuple(self.root / str(i) for i in range(3))
        second = tuple(self.root / str(i) for i in range(3, 6))
        for p in (*first, *second):
            p.mkdir()
        pair = dict(first={"frozen_sha256": "one"}, second={"frozen_sha256": "two"})
        (second[2] / "frozen.json").touch()
        marker = first[0] / "retire-started.json"
        with patch.object(compare, "bind", return_value=pair) as bind:
            marker.write_bytes(measure.encode(pair["second"]))
            with self.assertRaises(ValueError):
                report.binding(first, second)
            marker.write_bytes(measure.encode(pair["first"]))
            self.assertEqual(report.binding(first, second), pair)
            bind.assert_called_with(first, second, freeze=False)
            (second[2] / "summary.json").touch()
            with self.assertRaises(ValueError):
                report.binding(first, second)
            (second[2] / "summary.json").unlink()
            (second[0] / marker.name).symlink_to("missing")
            with self.assertRaises(ValueError):
                report.binding(first, second)

    def test_exact_shape_and_raw_binding(self):
        out = self.root / "out"
        out.mkdir()
        (out / "frozen.json").touch()
        for name, _, _, traced in batch.JOBS[:report.STOP+1]:
            run = out / name
            (run / "logs").mkdir(parents=True)
            for log in batch.observe.LOGS | (batch.readout.HARTS if traced else set()):
                (run / "logs" / log).touch()
            for key in ("host.bin", "final.bin", "sim.txt", "status"):
                (run / key).touch()
            if name != "illegal":
                (run / "packed.bin").touch()
                (run / "expected.bin").touch()
            if name != report.LABEL:
                (run / "receipt.json").touch()
        with self.assertRaisesRegex(ValueError, "different raw"):
            report.observations(out)
        last = out / report.LABEL
        groups = {}
        for name, _, _, _ in batch.JOBS[:report.STOP+1]:
            run = out / name
            groups[name] = report.digest({str(p.relative_to(run)): report.sha256(b"").hexdigest()
                                          for p in run.rglob("*") if p.is_file()
                                          and p.name not in ("receipt.json", ".rtlbinary")})
        with patch.object(report, "PORTABLE", report.digest(groups)):
            (last / "logs/.rtlbinary").write_text("local ELF path")
            self.assertEqual(report.observations(out), groups)
            (out / "trace-16-0/logs/wn_dma.trace").write_text("modified")
            with self.assertRaisesRegex(ValueError, "different raw"):
                report.observations(out)
        (last / "receipt.json").touch()
        with self.assertRaisesRegex(ValueError, "trial shape"):
            report.observations(out)
        (out / "summary.json").touch()
        with self.assertRaisesRegex(ValueError, "capture shape"):
            report.observations(out)

    def test_frozen_failure_origin_and_verified_prefix(self):
        # Exercise the real events generator on a miniature trace. Keep the
        # intervening call structure, but do not require a model or a lab.
        self.bank.write_bytes(ROWS)
        names = [job[0] for job in batch.JOBS[:report.STOP]]

        def check_banks():
            list(banks.events(self.bank, b"", [], [], 117299))

        def check_run():
            check_banks()

        def trial(job):
            check_run()

        def matrix(work, checks, out, action):
            self.assertEqual(action, "verify")
            for name in names[:work]:
                print("verified", name, file=sys.stderr)
            if checks == "wrong":
                raise ValueError(report.ERROR)
            if checks == "trial":
                trial(batch.JOBS[out])

        with patch.object(batch, "matrix", matrix), patch.object(batch, "trial", trial), \
                patch.object(batch.observe, "check", check_run), patch.object(banks, "check", check_banks):
            self.assertEqual(report.replay((13, "trial", 13)), names)
            for args in ((12, "trial", 13), (13, "trial", 14), (13, "wrong", 13), (13, "pass", 13)):
                with self.subTest(args=args), self.assertRaises(ValueError):
                    report.replay(args)
            self.bank.write_bytes(ROWS.replace(b"END 117299", b"END 117300"))
            with self.assertRaisesRegex(ValueError, "bank footer"):
                report.replay((13, "trial", 13))


if __name__ == "__main__":
    unittest.main()
