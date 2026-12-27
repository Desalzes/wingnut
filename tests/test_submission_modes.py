"""Exercise the PR path guard on synthetic Git trees without a checkout."""

import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/verify-capsules.yml"
SUBMISSION = "capsules/CAP-002/submission.py"
OTHER = "capsules/CAP-003/submission.py"
ORIGINAL = ("100644", "original")
UPDATED = ("100644", "updated")


class TestSubmissionModes(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        # Ignore any enclosing Git hook's index, repository and user configuration.
        self.env = {
            "PATH": os.environ["PATH"], "HOME": self.root, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        }
        self.git("init", "-q")

    def git(self, *args, data=""):
        return subprocess.check_output(
            ["git", *args], input=data, text=True, cwd=self.root, env=self.env
        ).strip()

    def commit(self, files, parent=None):
        # Store mode entries directly. Even a symlink stays an inert Git object.
        self.git("read-tree", "--empty")
        for path, (mode, content) in files.items():
            oid = parent if mode == "160000" else self.git("hash-object", "-w", "--stdin", data=content)
            self.git("update-index", "--add", "--cacheinfo", mode, oid, path)
        parents = ["-p", parent] if parent else []
        return self.git("commit-tree", self.git("write-tree"), *parents, "-m", "fixture")

    def check_guard(self, base, head, error=None):
        old = self.commit(base)
        self.git("update-ref", "refs/remotes/origin/main", old)
        self.git("update-ref", "HEAD", self.commit(head, old))

        steps = WORKFLOW.read_text(encoding="utf-8").split("\n      - name: ")
        step, = (s for s in steps if s.startswith("Guard against verifier tampering in capsule PRs\n"))
        script = textwrap.dedent(step.split("\n        run: |\n", 1)[1])
        self.assertIn("${{ github.base_ref }}", script)
        script = script.replace("${{ github.base_ref }}", "main")
        self.assertNotIn("${{", script)
        result = subprocess.run(
            ["bash", "-e", "-c", script], cwd=self.root, env=self.env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        self.assertEqual(result.returncode, 1 if error else 0, result.stdout)
        if error:
            self.assertIn(error, result.stdout)

    def test_regular_edits_and_first_introduction(self):
        for mode in ("100644", "100755"):
            with self.subTest(mode=mode):
                self.check_guard({SUBMISSION: (mode, "original")}, {SUBMISSION: (mode, "updated")})
        self.check_guard({}, {SUBMISSION: UPDATED})

    def test_deletion_symlink_and_gitlink(self):
        for head in ({}, {SUBMISSION: ("120000", "local.txt")}, {SUBMISSION: ("160000", None)}):
            with self.subTest(head=head):
                self.check_guard({SUBMISSION: ORIGINAL}, head, "must be a regular Git file")

    def test_each_changed_submission_is_checked(self):
        self.check_guard({}, {SUBMISSION: UPDATED, OTHER: ("100755", "second")})
        self.check_guard({}, {SUBMISSION: UPDATED, OTHER: ("120000", "note.txt")},
                         f"{OTHER} must be a regular Git file")

    def test_maintainer_only_and_mixed_paths(self):
        note = {"docs/note.txt": ORIGINAL}
        self.check_guard({}, note)
        self.check_guard({}, {SUBMISSION: UPDATED, **note}, "may ONLY modify")
        # Moving the submission to a non-capsule path also removes the source.
        self.check_guard({SUBMISSION: ORIGINAL}, note, "may ONLY modify")
