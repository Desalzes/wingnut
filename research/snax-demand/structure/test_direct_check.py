"""Set WN_DEMAND_D and WN_DEMAND_C to two built snax_cluster directories."""
import json
import os
from pathlib import Path
import unittest

import direct_check as direct


class Structure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.labs = {arm: Path(os.environ["WN_DEMAND_"+arm]) for arm in ("D", "C")}

    def test_arms(self):
        spec = json.loads((direct.HERE / "protocol.json").read_bytes())
        reports = {}
        for arm, sx in self.labs.items():
            report = direct.check(sx, arm)
            self.assertEqual(report, json.loads(json.dumps(report)))
            self.assertEqual(report["arm"], arm)
            att = report["attachment"]
            self.assertEqual(att["chain"], arm == "C")
            self.assertEqual(att["tile_sha256"], spec["wtile_sha256"])
            self.assertEqual(att["packer_sha256"], spec["packer_sha256"])
            self.assertEqual(att["trace_sha256"], spec["trace_sha256"])
            self.assertEqual(report["geometry"]["response_edges"], 1)
            self.assertEqual(report["hdl_files"], 490)
            self.assertEqual(report["verilator"]["queues"], 0)
            self.assertEqual(report["verilator"]["cpp_files"], 120)
            reports[arm] = report
        for key in ("manager_sha256", "geometry", "files_sha256"):
            self.assertEqual(reports["C"][key], reports["D"][key])
        for key in ("root_sha256", "cpp_sha256"):
            self.assertNotEqual(reports["C"]["verilator"][key], reports["D"]["verilator"][key])

    def test_wrong_lab(self):
        for arm, sx in self.labs.items():
            with self.assertRaisesRegex(ValueError, "direct top or arm"):
                direct.check(sx, "C" if arm == "D" else "D")
            with self.assertRaisesRegex(ValueError, "expected D or C"):
                direct.check(sx, "S")

    def test_live_code_without_header(self):
        for arm, sx in self.labs.items():
            data = direct.inputs(sx, arm)
            with self.assertRaisesRegex(ValueError, "CHAIN logic"):
                direct.engines(data, "C" if arm == "D" else "D")
            marker = b"i_wn__DOT__csrManager__DOT__regs_0"
            stale = {k: v.replace(marker, b"absent") for k, v in data.items() if k.endswith(".cpp")}
            with self.assertRaisesRegex(ValueError, "missing engine"):
                direct.engines(data | stale, arm)

    def test_controls(self):
        for arm, sx in self.labs.items():
            checks = direct.exercise(sx, arm)
            self.assertTrue(checks["relocated"])
            self.assertEqual(checks["rejected"], 18)
            self.assertEqual(len(set(checks["controls"])), checks["rejected"])
            self.assertIn("stale elaboration", checks["controls"])
            self.assertIn("translation unit", checks["controls"])
