"""Additional EXP-076 checks. Both run inside the staged copy of the older kit."""

from hashlib import sha256
import json
from pathlib import Path

PARENT = "c8d4b8abb3f78ed93aebfe38da1d62b4501f9a4cad63ece8fbf5223fa9f71d71"
PROTOCOL = "747c87690a95b7a8ee090d8ffff9ebef0b959be7ae79b4cb0250a8115c190704"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def pinned(path, h):
    require(path.is_file() and not path.is_symlink(), path.name)
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == h, "unexpected " + path.name)
    return raw


def earlier():
    source = Path(__file__).resolve().with_name("earlier.json")
    return json.loads(pinned(source, PARENT))


def match_controls(observed):
    require(observed == earlier()["mutations"], "changed mutation results")


def match(variant, observed):
    old = earlier()["preflight"]["builds"][variant]["observations"]
    # Includes digests over the complete host.log and internal.log for this arm.
    require(json.dumps(observed, sort_keys=True) == json.dumps(old, sort_keys=True),
            "changed RTL observation " + variant)


def extraction(log):
    """Only the bus-state register should be exempt. Check the independent phase FSM."""
    def marker(name):
        return "Extracting FSM " + chr(96) + "\\" + name + "' from module " + chr(96) + "\\wn_shell'."

    phase, bus = marker("phase"), marker("state")
    order = ("Executing FSM_DETECT pass", "Found FSM state register wn_shell.phase.",
             "Executing FSM_EXTRACT pass", phase)
    require(all(log.count(key) == 1 for key in order)
            and sorted(order, key=log.index) == list(order), "phase extraction")
    require("Found FSM state register wn_shell.state." not in log and bus not in log, "bus extraction")
