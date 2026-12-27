"""Offline synchronization, fault, exit and structural controls."""

from hashlib import sha256
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import design
import observe


class Timing(unittest.TestCase):
    def setUp(self):
        self.run_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.logs = self.run_dir / "logs"
        self.logs.mkdir()

    def test_process_requires_dma_log(self):
        (self.run_dir / "status").write_bytes(b"0\n")
        for name in observe.LOGS:
            (self.logs / name).touch()
        output = self.run_dir / "sim.txt"
        output.write_bytes(observe.readout.BOOT + b"WN_EXIT 0 TIME 400\n")
        observe.termination(self.run_dir, 199, False)
        for edge, trace in [(198, False), (299, False), (199, True), (5000099, False)]:
            with self.assertRaises(ValueError):
                observe.termination(self.run_dir, edge, trace)
        (self.logs / "wn_dma.trace").unlink()
        with self.assertRaisesRegex(ValueError, "logs"):
            observe.termination(self.run_dir, 199, False)

    def test_clocks_and_dependent_branches(self):
        markers = [1, 14, 31]
        issue = dict(markers=markers, polls=4, dma_issues=[4, 6, 32], tag_issue=50, tohost_issue=60,
                     waits=[dict(polls=1, request=q, reply=q+1, hart_result=q+2, branch=q+3,
                                 completed=v) for q, v in [(8, 3), (40, 4)]])
        ack = dict(transfers=[{"enqueue": t} for t in (5, 7, 33)], conversion=12,
                   inbound=dict(polls=1, last_request=8, last_reply=9, target=3),
                   outbound=dict(polls=1, last_request=40, last_reply=41, target=4))
        args = issue, markers, {"polls": 4}, ack, {"end": 53}, {"tohost": 63}
        observe.join(*args)
        for item, bad in [(ack, dict(conversion=11)), (issue, dict(polls=5, tohost_issue=53)),
                          (issue["waits"][0], dict(reply=10, hart_result=9, branch=10, completed=4)),
                          (issue["waits"][1], dict(request=38, branch=50, polls=0)),
                          (ack["transfers"][2], dict(enqueue=34))]:
            for key, value in bad.items():
                with self.subTest(key=key), patch.dict(item, {key: value}), self.assertRaises(ValueError):
                    observe.join(*args)

@unittest.skipUnless(os.environ.get("WN_RETIRE_WORK"), "requires compiled observer")
class Wiring(unittest.TestCase):
    def test_observer_probe_pins(self):
        sx = Path(os.environ["WN_RETIRE_WORK"]) / "snax_cluster"
        raw = design.inputs(sx)
        key = design.rtl.HARNESS
        self.assertEqual(sha256(raw[key]).hexdigest(), design.probe.AFTER)
        design.topology(raw)
        for term, other in [(b"wn_dma.trace", b"wn_bad.trace"), (b"completed_id", b"next_id")]:
            self.assertIn(term, raw[key])
            with self.assertRaisesRegex(ValueError, "source digest"):
                design.topology(raw | {key: raw[key].replace(term, other, 1)})


if __name__ == "__main__":
    unittest.main()
