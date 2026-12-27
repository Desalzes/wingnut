"""Offline collector controls. Run from this directory with python3 -m unittest test_collect."""

import json
from pathlib import Path
import tempfile
import unittest

import collect
import mapped_check
from test_flow import fixture as route_fixture


def write(path, data):
    path.write_text(json.dumps(data))


class TestCollect(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_duplicate_keys_and_status_type(self):
        bad = self.root / "bad.json"
        bad.write_text('{"errors": ["failed"], "errors": []}')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            collect.load(bad)
        with self.assertRaises(ValueError):
            collect.same({"status": False}, {"status": 0}, "status")

    def test_previous_build_incomplete_flow_or_existing_output(self):
        root = self.root
        out = root / "out"
        manifest = dict(build=str(root), spec=collect.bench.SPEC, protocol_sha256=collect.physical.PROTOCOL_SHA,
                        flow_sha256=collect.physical.sha(collect.HERE / "flow.py"), tools=collect.TOOLS,
                        variants=collect.physical.VARIANTS,
                        pins="automatic, no LPF or external I/O timing constraints")
        write(root / "manifest.json", manifest)
        with self.assertRaisesRegex(ValueError, "build"):
            collect.check_manifest(root, root / "prior")
        for failed, incomplete in (([], []), (["tree/seed-1"], []), ([], ["tree/seed-1"])):
            write(root / "summary.json", dict(corners=[], failed=failed, incomplete=incomplete))
            with self.assertRaisesRegex(ValueError, "completion|incomplete"):
                collect.collect(root, root, root, root, out)
            self.assertFalse(out.exists())
        out.mkdir()
        with self.assertRaisesRegex(ValueError, "fresh"):
            collect.collect(root, root, root, root, out)

    def test_mapped_trace_and_offers_rechecked(self):
        root = self.root
        for name in ("ternary_tile.il", "ternary_tile.v", "mapped.v", "synth.json"):
            (root / name).touch()
        steps, frames = mapped_check.schedule("tree", smoke=False)
        samples = [s.observed() for s in steps]
        (root / "offers.hex").write_text("".join(s.drive() for s in steps))
        trace = "\n".join(samples) + "\n"
        for name in ("rtl.trace", "mapped.trace"):
            (root / name).write_text(trace)
        row = dict(edges=len(steps), frames=mapped_check.measurements(frames, samples),
                   detected_error=mapped_check.fault_control(steps, samples),
                   sha256=collect.hashes(*root.iterdir(), collect.HERE / "mapped_bench.v"))
        args = root, "tree", root, root, row
        self.assertEqual(collect.check_mapped(*args), 2370)
        (root / "rtl.trace").write_text(trace[:-10])
        with self.assertRaisesRegex(ValueError, "different RTL"):
            collect.check_mapped(*args)
        (root / "mapped.trace").write_text(trace[:-10])
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            collect.check_mapped(*args)
        (root / "offers.hex").write_text("bad")
        with self.assertRaisesRegex(ValueError, "fixture"):
            collect.check_mapped(*args)

    def test_corner_flags_route_and_summary(self):
        folder = self.root
        report = route_fixture(folder)
        clock = "$glbnet$clk$TRELLIS_IO_IN"
        report["fmax"] = {clock: report["fmax"]["clk"]}
        write(folder / "report.json", report)
        raw = collect.load(folder / "routed.json")
        raw["modules"]["top"]["settings"]["seed"] = "1"*64
        raw["modules"]["top"]["cells"]["1"]["parameters"]["MODE"] = "RAMW_BLOCK"
        write(folder / "routed.json", raw)
        log = (f"Info: Max frequency for clock '{clock}': 50.00 MHz (PASS at 50.00 MHz)\n"
               "Info: Program finished normally.\n")
        (folder / "route.log").write_text(log)
        synth = dict(errors=[], synth_command=["yosys", "-p", collect.physical.SYNTH], synth_status=0)
        binaries = folder / "bin"
        command = [str(binaries / "nextpnr-ecp5"), "--json", "../mapped.json", "--25k",
                   "--package", "CABGA381", "--speed", "6", "--freq", "50", "--seed", "3",
                   "--report", "report.json", "--textcfg", "design.config", "--write", "routed.json"]
        files = ["route.log", "report.json", "design.config", "routed.json"]
        row = dict(synth, **collect.physical.read_route(folder), variant="tree", seed=3, tools=collect.TOOLS,
                   route_command=command, route_status=0, sha256=collect.hashes(*(folder / f for f in files)))
        args = folder, "tree", 3, binaries, synth
        write(folder / "corner.json", row)
        compact, _ = collect.check_corner(*args, row)
        self.assertEqual(set(row)-set(compact), {"route_command", "synth_command", "tools"})
        with self.assertRaisesRegex(ValueError, "summary"):
            collect.check_corner(*args, dict(row, seed=4))
        for change in (dict(route_status=1), dict(errors=["failed"]), dict(fmax_mhz=60),
                       dict(route_command=command[:11]+["1"]+command[12:]),
                       dict(route_command=command+["--timing-allow-fail"])):
            bad = dict(row, **change)
            write(folder / "corner.json", bad)
            with self.subTest(change=change), self.assertRaises(ValueError):
                collect.check_corner(*args, bad)
        write(folder / "corner.json", row)
        (folder / "design.config").write_text("changed after routing")
        with self.assertRaises(ValueError):
            collect.check_corner(*args, row)

    def test_fixture_hashes_and_injection(self):
        expected = collect.fixture()
        self.assertEqual(expected["input_sha256"], "acfbabfaa9f89d64b72a60e11410f7faf9f40154341a56b1deb0e9638efbba4e")
        self.assertEqual(expected["result_sha256"], "9522f175852b3303d717f5272d19fa83aa351b6f4815cb0670082429bb149b85")
        self.assertEqual(expected["negative_controls"][0]["detail"], "row 0: expected -125, got -126")


if __name__ == "__main__":
    unittest.main()
