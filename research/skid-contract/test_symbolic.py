"""Exercise the distinction between an expected failure and a broken check."""

import unittest

from symbolic import DEPTH, verdict


def report(n, *end):
    steps = [f"Checking {p} in step {i}.." for i in range(n) for p in ("assumptions", "assertions")]
    return "".join(f"##   0:00:00  {line}\n" for line in (*steps, *end))


FAILED = "BMC failed!"
CAUSE = "Assert failed in symbolic: ready_exact"
CONSTRAINTS = "Checking witness constraints..."
OK = "Status: PASSED"
BAD = "Status: FAILED"


class SolverControls(unittest.TestCase):
    def test_only_check_witness_pairs_failed_bmc_with_pass(self):
        log = report(4, FAILED, CONSTRAINTS, OK)
        verdict(log, 0, "replay")
        for name in ("control", "base", "induction"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                verdict(log, 0, name)
        for banners in [(FAILED,), (CONSTRAINTS,), (FAILED, FAILED, CONSTRAINTS), ()]:
            with self.subTest(banners=banners), self.assertRaises(ValueError):
                verdict(report(4, *banners, OK), 0, "replay")
        with self.assertRaises(ValueError):
            verdict(report(4, FAILED, OK), 0, "control")

    def test_negative_requires_named_single_failure(self):
        for name in ("canary", "named_replay"):
            verdict(report(4, FAILED, CAUSE, BAD), 1, name)
            for banners in [(FAILED,), (FAILED, CAUSE, CAUSE), (CAUSE,),
                            (FAILED, CAUSE.replace("ready_exact", "tail_byte"))]:
                with self.subTest(name=name, banners=banners), self.assertRaises(ValueError):
                    verdict(report(4, *banners, BAD), 1, name)
            with self.assertRaises(ValueError):
                verdict(report(4, OK), 0, name)

    def test_missing_or_contradictory_process_result(self):
        for log, rc in [("", 1), (report(4, BAD), 0), (report(4, OK), 1),
                        (report(4, OK), -9), (report(4, BAD, OK), 0),
                        (report(4, OK, "truncated result"), 0)]:
            with self.subTest(rc=rc, log=log), self.assertRaises(RuntimeError):
                verdict(log, rc, "control")

    def test_full_steps_and_induction_are_required(self):
        verdict(report(DEPTH, OK), 0, "base")
        verdict(report(4, OK), 0, "control")
        verdict(report(0, "Temporal induction successful.", OK), 0, "induction")
        for name, log in [("base", report(DEPTH-1, OK)), ("control", report(3, OK)),
                          ("control", report(4, OK).replace("assumptions", "assertions", 1)),
                          ("induction", report(0, OK))]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                verdict(log, 0, name)
