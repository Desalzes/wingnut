"""Generate the restricted simulation-only EXP-075 ECP5 library from pinned sources."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path


PINS = {
    "brams_16kd.txt": "faf42a66c03a939808f09e1ef580d647133d8c81863eb625c3cb65268f98ecb5",
    "brams_map_16kd.v": "a18f1fba714c81c8e469a20fc0fae0dcd93cfb56cf27037e3d0a11573f3595b4",
    "cells_sim_ecp5.v": "26a9e84042ec9f5ecbbe1dcacc34e610c0cadfe9a83d52193a6d2be83191f11d",
    "common_sim.vh": "3d55fcb1b659f9a99e081d0e8cd3e0a74fb8d659644103db9ad10b04a64ce75d",
    "ccu2c_sim.vh": "178b1310b2e70768114e1c795118529055799df1ad650a09d0613b3856a81ccc",
    "cells_ff.vh": "9d3c49d7a470d87a8888ffef5312334f5a4b9567d71bffb33782f88a59c296f4",
    "cells_io.vh": "bbc7bb1406ed0d249ac588f1216c3c3964eb98a802816a4a21b14703d8dae62b",
}
FIXED = dict(REGMODE_A="NOREG", REGMODE_B="NOREG", WRITEMODE_A="NORMAL", WRITEMODE_B="NORMAL",
             CSDECODE_A="0b000", CSDECODE_B="0b000", INIT_DATA="STATIC")
INPUTS = {name+s for s in "AB" for name in ("CLK", "CE", "OCE", "WE", "RST")}
for prefix, width in (("DI", 18), ("AD", 14), ("CS", 3)):
    INPUTS.update(f"{prefix}{s}{i}" for s in "AB" for i in range(width))
OUTPUTS = {f"DO{s}{i}" for s in "AB" for i in range(18)}
FIXED.update({pin+"MUX": pin for pin in INPUTS | OUTPUTS})
ZEROS = {f"INITVAL_{i:02X}" for i in range(64)}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sources(suite):
    require((suite/"VERSION").read_text().strip() == "20261216", "wrong suite")
    result = {}
    for name, digest in PINS.items():
        raw = (suite/"share/yosys/lattice"/name).read_bytes()
        require(sha256(raw).hexdigest() == digest, "wrong source " + name)
        result[name] = raw.decode()
    return result


def validate_cell(cell):
    p = cell["parameters"]
    require(isinstance(p, dict), "parameters")
    widths = []
    for key in ("DATA_WIDTH_A", "DATA_WIDTH_B"):
        bits = p[key]
        require(isinstance(bits, str) and 0 < len(bits) <= 32 and set(bits) <= {"0","1"}, key)
        widths.append(int(bits, 2))
    require(widths in ([36,36], [18,18]), "unsupported RAM widths")
    width = widths[0]
    require(p.get("GSR") in ("AUTO", "DISABLED"), "expected mapped GSR")
    # This shell has no memory reset. Both reset pins must be tied off.
    require(p.get("RESETMODE", "SYNC") == p.get("ASYNC_RESET_RELEASE", "SYNC") in ("SYNC","ASYNC"),
            "reset mode")
    for key, value in p.items():
        if key in ("GSR", "DATA_WIDTH_A", "DATA_WIDTH_B", "RESETMODE", "ASYNC_RESET_RELEASE"):
            continue
        if key in ZEROS:
            require(value == "0"*320, key)
        elif key == "WID":
            require(value == "0"*32, key)
        else:
            require(key in FIXED and value == FIXED[key], key)

    pins = cell["connections"]
    require(isinstance(pins, dict) and INPUTS <= pins.keys() <= INPUTS | OUTPUTS, "RAM pins")
    for pin, wire in pins.items():
        if pin in OUTPUTS and wire == []:
            continue
        require(isinstance(wire, list) and len(wire) == 1, pin)
        bit = wire[0]
        require((type(bit) is int and bit >= 2) or
                (pin in INPUTS and bit in ("0", "1", "x")), pin)
    fixed = {f"CS{s}{i}": "0" for s in "AB" for i in range(3)}
    fixed.update(RSTA="0", RSTB="0", OCEA="0" if width == 36 else "1", OCEB="1")
    if width == 36:
        fixed.update(WEA="1", WEB="0")
        writers = "A"
    else:
        writers = "".join(s for s in "AB" if pins["WE"+s] != ["0"])
        require(len(writers) == 1, "expected a single writer")
    for name, value in fixed.items():
        require(pins[name] == [value], name)
    for s in "AB":
        for name in ("CE"+s, "WE"+s):
            require(pins[name] != ["x"], name)
        # Yosys can leave unused data padding and low address pins undefined.
        used = set(range(5 if width == 36 else 4, 14))
        if s in writers:
            used.update(range(width//9))
        for i in used:
            require(pins[f"AD{s}{i}"] != ["x"], "undefined address or write mask")
    clk = pins["CLKA"][0]
    require(type(clk) is int and pins["CLKB"] == [clk], "RAM clocks")
    require(any(pins.get(port) for port in OUTPUTS if width == 36 or port[2] != writers),
            "missing read outputs")
    return width, clk


def validate(netlist):
    modules = netlist["modules"]
    require("wn_shell" in modules, "missing wn_shell")
    widths, clocks = Counter(), set()
    for name, module in modules.items():
        for path, cell in module["cells"].items():
            require(cell["type"] not in ("PDPW16KD", "$__DP16KD_", "$__PDPW16KD_"),
                    "unmapped block RAM " + path)
            if cell["type"] != "DP16KD":
                continue
            require(name == "wn_shell", "unflattened DP16KD")
            try:
                width, clk = validate_cell(cell)
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{path}: {exc}") from exc
            widths[str(width)] += 1
            clocks.add(clk)
    require(widths and len(clocks) == 1, "expected DP16KD on one clock")
    return dict(dp16kd=sum(widths.values()), widths=dict(widths), clock_bit=clocks.pop())


def parameter_guard():
    """Reject unsupported parameters on the actual simulated instances too."""
    rules = [
        'DATA_WIDTH_A === DATA_WIDTH_B && (DATA_WIDTH_A === 18 || DATA_WIDTH_A === 36)',
        '(RESETMODE === "SYNC" || RESETMODE === "ASYNC") && RESETMODE === ASYNC_RESET_RELEASE',
        'GSR === "AUTO" || GSR === "DISABLED"',
        'WID === 0',
    ]
    rules.extend(f'{key} === "{FIXED[key]}"' for key in sorted(FIXED))
    rules.extend(f"{key} === 320'b0" for key in sorted(ZEROS))
    condition = " &&\n        ".join(f"({expr})" for expr in rules)
    return f'initial if (!({condition})) $fatal(1, "DP16KD unsupported parameters");\n'


def library(src):
    # Inline only the pinned includes. No search-path dependency in simulation.
    text = src["cells_sim_ecp5.v"]
    for name in ("common_sim.vh", "ccu2c_sim.vh", "cells_ff.vh", "cells_io.vh"):
        include = '`include "'+name+'"'
        require(text.count(include) == 1, "include " + name)
        text = text.replace(include, src[name])
    before, sep, module = text.partition("(* blackbox *)\nmodule DP16KD(")
    require(sep and module.rstrip().endswith("endmodule") and "`include" not in text, "library layout")
    header = module.rsplit("endmodule", 1)[0]
    body = Path(__file__).with_name("dp16kd.svh").read_text()
    return (before + "module DP16KD(" + header + parameter_guard() + body + "endmodule\n").encode()


def unique(entries):
    obj = dict(entries)
    require(len(obj) == len(entries), "duplicate JSON key")
    return obj


def generate(suite: Path, mapped: Path, output: Path) -> dict:
    raw = mapped.read_bytes()
    report = validate(json.loads(raw, object_pairs_hook=unique))
    data = library(sources(suite))
    with output.open("xb") as f:
        f.write(data)
    return dict(report, mapped_sha256=sha256(raw).hexdigest(),
                cells_sha256=sha256(data).hexdigest(), sources=PINS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("suite", "mapped", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(generate(args.suite, args.mapped, args.output), sort_keys=True))
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        parser.error(str(exc))
