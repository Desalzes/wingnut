"""Adversarial tests for the capsule sandbox: static AST checks and the isolated worker.

Each escape vector must be refused with a stable error code. Static vectors are
caught by `sandbox_guard` before any code runs; runtime vectors are sent straight
to the worker (as if the static check had missed them) to prove the second layer
holds on its own.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from wingnut_bench import errors, runner
from wingnut_bench.errors import CapsuleEvaluationError
from wingnut_bench.sandbox_guard import SandboxViolationError, validate_submission_file

REPO_ROOT = Path(__file__).resolve().parents[1]

STATIC_ESCAPES = {
    "builtin alias": "imp = __import__\nos = imp('os')\n",
    "subscripted builtin": "f = [open][0]\nf('/etc/passwd')\n",
    "dunder attribute": "cls = (1).__class__\n",
    "generator frame walk": "def g():\n    yield 1\nx = g().gi_frame.f_globals\n",
    "code object constants": "def f():\n    return 1\nc = f.co_consts\n",
    "format-string dunder walk": "s = '{0.__class__}'.format(1)\n",
    "dunder identifier": "b = __builtins__\n",
}


def _cap001_source(body: str) -> str:
    return "from __future__ import annotations\n\ndef build_mul16_circuit():\n" + "".join(
        f"    {line}\n" for line in body.splitlines()
    )


def _task(capsule_id: str, source: str) -> dict:
    return {
        "capsule_id": capsule_id,
        "source": source,
        "filename": "submission.py",
        "module_name": "wingnut_sub_test",
    }


class TestStaticGuard(unittest.TestCase):
    def test_each_static_escape_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "submission.py"
            for label, code in STATIC_ESCAPES.items():
                p.write_text(code, encoding="utf-8")
                with self.subTest(vector=label):
                    self.assertTrue(validate_submission_file(p), f"{label} slipped past the AST guard")

    def test_champions_pass_the_guard(self) -> None:
        for cap in ("CAP-001", "CAP-002", "CAP-003"):
            self.assertEqual(validate_submission_file(REPO_ROOT / "capsules" / cap / "submission.py"), [])

    def test_static_violation_carries_code(self) -> None:
        err = SandboxViolationError("x")
        self.assertEqual(err.code, errors.E_SANDBOX_VIOLATION)
        self.assertIsInstance(err, ValueError)


class TestIsolatedWorker(unittest.TestCase):
    def _expect(self, code: str, capsule_id: str, source: str, timeout_s: float = 3.0) -> None:
        with self.assertRaises(CapsuleEvaluationError) as ctx:
            runner._run_in_worker(_task(capsule_id, source), timeout_s=timeout_s)
        self.assertEqual(ctx.exception.code, code, str(ctx.exception))

    def test_runtime_import_is_blocked(self) -> None:
        self._expect(errors.E_SANDBOX_VIOLATION, "CAP-001", "import os\n")

    def test_runtime_open_is_blocked_even_if_caught(self) -> None:
        src = _cap001_source("try:\n    open('/etc/hostname')\nexcept Exception:\n    pass\nreturn [], []")
        self._expect(errors.E_SANDBOX_VIOLATION, "CAP-001", src)

    def test_infinite_loop_is_killed(self) -> None:
        self._expect(errors.E_TIMEOUT, "CAP-001", _cap001_source("while True:\n    pass"), timeout_s=1.0)

    def test_memory_bomb_hits_address_space_limit(self) -> None:
        self._expect(errors.E_RESOURCE_LIMIT, "CAP-001", _cap001_source("x = bytearray(2 * 1024 ** 3)\nreturn [], []"))

    def test_forged_result_line_is_ignored(self) -> None:
        fake = json.dumps({"ok": True, "payload": {"nodes": [], "outputs": [0] * 31, "elapsed_s": 0.0}})
        src = _cap001_source(f"print({runner._RESULT_MARKER!r} + {fake!r})\nreturn [], []")
        self._expect(errors.E_VERIFICATION_FAILED, "CAP-001", src)

    def test_int_subclass_output_is_rejected(self) -> None:
        src = _cap001_source("return [('MUL18', True, 16)], [0] * 31")
        self._expect(errors.E_VERIFICATION_FAILED, "CAP-001", src)


class TestEvaluateCapsuleRejections(unittest.TestCase):
    def _eval_with(self, capsule_id: str, source: str) -> CapsuleEvaluationError:
        with tempfile.TemporaryDirectory() as tmp:
            cap_dir = Path(tmp) / "capsules" / capsule_id
            cap_dir.mkdir(parents=True)
            shutil.copy(REPO_ROOT / "capsules" / capsule_id / "capsule.json", cap_dir / "capsule.json")
            (cap_dir / "submission.py").write_text(source, encoding="utf-8")
            with self.assertRaises(CapsuleEvaluationError) as ctx:
                runner.evaluate_capsule(capsule_id, tmp)
            return ctx.exception

    def test_static_escape_rejected_before_any_execution(self) -> None:
        err = self._eval_with("CAP-001", STATIC_ESCAPES["builtin alias"])
        self.assertEqual(err.code, errors.E_SANDBOX_VIOLATION)

    def test_infinite_loop_times_out_through_evaluate(self) -> None:
        with mock.patch.object(runner, "WORKER_TIMEOUT_S", 1.0):
            err = self._eval_with("CAP-001", _cap001_source("while True:\n    pass"))
        self.assertEqual(err.code, errors.E_TIMEOUT)

    def test_cap002_out_of_range_request_is_rejected(self) -> None:
        champion = (REPO_ROOT / "capsules" / "CAP-002" / "submission.py").read_text(encoding="utf-8")
        hostile = champion + (
            "\n\nclass _Hostile(MoETierPolicy):\n"
            "    def plan_prefetches(self, **kwargs):\n"
            "        return [(999, 0)], []\n"
            "\n\nMoETierPolicy = _Hostile\n"
        )
        err = self._eval_with("CAP-002", hostile)
        self.assertEqual(err.code, errors.E_VERIFICATION_FAILED)
        self.assertIn("prefetch request", err.detail)

    def test_wrong_circuit_is_a_verification_failure(self) -> None:
        err = self._eval_with("CAP-001", _cap001_source("return [], [0] * 31"))
        self.assertEqual(err.code, errors.E_VERIFICATION_FAILED)

    # --- Module-attribute pivot. Reported on PR #23 and reproduced end to end:
    # an allowlisted module re-exports the real `sys`, and from `sys.modules`
    # the already-imported `os` and `builtins` are reachable without any import
    # and without naming a banned builtin. Every vector below reads a file; a
    # regression here is an arbitrary-read hole, not a style issue.

    def test_module_attribute_pivot_to_sys_is_rejected(self) -> None:
        for owner in ("dataclasses", "typing"):
            with self.subTest(owner=owner):
                err = self._eval_with(
                    "CAP-001",
                    f"import {owner}\n"
                    + _cap001_source(f"_ = {owner}.sys.modules\n    return [], [0] * 31"),
                )
                self.assertEqual(err.code, errors.E_SANDBOX_VIOLATION)

    def test_module_attribute_pivot_cannot_read_files(self) -> None:
        err = self._eval_with(
            "CAP-001",
            "import dataclasses\n"
            + _cap001_source(
                "_f = dataclasses.sys.modules['builtins'].open('/etc/hostname')\n"
                "    return [], [0] * 31"
            ),
        )
        self.assertEqual(err.code, errors.E_SANDBOX_VIOLATION)

    def test_banned_module_attrs_is_computed_not_just_listed(self) -> None:
        # The literal floor alone would go stale; the computed half is what
        # makes the rule track the standard library.
        from wingnut_bench.sandbox_guard import _module_valued_attrs

        computed = _module_valued_attrs()
        self.assertIn("sys", computed, "dataclasses/typing no longer re-export sys")

    def test_allowlisted_module_use_still_works(self) -> None:
        # The fix must not cost contributors the allowlist they are promised:
        # a dataclass, collections.abc and math all stay available.
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "submission.py"
            p.write_text(
                "import collections, dataclasses, math\n"
                "from collections import abc\n"
                "@dataclasses.dataclass\n"
                "class P:\n"
                "    x: int\n"
                "def solve():\n"
                "    return [P(3).x, math.gcd(12, 18), isinstance([], abc.Sequence)]\n",
                encoding="utf-8",
            )
            self.assertEqual(validate_submission_file(p), [])


if __name__ == "__main__":
    unittest.main()
