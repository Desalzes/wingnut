"""Run from research/ternary-tile with python3 -m unittest test_flow."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import flow


def write(path, data):
    path.write_text(json.dumps(data))


def fixture(root):
    top = {"ports": {key: {"direction": direction, "bits": list(range(width))}
                     for key, (direction, width) in flow.PORTS.items()},
           "cells": {"adder": {"type": "CCU2C"}, "ram": {"type": "TRELLIS_DPR16X4"},
                     "mux": {"type": "LUT4"}}}
    write(root / "mapped.json", {"modules": {"ternary_tile": top}})
    (root / "mapped.v").write_text("module ternary_tile; endmodule")
    cells = {str(i): {"type": "TRELLIS_COMB", "parameters": {"MODE": mode}}
             for i, mode in enumerate(["CCU2", "CCU2", "DPRAM", "LOGIC"])}
    settings = {"route": "1", "place": "1", "pack": "1", "arch.type": "lfe5u_25f",
                "arch.package": "CABGA381", "arch.speed": "6", "target_freq": "50000000"}
    write(root / "routed.json", {"modules": {"top": {"settings": settings, "cells": cells}}})
    (root / "design.config").write_text("dummy config")
    report = {"fmax": {"clk": {"constraint": 50, "achieved": 50}},
              "utilization": {k: {"used": 0, "available": 100} for k in flow.PACKED}}
    report["utilization"]["TRELLIS_COMB"]["used"] = 4
    write(root / "report.json", report)
    return report


class TestFlow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.report = fixture(self.root)

    def test_raw_and_packed_are_distinct(self):
        mapped = flow.mapped_counts(self.root)
        self.assertEqual(mapped["LUT4"], 1)
        self.assertEqual(mapped["TRELLIS_DPR16X4"], 1)
        self.assertEqual(mapped["DP16KD"], 0)
        result = flow.read_route(self.root)
        self.assertEqual(result["packed"]["TRELLIS_COMB"], 4)
        self.assertEqual(result["comb_modes"]["CCU2"], 2)
        self.assertEqual(result["fmax_mhz"], 50)

    def test_malformed_reports(self):
        for key, value in [
            ("fmax", {}), ("fmax", dict.fromkeys(["clk", "other"],
                                                 {"constraint": 50, "achieved": 51})),
            ("fmax", {"clk": {"constraint": 49, "achieved": 51}}),
            ("fmax", {"clk": {"constraint": 50, "achieved": float("nan")}}),
            ("utilization", {}),
            *[("utilization", {**self.report["utilization"],
                               "TRELLIS_COMB": {"used": n, "available": 100}})
              for n in (-1, True, 0, 8, 101, 4.1)],
        ]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                write(self.root / "report.json", {**self.report, key: value})
                flow.read_route(self.root)

    def test_wrong_target_or_unrouted(self):
        path = self.root / "routed.json"
        for field, value in [("route", "0"), ("arch.speed", "8"), ("target_freq", "40000000")]:
            fixture(self.root)
            data = json.loads(path.read_text())
            data["modules"]["top"]["settings"][field] = value
            write(path, data)
            with self.subTest(field=field), self.assertRaises(ValueError):
                flow.read_route(self.root)

    def test_wrong_top_port(self):
        path = self.root / "mapped.json"
        data = json.loads(path.read_text())
        data["modules"]["ternary_tile"]["ports"]["o_data"]["bits"].pop()
        write(path, data)
        with self.assertRaises(ValueError):
            flow.mapped_counts(self.root)

    def test_wrong_tool_build(self):
        (self.root / "VERSION").write_text("20261216")
        for part in ("bin", "libexec"):
            (self.root / part).mkdir()
            for name in flow.BINARIES:
                (self.root / part / name).write_text("other build")
        with self.assertRaisesRegex(ValueError, "pinned"):
            flow.tool_info(self.root)

    def test_synthesis_status_trumps_mapped_files(self):
        source = self.root / "ternary_tile.il"
        source.write_text("dummy")
        folder = self.root / "failed"

        def invoke(path, command, log):
            fixture(path)
            return 3

        with mock.patch.object(flow, "invoke", side_effect=invoke) as calls:
            synth = flow.synthesize(source, folder, "yosys")
            row = flow.route(self.root, "failed", 1, synth, {}, "nextpnr-ecp5")
        calls.assert_called_once()
        self.assertEqual(row["synth_status"], 3)
        self.assertIsNone(row["route_status"])
        self.assertTrue(row["errors"])

    def test_driver_preserves_every_attempt(self):
        for variant in ("tree", "table"):
            folder = self.root / variant
            folder.mkdir()
            (folder / "ternary_tile.il").write_text("dummy")

        def invoke(folder, command, log):
            report = fixture(folder)
            (folder / log).write_text("dummy")
            if log == "synth.log":
                self.assertIn("synth_ecp5 -top ternary_tile -nodsp", command[-1])
                return 0
            self.assertEqual(command[command.index("--seed") + 1], folder.name[-1])
            self.assertNotIn("--timing-allow-fail", command)
            if folder.name == "seed-2":
                report["fmax"]["clk"]["achieved"] = 49.999
                write(folder / "report.json", report)
            if folder.name == "seed-3":
                (folder / "report.json").write_text("{")
            if folder.name == "seed-4":
                return 1
            if folder.name == "seed-5":
                data = json.loads((folder / "routed.json").read_text())
                data["modules"]["top"]["cells"]["mac"] = {"type": "MULT18X18D"}
                write(folder / "routed.json", data)
                report["utilization"]["MULT18X18D"]["used"] = 1
                write(folder / "report.json", report)
            return 0

        out = self.root / "output"
        with mock.patch("builtins.print"), mock.patch.object(flow, "invoke", side_effect=invoke), \
             mock.patch.object(flow, "tool_info", return_value={"suite": "dummy"}):
            self.assertEqual(flow.run(self.root, out, self.root), 1)
            with self.assertRaises(FileExistsError):
                flow.run(self.root, out, self.root)
        summary = json.loads((out / "summary.json").read_text())
        self.assertEqual(len(summary["corners"]), 15)
        self.assertEqual(len(summary["incomplete"]), 7)
        corners = summary["corners"]
        self.assertEqual(corners[0]["errors"], [])
        self.assertEqual(corners[1]["fmax_mhz"], 49.999)
        self.assertEqual(corners[3]["route_status"], 1)
        for item in corners[1:5] + corners[10:]:
            self.assertTrue(item["errors"])
        for item in corners:
            path = out / item["variant"] / f"seed-{item['seed']}" / "corner.json"
            self.assertEqual(json.loads(path.read_text()), item)
