"""CAP-006 infrastructure tests. The greedy fixture is not a live submission."""

from __future__ import annotations

import hashlib
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wingnut_bench import cap006, errors, runner
from wingnut_bench.epfl_aiger import eval_aig_truth_tables, permute_aig_npn

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "epfl"
BASE = FIXTURE / "capsules" / "CAP-006"
GREEDY_SHA256 = "f246f74c146f93a24f689a1fb7bf434c0dac7ae034c0a635e4443223838da87c"


class TestEpflBaseline(unittest.TestCase):
    def test_frozen_sources_and_registration(self):
        source = (BASE / "submission.py").read_bytes()
        self.assertEqual(hashlib.sha256(source).hexdigest(), GREEDY_SHA256)
        # This is a baseline-only registration. Keep submissions closed
        # until mandatory same-base checks include CAP-006.
        registered = REPO / "capsules" / "CAP-006"
        self.assertEqual((registered / "submission.py").read_bytes(), source)
        self.assertEqual((registered / "capsule.json").read_bytes(), (BASE / "capsule.json").read_bytes())

        data = REPO / "wingnut_bench" / "data" / "epfl"
        for name, digest in {
            "ctrl": "9da22b9ba9917569878d750926623d3920a4cd985a0980cc65763c5d3ac0e78b",
            "int2float": "ad280bdb8331591998b8184ff70ad00d31184649c245796965fc6777e3016bab",
            "cavlc": "125e0fdeb41ccadac5e6ada71f3c416fd026cfcbc8e75ad1c6b57ddc2b100f31",
        }.items():
            self.assertEqual(hashlib.sha256((data / f"{name}.aig").read_bytes()).hexdigest(), digest)

    def test_registered_baseline_matches_fixture_on_both_offsets(self):
        # The parent of the registration commit has no capsule.json.
        # Check reproducibility only. This cannot certify an improvement.
        public = cap006.prepare(0)
        for offset, fixture_score in ((1, 9895), (77, 10012)):
            with self.subTest(offset=offset):
                expected = [permute_aig_npn(*g, seed=20261216 + offset * 131 + i)
                            for i, g in enumerate(public)]
                with patch.object(cap006, "score", wraps=cap006.score) as score:
                    reference = runner.evaluate_capsule("CAP-006", FIXTURE, holdout_seed_offset=offset)
                    registered = runner.evaluate_capsule("CAP-006", REPO, holdout_seed_offset=offset)
                self.assertEqual(score.call_count, 2)
                for call in score.call_args_list:
                    self.assertEqual(call.args[0], expected)
                for result in (reference, registered):
                    self.assertTrue(result["containment"]["enforced"])
                    self.assertEqual(result["submission_sha256"], GREEDY_SHA256)
                    self.assertTrue(result["evaluation"]["details"]["exhaustive_all_truth_tables_verified"])
                # Both runs share a scorer, so equality alone can miss a regression.
                self.assertEqual(reference["candidate_score"], fixture_score)
                self.assertEqual(registered["candidate_score"], reference["candidate_score"])
                self.assertEqual(registered["evaluation"]["details"]["circuits"],
                                 reference["evaluation"]["details"]["circuits"])

    def test_strict_cli_and_replay(self):
        cmd = [sys.executable, "-m", "wingnut_bench", "evaluate", "CAP-006",
               "--root", str(FIXTURE), "--strict"]
        public = json.loads(subprocess.check_output(cmd, cwd=REPO, text=True, timeout=20))
        # Compare the worker's full JSON netlists, excluding wall time.
        with patch.object(cap006, "score", wraps=cap006.score) as score:
            first = runner.evaluate_capsule("CAP-006", FIXTURE)
            second = runner.evaluate_capsule("CAP-006", FIXTURE)
        left, right = score.call_args_list
        self.assertEqual(left.args[1]["netlists"], right.args[1]["netlists"])
        for result in (public, first, second):
            self.assertTrue(result["containment"]["enforced"])
            self.assertEqual(result["containment"]["kernel_filter"], "seccomp-bpf")
            self.assertEqual(result["submission_sha256"], GREEDY_SHA256)
            self.assertEqual(result["status"], "MATCHES_CHAMPION_BASELINE")
            self.assertEqual(result["candidate_score"], 9897)
            details = result["evaluation"]["details"]
            self.assertTrue(details["exhaustive_all_truth_tables_verified"])
            self.assertEqual(
                {k: (v["lut4_count"], v["critical_path_lut_depth"]) for k, v in details["circuits"].items()},
                {"ctrl": (81, 7), "int2float": (110, 8), "cavlc": (327, 10)},
            )

    def test_mutated_mapper_rejected_by_parent(self):
        original = (BASE / "submission.py").read_text()
        self.assertEqual(original.count("    return luts, out_wires"), 1)
        mutant = original.replace(
            "    return luts, out_wires",
            "    luts[-1] = luts[-1][:4] + (luts[-1][4] ^ 65535,)\n    return luts, out_wires",
        )
        with tempfile.TemporaryDirectory() as folder:
            cap = Path(folder) / "capsules" / "CAP-006"
            cap.mkdir(parents=True)
            (cap / "capsule.json").write_bytes((BASE / "capsule.json").read_bytes())
            (cap / "referee.py").write_bytes((BASE / "referee.py").read_bytes())
            (cap / "submission.py").write_text(mutant)
            with self.assertRaisesRegex(errors.CapsuleEvaluationError, "equivalence FAILED") as caught:
                runner.evaluate_capsule("CAP-006", folder)
            self.assertEqual(caught.exception.code, errors.E_VERIFICATION_FAILED)

    def test_unsupported_platform_requires_isolated_host(self):
        with (
            patch.dict(os.environ, {runner.UNSAFE_NO_SANDBOX_ENV: "0"}),
            patch.object(sys, "platform", "darwin"),
            patch.object(runner, "_run_in_worker", side_effect=AssertionError("unexpected worker")),
            self.assertRaises(errors.CapsuleEvaluationError) as caught,
        ):
            runner.evaluate_capsule("CAP-006", FIXTURE)
        self.assertEqual(caught.exception.code, errors.E_WORKER_CRASH)
        message = caught.exception.detail
        self.assertIn("darwin", message)
        self.assertNotIn(runner.UNSAFE_NO_SANDBOX_ENV, message)
        self.assertIn("CAP-006", message)
        self.assertIn("Linux x86_64 or aarch64", message)

    def test_no_uncontained_import(self):
        with patch.dict(os.environ, {runner.UNSAFE_NO_SANDBOX_ENV: "1"}), patch.object(
            runner, "_load_submission_module", side_effect=AssertionError("unexpected import")
        ):
            with self.assertRaises(errors.CapsuleEvaluationError) as caught:
                runner.evaluate_capsule("CAP-006", FIXTURE)
            self.assertEqual(caught.exception.code, errors.E_SANDBOX_VIOLATION)

    def test_synthetic_transform_is_reproducible(self):
        # Two independent ANDs. Input swaps and negations preserve each
        # output's minority count, even if the output is complemented.
        graph = (2, [(2, 4), (3, 5)], [6, 8])
        transformed = permute_aig_npn(*graph, seed=101)
        self.assertEqual(transformed, permute_aig_npn(*graph, seed=101))
        self.assertNotEqual(transformed, graph)
        self.assertEqual(graph, (2, [(2, 4), (3, 5)], [6, 8]))
        tables = eval_aig_truth_tables(*transformed)
        self.assertEqual(len(tables), 2)
        for table in tables:
            self.assertIn(table.bit_count(), (1, 3))

    def test_real_graph_transforms_preserve_every_function(self):
        """Each output must equal the original up to the seed's input map and output sign."""
        public = cap006.prepare(0)
        signs = set()
        for offset in (1, 77):
            for index, (graph, changed) in enumerate(zip(public, cap006.prepare(offset))):
                n = graph[0]
                rng = random.Random(20261216 + offset * 131 + index)
                order = list(range(n))
                rng.shuffle(order)
                flips = [rng.randint(0, 1) for _ in range(n)]
                rows = [
                    sum(((row >> order[i] & 1) ^ flips[i]) << i for i in range(n))
                    for row in range(1 << n)
                ]
                full = (1 << (1 << n)) - 1
                before, after = eval_aig_truth_tables(*graph), eval_aig_truth_tables(*changed)
                self.assertEqual(len(before), len(after))
                for out, (old, new) in enumerate(zip(before, after)):
                    moved = sum((old >> source & 1) << row for row, source in enumerate(rows))
                    with self.subTest(offset=offset, circuit=cap006.CIRCUITS[index], output=out):
                        self.assertIn(new, (moved, full ^ moved))
                    signs.add(new == moved)
        self.assertEqual(signs, {True, False}, "output negation must be exercised")

    def test_graph_transform_uses_frozen_seed_schedule(self):
        # Check the contract without scoring holdouts.
        with patch.object(cap006, "permute_aig_npn", side_effect=lambda *graph, seed: graph) as transform:
            cap006.prepare(0)
            transform.assert_not_called()
            cap006.prepare(2)
            self.assertEqual([call.kwargs["seed"] for call in transform.call_args_list],
                             [20261216 + 2 * 131 + i for i in range(3)])


class TestEpflScoring(unittest.TestCase):
    def test_worker_budget_is_cumulative(self):
        class Mapper:
            @staticmethod
            def map_aig_to_lut4(n, gates, outputs):
                return [], [0]

        # Each call takes two seconds. Only the third crosses the batch limit.
        graphs = [(1, [], [2])] * 3
        with patch.object(cap006.time, "perf_counter", side_effect=[0, 2, 2, 4, 4, 6]):
            with self.assertRaisesRegex(TimeoutError, "cumulative"):
                cap006.run(Mapper, graphs)

    def test_plain_netlist_checks(self):
        # x0 is wire 0, constant zero is wire 1. The first LUT becomes wire 2.
        gate = [0, 1, 1, 1, 0xAAAA]
        verify = cap006._verify_lut4_netlist
        self.assertEqual(verify(1, [2], [gate], [2]), (1, 1))
        for gates, outputs in [
            ([gate[:-1]], [2]), ([[2, 1, 1, 1, 0]], [2]), ([gate[:4] + [65536]], [2]),
            ([gate], [3]), ([gate], []), ([gate], [False]), ([gate], [1]),
            ([gate] * 2001, [2]), ([None], [2]),
        ]:
            with self.subTest(count=len(gates), wires=outputs), self.assertRaises(ValueError):
                verify(1, [2], gates, outputs)

    def test_batch_must_be_complete_and_in_budget(self):
        graphs = [(1, [], [2])] * 3
        nets = [{"luts": [], "out_wires": [0]}] * 3
        for elapsed in (5.01, -1, float("nan"), None):
            with self.assertRaises(TimeoutError):
                cap006.score(graphs, {"elapsed_s": elapsed, "netlists": nets})
        for bad in (nets[:2], nets + nets, [None] * 3):
            with self.assertRaises(ValueError):
                cap006.score(graphs, {"elapsed_s": 1, "netlists": bad})
