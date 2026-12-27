"""Exercise EXP-068 with the recorded result and controlled corruptions."""
from copy import deepcopy
import json
import unittest

import report


class StudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = report.read_tables(report.HERE / "evidence")

    def test_registered_comparison(self):
        measured = report.summarize(*self.tables)
        saved = json.loads((report.HERE / "evidence/comparison.json").read_text())
        self.assertEqual(measured, saved)
        self.assertEqual(measured["outcome"], "FALSIFIED")
        self.assertEqual(measured["designs"]["table"]["cost"],
                         {"raw": 3394 * 452, "packed": 3394 * 1698})
        self.assertEqual(measured["designs"]["tree"]["cost"],
                         {"raw": 2370 * 722, "packed": 2370 * 1818})
        self.assertEqual(measured["designs"]["parallel"]["cycles"], 2370)

    def test_integer_threshold_and_ebr(self):
        base = report.costs(20, 10, 20, 1)
        self.assertEqual(base, {"raw": 2600, "packed": 2800})
        for raw, packed in ((2600, 2799), (2599, 2800), (2601, 2700), (2000, 3000)):
            self.assertEqual(report.decide(base, report.costs(1, raw, packed, 0)), "FALSIFIED")
        self.assertEqual(report.decide(base, report.costs(1, 2599, 2799, 0)), "SUPPORTED_IN_TIER")
        # Avoid rounding large cost products before a strict comparison.
        larger = 10 ** 18
        self.assertEqual(report.decide(report.costs(1, larger, larger, 0),
                                       report.costs(1, larger - 1, larger - 1, 0)), "SUPPORTED_IN_TIER")
        for values in ((-1, 1, 1, 0), (1, True, 1, 0), (1, 2, 0, 0), (1, 2, 3, -1)):
            with self.assertRaises(ValueError):
                report.costs(*values)

    def test_inventory_and_timing(self):
        for edit in (lambda rows: rows.pop(), lambda rows: rows.append(rows[0]),
                     lambda rows: rows[0].update(seed=True), lambda rows: rows[-1].update(seed=6),
                     lambda rows: rows[0].update(fmax_mhz=49.9999999),
                     lambda rows: rows[0].update(fmax_mhz=float("nan")),
                     lambda rows: rows[0].update(constraint_mhz=45),
                     lambda rows: rows[5].update(errors=["timing failure"]),
                     lambda rows: rows[-1].update(route_status=1)):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                tables = deepcopy(self.tables)
                edit(tables[2]["corners"])
                report.summarize(*tables)

    def test_simulation_and_mapped_evidence(self):
        for edit in (lambda s, m: s["parallel"].update(negative_controls=[]),
                     lambda s, m: s["tree"]["negative_controls"][0].update(expected_failure_detected=1),
                     lambda s, m: s["table"].update(result_sha256="0"*64),
                     lambda s, m: s["tree"].update(input_sha256="1"*64),
                     lambda s, m: s["table"]["frames"][0].update(input_wait=0),
                     lambda s, m: s["parallel"]["frames"][2].update(output_wait=0),
                     lambda s, m: m.update(smoke=True), lambda s, m: m["tree"].update(edges=0),
                     lambda s, m: m["table"]["sha256"].update({"rtl.trace": "a"*64, "mapped.trace": "a"*64}),
                     lambda s, m: m["parallel"]["sha256"].update({"mapped.v": "c"*64}),
                     lambda s, m: m["tree"].update(detected_error="")):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                s, m, p = deepcopy(self.tables)
                edit(s, m)
                report.summarize(s, m, p)

    def test_resources_and_toolchain(self):
        for edit in (lambda row: row["mapped"].update(MULT18X18D=1),
                     lambda row: row["packed"].update(ALU54B=1),
                     lambda row: row["packed"].update(TRELLIS_COMB=1),
                     lambda row: row["mapped"].update(DP16KD=1),
                     lambda row: row["comb_modes"].update(RAMW_BLOCK=0),
                     lambda row: row["mapped"].update(CCU2C=-1)):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                tables = deepcopy(self.tables)
                for row in tables[2]["corners"]:
                    edit(row)
                report.summarize(*tables)
        tables = deepcopy(self.tables)
        tables[2]["tools"]["libexec_sha256"]["yosys"] = "0"*64
        with self.assertRaisesRegex(ValueError, "Toolchain"):
            report.summarize(*tables)

    def test_placement_order_does_not_select_a_winner(self):
        tables = deepcopy(self.tables)
        tables[2]["corners"].reverse()
        self.assertEqual(report.summarize(*self.tables), report.summarize(*tables))
        tables[2]["corners"][0]["mapped"]["LUT4"] -= 1
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            report.summarize(*tables)

    def test_replay_catches_seed_drift_hidden_by_summary(self):
        tables = deepcopy(self.tables)
        rows = tables[2]["corners"]
        rows[0]["sha256"]["route.log"] = "a"*64
        self.assertEqual(report.compare_replay(tables, self.tables), report.summarize(*self.tables))
        rows[0]["fmax_mhz"], rows[1]["fmax_mhz"] = rows[1]["fmax_mhz"], rows[0]["fmax_mhz"]
        self.assertEqual(report.summarize(*tables), report.summarize(*self.tables))
        with self.assertRaisesRegex(ValueError, "replay"):
            report.compare_replay(tables, self.tables)
