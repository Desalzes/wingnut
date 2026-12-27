"""Offline controls. No generator, hardware tools or prepared lab required."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_frozen_helper_and_protocol(self):
        self.assertEqual(json.loads(check.receipt())["experiment"], "EXP-075")
        self.assertEqual(len(check.RTL), 3)
        (self.root / "integrate.py").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
            check.check_kit(self.root)

    def test_generated_inventory_in_subdirectory(self):
        root = self.root / "snax_cluster"
        gen = root / "target/snitch_cluster/generated"
        (gen / "snax_alu").mkdir(parents=True)
        for tag in ("Streamer", "streamer_wrapper", "wrapper", "csrman_wrapper",
                    "reqrspman_ReqRspManager"):
            (gen / "snax_alu" / f"snax_alu_{tag}.sv").touch()
        sidecar = gen / "snax_forge.f"
        with self.assertRaisesRegex(ValueError, "generated files"):
            check.check_generated(root)
        sidecar.touch()
        check.check_generated(root)
        sidecar.write_text("extra.sv")
        with self.assertRaisesRegex(ValueError, "forge list"):
            check.check_generated(root)

    def test_raw_source_drift_before_transformation(self):
        source = self.root / check.integrate.MODEL
        source.parent.mkdir(parents=True)
        source.write_bytes(b"wrong streamer")
        with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
            check.derive(self.root)

    def test_receipt_and_file_binding(self):
        rtl = self.root / "rtl"
        rtl.mkdir()
        source = rtl / "test.sv"
        source.write_bytes(b"")
        with patch.object(check, "RTL", {"test.sv": hashlib.sha256(b"").hexdigest()}):
            (self.root / "status").write_bytes(b"0\n")
            (self.root / "receipt.json").write_text(check.receipt() + "\n")
            check.check(self.root)
            (self.root / "receipt.json").write_text("{}\n")
            with self.assertRaisesRegex(ValueError, "receipt mismatch"):
                check.check(self.root)
            source.write_bytes(b"drift")
            with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
                check.check_rtl(rtl)
            (rtl / "extra").touch()
            with self.assertRaisesRegex(ValueError, "inventory"):
                check.check_rtl(rtl)

    def test_paths_rejected_before_dispatch(self):
        stock = self.root / "stock"
        for sub in ("snax_cluster/.git", "snax_cluster/.pixi/envs/default", "home/.sbt"):
            (stock / sub).mkdir(parents=True)
        link = self.root / "alias"
        link.symlink_to(stock)
        for path, out in [
            ("relative", self.root / "new"), (self.root / "missing", self.root / "new"),
            (stock, self.root), (stock, stock / "new"), (stock, link / "new"),
            (stock, HERE / "new"),
        ]:
            with self.subTest(path=path, out=out):
                result = subprocess.run(["bash", HERE / "generate.sh", path, out], capture_output=True)
                self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse((self.root / "new").exists())
        self.assertFalse((stock / "new").exists())


if __name__ == "__main__":
    unittest.main()
