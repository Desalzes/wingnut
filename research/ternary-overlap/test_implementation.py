"""Synthetic checks. No EDA installation, synthesis, or actual routes."""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import implementation as impl


def write(path, value):
    path.write_text(json.dumps(value))


class PhysicalChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.build = self.root / "build"
        self.suite = self.root / "suite"
        self.out = self.root / "flow"
        for name in ("tree", "pairs"):
            folder = self.build / name
            folder.mkdir(parents=True)
            (folder / "ternary_tile.il").write_text(name + " IL")
            (folder / "ternary_tile.v").write_text(name + " V")
            write(folder / "source.json", impl.hashes(folder, ("ternary_tile.il", "ternary_tile.v")))
        self.tree = impl.load(self.build / "tree/source.json")
        self.enterContext(patch.object(impl, "TREE_FILES", self.tree))
        self.enterContext(patch.object(impl, "check_tools", return_value=impl.REFERENCE["tools"]))
        self.invoke = self.enterContext(patch.object(impl.flow, "invoke", side_effect=self.fake_stage))
        self.bad = None
        self.log = io.StringIO()

    def fake_stage(self, folder, command, log):
        """Write tiny Yosys and nextpnr fixtures at the tool boundary."""
        if log == "synth.log":
            arm = folder.name
            (folder / log).write_text(impl.flow.SYNTH)
            (folder / "mapped.v").write_text("mock mapped " + arm)
            ports = {k: dict(direction=d, bits=list(range(w))) for k, (d, w) in impl.flow.PORTS.items()}
            cells = {"m": {"type": "LUT4"}}
            top = dict(ports=ports, cells=cells)
            write(folder / "mapped.json", dict(modules=dict(ternary_tile=top)))
            return int(self.bad == arm)
        seed = int(command[command.index("--seed") + 1])
        arm = folder.parent.name
        broken = (arm, seed) == self.bad
        settings = {"arch.type": "lfe5u_25f", "arch.package": "CABGA381", "arch.speed": "6",
                    "target_freq": "50000000", "route": "1", "place": "1", "pack": "1",
                    "seed": impl.INTERNAL_SEEDS[seed]}
        cells = {"c": {"type": "TRELLIS_COMB", "parameters": {}}}
        write(folder / "routed.json", dict(modules=dict(top=dict(settings=settings, cells=cells))))
        used = dict.fromkeys(impl.flow.PACKED, 0)
        used["TRELLIS_COMB"] = 1
        usage = {k: dict(available=10, used=n) for k, n in used.items()}
        clock = dict(achieved=100, constraint=50)
        paths = [{"from": "posedge clk", "to": "posedge clk", "path": [{"delay": 10}]}]
        write(folder / "report.json", dict(fmax=dict(clk=clock), utilization=usage, critical_paths=paths))
        (folder / "design.config").write_text("mock")
        (folder / log).write_text(
            "Info: Routing complete.\nInfo: Max frequency for clock 'clk': 100.00 MHz "
            "(PASS at 50.00 MHz)\nInfo: Program finished normally.\n")
        return int(broken)

    def execute(self, recheck=False):
        reference = [dict(variant="tree", seed=i, mapped=dict.fromkeys(impl.flow.MAPPED, 0) | {"LUT4": 1},
                          packed=dict.fromkeys(impl.flow.PACKED, 0) | {"TRELLIS_COMB": 1}, comb_modes={"LOGIC": 1})
                     for i in range(1, 6)]
        with patch.dict(impl.REFERENCE, corners=reference), contextlib.redirect_stdout(self.log):
            return impl.run(self.build, self.suite, self.out, recheck=recheck)

    def test_all_ten_and_read_only_recheck(self):
        self.assertEqual(self.execute(), 0)
        self.assertEqual(self.invoke.call_count, 12)
        output = self.out / "physical.json"
        self.assertNotIn(str(self.root), output.read_text())
        rows = impl.load(output)["corners"]
        self.assertEqual([(r["variant"],r["seed"]) for r in rows],
                         [(v,s) for v in ("tree", "pairs") for s in range(1, 6)])
        self.assertTrue(all(r["internal_seed"] == impl.INTERNAL_SEEDS[r["seed"]] for r in rows))
        before = {p: p.stat().st_mtime_ns for p in self.out.rglob("*")}
        self.assertEqual(self.execute(recheck=True), 0)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.out.rglob("*")})
        self.assertEqual(self.invoke.call_count, 12)
        with self.assertRaises(FileExistsError):
            self.execute()

    def test_nonzero_exit_even_if_products_look_good(self):
        self.bad = ("tree", 2)
        self.assertEqual(self.execute(), 1)
        self.assertEqual(self.invoke.call_count, 12)
        raw = impl.load(self.out / "summary.json")
        self.assertEqual(raw["failed"], ["tree/seed-2"])
        self.assertEqual(raw["corners"][1]["route_status"], 1)
        self.assertEqual(raw["corners"][1]["fmax_mhz"], 100)
        self.assertEqual(self.execute(recheck=True), 1)

    def test_failed_synthesis_preserves_rows_and_other_arm(self):
        self.bad = "tree"
        self.assertEqual(self.execute(), 1)
        raw = impl.load(self.out / "summary.json")
        self.assertEqual(len(raw["corners"]), 10)
        self.assertEqual(raw["incomplete"], [f"tree/seed-{i}" for i in range(1, 6)])
        self.assertEqual(raw["failed"], raw["incomplete"])
        self.assertEqual(self.invoke.call_count, 7)

    def test_recheck_rejects_changed_route_evidence(self):
        self.assertEqual(self.execute(), 0)
        base = self.out / "pairs/seed-3"
        cases = [
            ("routed.json", lambda data: data.replace(impl.INTERNAL_SEEDS[3], impl.INTERNAL_SEEDS[4])),
            ("design.config", lambda data: data+"changed"),
            ("route.log", lambda data: data.replace("100.00 MHz", "90.00 MHz")),
            ("report.json", lambda data: data.replace('"delay": 10', '"delay": 12')),
            ("report.json", lambda data: data.replace('"achieved": 100', '"achieved": 49')),
            ("corner.json", lambda data: data.replace('"--seed"', '"--randomize-seed"')),
            ("corner.json", lambda data: data.replace('"-p"', '"-X"')),
        ]
        for name, mutate in cases:
            with self.subTest(name=name):
                path = base / name
                text = path.read_text()
                path.write_text(mutate(text))
                with self.assertRaisesRegex(ValueError, "portable evidence"):
                    self.execute(recheck=True)
                path.write_text(text)

    def test_mismatched_source_and_identical_arms(self):
        folder = self.build / "pairs"
        for f in self.tree:
            (folder / f).write_bytes((self.build / "tree" / f).read_bytes())
        with self.assertRaisesRegex(ValueError, "source hashes"):
            self.execute()
        write(folder / "source.json", self.tree)
        with self.assertRaisesRegex(ValueError, "identical arms"):
            self.execute()
        self.invoke.assert_not_called()

    def test_unexpected_reference_counts(self):
        self.assertEqual(self.execute(), 0)
        with contextlib.redirect_stdout(self.log), self.assertRaisesRegex(ValueError, "portable evidence"):
            # The synthetic tree deliberately differs from the real reference.
            impl.run(self.build, self.suite, self.out, recheck=True)
        self.assertIn("mismatched EXP-068 tree", self.log.getvalue())

    def test_summary_and_portable_evidence(self):
        self.assertEqual(self.execute(), 0)
        raw = self.out / "summary.json"
        summary = impl.load(raw)
        write(raw, dict(summary, failed=["tree/seed-5"]))
        with self.assertRaisesRegex(ValueError, "failure lists"):
            self.execute(recheck=True)
        write(raw, summary)
        record = self.out / "physical.json"
        data = impl.load(record)
        data["corners"].pop()
        write(record, data)
        with self.assertRaisesRegex(ValueError, "portable evidence"):
            self.execute(recheck=True)

    def test_reference_pin_and_fail_closed_status(self):
        with self.assertRaisesRegex(ValueError, "pinned input"):
            impl.pinned(impl.HERE / "protocol.json", "0"*64)
        with self.assertRaisesRegex(ValueError, "mismatched status"):
            impl.same(False, 0, "status")


if __name__ == "__main__":
    unittest.main()
