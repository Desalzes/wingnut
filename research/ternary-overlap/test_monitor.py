"""Synthetic event traces from the registered 33-edge schedule. No HDL."""
from copy import deepcopy
import json
import unittest

from monitor import Monitor, check_faults


def edge(**changes):
    return dict(rst=0, i_valid=0, i_ready=0, i_data=0, o_valid=0, o_ready=1, o_data=0,
                load=0, push=0, issue=0, issue_word=0, issue_group=0, issue_block=0,
                build=0, build_group=0, entry=0, count=0, rptr=0, wptr=0,
                read_bank=0, write_bank=0) | changes


def continuous():
    samples = []
    writes = reads = 0
    for t in range(1, 2379):
        g, k = divmod(t - 1, 33)
        h, b = divmod(t - 10, 33)
        s = edge(count=writes - reads, rptr=reads % 16, wptr=writes % 16)
        if g < 64:
            s.update(i_valid=1, i_ready=1, load=int(k == 0), push=int(k > 0),
                     i_data=g if not k else (1 << 63) + writes)
            writes += k > 0
        if g < 64 and 1 <= k <= 8:
            s.update(build=1, build_group=g, entry=k - 1, write_bank=g % 2)
        if 0 <= h < 64 and b < 32:
            s.update(issue=1, issue_group=h, issue_block=b,
                     issue_word=(1 << 63) + reads, read_bank=h % 2)
            reads += 1
        if t >= 2123:
            s.update(o_valid=1, o_data=t - 2251)
        samples.append(s)
    return samples


def check(samples):
    m = Monitor()
    for s in samples:
        m.step(**s)
    return m.finish()


class TestMonitor(unittest.TestCase):
    def setUp(self):
        self.samples = continuous()

    def test_frame_and_turnover(self):
        result = check(self.samples * 2)
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertEqual(result["completed"], 2)
        self.assertEqual(result["frames"][0], result["frames"][1])
        for key, value in dict(cycles=2378, inputs=2112, pushes=2048, issues=2048,
                               builds=512, outputs=256, overlaps=441, max_count=8,
                               last_issue=2120, schedule_misses=0).items():
            self.assertEqual(result["frames"][0][key], value)

    def test_aborts_and_holds(self):
        s = self.samples
        reset = edge(rst=1, i_valid=1, load=1, count=8, rptr=12)
        held = s[2122] | dict(o_ready=0, o_data=s[2122]["o_data"] & 0x3ffff)
        prefix = [reset]
        for stop in (4, 36, 2116, 2121):
            prefix.extend(s[:stop] + [reset])
        prefix.extend(s[:2122] + [held, reset])
        result = check(prefix + s[:2122] + [held, held] + s[2122:])
        self.assertEqual(result["aborts"], 5)
        self.assertEqual(result["resets"], 6)
        self.assertEqual(result["frames"][0]["cycles"], 2380)
        self.assertEqual(result["frames"][0]["output_wait"], 2)
        self.assertEqual(result["frames"][0]["schedule_misses"], 0)

    def test_wait_diagnostic_and_input_holds(self):
        s = self.samples
        wait = s[0] | dict(i_ready=0, load=0)
        stats = check([wait] + s)["frames"][0]
        self.assertEqual((stats["cycles"], stats["schedule_misses"]), (2379, 1))
        for bad in (edge(), wait | dict(i_data=42)):
            with self.assertRaisesRegex(ValueError, "input"):
                check([wait, bad] + s)

    def test_gap_during_previous_group_drain(self):
        # Shift group 1 and the rest by four edges while draining group 0.
        s = self.samples
        extra = []
        for t in range(34, 38):
            extra.append(edge(i_ready=1, issue=1, issue_group=0, issue_block=t-10,
                              issue_word=(1 << 63) + t-10, count=42-t,
                              rptr=(t-10) % 16, wptr=0))
        shifted = deepcopy(s[33:])
        for i in range(8):
            if i < 4:
                base = s[37+i]
                shifted[i].update(issue_word=base["issue_word"], issue_block=base["issue_block"])
            else:
                shifted[i]["issue"] = 0
            shifted[i].update(rptr=min(28+i,32) % 16, count=32+max(0,i-1)-min(28+i,32))
        stats = check(s[:33] + extra + shifted)["frames"][0]
        self.assertEqual((stats["cycles"], stats["input_gaps"]), (2382, 4))
        self.assertEqual(stats["schedule_misses"], 0)

    def test_corrupt_events(self):
        for i, changes in [(0, dict(load=0)), (1, dict(push=0)), (2, dict(entry=2)),
                           (6, dict(build=0)), (9, dict(issue_group=1)), (9, dict(issue_block=1)),
                           (8, dict(issue=1)), (9, dict(count=9)), (9, dict(rptr=8)),
                           (11, dict(wptr=9)), (34, dict(write_bank=0)), (40, dict(build_group=0)),
                           (2119, dict(issue=0)), (2121, dict(o_valid=1)), (0, dict(rst=1))]:
            with self.subTest(i=i, changes=changes), self.assertRaises(ValueError):
                s = self.samples.copy()
                s[i] = s[i] | changes
                check(s)

    def test_extra_missing_and_unstable_output(self):
        s = self.samples
        hold = s[2122] | dict(o_ready=0)
        for trace in ([s[-1]], s[:-1], s + [s[-1]], s[:37],
                      s[:2122] + [hold, edge()] + s[2122:],
                      s[:2122] + [hold | dict(o_data=42)] + s[2122:]):
            with self.assertRaises(ValueError):
                check(trace)

    def test_late_issue_is_measured_and_reset_invalidates_fifo(self):
        s = self.samples
        wait = s[2119] | dict(issue=0)
        frame = check(s[:2119] + [wait] + s[2119:])["frames"][0]
        self.assertEqual((frame["cycles"], frame["last_issue"], frame["schedule_misses"]),
                         (2379, 2121, 1))
        with self.assertRaisesRegex(ValueError, "FIFO"):
            check(s[:14] + [edge(rst=1), s[0] | dict(count=8)] + s[1:])

    def test_fault_injection(self):
        original = deepcopy(self.samples)
        prefix = self.samples[:38] + [edge(rst=1)]
        controls = check_faults(prefix + self.samples)
        self.assertIn("edge 74:", controls[0]["detail"])
        self.assertIn("edge 50:", controls[1]["detail"])
        self.assertEqual(original, self.samples)
        self.assertEqual(len(controls), 2)
        self.assertEqual(len({c["name"] for c in controls}), 2)
        self.assertTrue(all(c["expected_failure_detected"] is True and c["detail"] for c in controls))
        for s in self.samples:
            if s["push"] or s["issue"]:
                s.update(i_data=7, issue_word=7)
        with self.assertRaisesRegex(ValueError, "distinct"):
            check_faults(self.samples)
