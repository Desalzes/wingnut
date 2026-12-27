"""Materialize the registered EXP-076 overlay outside a clean Wingnut checkout."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from binding import PARENT, PROTOCOL, pinned, require

OLD = HERE.parent/"snax-ecp5"
BASE = "snax-ecp5/"
ORIGINAL = b"    bus_state_t state;\n"


def once(raw, old, new):
    require(raw.count(old) == 1, "missing or ambiguous anchor")
    return raw.replace(old, new)


def annotated(raw, change):
    require(change["file"] == "shell.sv" and sha256(raw).hexdigest() == change["before"], "old shell")
    data = once(raw, ORIGINAL, change["declaration"].encode() + b"\n")
    require(sha256(data).hexdigest() == change["after"], "annotated shell")
    return data


def expected():
    protocol = pinned(HERE/"protocol.json", PROTOCOL)
    spec = json.loads(protocol)
    earlier = pinned(OLD/"evidence/record.json", PARENT)
    obs = json.loads(earlier)
    pinned(OLD/"evidence/synthesis.txt", obs["diagnostic"]["log_sha256"])
    require(spec["parent_record_sha256"] == PARENT and
            spec["parent_protocol_sha256"] == obs["protocol"], "parent")
    files = {key: pinned(HERE.parent/key, digest)
             for key, digest in obs["preflight"]["kit"].items()}
    parent = json.loads(files[BASE+"protocol.json"])
    changes = {k for k in parent if parent[k] != spec[k]}
    require(changes == {"title", "hypothesis_id", "experiment_id", "parent_commit"}, "question drift")
    files[BASE+"shell.sv"] = annotated(files[BASE+"shell.sv"], spec["synthesis_change"])

    # Source recovery still verifies the original generator receipts. Assign only
    # the new study commands and measurements to the new registration.
    source = once(files[BASE+"source.py"], obs["protocol"].encode(), PROTOCOL.encode())
    source = once(source, b'HERE / "protocol.json"', b'HERE / "controller.json"')
    needle = b'SPEC = json.loads(pin(HERE / "controller.json", PROTOCOL))\n'
    files[BASE+"source.py"] = once(source, needle, needle +
                                    b'pin(HERE / "shell.sv", SPEC["synthesis_change"]["after"])\n')
    files[BASE+"earlier.json"] = earlier
    files[BASE+"controller.json"] = protocol
    files[BASE+"binding.py"] = (HERE/"binding.py").read_bytes()

    # Add guards without changing any tool argv, flags, tests, timing or scoring.
    pre = files[BASE+"preflight.py"]
    pre = once(pre, b"    return obs\n",
               b"    import binding\n    binding.match(variant, obs)\n    return obs\n")
    needle = b'                mutations = faults.controls(folder)\n'
    files[BASE+"preflight.py"] = once(pre, needle, needle +
        b'                import binding\n                binding.match_controls(mutations)\n')
    script = files[BASE+"mapping.py"]
    needle = b'    preflight.command(folder, "synth", argv["synth"], 600)\n'
    script = once(script, needle, needle + b'    import binding\n    binding.extraction((folder/"synth.log").read_text())\n')
    needle = b'    synth = (folder / "synth.log").read_text()\n'
    files[BASE+"mapping.py"] = once(script, needle, needle + b'    import binding\n    binding.extraction(synth)\n')
    return files


def stage(out, create):
    require(not out.is_relative_to(HERE.parents[1]), "use external scratch")
    files = expected()
    if create:
        out.mkdir()
        for key, blob in files.items():
            p = out/key
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("xb") as f:
                f.write(blob)
    actual = {}
    for p in out.rglob("*"):
        require(not p.is_symlink() and (p.is_file() or p.is_dir()), "invalid entry")
        if p.is_file():
            actual[str(p.relative_to(out))] = p.read_bytes()
    require(actual == files, "overlay inventory")
    return {k: sha256(v).hexdigest() for k, v in files.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["create", "verify"])
    parser.add_argument("destination", type=Path)
    a = parser.parse_args()
    print(json.dumps(stage(a.destination.resolve(), a.action == "create"), sort_keys=True, indent=2))
