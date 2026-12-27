"""Add a passive DMA observer to an unbuilt, fully integrated diagnostic copy."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import identity

HARNESS = identity.TC / "test/testharness.sv"
MONITOR = "1f5b5e4ac68c6e10e71bc602949fbfb731240be9a679fe28309781704cb8b043"
PRISTINE = "224df863e372f73f95f7eb2ea22a32a59e82ef5073b0251856eb53bfd501042b"


def expected(original, monitor):
    if hashlib.sha256(original).hexdigest() != PRISTINE:
        raise ValueError("unexpected harness")
    if hashlib.sha256(monitor).hexdigest() != MONITOR:
        raise ValueError("unexpected observer")
    head, sep, end = original.rpartition(b"\nendmodule")
    if not sep or end.strip():
        raise ValueError("unexpected endmodule")
    return head + b"\n" + monitor + sep + end


def install(work):
    work = work.resolve(strict=True)
    sx = work / "snax_cluster"
    target = sx / HARNESS
    record = work / "observer.json"
    vlt = sx / identity.TC / "work-vlt"
    if (sx / identity.MODEL).exists() or any(vlt.glob("Vtestharness*")):
        raise FileExistsError("use a separate unbuilt copy")
    if identity.digest(work / "overlay.json") != identity.OVERLAY_SHA:
        raise ValueError("unknown overlay")
    if target.resolve() != target.absolute() or target.stat().st_nlink != 1:
        raise ValueError("expected a private harness")
    new = expected(target.read_bytes(), (HERE / "dma.svh").read_bytes())
    result = dict(before=PRISTINE, monitor=MONITOR, after=hashlib.sha256(new).hexdigest())
    with record.open("x") as f:
        target.write_bytes(new)
        if identity.digest(target) != result["after"]:
            raise ValueError("observer installation failed")
        json.dump(result, f, indent=2, sort_keys=True)
        f.write("\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    print(json.dumps(install(**vars(parser.parse_args())), sort_keys=True))
