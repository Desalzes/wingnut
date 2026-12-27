"""Synthetic control cases for the stopped-batch reader. No simulator access."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from diagnostics import failure, instrument, probe
import measure


class StopTests(unittest.TestCase):
    def test_stop_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "frozen.json").touch()
            for name, *_ in measure.JOBS[:16]:
                (root / name).mkdir()
            raw = {"status": "ignored", "logs/wn.trace": "ignored"}
            stop = root / failure.LABEL
            (stop / "status").touch()
            (stop / "logs").mkdir()
            with patch.object(measure, "raw_files", return_value=raw):
                self.assertEqual(len(failure.shape(root)), 19)
                for extra in [root / "summary.json", stop / "receipt.json",
                              root / measure.JOBS[16][0]]:
                    extra.touch()
                    with self.assertRaises(ValueError):
                        failure.shape(root)
                    extra.unlink()
                (root / "illegal").rmdir()
                with self.assertRaises(ValueError):
                    failure.shape(root)

    def test_no_other_failure_counts(self):
        names = [job[0] for job in measure.JOBS]
        def fake(*args):
            for name in names[:15]:
                print("verified", name)
            # Same text in a different function cannot substitute for bus rejection.
            raise ValueError(failure.ERROR)
        for action in (fake, ValueError("unrelated"), None):
            with patch.object(measure, "matrix", side_effect=action), redirect_stdout(StringIO()):
                with self.assertRaises(ValueError):
                    failure.replay(None, None, None, names)

    def test_observer_rejects_wrong_files(self):
        with self.assertRaisesRegex(ValueError, "unexpected harness"):
            instrument.expected(b"endmodule\n", b"")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name in ("Vtestharness__verFiles.dat", "Vtestharness__ALL.a"):
                item = work / "snax_cluster" / instrument.identity.TC / "work-vlt" / name
                item.parent.mkdir(parents=True, exist_ok=True)
                item.touch()
                with self.assertRaisesRegex(FileExistsError, "unbuilt"):
                    instrument.install(work)
                item.unlink()

    def test_concordance(self):
        phase = dict(selector=2, value=0, completed_observed=False, last_poll_return=12, retirement=30)
        ack = dict(mode=0, early_tag=True, post_tag_writes=6, retired_before_tag=False,
                   problems=["late"], inbound=dict(phase, last_poll_return=4, retirement=5),
                   outbound=phase, last_w=10, busy_falls=[11], tag=20, last_commit=29, last_b=30)
        issue = dict(last_poll_issue=10, last_poll_return=13, barrier=[8, 14],
                     tag_issue=19, tag_commit=20, tohost_issue=35)
        witness = dict(tag_edge=20, first_pending_request=21, late_commit_edges=[29])
        probe.join(issue, ack, witness)
        for row, updates in [
                (phase, dict(selector=0, value=1, completed_observed=True, last_poll_return=13)),
                (issue, dict(barrier=[8, 12], tag_issue=20, tag_commit=21, tohost_issue=30)),
                (ack, dict(busy_falls=[12], last_w=11, last_b=29, post_tag_writes=5,
                           retired_before_tag=True, early_tag=False)),
                (witness, dict(first_pending_request=20, late_commit_edges=[30]))]:
            for key, value in updates.items():
                with self.subTest(key=key), patch.dict(row, {key: value}), self.assertRaises(ValueError):
                    probe.join(issue, ack, witness)


if __name__ == "__main__":
    unittest.main()
