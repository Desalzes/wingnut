"""Inspect one completed EXP-075 nextpnr run, using unrounded Fmax for the decision.

Run python3 -IB route/inspect_route.py SEED_DIRECTORY SEED EXIT_CODE. A complete
timing miss emits JSON with pass=false and succeeds. Invalid captures exit nonzero
without a summary. The caller retains the original files and binds provenance.
"""

from collections import Counter
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent.parent
CLOCK = "$glbnet$clk_i$TRELLIS_IO_IN"
INPUTS = {"clk_i", "rst_ni", "req_data_i", "req_valid_i", "rsp_ready_i",
          "allow_read_i", "allow_write_i"}
PINS = "a5a6aa5e4d3244d50aab00fae8ae54bdb39b5f89ff263e6120643c3c748b1630"
# nextpnr serializes a transformed state, not the CLI seed. Same five words
# for all three EXP-068 circuits with the registered OSS CAD Suite release.
SEEDS = (0x081FD0210EB25E00, 0x1036A0421EC4BC03, 0x182970631076E203,
         0x006A006438415E86, 0x0875D04536F30086)
CAPACITY = dict(ALU54B=14, CLKDIVF=4, DCCA=56, DCSC=2, DDRDLL=4, DLLDELD=8,
                DP16KD=56, DQSBUFM=8, DTR=1, ECLKBRIDGECS=2, ECLKSYNCB=10,
                EHXPLLL=2, EXTREFB=1, GND=1, GSR=1, IOLOGIC=128, JTAGG=1,
                MULT18X18D=28, OSCG=1, PCSCLKDIV=2, SEDGA=1, SIOLOGIC=69,
                TRELLIS_COMB=24288, TRELLIS_ECLKBUF=8, TRELLIS_FF=24288,
                TRELLIS_IO=197, TRELLIS_RAMW=3036, USRMCLK=1, VCC=1)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def unique(items):
    result = dict(items)
    require(len(result) == len(items), "duplicate JSON key")
    return result


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def read(path):
    def finite(s):
        value = float(s)
        require(math.isfinite(value), "nonfinite JSON")
        return value
    return json.loads(path.read_bytes(), object_pairs_hook=unique, parse_float=finite,
                      parse_constant=finite)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode()).hexdigest()


def pins():
    raw = (HERE / "pins.csv").read_bytes()
    require(sha256(raw).hexdigest() == PINS, "changed registered pin table")
    return {p["port"]: (p["site"], f"X{p['col']}/Y{p['row']}/PIO{p['pio']}")
            for p in csv.DictReader(raw.decode().splitlines())}


def pads(m, log):
    spec = pins()
    cells = m["cells"]
    ios = {k for k, c in cells.items() if c["type"] == "TRELLIS_IO"}
    bits = {}
    for key, port in m["ports"].items():
        width = 64 if key in ("req_data_i", "rsp_data_o") else 1
        direction = "input" if key in INPUTS else "output"
        require(len(port["bits"]) == width and port["direction"] == direction, f"port {key}")
        for i, bit in enumerate(port["bits"]):
            bits[f"{key}[{i}]" if width > 1 else key] = bit
    require(bits.keys() == spec.keys() and len(set(bits.values())) == 137 and
            ios == {p + "$tr_io" for p in spec}, "IO inventory")
    locked = []
    for p, (site, bel) in spec.items():
        key = p + "$tr_io"
        io = cells[key]
        a = io["attributes"]
        require(a["LOC"] == site and a["NEXTPNR_BEL"] == bel and a["IO_TYPE"] == "LVCMOS33"
                and a["BEL_STRENGTH"] == f"{6:032b}"
                and io["connections"]["B"] == [bits[p]] == m["netnames"][p]["bits"]
                and io["parameters"]["DIR"] == m["ports"][p.split("[")[0]]["direction"].upper(),
                f"pad {p}")
        locked.append(f"Info: pin '{key}' constrained to Bel '{bel}'.")
    require(sorted(x for x in log if x.startswith("Info: pin ")) == sorted(locked), "LPF log")
    clk = cells["clk_i$tr_io"]["connections"]["O"]
    global_clk = m["netnames"][CLOCK]["bits"]
    require(spec["clk_i"][0] == "B11" and clk == m["netnames"]["clk_i$TRELLIS_IO_IN"]["bits"]
            and all(m["netnames"][k]["attributes"]["ROUTING"].strip()
                    for k in ("clk_i$TRELLIS_IO_IN", CLOCK))
            and sum(c["type"] == "DCCA" and c["connections"]["CLKI"] == clk and
                    c["connections"]["CLKO"] == global_clk for c in cells.values()) == 1
            and all(c["connections"]["CLK"] == global_clk for c in cells.values()
                    if c["type"] == "TRELLIS_FF"), "clock connection")
    for c in cells.values():
        if c["type"] == "DP16KD":
            require(global_clk in (c["connections"]["CLKA"], c["connections"]["CLKB"]),
                    "unclocked memory")
    return digest(spec)


def layout(m, seed, usage):
    s = m["settings"]
    require(type(seed) is int and 1 <= seed <= 5 and s["seed"] == f"{SEEDS[seed-1]:064b}",
            "placement seed")
    target = {"arch.type": "lfe5u_25f", "arch.package": "CABGA381", "arch.speed": "6",
              "arch.name": "ecp5", "input/lpf": "../pins.lpf", "target_freq": "50000000.000000",
              "auto_freq": "0" * 32, "placer": "heap", "router": "router1"}
    require(all(s[k] == v for k, v in target.items()) and
            all(s[k] == f"{1:032b}" for k in ("synth", "pack", "place", "route", "timing_driven")),
            "target, LPF or route settings")
    cells = m["cells"]
    counts = Counter(c["type"] for c in cells.values())
    require(set(counts) <= CAPACITY.keys() == usage.keys() and counts["DP16KD"] and
            counts["TRELLIS_COMB"] and counts["TRELLIS_FF"] and
            not (counts["ALU54B"] or counts["MULT18X18D"]), "primitive inventory")
    for kind, capacity in CAPACITY.items():
        used = counts[kind]
        require(used <= capacity and type(usage[kind]["used"]) is int and
                type(usage[kind]["available"]) is int and
                usage[kind] == dict(used=used, available=capacity), f"utilization {kind}")
    require(len({c["attributes"]["NEXTPNR_BEL"] for c in cells.values()}) == len(cells),
            "duplicate placement")
    nets = m["netnames"]
    ids = {n["bits"][0] for n in nets.values()}
    require(len(ids) == len(nets) and all(type(b) is int for b in ids), "net identities")
    for n in nets.values():
        route = n["attributes"]["ROUTING"].split(";")
        require(len(n["bits"]) == 1 and (route == [" "] or len(route) % 3 == 0
                and all(x.startswith("X") for x in route[::3]) and
                all(x.isdecimal() for x in route[2::3])), "routing data")
    require(all(b in ids for c in cells.values() for port in c["connections"].values()
                for b in port), "dangling connection")
    modes = Counter(c["parameters"].get("MODE", "LOGIC") for c in cells.values()
                    if c["type"] == "TRELLIS_COMB")
    # Include placement, connectivity, primitive parameters and every routed wire.
    # Exclude source-location metadata. Raw inputs remain unchanged on disk.
    for obj in (m, *cells.values(), *nets.values()):
        obj["attributes"].pop("src", None)
    return {k: counts[k] for k in CAPACITY}, dict(modes), digest(m)


def timing(report, m):
    require(set(report["fmax"]) == {CLOCK}, "expected one internal clock")
    value = report["fmax"][CLOCK]
    mhz = value["achieved"]
    require(number(mhz) and mhz > 0 and value["constraint"] == 50, "invalid Fmax or target")
    edge = "posedge " + CLOCK
    paths = {}
    for entry in report["critical_paths"]:
        pair = entry["from"], entry["to"]
        require(set(pair) <= {edge, "<async>"} and pair not in paths, "clock domains")
        chain = entry["path"]
        require(chain and chain[0]["type"] == ("clk-to-q" if pair[0] == edge else "source")
                and chain[-1]["type"] == ("setup" if pair[1] == edge else "routing"),
                "path endpoints")
        last = None
        for step in chain:
            kind = step["type"]
            require(number(step["delay"]) and (not last or last == step["from"]),
                    "broken critical path")
            last = step["to"]
            for ep in (step["from"], step["to"]):
                c = m["cells"][ep["cell"]]
                x, y = ep["loc"]
                require(c["attributes"]["NEXTPNR_BEL"].startswith(f"X{x}/Y{y}/")
                        and ep["port"] in c["connections"], "path endpoint")
                if kind == "routing":
                    require(m["netnames"][step["net"]]["bits"] == c["connections"][ep["port"]],
                            "path net")
            if kind == "routing":
                del step["sources"]
            else:
                require(kind in ("clk-to-q", "logic", "source", "setup")
                        and step["from"]["cell"] == last["cell"], "logic arc")
        paths[pair] = chain
    path = paths[edge, edge]
    delay = math.fsum(t["delay"] for t in path)
    routing = math.fsum(t["delay"] for t in path if t["type"] == "routing")
    # nextpnr serializes delays and frequency from separate single-precision values.
    require(math.isclose(delay, 1000 / mhz, rel_tol=1e-6), "critical delay vs frequency")
    critical = {"from": path[0]["from"], "to": path[-1]["to"], "segments": len(path),
                "logic_ns": delay - routing, "routing_ns": routing, "delay_ns": delay,
                "sha256": digest(path)}
    return mhz, critical, digest(report["critical_paths"])


def log_check(lines, mhz, status, counts):
    passed = mhz >= 50
    require(type(status) is int and status == int(not passed), "tool exit code")
    prefix, verdict = ("Info", "PASS") if passed else ("ERROR", "FAIL")
    result = f"{prefix}: Max frequency for clock '{CLOCK}': {mhz:.2f} MHz ({verdict} at 50.00 MHz)"
    end = "Info: Program finished normally."
    markers = ["Info: Packing IOs..", "Info: Device utilisation:",
               "Info: Slack histogram:", "Info: Routing complete.",
               f"Info: Critical path report for clock '{CLOCK}' (posedge -> posedge):",
               result, "Info: Slack histogram:", end]
    require([s for s in lines if s in markers] == markers and lines[-1] == end and
            [s for s in lines if "Max frequency for" in s] == [result], "final timing log")
    errors = [s for s in lines if s.startswith("ERROR:")]
    warnings = [s for s in lines if s.startswith("Warning:")]
    require(errors == ([] if passed else [result]) and
            not any(re.search(r"\bpins?\b|lpf|constrain|clock|timing|unrout", s, re.I) for s in warnings),
            "unexpected tool diagnostic")
    summaries = [s for s in lines if s and not s.startswith(("Info:", "Warning:", "ERROR:"))]
    totals = f"{len(warnings)} warning{'' if len(warnings) == 1 else 's'}, {status} error{'' if status else 's'}"
    require(summaries == ([totals] if status or warnings else []), "tool summary")
    usage = re.findall(r"^Info:\s+(\w+):\s+(\d+)/\s*(\d+)\s+\d+%\s*$",
                       "\n".join(lines[lines.index(markers[1])+1:]), re.M)
    require(sorted(usage) == sorted((k, str(counts[k]), str(v)) for k, v in CAPACITY.items()),
            "utilization log")


def configuration(raw, cells):
    text = raw.decode()
    require(text.startswith(".device LFE5U-25F\n\n.comment Part: LFE5U-25F-6CABGA381\n\n.tile ")
            and "\narc: " in text and text.endswith("\n\n"), "text configuration")
    # The pinned writer emits a BASE_TYPE for each IO tile and its PIC.
    pads = Counter((c["attributes"]["NEXTPNR_BEL"].split("/")[-1], c["parameters"]["DIR"])
                   for c in cells.values() if c["type"] == "TRELLIS_IO")
    bases = re.findall(r"^enum: (PIO[A-D])\.BASE_TYPE (INPUT|OUTPUT)_LVCMOS33$", text, re.M)
    require(Counter(bases) == pads + pads, "config pads")
    ids = {int(c["attributes"]["WID"], 2) for c in cells.values() if c["type"] == "DP16KD"}
    headers = re.findall(r"^\.bram_init (\w+)\n((?:[0-9a-fA-F ]+\n)+)\n", text, re.M)
    words = re.findall(r"^word: EBR\d+\.WID ([01]{9})$", text, re.M)
    require(len(ids) == sum(c["type"] == "DP16KD" for c in cells.values()) and
            len(headers) == len(words) == len(ids) == len(re.findall(r"^\.tile_group ", text, re.M))
            and {int(w[::-1], 2) for w in words} == ids and
            {name for name, _ in headers} == {str(i) for i in ids}
            and all(len(data.split()) == 2048 for _, data in headers)
            and len(re.findall(r"^enum: EBR\d+\.MODE (?:DP16KD|PDPW16KD)$", text, re.M)) == len(ids),
            "config RAM")
    return sha256(raw).hexdigest()


def inspect_route(folder: Path, seed: int, exit_code: int) -> dict:
    report = read(folder / "report.json")
    routed = read(folder / "routed.json")
    require(set(routed["modules"]) == {"top"} and
            routed["creator"] == "Next Generation Place and Route (Version nextpnr-0.11.1-181-gd8576b42)",
            "unexpected netlist")
    m = routed["modules"]["top"]
    log_text = (folder / "nextpnr.log").read_text()
    require(log_text.endswith("\n"), "incomplete log")
    log = log_text.splitlines()
    pad_hash = pads(m, log)
    counts, modes, route_hash = layout(m, seed, report["utilization"])
    config = configuration((folder / "design.config").read_bytes(), m["cells"])
    mhz, path, paths_hash = timing(report, m)
    log_check(log, mhz, exit_code, counts)
    return {"seed": seed, "clock": CLOCK, "target_MHz": 50, "achieved_MHz": mhz,
            "pass": mhz >= 50, "counts": counts, "utilization": report["utilization"],
            "comb_modes": modes, "critical_path": path, "paths_sha256": paths_hash,
            "pads_sha256": pad_hash, "route_sha256": route_hash, "config_sha256": config}


if __name__ == "__main__":
    try:
        directory, seed, status = sys.argv[1:]
        summary = inspect_route(Path(directory), int(seed), int(status))
        print(json.dumps(summary, sort_keys=True, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError) as exc:
        sys.exit(f"invalid route: {exc}")
