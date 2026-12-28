"""Public-only eligibility on disposable Git repositories with a stub scorer."""

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from wingnut_bench import _seccomp, public_check, runner
from wingnut_bench.errors import CapsuleEvaluationError, E_VERIFICATION_FAILED


class TestPublicCheck(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(contextlib.chdir(self.root))
        self.enterContext(patch.dict(os.environ, {
            "PATH": os.environ["PATH"], "HOME": str(self.root), "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        }, clear=True))
        self.git("init", "-q")
        for name in ("CAP-001", "CAP-002", "CAP-003"):
            folder = Path("capsules") / name
            folder.mkdir(parents=True)
            (folder / "capsule.json").write_text(json.dumps({
                "capsule_id": name, "champion_score": 100, "lower_is_better": True,
                "track": "test", "title": "public control",
            }))
            (folder / "submission.py").write_bytes(b"# original\n")
        self.source = Path("capsules/CAP-001/submission.py")
        self.base = self.commit()
        self.unsupported = self.enterContext(patch.object(_seccomp, "unsupported_reason", return_value=None))
        self.scorer = self.enterContext(patch.object(public_check, "evaluate_capsule", side_effect=self.score))

    def git(self, *args):
        return subprocess.check_output(["git", *args], text=True).strip()

    def commit(self):
        self.git("add", "-A")
        return self.git("commit-tree", self.git("write-tree"), "-m", "fixture")

    def score(self, name, root, holdout_seed_offset=0):
        self.assertEqual(Path(root), self.root)
        self.assertEqual(holdout_seed_offset, 0)
        data = (self.root / "capsules" / name / "submission.py").read_bytes()
        return {"capsule_id": name, "submission_sha256": hashlib.sha256(data).hexdigest(),
                "status": "VERIFIED_IMPROVEMENT", "containment": {"enforced": True},
                "champion_score": 100.0, "candidate_score": 98.0}

    def run_check(self, error=None, base=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = public_check.main(["--base-ref", base if base is not None else self.base])
        self.assertEqual(result, int(error is not None), err.getvalue())
        if error is not None:
            self.assertEqual(out.getvalue(), "")
            self.assertIn(error, err.getvalue())
            return err.getvalue()
        self.assertEqual(err.getvalue(), "")
        report = json.loads(out.getvalue())
        self.assertEqual(report["scope"], "PUBLIC_ONLY")
        self.assertEqual(report["base_ref"], self.base)
        self.assertEqual(len(report["rows"]), 3)
        return {row["capsule_id"]: row["status"] for row in report["rows"]}

    def test_unchanged_and_closed_are_never_scored(self):
        closed = Path("capsules/CAP-006")
        closed.mkdir()
        (closed / "submission.py").write_bytes(b"# excluded\n")
        self.assertEqual(self.run_check(), {f"CAP-00{i}": "UNCHANGED" for i in range(1, 4)})
        self.scorer.assert_not_called()

    def test_working_bytes_and_multiple_open_changes(self):
        self.source.write_bytes(b"# staged\n")
        self.git("add", str(self.source))
        self.source.write_bytes(b"# current\r\n")
        Path("capsules/CAP-003/submission.py").write_bytes(b"# changed\n")
        self.assertEqual(self.run_check(), {"CAP-001": "VERIFIED_IMPROVEMENT", "CAP-002": "UNCHANGED",
                                            "CAP-003": "VERIFIED_IMPROVEMENT"})
        self.assertEqual(self.scorer.call_count, 2)

    def test_real_public_status_with_synthetic_worker_result(self):
        # The migrated runner may load a trusted checkout referee before dispatch.
        self.source.with_name("referee.py").write_text(
            "INTERACTIVE = False\ndef prepare(meta, seed): return {}\n"
            "def run(*args): raise AssertionError\ndef score(*args): raise AssertionError\n"
        )
        self.source.write_bytes(b"# synthetic change")
        self.scorer.side_effect = runner.evaluate_capsule
        result = {"lower_is_better": True, "score": 98.0}
        with patch.object(runner, "_evaluate_isolated", return_value=(result, {"enforced": True})):
            self.assertEqual(self.run_check()["CAP-001"], "VERIFIED_IMPROVEMENT")
            result["score"] = 98.001
            self.run_check("MARGINAL_GAIN_BELOW_2PCT_THRESHOLD")

    def test_any_changed_source_must_win(self):
        for name in ("CAP-001", "CAP-002", "CAP-003"):
            (Path("capsules") / name / "submission.py").write_bytes(b"# changed\n")
        for status in ("MATCHES_CHAMPION_BASELINE", "MARGINAL_GAIN_BELOW_2PCT_THRESHOLD",
                       "REGRESSION_VS_CHAMPION"):
            with self.subTest(status=status):
                def score(name, root, holdout_seed_offset=0):
                    record = self.score(name, root, holdout_seed_offset)
                    if name == "CAP-003":
                        record["status"] = status
                    return record
                self.scorer.side_effect = score
                self.run_check(status)

    def test_base_gain_is_required_when_the_record_lags_a_merged_win(self):
        self.source.write_bytes(b"# changed\n")
        for base_score, passes in ((100.0, True), (96.0, False), (98.0, False), (99.9, False)):
            def score(name, root, holdout_seed_offset=0):
                data = (Path(root) / "capsules" / name / "submission.py").read_bytes()
                is_base = Path(root) != self.root
                self.assertEqual(data, b"# original\n" if is_base else b"# changed\n")
                return {"capsule_id": name, "submission_sha256": hashlib.sha256(data).hexdigest(),
                        "status": "VERIFIED_IMPROVEMENT", "containment": {"enforced": True},
                        "champion_score": 100.0, "candidate_score": base_score if is_base else 98.0}
            self.scorer.side_effect = score
            with self.subTest(base_score=base_score):
                self.assertEqual(self.run_check()["CAP-001"], "VERIFIED_IMPROVEMENT")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = public_check.main(["--require-base-gain", "--base-ref", self.base])
                self.assertEqual(code, 0 if passes else 1, err.getvalue())
                if not passes:
                    self.assertIn("must beat the base submission", err.getvalue())

    def test_uncontained_base_is_refused(self):
        self.source.write_bytes(b"# changed\n")
        def score(name, root, holdout_seed_offset=0):
            data = (Path(root) / "capsules" / name / "submission.py").read_bytes()
            return {"capsule_id": name, "submission_sha256": hashlib.sha256(data).hexdigest(),
                    "status": "VERIFIED_IMPROVEMENT", "containment": {"enforced": Path(root) == self.root},
                    "champion_score": 100.0, "candidate_score": 98.0}
        self.scorer.side_effect = score
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(public_check.main(["--require-base-gain", "--base-ref", self.base]), 1)
        self.assertIn("missing base containment", err.getvalue())

    def test_invalid_results_do_not_count(self):
        self.source.write_bytes(b"# changed\n")
        valid = self.score("CAP-001", self.root)
        for record in (None, {}, {k: v for k, v in valid.items() if k != "containment"},
                       *(dict(valid, containment=c) for c in (None, {}, {"enforced": False}, {"enforced": 1})),
                       dict(valid, submission_sha256="0"*64), dict(valid, capsule_id="CAP-002"),
                       dict(valid, champion_score=200), dict(valid, status=None),
                       *(dict(valid, candidate_score=s) for s in (True, "98", float("nan"), float("inf"), 0, 100))):
            with self.subTest(record=record):
                self.scorer.side_effect = None
                self.scorer.return_value = record
                self.run_check("CAP-001")

    def test_missing_files_wrong_base_and_unsafe_mode_stop_before_scoring(self):
        self.source.write_bytes(b"# changed\n")
        for base in ("main", self.base[:8], "a"*40, self.git("write-tree")):
            with self.subTest(base=base):
                self.run_check("base", base)
        with patch.dict(os.environ, {"WINGNUT_UNSAFE_NO_SANDBOX": "1"}):
            self.run_check("containment")
        self.source.unlink()
        self.run_check("submission.py")
        missing = self.commit()
        self.source.write_bytes(b"# changed\n")
        self.run_check("submission.py", missing)
        self.source.with_name("capsule.json").write_text("{}")
        self.run_check("capsule.json")
        self.scorer.assert_not_called()

    def test_only_changes_require_a_supported_host(self):
        self.unsupported.return_value = "unsupported test CPU"
        self.run_check()
        self.unsupported.assert_not_called()
        Path("capsules/CAP-003/submission.py").write_bytes(b"# changed\n")
        message = self.run_check("E_WORKER_CRASH")
        self.assertIn("CAP-003", message)
        self.assertIn("unsupported test CPU", message)
        self.assertIn("Linux x86_64 or aarch64", message)
        self.assertNotIn(runner.UNSAFE_NO_SANDBOX_ENV, message)
        self.scorer.assert_not_called()

    def test_trusted_grader_load_errors(self):
        self.source.write_bytes(b"# changed\n")
        for error in (SyntaxError("unfinished referee"), ModuleNotFoundError("missing dependency")):
            with self.subTest(error=error):
                self.scorer.side_effect = error
                message = self.run_check(str(error))
                self.assertIn("CAP-001", message)
                self.assertIn("trusted", message)

    def test_invalid_sources_never_reach_the_scorer(self):
        for content in (b"", b"  ", b"# bad encoding \xff", b"# null\x00"):
            with self.subTest(content=content):
                self.source.write_bytes(content)
                self.run_check("submission.py")
        self.source.unlink()
        self.source.symlink_to("capsule.json")
        self.run_check("submission.py")
        link_base = self.commit()
        self.source.unlink()
        self.source.write_bytes(b"# regular")
        self.run_check("submission.py", link_base)
        self.scorer.assert_not_called()

    def test_invalid_champion_record(self):
        path = self.source.with_name("capsule.json")
        path.write_text('{"capsule_id":"CAP-001","lower_is_better":true,"champion_score":true}')
        base = self.commit()
        self.source.write_bytes(b"# changed")
        self.run_check("capsule.json", base)
        self.scorer.assert_not_called()

    def test_drift_and_evaluation_error(self):
        self.source.write_bytes(b"# changed\n")

        def drift(*args, **kwargs):
            result = self.score(*args, **kwargs)
            self.source.write_bytes(b"# later\n")
            return result

        self.scorer.side_effect = drift
        self.run_check("submission.py")
        self.scorer.side_effect = CapsuleEvaluationError(E_VERIFICATION_FAILED, "test refusal")
        self.run_check("test refusal")
