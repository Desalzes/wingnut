"""Regression tests: an allowlisted module must not be a route to another module.

`dataclasses.sys` and `typing.sys` are the real `sys`, so a submission that only
imports allowlisted modules could reach `sys.modules["builtins"].open` and read
arbitrary files without ever naming a banned builtin.
"""

from __future__ import annotations

import importlib
import shutil
import tempfile
import types
import unittest
from pathlib import Path

from wingnut_bench import SandboxViolationError, evaluate_capsule
from wingnut_bench.sandbox_guard import ALLOWED_MODULES, validate_submission_file

REPO_ROOT = Path(__file__).resolve().parents[1]

# Reads a file the submission has no business reading and makes it observable.
ESCAPE_POC = (
    "import dataclasses\n"
    "first = dataclasses.sys.modules['builtins'].open('/etc/hostname').readline()\n"
    "raise RuntimeError('ESCAPED: ' + first)\n"
)


def _violations(source: str) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "submission.py"
        p.write_text(source, encoding="utf-8")
        return validate_submission_file(p)


def _module_valued_pairs() -> list[tuple[str, str]]:
    """(module, attr) pairs found by walking the live interpreter, not the guard's set."""
    pairs = []
    for name in sorted(ALLOWED_MODULES):
        mod = importlib.import_module(name)
        for attr in dir(mod):
            if attr.startswith("__") or attr in ALLOWED_MODULES:
                continue
            if isinstance(getattr(mod, attr, None), types.ModuleType):
                pairs.append((name, attr))
    return pairs


class TestModuleAttributeEscape(unittest.TestCase):
    def test_poc_is_rejected_end_to_end_by_the_scorer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cap = Path(tmp) / "capsules" / "CAP-003"
            cap.mkdir(parents=True)
            shutil.copy(REPO_ROOT / "capsules" / "CAP-003" / "capsule.json", cap / "capsule.json")
            (cap / "submission.py").write_text(ESCAPE_POC, encoding="utf-8")
            with self.assertRaises(SandboxViolationError):
                evaluate_capsule("CAP-003", repo_root=tmp)

    def test_each_vector_is_rejected(self) -> None:
        vectors = {
            "dataclasses.sys": "import dataclasses\ns = dataclasses.sys\n",
            "typing.sys": "import typing\ns = typing.sys\n",
            "aliased import": "import dataclasses as d\ns = d.sys\n",
            "from-import": "from dataclasses import sys\n",
            "from-import aliased": "from typing import sys as q\n",
            "star import": "from typing import *\n",
            "__dict__ lookup": "import dataclasses\ns = dataclasses.__dict__['sys']\n",
            "__getattribute__ lookup": "import dataclasses\ns = dataclasses.__getattribute__('sys')\n",
        }
        for label, src in vectors.items():
            with self.subTest(vector=label):
                self.assertTrue(_violations(src), f"guard accepted: {label}")

    def test_controls_open_and_import_os_are_rejected(self) -> None:
        for label, src in {
            "open()": "x = open('/etc/hostname').read()\n",
            "import os": "import os\n",
        }.items():
            with self.subTest(control=label):
                self.assertTrue(_violations(src))

    def test_every_module_valued_alias_is_rejected_as_attribute_and_from_import(self) -> None:
        pairs = _module_valued_pairs()
        self.assertIn(("dataclasses", "sys"), pairs)  # sanity: the walk finds the known alias
        for mod, attr in pairs:
            with self.subTest(module=mod, attr=attr):
                self.assertTrue(_violations(f"import {mod}\nx = {mod}.{attr}\n"))
                self.assertTrue(_violations(f"from {mod} import {attr}\n"))

    def test_legitimate_imports_still_pass(self) -> None:
        ok = (
            "import math, functools, itertools, heapq, bisect\n"
            "from collections import deque, OrderedDict\n"
            "from collections.abc import Mapping\n"
            "from dataclasses import dataclass, field\n"
            "from typing import List, Dict\n"
            "class A:\n    def __init__(self) -> None:\n        super().__init__()\n"
        )
        self.assertEqual(_violations(ok), [])
        for sub in sorted((REPO_ROOT / "capsules").glob("CAP-*/submission.py")):
            with self.subTest(submission=sub.parent.name):
                self.assertEqual(validate_submission_file(sub), [])


if __name__ == "__main__":
    unittest.main()
