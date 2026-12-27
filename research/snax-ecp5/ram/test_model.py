"""Offline parameter controls and isolated RAM wrapper simulation. No synthesis."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import model

SUITE = Path(os.environ.get("WN_OSS_CAD_SUITE", Path.home()/".cache/wingnut-eda/oss-cad-suite"))
TOOLS = {
    "bin/iverilog": "6d84be4052a92cf7184c7149506f5db6ac251f99e438a96ae3ce33f326e2ff9d",
    "bin/vvp": "9f6d770762b5e77d81216e5f21a634028a9ee062a724eeb116980bdb6cb110cc",
    "libexec/iverilog": "d4fbac00fd66e2b243511cd407995f12eb01e5f8e05269a24751e573b1cb7c6c",
    "libexec/vvp": "cdd10a63169fd4a23aac16db6002e70b7d64cbf4c01497383245c8d33cee0f7b",
}


def cell(width):
    bits = f"{width:032b}"
    p = dict(DATA_WIDTH_A=bits, DATA_WIDTH_B=bits, CLKAMUX="CLKA", CLKBMUX="CLKB",
             GSR="DISABLED", RESETMODE="ASYNC", ASYNC_RESET_RELEASE="ASYNC",
             CSDECODE_A="0b000", CSDECODE_B="0b000", REGMODE_A="NOREG", REGMODE_B="NOREG")
    p.update({name:"0"*320 for name in model.ZEROS})
    pins = {name:[i] for i,name in enumerate(sorted(model.INPUTS | model.OUTPUTS),10)}
    for s in "AB":
        for i in range(3):
            pins[f"CS{s}{i}"] = ["0"]
    pins.update(CLKA=[2], CLKB=[2], WEA=["1"], WEB=["0"], RSTA=["0"], RSTB=["0"],
                OCEA=["0" if width == 36 else "1"], OCEB=["1"])
    return dict(type="DP16KD", parameters=p, connections=pins)


def design():
    return dict(modules={"wn_shell":dict(cells={"p":cell(36),"t":cell(18)})})


def adapt(source):
    """Translate the two Yosys-only header ellipses and trailing instance commas."""
    for original, name in (("$__DP16KD_", "map_dp"), ("$__PDPW16KD_", "map_pdp")):
        header = f"module {original} (...);"
        ports = source.split(header)[1].split("function")[0]
        names = re.findall(r"^(?:input|output).*? (PORT_[A-Z_]+);$", ports, flags=re.M)
        model.require(len(names) == (18 if name == "map_dp" else 11), "mapping ports")
        source = source.replace(header, f"module {name} ({','.join(names)});")
    model.require(source.count(",\n);") == 2, "mapping syntax")
    return source.replace(",\n);", "\n);")


class Parameters(unittest.TestCase):
    def test_supported(self):
        self.assertEqual(model.validate(design()), dict(dp16kd=2,widths={"36":1,"18":1},clock_bit=2))
        other = cell(18)
        other["connections"].update(WEA=["0"], WEB=[2_000])
        other["parameters"].update(GSR="AUTO", RESETMODE="SYNC", ASYNC_RESET_RELEASE="SYNC")
        self.assertEqual(model.validate_cell(other), (18,2))

    def test_bad_parameters(self):
        for key, bad in (("CLKAMUX","INV"), ("CLKBMUX","INV"), ("REGMODE_B","OUTREG"),
                         ("DATA_WIDTH_B",f"{18:032b}"), ("DATA_WIDTH_A","x"),
                         ("INITVAL_00","0"*319+"1"), ("INITVAL_3F","x"*320),
                         ("INITVAL_40","0"*320), ("CSDECODE_A","0b001"), ("GSR","ENABLED"),
                         ("RESETMODE","SYNC"), ("WRITEMODE_B","WRITETHROUGH"), ("WID","1"),
                         ("CEAMUX","INV"), ("DIA0MUX","1"), ("INIT_DATA","DYNAMIC")):
            fixture = design()
            fixture["modules"]["wn_shell"]["cells"]["p"]["parameters"][key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                model.validate(fixture)
        narrow = cell(18)
        narrow["parameters"].update(DATA_WIDTH_A="1001", DATA_WIDTH_B="1001")
        with self.assertRaises(ValueError):
            model.validate_cell(narrow)

    def test_bad_pins(self):
        for key, bad in (("CLKA",[0]), ("CLKB",[3]), ("OCEA",["1"]),
                         ("CEB",["x"]), ("RSTB",[5]), ("CSA0",["1"]), ("WEB",[6]),
                         ("ADA1",["x"]), ("ADB7",["x"]), ("ADA13",[]), ("DIA0",[4,5])):
            fixture = cell(36)
            fixture["connections"][key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                model.validate_cell(fixture)
        fixture = cell(18)
        fixture["connections"]["WEB"] = [4]
        with self.assertRaises(ValueError):
            model.validate_cell(fixture)

    def test_shape_and_clocks(self):
        valid = design()
        modules = valid["modules"]
        for obj in ({}, {"wn_shell":dict(cells={})}, modules | {"other":modules["wn_shell"]}):
            with self.assertRaises(ValueError):
                model.validate(dict(modules=obj))
        modules["wn_shell"]["cells"]["p"]["connections"].update(CLKA=[4], CLKB=[4])
        with self.assertRaises(ValueError):
            model.validate(valid)
        modules["wn_shell"]["cells"]["p"]["type"] = "PDPW16KD"
        with self.assertRaisesRegex(ValueError, "unmapped block"):
            model.validate(valid)


class Library(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.mapped = self.root/"mapped.json"
        self.output = self.root/"cells.v"
        self.mapped.write_text(json.dumps(design(), sort_keys=True))

    def test_generation(self):
        summary = model.generate(SUITE, self.mapped, self.output)
        self.assertEqual(sha256(self.output.read_bytes()).hexdigest(), summary["cells_sha256"])
        data = self.output.read_text()
        self.assertNotIn("`include", data)
        self.assertEqual(data.count("module DP16KD("), 1)
        with self.assertRaises(FileExistsError):
            model.generate(SUITE, self.mapped, self.output)
        self.assertEqual(sha256(self.output.read_bytes()).hexdigest(), summary["cells_sha256"])

    def test_bad_input_no_output(self):
        for text in ('{"modules":{}, "modules":{}}', '{"modules":{}}'):
            self.mapped.write_text(text)
            with self.assertRaises(ValueError):
                model.generate(SUITE, self.mapped, self.output)
            self.assertFalse(self.output.exists())

    def test_wrapper_and_mutations(self):
        for path, digest in TOOLS.items():
            self.assertEqual(sha256((SUITE/path).read_bytes()).hexdigest(), digest)
        model.generate(SUITE, self.mapped, self.output)
        wrapper = adapt(model.sources(SUITE)["brams_map_16kd.v"])
        tb = Path(__file__).resolve().with_name("tb.sv")
        lane = ".ADA0(PORT_W_WIDTH >= 18 ? PORT_W_WR_EN"
        for name, old, new in (("normal", "", ""),
                               ("alias", ".ADA5(PORT_W_ADDR[5])", ".ADA5(PORT_W_ADDR[6])"),
                               ("lane", lane+"[0]", lane+"[1]"),
                               ("high", ".DIB17(DI[35])", ".DIB17(DI[34])"),
                               ("mode", '.DATA_WIDTH_B(PORT_R_WIDTH)', '.DATA_WIDTH_B(9)')):
            with self.subTest(name=name):
                if old:
                    self.assertEqual(wrapper.count(old), 1)
                (self.root/"map.v").write_text(wrapper.replace(old,new))
                compile_run = subprocess.run([SUITE/"bin/iverilog","-g2012","-s","tb","-o","check",
                                              "cells.v","map.v",tb], cwd=self.root, timeout=30,
                                             text=True, capture_output=True)
                self.assertEqual(compile_run.returncode, 0, compile_run.stderr)
                self.assertEqual(compile_run.stderr, "")
                result = subprocess.run([SUITE/"bin/vvp","check"], cwd=self.root, timeout=30,
                                        text=True, capture_output=True)
                log = result.stdout+result.stderr
                if old:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("DP16KD unsupported parameters" if name == "mode" else "RAM mismatch", log)
                else:
                    self.assertEqual(result.returncode, 0, log)
                    self.assertIn("PASS DP16KD 512x36 1024x18 A/B", log)
