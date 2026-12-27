"""Synthetic report fragments only. Run python3 -IB route/test_route.py."""

from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inspect_route as r


def specimen(mhz=50):
    settings = {"arch.type": "lfe5u_25f", "arch.package": "CABGA381", "arch.speed": "6",
                "arch.name": "ecp5", "input/lpf": "../pins.lpf", "target_freq": "50000000.000000",
                "auto_freq": "0" * 32, "placer": "heap", "router": "router1",
                "seed": f"{0x081FD0210EB25E00:064b}"}
    settings.update(dict.fromkeys(("synth", "pack", "place", "route", "timing_driven"), f"{1:032b}"))
    log = ["Info: Packing IOs.."]
    config = [".device LFE5U-25F", "", ".comment Part: LFE5U-25F-6CABGA381", "", ".tile A", "arc: a b"]
    cells, nets, ports = {}, {}, {}

    def cell(name, kind, bel, **signals):
        cells[name] = dict(type=kind, parameters={}, attributes=dict(NEXTPNR_BEL=bel),
                           connections=signals)
        return cells[name]

    outputs = ("req_ready_o", "rsp_valid_o", "rsp_data_o", "rsp_error_o")
    for i, (name, (site, bel)) in enumerate(r.pins().items(), 1):
        key = name.split("[")[0]
        direction = "output" if key in outputs else "input"
        ports.setdefault(key, dict(direction=direction, bits=[]))["bits"].append(i)
        nets[name] = dict(bits=[i], attributes={"ROUTING": " "})
        pad = cell(name + "$tr_io", "TRELLIS_IO", bel, B=[i])
        pad["attributes"].update(LOC=site, IO_TYPE="LVCMOS33", BEL_STRENGTH=f"{6:032b}")
        pad["parameters"]["DIR"] = direction.upper()
        log.append(f"Info: pin '{name}$tr_io' constrained to Bel '{bel}'.")
        config += [f"enum: {bel.split('/')[-1]}.BASE_TYPE {direction.upper()}_LVCMOS33"] * 2
    cells["clk_i$tr_io"]["connections"]["O"] = [138]
    for i, name in enumerate(("clk_i$TRELLIS_IO_IN", r.CLOCK, "wire"), 138):
        nets[name] = dict(bits=[i], attributes={"ROUTING": "X1/Y1/X;;1"})
    cell("clk", "DCCA", "X31/Y0/TDCC2", CLKI=[138], CLKO=[139])
    cell("ram", "DP16KD", "X4/Y25/EBR0", CLKA=[139], CLKB=[139], DOB13=[140])[
        "attributes"]["WID"] = f"{10:032b}"
    cell("ff", "TRELLIS_FF", "X4/Y24/SLICEA.FF0", CLK=[139], DI=[140])
    cell("lut", "TRELLIS_COMB", "X4/Y24/SLICEA.K0")
    top = dict(cells=cells, netnames=nets, ports=ports, settings=settings, attributes={})
    design = dict(modules=dict(top=top),
                  creator="Next Generation Place and Route (Version nextpnr-0.11.1-181-gd8576b42)")
    config += ["", ".bram_init 10"] + [" ".join(["000"]*8)]*256
    config += ["", ".tile_group MIB_R25C4:MIB_EBR0 MIB_R25C5:MIB_EBR1",
               "word: EBR0.WID 010100000", "enum: EBR0.MODE PDPW16KD", "enum: EBR0.OCEBMUX OCEB", "", ""]
    src = dict(cell="ram", loc=[4, 25], port="DOB13")
    dst = dict(cell="ff", loc=[4, 24], port="DI")
    path = [{"from": src, "to": src, "delay": 5, "type": "clk-to-q"},
            {"from": src, "to": dst, "delay": 1000/mhz - 5, "type": "routing", "net": "wire",
             "sources": ["dir/rtl.v"]}, {"from": dst, "to": dst, "delay": 0, "type": "setup"}]
    clock = "posedge " + r.CLOCK
    usage = Counter(c["type"] for c in cells.values())
    report = dict(fmax={r.CLOCK: dict(achieved=mhz, constraint=50)},
                  critical_paths=[{"from": clock, "to": clock, "path": path}],
                  utilization={k: dict(used=usage[k], available=v) for k, v in r.CAPACITY.items()})
    log.append("Info: Device utilisation:")
    log += [f"Info: {k}: {usage[k]}/{v} 0%" for k, v in r.CAPACITY.items()]
    prefix, verdict = ("Info", "PASS") if mhz >= 50 else ("ERROR", "FAIL")
    log += ["Info: Slack histogram:", "Info: Routing complete.",
            f"Info: Critical path report for clock '{r.CLOCK}' (posedge -> posedge):",
            f"{prefix}: Max frequency for clock '{r.CLOCK}': {mhz:.2f} MHz ({verdict} at 50.00 MHz)",
            "Info: Slack histogram:"]
    if mhz < 50:
        log.append("0 warnings, 1 error")
    return {"report.json": json.dumps(report), "routed.json": json.dumps(design),
            "nextpnr.log": "\n".join(log + ["Info: Program finished normally.", ""]),
            "design.config": "\n".join(config)}


def run(files, seed=1, status=0):
    with TemporaryDirectory() as folder:
        for name, contents in files.items():
            (Path(folder) / name).write_text(contents)
        return r.inspect_route(Path(folder), seed, status)


class TestSeed(unittest.TestCase):
    def test_unrounded(self):
        for mhz in (49.998, 50, 50.002):
            result = run(specimen(mhz), status=int(mhz < 50))
            self.assertEqual(result["achieved_MHz"], mhz)
            self.assertIs(result["pass"], mhz >= 50)
            self.assertEqual(result["counts"]["TRELLIS_IO"], 137)

    def test_mixed_or_incomplete(self):
        for mhz, status in ((50, 1), (48, 0), (48, 124), (48, -9)):
            with self.assertRaises(ValueError):
                run(specimen(mhz), status=status)
        for seed in (0, 2, 6):
            with self.assertRaises(ValueError):
                run(specimen(), seed)
        for key in specimen():
            for value in (None, specimen()[key][:-10]):
                files = specimen()
                if value is None:
                    files.pop(key)
                else:
                    files[key] = value
                with self.subTest(key=key), self.assertRaises((OSError, ValueError)):
                    run(files)

    def test_reset_direction(self):
        files = specimen()
        design = json.loads(files["routed.json"])
        top = design["modules"]["top"]
        self.assertEqual(top["ports"]["rst_ni"]["direction"], "input")
        self.assertEqual(top["cells"]["rst_ni$tr_io"]["parameters"]["DIR"], "INPUT")
        top["cells"]["rst_ni$tr_io"]["parameters"]["DIR"] = "OUTPUT"
        files["routed.json"] = json.dumps(design)
        with self.assertRaisesRegex(ValueError, "pad rst_ni"):
            run(files)
        top["ports"]["rst_ni"]["direction"] = "output"
        files["routed.json"] = json.dumps(design)
        with self.assertRaisesRegex(ValueError, "port rst_ni"):
            run(files)

    def test_mutations(self):
        for key, old, new in [
            ("report.json", '"achieved": 50', '"achieved": 49.999'),
            ("report.json", '"achieved": 50', '"achieved": NaN'),
            ("report.json", '"constraint": 50', '"constraint": 40, "constraint": 50'),
            ("report.json", '"used": 137', '"used": 136'),
            ("report.json", '"port": "DOB13"', '"port": "DOB12"'),
            ("report.json", '"delay": 5', '"delay": 6'),
            ("routed.json", "B11", "A6"), ("routed.json", "X29/Y0/PIOA", "X29/Y0/PIOB"),
            ("routed.json", "LVCMOS33", "LVCMOS18"), ("routed.json", "CABGA381", "CABGA256"),
            ("routed.json", "../pins.lpf", "other.lpf"), ("routed.json", '"CLK": [139]', '"CLK": [138]'),
            ("routed.json", "50000000", "40000000"), ("routed.json", "DP16KD", "GND"),
            ("design.config", ".bram_init 10", ".bram_init a"),
            ("design.config", "000 000 000", "000 000"), ("design.config", "25F", "45F"),
            ("nextpnr.log", "Info: pin", "Info: missing"), ("nextpnr.log", "Routing complete.", "failed"),
            ("nextpnr.log", "0 warnings", "ERROR: further error\n0 warnings"),
            ("nextpnr.log", "FAIL", "PASS"), ("nextpnr.log", "1 error", "2 errors")]:
            with self.subTest(old=old):
                files = specimen(48 if key == "nextpnr.log" else 50)
                self.assertIn(old, files[key])
                files[key] = files[key].replace(old, new, 1)
                with self.assertRaises((ValueError, KeyError)):
                    run(files, status=int(key == "nextpnr.log"))

    def test_relocation_and_route(self):
        files = specimen()
        a = run(files)
        files["report.json"] = files["report.json"].replace("dir/rtl.v", "other/rtl.v")
        self.assertEqual(a, run(files))
        files["routed.json"] = files["routed.json"].replace("X1/Y1/X", "X1/Y2/X")
        self.assertNotEqual(a["route_sha256"], run(files)["route_sha256"])


if __name__ == "__main__":
    unittest.main()
