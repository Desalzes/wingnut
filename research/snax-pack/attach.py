"""Install EXP-073 only after the unbuilt tile and DMA monitors are pinned."""

import argparse
from hashlib import sha256
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
OLD = HERE.parent/"snax-stream/rtl"
TC = "snax_cluster/target/snitch_cluster/"
TOP = TC+"generated/snax_alu/snax_alu_wrapper.sv"
TB = TC+"test/testharness.sv"
INPUTS = {
    "overlay.json": "aced674675d8ec7fa2db183a0717d081ae4a8a76767dc06a7db6a862f981d7dc",
    "observer.json": "2cfec1d046e4dd12467a874086e3e6ae961dbc44f220a919e3216c2c2a78845a",
    TOP: "04b81505283fcca458981d477be22d92ae945ad78e354a9afd1229efcb034849",
    TB: "6a3e0a503e3b35b63176e8e3eedd944266f03bab7da230ee89537eeeed887441",
}
SOURCES = {
    "packer/wn_packer.sv": "29a713f7eb82e57820592e9218f2686b615f4c89b6832306299756de73721a6b",
    "packer/wrapper_body.svh": "dcd670b683ecb90fd46c7973d83ab32e4f1ce11499b3b366918447f4466c4684",
    "owners/ports.svh": "9ea7bc9ec86c7ca6f0558a19582e22e7cd91873809f79579f9a45a07d41077ff",
}


def require(ok, what):
    if not ok:
        raise ValueError(what)


def digest(data):
    return sha256(data).hexdigest()


def private(path):
    require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1,
            "expected a private file " + str(path))
    return path.read_bytes()


def components():
    files = {k: (HERE/k).read_bytes() for k in SOURCES}
    require({k:digest(v) for k,v in files.items()} == SOURCES, "different packer or observer")
    return files


def convert(top, bench):
    require(digest(top) == INPUTS[TOP] and digest(bench) == INPUTS[TB], "changed integration")
    files = components()
    old = (OLD/"wrapper_body.svh").read_bytes()
    require(top.count(old) == 1, "unrecognized wrapper")
    top = top.replace(old, files["packer/wrapper_body.svh"])
    top += b"\n" + files["packer/wn_packer.sv"]
    head, sep, tail = bench.rpartition(b"\nendmodule")
    require(sep and not tail.strip(), "unexpected test harness")
    return {TOP:top, TB:head+b"\n"+files["owners/ports.svh"]+sep+tail}


def original(top, bench):
    """Recover and authenticate every unchanged byte, including the frozen tile."""
    files = components()
    block = b"\n" + files["packer/wn_packer.sv"]
    mux = files["packer/wrapper_body.svh"]
    probe = b"\n" + files["owners/ports.svh"]
    require(top.endswith(block) and top.count(mux) == bench.count(probe) == 1, "attachment")
    before = top[:-len(block)].replace(mux, (OLD/"wrapper_body.svh").read_bytes())
    harness = bench.replace(probe, b"")
    require(convert(before, harness) == {TOP:top, TB:bench}, "different overlay")
    return before, harness


def record(files):
    return dict(inputs=INPUTS, sources=SOURCES, installed={k:digest(v) for k,v in files.items()})


def install(work):
    work = work.resolve(strict=True)
    vlt = work/TC/"work-vlt"
    require(not (work/TC/"bin/snitch_cluster.vlt").exists() and not any(vlt.glob("Vtestharness*")),
            "use an unbuilt copy")
    raw = {k:private(work/k) for k in INPUTS}
    require({k:digest(v) for k,v in raw.items()} == INPUTS, "unexpected input")
    files = convert(raw[TOP], raw[TB])
    with (work/"packer.json").open("x") as receipt:
        for name, content in files.items():
            (work/name).write_bytes(content)
        original(private(work/TOP), private(work/TB))
        json.dump(record(files), receipt, indent=2, sort_keys=True)
        receipt.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    install(parser.parse_args().work)
