"""A capsule is its folder: a new one is discovered and scored with no edit to wingnut_bench/."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from wingnut_bench import SandboxViolationError, _seccomp, evaluate_all_capsules, evaluate_capsule, runner

REFEREE = '''
INTERACTIVE = False


def prepare(meta, seed_base):
    return {"target": 7 + seed_base % 2}


def run(module, instance):
    return {"value": module.answer(instance["target"])}


def score(instance, output):
    if output["value"] != instance["target"] * 2:
        raise ValueError("answer is not twice the target")
    return {"primary_metric_name": "toy_cost", "score": float(output["value"]),
            "lower_is_better": True, "details": {}}
'''

INTERACTIVE_REFEREE = '''
INTERACTIVE = True


def prepare(meta, seed_base):
    return {}


def run(module, instance):
    return {"primary_metric_name": "toy_cost", "score": float(module.Policy().pick()),
            "lower_is_better": True, "details": {}}
'''

META = {"capsule_id": "CAP-900", "track": "toy", "title": "Throwaway capsule", "champion_score": 14.0,
        "champion_handle": "nobody", "lower_is_better": True}


def _make_root(tmp: str, cap_id: str, submission: str, referee: str) -> Path:
    cap = Path(tmp) / "capsules" / cap_id
    cap.mkdir(parents=True)
    (cap / "capsule.json").write_text(json.dumps(dict(META, capsule_id=cap_id)), encoding="utf-8")
    (cap / "submission.py").write_text(submission, encoding="utf-8")
    (cap / "referee.py").write_text(referee, encoding="utf-8")
    return Path(tmp)


needs_kernel_filter = unittest.skipIf(_seccomp.unsupported_reason(), "needs the kernel filter")


@needs_kernel_filter
class TestCapsuleFolderIsSelfContained(unittest.TestCase):
    def test_new_capsule_is_discovered_and_scored_in_the_worker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(tmp, "CAP-900", "def answer(t):\n    return t * 2\n", REFEREE)
            results = evaluate_all_capsules(root)
            self.assertEqual([r["capsule_id"] for r in results], ["CAP-900"])
            self.assertEqual(results[0]["candidate_score"], 14.0)
            self.assertEqual(results[0]["status"], "MATCHES_CHAMPION_BASELINE")
            self.assertTrue(results[0]["containment"]["enforced"])

    def test_the_referee_rejects_a_wrong_answer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(tmp, "CAP-900", "def answer(t):\n    return t\n", REFEREE)
            with self.assertRaises(runner.CapsuleEvaluationError) as ctx:
                evaluate_capsule("CAP-900", repo_root=root)
            self.assertIn("twice the target", str(ctx.exception))

    def test_interactive_referee_runs_inside_the_worker(self) -> None:
        sub = "class Policy:\n    def pick(self):\n        return 14\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(tmp, "CAP-901", sub, INTERACTIVE_REFEREE)
            result = evaluate_capsule("CAP-901", repo_root=root)
            self.assertEqual(result["candidate_score"], 14.0)
            self.assertTrue(result["containment"]["enforced"])

    def test_a_submission_that_opens_a_file_is_refused(self) -> None:
        sub = "def answer(t):\n    return open('referee.py').read()\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(tmp, "CAP-900", sub, REFEREE)
            with self.assertRaisesRegex(SandboxViolationError, "Disallowed builtin reference 'open'"):
                evaluate_capsule("CAP-900", repo_root=root)


class TestRunnerIsGeneric(unittest.TestCase):
    def test_runner_has_no_per_capsule_branch(self) -> None:
        text = Path(runner.__file__).read_text(encoding="utf-8")
        self.assertNotIn("capsule_id ==", text)
        self.assertNotIn('"CAP-00', text)

    def test_a_referee_missing_a_function_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(tmp, "CAP-902", "x = 1\n", "INTERACTIVE = False\ndef prepare(m, s):\n    return {}\n")
            with self.assertRaisesRegex(RuntimeError, "must define run"):
                evaluate_capsule("CAP-902", repo_root=root)


if __name__ == "__main__":
    unittest.main()
