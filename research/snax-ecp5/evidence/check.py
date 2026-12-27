"""Verify the published stopped record. No CAD tools or private files required."""

from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture
from campaign import CASES, read
from source import HERE, PROTOCOL, digest, encode, require
import jobs
import mapping
import preflight

FOLDER = Path(__file__).resolve().parent
RECORD = "c8d4b8abb3f78ed93aebfe38da1d62b4501f9a4cad63ece8fbf5223fa9f71d71"
CONSOLE = "030ce194fc382d33af4f3db2c88fd097e11423c6bc8192d74b69a0e13770d986"


def check(record, text):
    p = record["preflight"]
    require(record["protocol"] == PROTOCOL and p["kit"] == preflight.kit()
            and p["guard"] == preflight.GUARD and p["warnings"] == preflight.WARNINGS
            and p["suite"] == digest(HERE/"suite.json") == preflight.SUITE
            and p["recovery"] == preflight.RECOVERY, "apparatus")
    require(sha256(encode(p)).hexdigest() == record["preflight_sha256"], "preflight digest")
    inputs = p["builds"]["A"]["inputs"]
    expected = mapping.commands(Path("$OSS_CAD_SUITE"), inputs)["synth"]
    require(record["command"] == expected and (b"Running command " + bytes([96]) +
            expected[-1].encode() + b"'") in text, "first command")
    require(record["diagnostic"] == capture.diagnostic(text)
            and record["diagnostic"]["log_sha256"] == CONSOLE, "diagnostic")
    m = record["files"]
    require(record["status"] == 1 and m["01/A/synth.exit"] == sha256(b"1\n").hexdigest(),
            "synthesis status")
    roots = {"inputs.json", "freeze.json", "map.started", "01/A/synth.log", "01/A/synth.argv",
             "01/A/synth.exit", "01/A/.local/state/yosys/history"}
    mutations = sha256(encode(record["mutations"])).hexdigest()
    require(len({r["name"] for r in record["mutations"]}) == 12, "mutations")
    hosts = {}
    for lab, v in CASES:
        where = f"{lab}/{v}/"
        ref = p["builds"][v]
        expected_files = dict(ref["inputs"]["sha256"],
                              **{"program.txt": sha256(jobs.program(v)).hexdigest(),
                                 "tb.sv": digest(HERE/"tb.sv")})
        for k, h in expected_files.items():
            require(m[where+k] == p["files"][where+k] == h, "staged source " + k)
            roots.add(where+k)
        observation = ref["observations"]
        for name in ("internal", "host"):
            require(observation[name]["log"] == p["files"][where+name+".log"], "RTL transcript")
        require(p["files"][lab+"/mutations.json"] == mutations, "mutation digest")
        h = observation["host"]
        hosts[v] = {k: h[k] for k in ("edges", "commands", "readback", "rejected")}
    require(m.keys() == roots, "work after stop")
    require(sha256(encode(record)).hexdigest() == RECORD, "record digest")
    return dict(outcome="INCONCLUSIVE", rtl_per_build=hosts, mapped=0, placements=0,
                attempted="01/A/synth", diagnostic=record["diagnostic"])


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(check(read(FOLDER/"record.json"), (FOLDER/"synthesis.txt").read_bytes())))
