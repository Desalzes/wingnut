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


# The same read through an alias of a builtin: no banned name is ever called.
ALIAS_POC = (
    "def synthesize_lut4_netlist(num_vars, output_anf):\n"
    "    f = open\n"
    "    raise RuntimeError('ALIAS-ROUTE-WORKS ' + f('/etc/hostname').read())\n"
)


def _evaluate_in_temp_capsule(source: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        cap = Path(tmp) / "capsules" / "CAP-003"
        cap.mkdir(parents=True)
        shutil.copy(REPO_ROOT / "capsules" / "CAP-003" / "capsule.json", cap / "capsule.json")
        shutil.copy(REPO_ROOT / "capsules" / "CAP-003" / "referee.py", cap / "referee.py")
        (cap / "submission.py").write_text(source, encoding="utf-8")
        evaluate_capsule("CAP-003", repo_root=tmp)


class TestModuleAttributeEscape(unittest.TestCase):
    def test_poc_is_rejected_end_to_end_by_the_scorer(self) -> None:
        with self.assertRaises(SandboxViolationError):
            _evaluate_in_temp_capsule(ESCAPE_POC)

    def test_builtin_alias_poc_is_rejected_end_to_end_by_the_scorer(self) -> None:
        with self.assertRaises(SandboxViolationError):
            _evaluate_in_temp_capsule(ALIAS_POC)

    def test_banned_builtin_is_rejected_wherever_it_is_referenced(self) -> None:
        vectors = {
            "alias": "f = open\nx = f('/etc/hostname')\n",
            "subscript": "x = [open][0]('/etc/hostname')\n",
            "getattr alias": "g = getattr\n",
            "__import__ alias": "i = __import__\ny = i('os')\n",
            "default argument": "def f(o=open):\n    return o\n",
            "decorator": "@open\ndef f():\n    pass\n",
            "class body": "class A:\n    x = open\n",
            "comprehension": "x = [open for _ in (1,)]\n",
            "eval alias": "e = eval\n",
        }
        for label, src in vectors.items():
            with self.subTest(vector=label):
                self.assertTrue(_violations(src), f"guard accepted: {label}")

    def test_module_attribute_is_rejected_through_an_alias_of_the_module(self) -> None:
        vectors = {
            "variable alias": "import dataclasses\nd = dataclasses\ns = d.sys\n",
            "subscript": "import dataclasses\ns = [dataclasses][0].sys\n",
            "parameter": "import dataclasses\ndef f(m):\n    return m.sys\n",
            "chain": "import dataclasses\ns = dataclasses.sys.modules\n",
        }
        for label, src in vectors.items():
            with self.subTest(vector=label):
                self.assertTrue(_violations(src), f"guard accepted: {label}")

    def test_ordinary_code_that_shares_a_name_with_a_module_is_accepted(self) -> None:
        ok = {
            "dict.copy()": "def solve(x):\n    d = {1: 2}\n    e = d.copy()\n    return e\n",
            "list.copy()": "def solve(x):\n    return [1, 2].copy()\n",
            "local named re": "re = 3\nre += 1\n",
            "local named types and operator": "types = [1]\noperator = 2\nx = types[0] + operator\n",
            "own methods": (
                "class A:\n    def types(self):\n        return 1\n"
                "    def operator(self):\n        return 2\n"
                "    def go(self):\n        return self.types() + self.operator()\n"
            ),
            "own attribute store": "class A:\n    def __init__(self):\n        self.re = 1\n        self.types = 2\n",
        }
        for label, src in ok.items():
            with self.subTest(code=label):
                self.assertEqual(_violations(src), [])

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
