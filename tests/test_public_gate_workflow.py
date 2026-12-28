"""Run the workflow's public-win step on real merge commits in a disposable clone."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from wingnut_bench import _seccomp, evaluate_capsule

REPO = Path(__file__).resolve().parents[1]
STEP = "Require a public win for each changed open submission\n"
SUBMISSION = "capsules/CAP-001/submission.py"


@unittest.skipIf(_seccomp.unsupported_reason(), "needs the kernel filter")
class TestPublicGateWorkflow(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            HOME=str(self.root), GIT_CONFIG_NOSYSTEM="1", PYTHONDONTWRITEBYTECODE="1",
            GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
            GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid",
        )
        for folder in ("wingnut_bench", "capsules"):
            for source in (REPO / folder).rglob("*"):
                if source.is_file() and "__pycache__" not in source.parts:
                    target = self.root / source.relative_to(REPO)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(source.read_bytes())
        # Pin the copy's champion to its own score, so the comment-only edit is a tie
        # even while a real, unrecorded win is checked out.
        meta_path = self.root / "capsules/CAP-001/capsule.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["champion_score"] = evaluate_capsule("CAP-001", self.root)["candidate_score"]
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        self.git("init", "-q")
        self.git("add", "-f", "wingnut_bench", "capsules")
        self.git("commit", "-qm", "base")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env, text=True).strip()

    def run_step(self, path, addition):
        """Merge one edit the way GitHub does, then run the step's own command."""
        base = self.git("rev-parse", "HEAD")
        with (self.root / path).open("a", encoding="utf-8") as handle:
            handle.write(addition)
        self.git("add", "-f", path)
        self.git("commit", "-qm", "change")
        merge = self.git("commit-tree", "HEAD^{tree}", "-p", base, "-p", "HEAD", "-m", "merge")
        self.git("reset", "-q", "--hard", merge)
        workflow = (REPO / ".github/workflows/verify-capsules.yml").read_text(encoding="utf-8")
        step, = (s for s in workflow.split("\n      - name: ") if s.startswith(STEP))
        self.assertIn("\n        if: github.event_name == 'pull_request'\n", step)
        command = re.search(r"\n        run: (python3 .+)", step).group(1)
        command = command.replace("python3", f'"{sys.executable}"', 1)
        return subprocess.run(["bash", "-e", "-c", command], cwd=self.root, env=self.env,
                              text=True, capture_output=True)

    def test_tied_cap001_submission_is_refused(self):
        result = self.run_step(SUBMISSION, "\n# no functional change\n")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("CAP-001: public win required, got 'MATCHES_CHAMPION_BASELINE'", result.stderr)

    def test_change_without_a_submission_passes(self):
        result = self.run_step("wingnut_bench/errors.py", "\n# no functional change\n")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
