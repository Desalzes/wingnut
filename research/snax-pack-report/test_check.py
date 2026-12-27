"""No hardware, binaries or local lab needed."""

import json
import unittest

import check


RAW = (check.HERE/"stopped.json").read_bytes()


class Stopped(unittest.TestCase):
    def test_portable(self):
        report = check.verify(RAW)
        self.assertEqual(report["outcome"], "INCONCLUSIVE")
        self.assertEqual(report["verified"], [])
        self.assertFalse(report["checked_lab"])

    def test_false_result_or_inventory(self):
        for field, wrong in (("verified", [check.JOB]), ("second_launched", True),
                             ("outcome", "SUPPORTED_IN_TIER"), ("reason", "other"), ("files", {})):
            with self.subTest(field), self.assertRaises(ValueError):
                check.check(dict(json.loads(RAW), **{field:wrong}))

    def test_samples(self):
        for field, old, new in (("tag_line", "e0000003", "51a70001"),
                                ("tohost_line", "0007 ", "0001 "),
                                ("previous_line", "0 1 1 ", "0 0 0 "),
                                ("previous_line", "2d20 ", "2d40 "),
                                ("line", "52822", "52823"),
                                ("line", "0 1 1 ", "1 1 1 "),
                                ("line", "80001348", "80001347")):
            data = json.loads(RAW)
            w = data["witness"]
            w[field] = w[field].replace(old, new)
            with self.subTest(field, old=old), self.assertRaises(ValueError):
                check.check(data)

    def test_load_coverage(self):
        for column, wrong in ((0, 0), (2, 71), (3, 5)):
            data = json.loads(RAW)
            data["elf"]["loads"][1][column] = wrong
            with self.subTest(column), self.assertRaises(ValueError):
                check.check(data)

    def test_slice_binding(self):
        for field, wrong in (("previous_offset", 0x3d20), ("slice_sha256", "0"*64)):
            data = json.loads(RAW)
            data["elf"][field] = wrong
            with self.subTest(field), self.assertRaisesRegex(ValueError, "ELF slice"):
                check.check(data)

    def test_archive_pin(self):
        data = json.loads(RAW)
        data["files"]["logs/wn_wide.trace"] = "0"*64
        with self.assertRaisesRegex(ValueError, "changed excerpt"):
            check.verify((json.dumps(data, indent=2, sort_keys=True)+"\n").encode())


if __name__ == "__main__":
    unittest.main()
