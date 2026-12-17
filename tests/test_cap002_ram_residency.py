"""CAP-002 regression: evicted DDR5 entries must not retain stale DMA residency.

This isolates the real nested _insert_ram function from runner.py using the AST,
without loading or executing any contributor submission.
"""
from __future__ import annotations

import ast
import unittest
from collections import OrderedDict
from pathlib import Path
from typing import Dict, Tuple

RUNNER = Path(__file__).resolve().parents[1] / "wingnut_bench" / "runner.py"


def _load_ram_insert(environment: dict):
    source = ast.parse(RUNNER.read_text(encoding="utf-8"))
    functions = [
        node for node in ast.walk(source)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "_insert_ram"
    ]
    if len(functions) != 1:
        raise AssertionError("Expected exactly one CAP-002 _insert_ram implementation")
    fn = functions[0]
    # Keep the implementation under test; remove type annotations so the
    # isolated function needs no imports from the evaluator's module.
    fn.returns = None
    for arg in fn.args.args:
        arg.annotation = None
    module = ast.fix_missing_locations(ast.Module(body=[fn], type_ignores=[]))
    exec(compile(module, str(RUNNER), "exec"), environment)
    return environment["_insert_ram"]


class _EvictFirst:
    def choose_ram_victim(self, residents):
        return residents[0]


class TestCap002RamResidency(unittest.TestCase):
    def test_eviction_clears_stale_inflight_and_forces_nvme_path(self):
        old = (0, 1)
        new = (0, 2)
        ram_res = OrderedDict([(old, None)])
        ram_inflight = {old: 500.0}
        vram_res = OrderedDict()
        env = dict(
            ram_res=ram_res,
            ram_inflight=ram_inflight,
            vram_res=vram_res,
            ram_cap=1,
            policy=_EvictFirst(),
            # Stand-in for the nested bounds-checking helper next to _insert_ram.
            _as_key=lambda obj: obj if type(obj) is tuple and len(obj) == 2 else None,
        )
        insert = _load_ram_insert(env)
        insert(new)
        self.assertNotIn(old, ram_res)
        self.assertNotIn(old, ram_inflight)
        self.assertIn(new, ram_res)
        # This is the same branch predicate as the real demand path.
        self.assertFalse(old in ram_res or old in ram_inflight)

    def test_non_evicted_pending_transfer_keeps_ready_time(self):
        pending = (0, 3)
        other = (0, 4)
        ram_res = OrderedDict([(pending, None)])
        ram_inflight = {pending: 500.0}
        env = dict(
            ram_res=ram_res,
            ram_inflight=ram_inflight,
            vram_res=OrderedDict(),
            ram_cap=2,
            policy=_EvictFirst(),
        )
        _load_ram_insert(env)(other)
        self.assertEqual(ram_inflight[pending], 500.0)
        self.assertIn(pending, ram_res)
        self.assertIn(other, ram_res)

    def test_vram_resident_is_not_inserted_in_ram(self):
        key = (0, 5)
        ram_res = OrderedDict()
        env = dict(
            ram_res=ram_res,
            ram_inflight={},
            vram_res=OrderedDict([(key, None)]),
            ram_cap=1,
            policy=_EvictFirst(),
            # Stand-in for the nested bounds-checking helper next to _insert_ram.
            _as_key=lambda obj: obj if type(obj) is tuple and len(obj) == 2 else None,
        )
        _load_ram_insert(env)(key)
        self.assertNotIn(key, ram_res)


if __name__ == "__main__":
    unittest.main()
