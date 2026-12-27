"""Build and inspect the mapped controls. Use the same JSON for replay and P&R."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ram import model
from route.inspect_route import INPUTS
import preflight
import readback
from source import PINS, SPEC, digest, encode, require

RAW = ("LUT4", "CCU2C", "PFUMX", "L6MUX21", "TRELLIS_FF", "TRELLIS_DPR16X4",
       "DP16KD", "PDPW16KD", "MULT18X18D", "ALU54B")
LIBRARY = "10f2c2cf3931914b7cba32236fea42d20c7997b45ea9f38e3a6173c0a63b43cd"


def commands(suite, inputs):
    flags = ["-DWN_PACKER"] if inputs["variant"] == "B" else []
    # read_slang implicitly defines SYNTHESIS. No simulation files in this list.
    synth = "; ".join(["plugin -i slang",
                       " ".join(["read_slang --single-unit --top wn_shell", *flags, *inputs["sources"]]),
                       "synth_ecp5 -top wn_shell -nodsp", "check -assert", "write_json mapped.json"])
    dump = "read_json mapped.json; write_verilog -noattr -noexpr mapped.v"
    tool = suite / "bin"
    return {
        "synth": [str(tool / "yosys"), "-Q", "-T", "-p", synth],
        "dump": [str(tool / "yosys"), "-Q", "-T", "-p", dump],
        "build": [str(tool / "iverilog"), "-g2012", "-s", "tb", "-o", "sim.vvp",
                  "cells.v", "mapped.v", "tb.sv"],
        "replay": [str(tool / "vvp"), "sim.vvp"],
    }


def record(folder, name, argv, allowed=(0,)):
    require((folder / (name + ".argv")).read_bytes() == encode(argv), "argv " + name)
    status = (folder / (name + ".exit")).read_text()
    require(status in {f"{n}\n" for n in allowed}, "exit " + name)
    require((folder / (name + ".log")).is_file(), "missing " + name)
    return int(status)


def primitives(netlist):
    """Check the chip interface and retain all cell counts, including zero DSPs."""
    memory = model.validate(netlist)
    m = netlist["modules"][SPEC["top"]]
    widths = Counter(bit.split("[")[0] for bit in PINS)
    require(m["ports"].keys() == widths.keys() and int(m["attributes"]["top"], 2) == 1,
            "top interface")
    for port, n in widths.items():
        desc = m["ports"][port]
        require(desc["direction"] == ("input" if port in INPUTS else "output")
                and len(desc["bits"]) == n and not desc.get("upto") and not desc.get("offset")
                and all(type(i) is int for i in desc["bits"]), "pad bus " + port)
    counted = Counter(cell["type"] for cell in m["cells"].values())
    require(counted["DP16KD"] == memory["dp16kd"] > 0 and
            [memory["clock_bit"]] == m["ports"]["clk_i"]["bits"], "RAM clock or count")
    require(counted["LUT4"] and counted["TRELLIS_FF"] and not counted["MULT18X18D"]
            and not counted["ALU54B"] and not any(t.startswith("$") for t in counted),
            "technology mapping")
    for obj in (m, *m["cells"].values(), *m["netnames"].values()):
        obj["attributes"].pop("src", None)
    return dict(raw={k: counted[k] for k in sorted(set(RAW) | counted.keys())}, memory=memory,
                logic_sha256=sha256(encode(m)).hexdigest())


def run(folder, suite, argv):
    preflight.command(folder, "synth", argv["synth"], 600)
    net = folder / "mapped.json"
    ram = model.generate(suite, net, folder / "cells.v")
    require(ram["cells_sha256"] == LIBRARY, "simulation primitives")
    primitives(json.loads(net.read_bytes(), object_pairs_hook=model.unique))
    preflight.command(folder, "dump", argv["dump"], 240)
    require(digest(net) == ram["mapped_sha256"], "replay input")
    preflight.command(folder, "build", argv["build"], 300)
    preflight.command(folder, "replay", argv["replay"], 7200)
    require(digest(net) == ram["mapped_sha256"], "mapped netlist changed")


def inspect(folder, suite, reference):
    inputs = reference["inputs"]
    for name, argv in commands(suite, inputs).items():
        record(folder, name, argv)
    synth = (folder / "synth.log").read_text()
    require("Build succeeded: 0 errors, 0 warnings" in synth and
            "Found and reported 0 problems." in synth and "ERROR:" not in synth, "synthesis log")
    raw = (folder / "mapped.json").read_bytes()
    logic = primitives(json.loads(raw, object_pairs_hook=model.unique))
    require(digest(folder / "cells.v") == LIBRARY and
            (folder / "cells.v").read_bytes() == model.library(model.sources(suite)), "cell library")
    for name in ("mapped.v", "sim.vvp"):
        path = folder / name
        require(path.is_file() and not path.is_symlink() and path.stat().st_size > 0,
                "missing simulation input " + name)
    host = readback.verify(folder, inputs["variant"], False)["host"]
    require(host == reference["observations"]["host"], "mapped vs RTL host")
    messages = (folder / "replay.log").read_text().splitlines()
    require(messages.count(f"PASS host script ({host['edges']} edges)") == 1 and
            not any(s.startswith(("FATAL:", "ERROR:", "WARNING:")) for s in messages), "mapped replay")
    return dict(**logic, host=host, cells_sha256=LIBRARY,
                json_sha256=sha256(raw).hexdigest(), verilog_sha256=digest(folder / "mapped.v"))
