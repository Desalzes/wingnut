"""Reject incomplete HDL control traces and inconsistent completion records."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import rtl_check as rtl
from stimulus import validate_trace


XML = """<testsuite><property name="random_seed" value="20261227"/>
<testcase name="overlap_frames" classname="tb_overlap" sim_time_ns="80.0" /></testsuite>"""
PASS = "TESTS=1 PASS=1 FAIL=0 SKIP=0"


class CheckTests(unittest.TestCase):
    def test_normal_completion(self):
        with TemporaryDirectory() as d:
            folder = Path(d)
            (folder / "results.xml").write_text(XML)
            (folder / "test.log").write_text(PASS)
            rtl.check_completion(folder, 4)
            with self.assertRaises(ValueError):
                rtl.check_completion(folder, 3)
            for invalid in (XML.replace("20261227", "1"), XML.replace("overlap_frames", "other"),
                            XML.replace(" /></testsuite>", "><failure/></testcase></testsuite>"),
                            XML.replace("tb_overlap", "old")):
                (folder / "results.xml").write_text(invalid)
                with self.assertRaises(ValueError):
                    rtl.check_completion(folder, 4)
            (folder / "results.xml").write_text(XML)
            for text in ("", PASS*2, PASS.replace("SKIP=0", "SKIP=1")):
                (folder / "test.log").write_text(text)
                with self.assertRaises(ValueError):
                    rtl.check_completion(folder, 4)

    def test_invalid_reset_fields(self):
        for wrong in ("01 00000\n", "02 00000\n", "00 00001\n", "00 40000\n", "00 00000"):
            with self.subTest(response=wrong), self.assertRaises(ValueError):
                validate_trace("pairs", ["700000000deadbeef\n"], [wrong])

    def test_short_monitor(self):
        with TemporaryDirectory() as d:
            trace = Path(d) / "internal.jsonl"
            trace.write_text("")
            with self.assertRaises(ValueError):
                rtl.check_internal(trace, [], [])
            with self.assertRaises(ValueError):
                rtl.check_internal(trace, ["700000000deadbeef\n"], ["00 00000\n"])
