"""Tests for the optional Claude Code kit under .claude/ (hooks and skills)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / ".claude" / "hooks" / "capsule_guard.py"
SKILLS = ROOT / ".claude" / "skills"

_spec = importlib.util.spec_from_file_location("capsule_guard", HOOK)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


class CapsuleEditGuardTests(unittest.TestCase):
    branch = "feat/cap-001-someone"

    def check(self, path, branch=None, env=None):
        return guard.check_edit(str(path), ROOT, self.branch if branch is None else branch, env or {})

    def test_submission_allowed_on_capsule_branch(self):
        self.assertIsNone(self.check(ROOT / "capsules/CAP-001/submission.py"))
        self.assertIsNone(self.check("capsules/CAP-002/submission.py"))
        self.assertIsNone(self.check(ROOT / "formal_capsules/CAP-004/Submission.lean", branch="feat/cap-004-alice"))
        self.assertIsNone(self.check(ROOT / "formal_capsules/CAP-005/submission_amaranth.py", branch="feat/cap-005-alice"))

    def test_verifier_and_capsule_json_refused_on_capsule_branch(self):
        for rel in ("wingnut_bench/runner.py", "capsules/CAP-001/capsule.json",
                    "formal_capsules/CAP-005/capsule.json", "wingnut_formal/runner.py",
                    "tests/test_wingnut_capsules.py", "AGENTS.md"):
            with self.subTest(rel=rel):
                msg = self.check(ROOT / rel)
                self.assertIsNotNone(msg)
                self.assertIn(rel, msg)

    def test_path_traversal_does_not_pass_as_submission(self):
        self.assertIsNotNone(self.check(ROOT / "capsules/CAP-001/../../wingnut_bench/runner.py"))

    def test_files_outside_repo_allowed(self):
        self.assertIsNone(self.check(Path(tempfile.gettempdir()) / "notes.md"))

    def test_inactive_on_other_branches(self):
        self.assertIsNone(self.check(ROOT / "wingnut_bench/runner.py", branch="main"))
        self.assertIsNone(self.check(ROOT / "wingnut_bench/runner.py", branch="feat/agent-starter-kit"))

    def test_env_overrides(self):
        runner = ROOT / "wingnut_bench/runner.py"
        self.assertIsNotNone(self.check(runner, branch="main", env={"WINGNUT_GUARD": "capsule"}))
        self.assertIsNone(self.check(runner, env={"WINGNUT_GUARD": "off"}))

    def test_hook_exits_2_with_message_when_refusing(self):
        event = {"tool_name": "Edit", "cwd": str(ROOT),
                 "tool_input": {"file_path": str(ROOT / "wingnut_bench/runner.py")}}
        proc = subprocess.run(
            [sys.executable, str(HOOK), "pre"], input=json.dumps(event),
            capture_output=True, text=True, cwd=ROOT,
            env={"WINGNUT_GUARD": "capsule", "CLAUDE_PROJECT_DIR": str(ROOT), "PATH": "/usr/bin:/bin"},
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("capsule guard", proc.stderr)


class SubmissionSandboxHookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        cap = self.root / "capsules" / "CAP-999"
        cap.mkdir(parents=True)
        (cap / "capsule.json").write_text('{"max_nonempty_lines": 250}', encoding="utf-8")
        self.sub = cap / "submission.py"
        sys.path.insert(0, str(ROOT))

    def tearDown(self):
        self.tmp.cleanup()

    def test_clean_submission_passes(self):
        self.sub.write_text("import math\n\ndef f(x):\n    return math.sqrt(x)\n", encoding="utf-8")
        self.assertIsNone(guard.check_submission(str(self.sub), self.root))

    def test_banned_import_reported(self):
        # Negative control: the hook must surface the same violation the runner rejects.
        self.sub.write_text("import os\n\ndef f():\n    return os.getcwd()\n", encoding="utf-8")
        msg = guard.check_submission(str(self.sub), self.root)
        self.assertIsNotNone(msg)
        self.assertIn("os", msg)

    def test_non_submission_files_ignored(self):
        other = self.root / "notes.py"
        other.write_text("import os\n", encoding="utf-8")
        self.assertIsNone(guard.check_submission(str(other), self.root))

    def test_formal_amaranth_and_lean_sandbox_checks(self):
        """The guard runs the formal trust gate on formal capsule submissions."""
        f_amar = self.root / "formal_capsules" / "CAP-998"
        f_amar.mkdir(parents=True)
        (f_amar / "capsule.json").write_text('{"max_nonempty_lines": 250}', encoding="utf-8")
        sub_py = f_amar / "submission_amaranth.py"

        # Importing Assume lets a submission make its own proof vacuous.
        sub_py.write_text("from amaranth import Assume, Module\n", encoding="utf-8")
        msg_amar = guard.check_submission(str(sub_py), self.root)
        self.assertIsNotNone(msg_amar)
        self.assertIn("Assume", msg_amar)

        sub_py.write_text("import os\n", encoding="utf-8")
        msg_os = guard.check_submission(str(sub_py), self.root)
        self.assertIsNotNone(msg_os)
        self.assertIn("os", msg_os)

        f_lean = self.root / "formal_capsules" / "CAP-997"
        f_lean.mkdir(parents=True)
        (f_lean / "capsule.json").write_text('{"max_nonempty_lines": 250}', encoding="utf-8")
        sub_lean = f_lean / "Submission.lean"

        sub_lean.write_text("theorem bad : 1 = 1 := by sorry\n", encoding="utf-8")
        msg_sorry = guard.check_submission(str(sub_lean), self.root)
        self.assertIsNotNone(msg_sorry)
        self.assertIn("sorry", msg_sorry)

        sub_lean.write_text("axiom bad : 1 = 2\n", encoding="utf-8")
        msg_ax = guard.check_submission(str(sub_lean), self.root)
        self.assertIsNotNone(msg_ax)
        self.assertIn("axiom", msg_ax)


class SkillFileTests(unittest.TestCase):
    def test_each_skill_has_name_and_description(self):
        skills = sorted(SKILLS.glob("*/SKILL.md"))
        self.assertGreaterEqual(len(skills), 3)
        for path in skills:
            with self.subTest(skill=path.parent.name):
                text = path.read_text(encoding="utf-8")
                self.assertTrue(text.startswith("---\n"))
                front = text.split("---\n", 2)[1]
                self.assertIn(f"name: {path.parent.name}\n", front)
                self.assertIn("description: ", front)

    def test_settings_json_points_at_existing_hook(self):
        settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
        commands = [h["command"] for groups in settings["hooks"].values() for g in groups for h in g["hooks"]]
        self.assertTrue(commands)
        for cmd in commands:
            self.assertIn(".claude/hooks/capsule_guard.py", cmd)
        self.assertTrue(HOOK.exists())


if __name__ == "__main__":
    unittest.main()
