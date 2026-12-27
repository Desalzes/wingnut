"""Set WN_PACK_WORK to the built lab containing snax_cluster. No model runs."""

import json
import os
from pathlib import Path
import unittest

import structure as s


class Structure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lab = Path(os.environ["WN_PACK_WORK"])
        if not lab.is_absolute():
            raise ValueError("WN_PACK_WORK must be absolute")
        cls.sx = lab / "snax_cluster"
        cls.data = s.inputs(cls.sx)

    def test_registered_layout(self):
        spec = json.loads((s.HERE / "protocol.json").read_bytes())
        report = s.check(self.sx)
        self.assertEqual(report, json.loads(json.dumps(report)))
        self.assertEqual(report["attachment"]["tile_sha256"], spec["reference_rtl_sha256"])
        self.assertEqual(report["geometry"]["tcdm_bytes"], 1024 * spec["tcdm_kib"])
        self.assertEqual(report["geometry"]["response_edges"], 1)
        self.assertEqual(report["queues"]["depth"], spec["max_unconsumed"])
        for k in ("start", "status"):
            self.assertEqual(report["csr"]["pack_"+k], spec["packer_"+k])
        vlt = report["verilator"]
        self.assertEqual(vlt["banks"], spec["banks"])
        self.assertEqual(vlt["hdl_files"], 490)
        self.assertEqual(vlt["stage_words"], spec["block_rows"])
        self.assertEqual(vlt["wrapper_bytes"], len(self.data[s.rtl.TOP]))
        self.assertEqual(vlt["harness_bytes"], len(self.data[s.rtl.HARNESS]))

    def test_relocation_and_mutations(self):
        self.assertEqual(s.exercise(self.sx), dict(relocated=True, historical=31, added=18, rejected=49))

    def test_dependency_records(self):
        deps = self.data[s.rtl.DEPS]
        source = next(line for line in deps.splitlines(keepends=True)
                      if line.startswith(b"S ") and s.rtl.TOP.encode() in line)
        target = next(line for line in deps.splitlines(keepends=True)
                      if line.startswith(b"T ") and Path(s.rtl.ROOT).name.encode() in line)
        for changed, why in ((deps+source, "duplicate dependency"),
                             (deps.replace(source, b""), "HDL dependency inventory"),
                             (deps.replace(source, b"S truncated\n"), "malformed dependency"),
                             (deps.replace(target, b""), "hierarchy binding")):
            with self.subTest(why=why), self.assertRaisesRegex(ValueError, why):
                s.hierarchy(self.data | {s.rtl.DEPS: changed})

    def test_header_content(self):
        for key in s.HEADERS:
            changed = b"xx" + self.data[key][2:]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "hierarchy fingerprint"):
                s.hierarchy(self.data | {key: changed})


if __name__ == "__main__":
    unittest.main()
