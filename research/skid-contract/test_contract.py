"""Controls on the abstract interface only. No judge, RTL or EDA dependencies."""

from itertools import product
import json
import unittest

from contract import State, matrix, report, step, witness


class Contract(unittest.TestCase):
    def test_complete_table(self):
        # Columns correspond to (valid, ready) = 00, 01, 10, 11.
        expected = {
            "":   ("",   "",  "C",  "C"),
            "A":  ("A",  "",  "AC", "C"),
            "AB": ("AB", "B", "AB", "B"),
        }
        rows = matrix()
        cases = {(e.before, e.offer, e.dn_ready): e for e in rows}
        self.assertEqual((len(rows), len(cases)), (20, 20))
        for words, targets in expected.items():
            for pipe in ((False, True) if words else (False,)):
                state = State(tuple(words), pipe)
                for (offer, ready), target in zip(product((None, "C"), (False, True)),
                                                   targets, strict=True):
                    e = cases[state, offer, ready]
                    self.assertFalse(e.reset)
                    self.assertEqual((e.up_ready, e.dn_valid, e.dn_data),
                                     (words != "AB", bool(words), "A" if words else None))
                    self.assertEqual((e.accepted, e.popped), ("C" in target, "A" in words and ready))
                    self.assertEqual(e.after, State(tuple(target), "C" in target))

    def test_reset_from_every_case(self):
        for e in matrix():
            reset = step(e.before, e.offer, e.dn_ready, reset=True)
            self.assertEqual(reset.after, State())
            self.assertEqual((reset.after.credits, reset.after.fifo_count), (2, 0))
            self.assertEqual((reset.accepted, reset.popped), (False, False))
            self.assertEqual((reset.up_ready, reset.dn_valid, reset.dn_data), (None, None, None))

    def test_conservation_order_and_stall_with_repeated_payloads(self):
        # The accepted sequence must equal the popped prefix plus live contents.
        for controls in product(range(4), repeat=5):
            state, accepted, popped = State(), [], []
            for label, bits in zip(("X", "X", "Y", "Z", "X"), controls, strict=True):
                offer = label if bits & 2 else None
                ready = bool(bits & 1)
                e = step(state, offer, ready)
                if e.popped:
                    popped.append(e.dn_data)
                if e.accepted:
                    accepted.append(label)
                self.assertEqual(accepted, popped + list(e.after.words))
                self.assertEqual(e.after.credits, 2 + len(popped) - len(accepted))
                self.assertEqual(e.after.fifo_count + e.after.pipe_valid + e.after.credits, 2)
                if e.dn_valid and not ready:
                    self.assertEqual(e.after.words[0], e.dn_data)
                state = e.after

    def test_two_blocked_edges_are_minimal(self):
        start = State()
        for s in [start] + [step(start, word, ready).after
                            for word, ready in product((None, "A"), (False, True))]:
            self.assertEqual(s.fifo_count < 2, s.credits > 0)
        a = step(start, "A", False)
        b = step(a.after, "B", False)
        self.assertEqual((a.dn_valid, b.dn_valid, b.dn_data), (False, True, "A"))
        self.assertEqual(witness(), {
            "prefix": [a.record(), b.record()],
            "observation": dict(words=["A", "B"], pipe_valid=True, credits=0, fifo_count=1),
            "offer": "C", "dn_ready": False, "up_ready": False, "missing_credit_ready": True,
        })
        # Even a downstream pop on the next edge cannot license a third input.
        pop = step(b.after, "C", True)
        self.assertEqual((pop.accepted, pop.popped, pop.after), (False, True, State(("B",))))

    def test_invalid_state_or_control(self):
        for words, valid in (((), True), (("A", "B", "C"), False), (("A",), 1),
                             ((None,), False), (["A"], False)):
            with self.assertRaises(ValueError):
                State(words, valid)
        for offer, ready in (("", True), (0, False), ("X", 1)):
            with self.assertRaises(ValueError):
                step(State(), offer, ready)

    def test_report_is_stable_json(self):
        first = json.loads(json.dumps(report(), sort_keys=True))
        self.assertEqual(first, report())
        self.assertEqual(first["witness"], witness())
        self.assertEqual(len(first["matrix"]), 20)


if __name__ == "__main__":
    unittest.main()
