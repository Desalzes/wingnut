"""Confirm installation path replacement is restricted to EDA source locations."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import collect
import source_paths as paths


class SourceLocationTests(unittest.TestCase):
    def setUp(self):
        self.left = "/opt/one"
        self.right = "/opt/two"

    def data(self, root, key="src", suffix="chip.v:3.5", x=7):
        name = root + "/lib/../share/yosys/" + suffix
        return json.dumps({key: name, "path": [{"sources": [name]}], "x": x}).encode()

    def test_path_only(self):
        a = paths.fingerprint(self.data(self.left), self.left)
        self.assertEqual(a["locations"], 2)
        self.assertEqual(a, paths.fingerprint(self.data(self.right), self.right))
        for changed in ({"x": 8}, {"suffix": "chip.v:4.5"}, {"suffix": "other.v:3.5"}):
            self.assertNotEqual(a, paths.fingerprint(self.data(self.right, **changed), self.right))

    def test_ambiguous_or_misplaced_prefix(self):
        for data in (self.data(self.right), self.data(self.left, key="net"), b"{}",
                     self.data(self.left, x="@oss-cad-suite@/lib/../share/yosys/f.v")):
            with self.assertRaises(ValueError):
                paths.fingerprint(data, self.left)

    def test_raw_hash_verified_first(self):
        placed = collect.load(Path(__file__).with_name("evidence") / "physical.json")
        with TemporaryDirectory() as tmp:
            first = Path(tmp) / min(paths.identities(placed))
            first.parent.mkdir(parents=True)
            first.write_bytes(self.data(self.left))
            with self.assertRaisesRegex(ValueError, "raw digest"):
                paths.manifest(Path(tmp), self.left, placed)

    def test_placement_inventory(self):
        placed = collect.load(Path(__file__).with_name("evidence") / "physical.json")
        self.assertEqual(len(paths.identities(placed)), 33)
        removed = placed["corners"].pop()
        with self.assertRaises(ValueError):
            paths.identities(placed)
        placed["corners"].append({**removed, "variant": "../unexpected"})
        with self.assertRaises(ValueError):
            paths.identities(placed)
