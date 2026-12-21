"""Negative controls for the optional Claude Code capsule edit hook."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / ".claude/hooks/capsule_guard.py"
spec = importlib.util.spec_from_file_location("wingnut_capsule_guard", HOOK)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class CapsuleGuardTests(unittest.TestCase):
    def test_scoped_edits(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "repo"
            root.mkdir()
            branch = "feat/cap-001-example"
            def check(path, env=None):
                return guard.check_edit(str(path), root, branch, env or {})
            self.assertIsNone(check("capsules/CAP-001/submission.py"))
            self.assertIsNone(check("formal_capsules/CAP-001/Submission.lean"))
            self.assertIsNone(check("formal_capsules/CAP-001/submission_amaranth.py"))
            self.assertIsNotNone(check("capsules/CAP-002/submission.py"))
            self.assertIsNotNone(check("formal_capsules/CAP-002/Submission.lean"))
            self.assertIsNotNone(check("README.md"))
            self.assertIsNotNone(check(Path(temp) / "outside.py"))
            outside = Path(temp) / "outside.py"
            outside.touch()
            (root / "capsules").mkdir()
            (root / "capsules" / "CAP-001").mkdir()
            (root / "capsules" / "CAP-001" / "submission.py").symlink_to(outside)
            self.assertIsNotNone(check("capsules/CAP-001/submission.py"))

    def test_forced_mode_requires_explicit_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertIsNotNone(guard.check_edit("capsules/CAP-001/submission.py", root, "main", {"WINGNUT_GUARD": "capsule"}))
            self.assertIsNone(guard.check_edit("capsules/CAP-001/submission.py", root, "main", {"WINGNUT_GUARD": "capsule", "WINGNUT_CAPSULE_ID": "001"}))
            self.assertIsNotNone(guard.check_edit("capsules/CAP-002/submission.py", root, "main", {"WINGNUT_GUARD": "capsule", "WINGNUT_CAPSULE_ID": "001"}))
            self.assertIsNotNone(guard.check_edit("", root, "main", {"WINGNUT_GUARD": "capsule", "WINGNUT_CAPSULE_ID": "001"}))
            self.assertIsNone(guard.check_edit("README.md", root, "main", {"WINGNUT_GUARD": "off"}))


if __name__ == "__main__":
    unittest.main()
