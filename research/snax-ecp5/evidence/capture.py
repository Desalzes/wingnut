"""Read a stopped EXP-075 capture without launching EDA or modifying it."""

from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import campaign
import mapping
import preflight
from source import PROTOCOL, digest, encode, require, write

ERROR = "ERROR: Assert " + chr(96) + "cell->hasPort(ID::Y)' failed in " + \
        "/work/_builds/linux-x64/yosys/yosys/kernel/consteval.h:136."
STEP = "Extracting FSM " + chr(96) + "\\state' from module " + chr(96) + "\\wn_shell'."
PLACEHOLDER = b"$OSS_CAD_SUITE"


def diagnostic(console):
    text = console.decode()
    for marker in ("Build succeeded: 0 errors, 0 warnings", "Executing FSM_EXTRACT pass",
                   STEP, ERROR):
        require(text.count(marker) == 1, "synthesis marker " + marker)
    require(text.index(STEP) < text.index(ERROR) and text.count("ERROR:") == 1,
            "different failure")
    return dict(step=STEP, error=ERROR, line=text[:text.index(ERROR)].count("\n") + 1,
                log_sha256=sha256(console).hexdigest())


def capture(pre, suite, out, dest):
    locked = campaign.plan(pre, suite)
    campaign.finish(out, suite, locked, pre)
    inputs = campaign.read(out/"inputs.json")
    campaign.check_files(out, inputs)
    require(campaign.read(out/"map.started") == digest(out/"inputs.json"), "input freeze")
    first = out/"01/A"
    argv = locked["designs"]["A"]["commands"]["synth"]
    code = mapping.record(first, "synth", argv, (1,))
    raw = (first/"synth.log").read_bytes()
    prefix = bytes(suite)
    require(raw.count(prefix) == 4, "suite paths")
    console = raw.replace(prefix, PLACEHOLDER)
    diag = diagnostic(console)
    files = preflight.file_set(out)
    names = {"freeze.json", "inputs.json", "map.started", "01/A/synth.argv",
             "01/A/synth.exit", "01/A/synth.log"}
    for lab, v in campaign.CASES:
        ref = locked["designs"][v]["reference"]
        names.update(f"{lab}/{v}/{k}" for k in (*ref["inputs"]["sha256"], "tb.sv", "program.txt"))
    hist = "01/A/.local/state/yosys/history"
    if hist in files:
        require((out/hist).read_bytes() == b"", "unexpected history")
        names.add(hist)
    require(files.keys() == names and inputs.keys() ==
            {k for k in names if k.endswith((".v", ".sv", ".lpf", ".txt"))} | {"freeze.json"},
            "unexpected work after first failure")
    data = dict(protocol=PROTOCOL, preflight_sha256=locked["preflight"],
                preflight=campaign.read(pre/"preflight.json"),
                mutations=campaign.read(pre/"01/mutations.json"), files=files,
                command=["$OSS_CAD_SUITE/bin/yosys", *argv[1:]], status=code, diagnostic=diag)
    dest.mkdir()
    write(dest/"synthesis.txt", console)
    write(dest/"record.json", encode(data))


if __name__ == "__main__":
    require(len(sys.argv) == 5, "capture.py PREFLIGHT SUITE CAMPAIGN NEW_DIRECTORY")
    capture(*(Path(s).resolve() for s in sys.argv[1:]))
