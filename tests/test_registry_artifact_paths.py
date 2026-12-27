"""Recording and verifying a portable artifact must use the same root."""

import hashlib
import shutil
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path

from wingnut_registry import ExperimentRegistry


class RegistryArtifactPaths(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.tmp / "checkout"
        self.root.mkdir()
        self.file = self.root / "sample.txt"
        self.file.write_bytes(b"local")
        self.db = self.root / "registry.sqlite"
        self.registry = ExperimentRegistry(self.db)
        self.registry.register_hypothesis("H1.9", "track1_reconfigurable", "Test", "base", "crit")

    def record(self, root, *paths):
        receipt = self.registry.record_run(
            experiment_id="EXP-999", hypothesis_id="H1.9", track="track1_reconfigurable",
            evidence_tier="SOFTWARE_TRACE_SIM", deterministic_seed=1,
            matched_baseline={"name": "b", "workload_id": "w", "parameters": {}},
            metrics={"baseline": {}, "candidate": {}, "comparison": {}},
            negative_controls=[{"name": "nc", "expected_failure_detected": True, "detail": "caught"}],
            falsification_criterion="crit", outcome="INCONCLUSIVE", notes="fixture",
            artifact_paths=list(paths), repo_root=root,
        )
        return receipt["artifacts"]

    def moved(self):
        dest = self.tmp / "copy"
        dest.mkdir()
        shutil.copyfile(self.db, dest / self.db.name)
        return ExperimentRegistry(dest / self.db.name), dest

    def test_dot_root_relocation_cannot_read_the_original(self):
        with chdir(self.root):
            entries = self.record(".", self.file)
        registry, dest = self.moved()
        self.assertEqual(len(registry.verify_artifacts(dest)), 1)
        self.assertEqual(entries[0]["path"], "sample.txt")
        shutil.copyfile(self.file, dest / self.file.name)
        self.assertEqual(registry.verify_artifacts(dest), [])

    def test_relative_input_uses_repo_even_with_same_name_in_cwd(self):
        with chdir(self.tmp):
            Path("sample.txt").write_bytes(b"other contents")
            entries = self.record("checkout", "./sample.txt")
        self.assertEqual(entries, [{"path": "sample.txt", "bytes": 5,
                                    "sha256": hashlib.sha256(b"local").hexdigest()}])
        self.assertEqual(self.registry.verify_artifacts(self.root), [])

    def test_equivalent_root_spellings(self):
        child = self.root / "child"
        child.mkdir()
        with chdir(self.root):
            for root in (None, self.root, Path("."), child / ".."):
                with self.subTest(root=root):
                    self.assertEqual(self.record(root, self.file)[0]["path"], "sample.txt")

    def test_parent_segments_follow_the_filesystem(self):
        child = self.root / "child"
        child.mkdir()
        via = self.root / "via"
        via.symlink_to(self.tmp / "outside", target_is_directory=True)
        (self.tmp / "outside").mkdir()
        (self.tmp / self.file.name).write_bytes(b"outside")
        external = via / ".." / self.file.name
        entries = self.record(self.root, child / ".." / self.file.name, external)
        self.assertEqual([item["path"] for item in entries], ["sample.txt", str(external)])
        self.assertEqual(self.registry.verify_artifacts(self.root), [])

    def test_external_absolute_path_keeps_its_identity(self):
        outside = self.tmp / "external.txt"
        outside.write_bytes(b"external")
        self.assertEqual(self.record(self.root, outside)[0]["path"], str(outside))
        registry, dest = self.moved()
        self.assertEqual(registry.verify_artifacts(dest), [])
        outside.write_bytes(b"changed")
        self.assertEqual(len(registry.verify_artifacts(dest)), 1)

    def test_root_alias_preserves_the_artifact_link_name(self):
        alias = self.tmp / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        link = self.root / "link"
        link.symlink_to(self.file.name)
        entries = self.record(alias, link, alias / "link")
        self.assertEqual([item["path"] for item in entries], ["link", "link"])
        registry, dest = self.moved()
        shutil.copyfile(self.file, dest / self.file.name)
        self.assertTrue(registry.verify_artifacts(dest))
        (dest / "link").symlink_to(self.file.name)
        self.assertEqual(registry.verify_artifacts(dest), [])

    def test_artifact_alias_with_a_real_root_is_portable(self):
        alias = self.tmp / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        self.assertEqual(self.record(self.root, alias / "sample.txt")[0]["path"], "sample.txt")
        registry, dest = self.moved()
        self.assertEqual(len(registry.verify_artifacts(dest)), 1)
