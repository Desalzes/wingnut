"""Synthetic boundary checks. Never synthesize or place a study design."""

from copy import deepcopy
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import campaign
import mapping
import placement
import preflight
from source import HERE, encode, write

SUITE = Path(os.environ.get("WN_OSS_CAD_SUITE", Path.home()/".cache/wingnut-eda/oss-cad-suite"))


def specimen(a=50.0, b=50.0):
    def rows(rate):
        return [{"achieved_MHz": rate, "seed": s, "pass": rate >= 50,
                 "route_sha256": str(s), "target_MHz": 50} for s in range(1, 6)]

    return {lab: {"A": rows(a), "B": rows(b)} for lab in ("01", "02")}


class Criterion(unittest.TestCase):
    def test_boundary(self):
        grade = placement.decision
        self.assertEqual(grade(specimen())["outcome"], "SUPPORTED_IN_TIER")
        low, high = math.nextafter(50, 0), math.nextafter(50, 51)
        for a, b in ((low, low), (low, high), (low, 50)):
            self.assertEqual(grade(specimen(a, b))["outcome"], "INCONCLUSIVE")
        for v in ("A", "B"):
            for i in range(5):
                data = specimen()
                for lab in data.values():
                    lab[v][i].update(achieved_MHz=low, **{"pass": False})
                result = grade(data)
                self.assertEqual(result["misses"][v], 2)
                self.assertEqual(result["outcome"], "FALSIFIED" if v == "B" else "INCONCLUSIVE")
                self.assertGreater(result["by_build"]["01"][v]["misses"][0]["shortfall_MHz"], 0)

    def test_order_statistics(self):
        data = specimen()
        for lab in data.values():
            for r, f in zip(lab["B"], [60, 80, 50, 76, 55]):
                r["achieved_MHz"] = f
        self.assertEqual(placement.decision(data)["by_build"]["02"]["B"],
                         dict(median_MHz=60, min_MHz=50, max_MHz=80, misses=[]))
        self.assertEqual(placement.differences({"a": 5, "b": 1}, {"b": 3, "c": 7}),
                         dict(a=-5, b=2, c=7))

    def test_coverage(self):
        for edit in (lambda r: r.pop("01"), lambda r: r["02"].pop("B"),
                     lambda r: r["01"]["A"].pop(), lambda r: r["02"]["A"].reverse(),
                     lambda r: r["01"]["A"][0].update(route_sha256="another route"),
                     lambda r: r["02"]["B"][4].update(achieved_MHz=51)):
            data = specimen()
            edit(data)
            with self.assertRaises(ValueError):
                placement.decision(data)

    def test_corrupt_rows(self):
        for k, bad in (("pass", 1), ("pass", False), ("seed", True), ("seed", 1.0),
                       ("target_MHz", 49), ("achieved_MHz", float("nan")),
                       ("achieved_MHz", float("inf")), ("achieved_MHz", 0),
                       ("achieved_MHz", True), ("achieved_MHz", 49.998)):
            data = specimen()
            for lab in data.values():
                lab["A"][0][k] = bad
            with self.subTest(k=k, bad=bad), self.assertRaises(ValueError):
                placement.decision(data)

    def test_stop_before_next_placement(self):
        data = specimen(b=49.998)
        data["02"]["A"][0]["route_sha256"] = "changed"
        steps = [row for lab in data.values() for rows in lab.values() for row in rows]
        with patch.object(placement, "one", side_effect=steps) as fake:
            with self.assertRaisesRegex(ValueError, "placement or timing drift"):
                placement.matrix(HERE, HERE, data, None, False)
            self.assertEqual(fake.call_count, 11)


class Artifacts(unittest.TestCase):
    def test_separation(self):
        for v in ("A", "B"):
            rec = campaign.originals(v, SUITE)
            args = mapping.commands(SUITE, rec)
            seq = args["synth"][-1]
            self.assertEqual("wn_packer.sv" in seq, v == "B")
            self.assertEqual("-DWN_PACKER" in seq, v == "B")
            self.assertTrue(seq.endswith("synth_ecp5 -top wn_shell -nodsp; check -assert; "
                                         "write_json mapped.json"))
            self.assertFalse(any(n in seq for n in ("cells.v", "tb.sv", "MONITOR", "observe")))
            self.assertEqual(args["dump"][-1], "read_json mapped.json; write_verilog -noattr -noexpr mapped.v")
            self.assertEqual(args["build"][-3:], ["cells.v", "mapped.v", "tb.sv"])
            for seed in range(1, 6):
                route = placement.argv(SUITE, seed)
                self.assertEqual(route[route.index("--seed")+1], str(seed))
                self.assertEqual(route[route.index("--json")+1], "../mapped.json")
                self.assertEqual(route[route.index("--lpf")+1], "../pins.lpf")
                self.assertFalse(any("allow" in arg for arg in route))

    def test_file_and_command_binding(self):
        with TemporaryDirectory() as work:
            path = Path(work)
            argv = ["test", "T"]
            write(path/"m.argv", encode(argv))
            write(path/"m.exit", b"1\n")
            write(path/"m.log", b"sample")
            expected = preflight.file_set(path)
            campaign.check_files(path, expected, True)
            self.assertEqual(mapping.record(path, "m", argv, (0, 1)), 1)
            with self.assertRaises(ValueError):
                mapping.record(path, "m", argv)
            with self.assertRaises(ValueError):
                mapping.record(path, "m", ["other"], (0, 1))
            with self.assertRaises(FileExistsError):
                write(path/"m.exit", b"0\n")
            write(path/"extra", b"stale")
            with self.assertRaises(ValueError):
                campaign.check_files(path, expected, True)
            (path/"m.log").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                campaign.check_files(path, expected)
            with self.assertRaises(ValueError):
                campaign.check_files(path, {"../elsewhere": ""})
            write(path/"d", b'{"x":0,"x":1}')
            with self.assertRaises(ValueError):
                campaign.read(path/"d")

    def test_mapping_disagreement(self):
        lock = {"designs": {v: dict(reference={}) for v in ("A","B")}}
        fake = dict(raw={}, memory={}, logic_sha256="x", host={}, cells_sha256="x")
        for key in fake:
            changed = deepcopy(fake)
            changed[key] = "changed"
            with patch.object(mapping, "inspect", side_effect=[fake, fake, changed]) as run:
                with self.assertRaisesRegex(ValueError, "mapping drift " + key):
                    campaign.maps(HERE, HERE, lock, False)
                self.assertEqual(run.call_count, 3)


class HostEdges(unittest.TestCase):
    def test_between_transactions(self):
        """Stub only. One short pulse while the host is idle must stop the driver."""
        preflight.tools(SUITE)
        stub = """module wn_shell(input clk_i,rst_ni,req_valid_i,rsp_ready_i,allow_read_i,allow_write_i,
            input [63:0] req_data_i, output [63:0] rsp_data_o,
            output req_ready_o,rsp_valid_o,rsp_error_o);
            integer n=0;
            always @(posedge clk_i) if (rst_ni) n <= n+1;
            wire pulse = n == 5;
            assign rsp_data_o = 0;
            assign rsp_error_o = 0;
            assign req_ready_o = READY;
            assign rsp_valid_o = VALID;
            endmodule
        """
        for ready, valid, message in (("1", "0", "PASS host script"),
                                      ("1", "pulse ? 1'bx : 0", "unknown handshake"),
                                      ("pulse ? 1'bx : 1", "0", "unknown handshake"),
                                      ("1", "pulse", "unexpected reply")):
            with self.subTest(signal=(ready, valid)), TemporaryDirectory() as work:
                path = Path(work)
                write(path/"tb.sv", (HERE/"tb.sv").read_bytes())
                write(path/"stub.sv", stub.replace("READY", ready).replace("VALID", valid).encode())
                write(path/"program.txt", b"0 0 0 0 0\n5 0 0 0 0\n")
                preflight.command(path, "compile", [SUITE/"bin/iverilog", "-g2012", "-s", "tb",
                                                    "-o", "sim", "tb.sv", "stub.sv"], 20)
                preflight.command(path, "test", [SUITE/"bin/vvp", "sim"], 20,
                                  (0,) if message.startswith("PASS") else (1,))
                self.assertIn(message, (path/"test.log").read_text())


if __name__ == "__main__":
    unittest.main()
