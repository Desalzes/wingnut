"""Offline byte controls on a disposable subset of an EXP-074 packer installation."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import install


def rejected(fn, *args):
    try:
        fn(*args)
    except ValueError as exc:
        print("rejected", exc)
    else:
        raise RuntimeError("negative control accepted")


def check(packed, out):
    out.mkdir()
    original = (packed / install.TOP).read_bytes()
    rejected(install.convert, original, "S")
    rejected(install.convert, original + b" ", "D")
    files = {name: (packed / name).read_bytes() for name in install.RETAIN}
    pair = {}
    for arm, other in (("D", "C"), ("C", "D")):
        lab = out / arm
        for name, data in {**files, install.TOP: original}.items():
            path = lab / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        binary = lab / install.TARGET / "bin/snitch_cluster.vlt"
        binary.parent.mkdir()
        binary.touch()
        rejected(install.install, lab, arm)
        binary.rename(binary.with_suffix(".inert"))
        record = install.install(lab, arm)
        top = lab / install.TOP
        pair[arm] = top.read_bytes()
        install.require(record == install.verify(lab, arm) and record["arm"] == arm, "receipt")
        install.require(all((lab / n).read_bytes() == data for n, data in files.items()), "parent")
        install.require(pair[arm] == install.convert(original, arm), "installation")
        for marker in (b"module wn_attachment ", b"i_stream ("):
            install.require(marker not in pair[arm], "residual stream")
        rejected(install.verify, lab, other)
        rejected(install.install, lab, arm)
        for name in (install.MANAGER, install.TB, "packer.json", install.TOP):
            raw = (lab / name).read_bytes()
            (lab / name).write_bytes(raw + b" ")
            rejected(install.verify, lab, arm)
            (lab / name).write_bytes(raw)
        install.verify(lab, arm)
        print(arm, record)
    install.require(pair["D"].count(b".CHAIN(1'b0)") == 1 and
                    pair["D"].replace(b".CHAIN(1'b0)", b".CHAIN(1'b1)") == pair["C"],
                    "extra arm difference")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packed", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    check(args.packed.resolve(), args.output.resolve())
