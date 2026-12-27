"""Synthetic command, sampled interface and replay checks. No HDL tool invocations."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from subprocess import CompletedProcess
import tempfile
import unittest
from unittest.mock import patch

import mapped as m


class MappedChecks(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.build, self.flow, self.source, self.suite, self.out = self.args = [
            root / label for label in ("build", "flow", "source", "suite", "out")]
        self.offers = ["700000000deadbeef\n", "10000000000000000\n"]
        self.replies = ["00 00000\n", "01 3ffff\n"]
        self.tool = self.enterContext(patch.object(m.subprocess, "run", side_effect=self.invoke))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.status = 0

    def invoke(self, argv, *, cwd, stdout, stderr):
        if Path(argv[0]).name == "iverilog":
            (cwd / argv[argv.index("-o")+1]).write_bytes(b"mock")
        else:
            stdout.write("".join(self.replies).encode("ascii"))
        return CompletedProcess(argv, self.status)

    def fixture(self):
        """Shorten the vector driver, retaining source, manifest and synthesis checks."""
        for name in m.impl.VARIANTS:
            src, net = self.build / name, self.flow / name
            src.mkdir(parents=True)
            net.mkdir(parents=True)
            for folder in (src, net):
                (folder / "ternary_tile.il").write_text(name)
            (src / "ternary_tile.v").write_text(name)
            record = m.hashes(src, ("ternary_tile.v", "ternary_tile.il"))
            m.impl.flow.save(src / "source.json", record)
            target, key = (m.impl, "TREE_FILES") if name == "tree" else (m, "PAIR_FILES")
            self.enterContext(patch.object(target, key, record))
            (net / "synth.log").write_text(m.impl.flow.SYNTH)
            (net / "mapped.v").write_text(name + " netlist")
            ports = {k: dict(direction=d, bits=list(range(n)))
                     for k, (d, n) in m.impl.flow.PORTS.items()}
            cells = {t: dict(type=t) for t in ("LUT4", "CCU2C", "TRELLIS_FF", "TRELLIS_DPR16X4")}
            top = dict(ports=ports, cells=cells)
            m.impl.flow.save(net / "mapped.json", dict(modules=dict(ternary_tile=top)))
            synth = dict(mapped=m.impl.flow.mapped_counts(net), errors=[], synth_status=0,
                         synth_command=[str(self.suite / "bin/yosys"), "-p", m.impl.flow.SYNTH],
                         synth_sha256=m.hashes(net, [p.name for p in net.iterdir()]))
            m.impl.flow.save(net / "synth.json", synth)
        self.enterContext(patch.object(m.impl, "check_tools", return_value={}))
        self.enterContext(patch.object(m.mapped_check, "toolchain", return_value={}))
        manifest = m.impl.metadata(self.build, self.suite, True)
        m.impl.flow.save(self.flow / "manifest.json", manifest)
        result = {"frames": [{"cycles": 2}] * 5, "aborts": list(m.stimulus.ABORTS)}
        self.validate = self.enterContext(patch.object(m.stimulus, "validate_trace", return_value=result))
        self.fault = self.enterContext(patch.object(m.stimulus, "fault", return_value={"detected": True}))
        self.enterContext(patch.object(m, "internal", return_value=({}, [])))
        for name in m.impl.VARIANTS:
            folder = self.source / name
            folder.mkdir(parents=True)
            (folder / "offers.hex").write_text("".join(self.offers))
            (folder / "source.trace").write_text("".join(self.replies))
            if name == "pairs":
                (folder / "internal.jsonl").write_text("")
            data = dict(result, edges=2, negative_controls=[{"detected": True}],
                        sha256=m.hashes(folder, [p.name for p in folder.iterdir()]))
            if name == "pairs":
                data["monitor"] = {}
            m.impl.flow.save(folder / "result.json", data)

    def test_fresh_run_and_read_only_replay(self):
        self.fixture()
        report = m.run(*self.args)
        self.assertNotIn(str(self.build.parent), json.dumps(report))
        self.assertEqual((self.validate.call_count, self.fault.call_count), (6, 6))
        self.assertEqual(self.tool.call_count, 8)
        self.tool.side_effect = AssertionError("recheck tried to invoke a simulator")
        self.assertEqual(report, m.run(*self.args, recheck=True))
        with self.assertRaises(FileExistsError):
            m.run(*self.args)

    def test_compiler_failure_retains_status(self):
        self.fixture()
        self.status = 7
        with self.assertRaisesRegex(ValueError, "exited 7"):
            m.run(*self.args)
        self.assertEqual(m.load(self.out / "tree/rtl.compile.json")["status"], 7)
        self.assertFalse((self.out / "mapped.json").exists())

    def test_recheck_rejects_changes(self):
        self.fixture()
        m.run(*self.args)
        for base, filename in ((self.build, "ternary_tile.v"), (self.flow, "mapped.v"),
                               (self.flow, "synth.json"), (self.source, "source.trace"),
                               (self.source, "result.json"), (self.out, "offers.hex"),
                               (self.out, "rtl.vvp"), (self.out, "mapped.trace"),
                               (self.out, "rtl.compile.json"), (self.out, "../mapped.json")):
            with self.subTest(base=base.name, filename=filename):
                path = base / "pairs" / filename
                prior = path.read_bytes()
                path.write_bytes(b"{}" if filename.endswith("json") else b"corrupted")
                with self.assertRaises(ValueError):
                    m.run(*self.args, recheck=True)
                path.write_bytes(prior)

    def test_every_edge_and_valid_data(self):
        self.fixture()
        path = self.source / "trace"
        for text in ("00 00000\n", "10 00000\n01 3ffff\n", "00 00000\n00 3ffff\n",
                     "00 00000\n01 3fffe\n", "00 00000\n01 xxxxx\n", "00 00000\n01 3ffff\n\n"):
            path.write_text(text)
            with self.assertRaises(ValueError):
                m.compare("tree", self.offers, self.replies, path, {})
        path.write_text("00 xxxxx\n01 3ffff\n")
        m.compare("tree", self.offers, self.replies, path, self.validate.return_value)
        self.assertEqual(self.validate.call_args.args[2], self.replies)

    def test_real_driver_rejects_prefix(self):
        self.source.mkdir()
        (self.source / "offers.hex").write_text(self.offers[0])
        (self.source / "source.trace").write_text(self.replies[0])
        with self.assertRaisesRegex(ValueError, "Truncated trace"):
            m.capture("tree", self.source)

    def test_internal_edges_linked_to_external_drive(self):
        keys = ("rst i_valid i_ready i_data o_valid o_ready o_data load push issue issue_word "
                "issue_group issue_block build build_group entry count rptr wptr read_bank write_bank")
        sample = dict.fromkeys(keys.split(), 0) | dict(rst=1, i_valid=1, o_ready=1, i_data=1)
        self.source.write_text(json.dumps(sample))
        with self.assertRaisesRegex(ValueError, "internal mismatch at 1"):
            m.internal(self.source, self.offers[:1], self.replies[:1])


if __name__ == "__main__":
    unittest.main()
