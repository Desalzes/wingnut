"""Build or compare the portable EXP-070 witness after read-only verification."""

import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import measure
from diagnostics import failure, probe
from external.trace import BASE, bus, require


def beats(path):
    first, rows = {}, ["address\tfirst_row\trequest_edge\tcommit_edge\tbytes_in_address_order"]
    def collect(e):
        if e.write:
            i = len(rows) - 1
            require(e.addr == BASE+0x6000+i*64 and e.mask == 2**64-1, "output sequence")
            first.setdefault(e.addr, e.edge)
            if e.commit:
                data = e.wdata.to_bytes(64, "little").hex()
                rows.append(f"{e.addr:#x}\t{i*8}\t{first[e.addr]}\t{e.edge}\t{data}")
    bus(path, 512, 16, collect)
    require(len(first) == 32 and len(rows) == 33, "output count")
    return ("\n".join(rows)+"\n").encode()


def tail(log):
    lines = log.read_bytes().splitlines(keepends=True)
    event = [row for row in lines if row.startswith(b"W 120667 ")]
    require(len(event) == 1, "expected last W")
    return b"".join(lines[lines.index(event[0]):])


def portable(stopped, diagnostic):
    require(stopped["outcome"] == "INCONCLUSIVE" and
            stopped["observations"][failure.LABEL] == diagnostic["observations"], "wrong probe")
    require(stopped["load_sha256"] == diagnostic["issue"]["load_sha256"], "different programs")
    # Preserve the local manifests and full file hashes separately. The ELF load
    # image, including every instruction word, remains part of this comparison.
    result = {k: v for k, v in stopped.items() if k not in ("model_sha256", "frozen_sha256")}
    detail = {k: v for k, v in diagnostic.items() if k != "observer_model_sha256"}
    detail["issue"] = {k: v for k, v in detail["issue"].items() if k != "elf_sha256"}
    return dict(stopped=result, diagnostic=detail)


def export(work, checks, batch, observer, trace, ack, out=None):
    stopped = failure.check(work, checks, batch)
    diagnostic = probe.check(work, batch, observer, trace, ack)
    data = {"observations.json": measure.encode(portable(stopped, diagnostic)),
            "output.tsv": beats(batch / failure.LABEL / "logs/wn_wide.trace"),
            "dma-tail.txt": tail(ack / "capture/logs/wn_dma.trace")}
    if out is not None:
        out.mkdir()
        for filename, contents in data.items():
            with (out / filename).open("xb") as stream:
                stream.write(contents)
    else:
        for filename, contents in data.items():
            require((HERE.parent / "evidence" / filename).read_bytes() == contents,
                    "published evidence differs " + filename)
    print("Confirmed early tag, EXP-070 remains INCONCLUSIVE")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("work", "checks", "batch", "observer", "trace", "ack"):
        parser.add_argument(key, type=lambda p: Path(p).resolve())
    parser.add_argument("--out", type=Path, help="write a fresh directory instead of comparing")
    export(**vars(parser.parse_args()))
