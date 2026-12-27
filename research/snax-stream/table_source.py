"""Recover the frozen EXP-070 serial table from local, pinned EXP-068 Git blobs."""

import argparse
from hashlib import file_digest, sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REV = "0a0114abf6369d51014ef623c96a63671a4949aa"
GENERATOR = "f4e4af2e4c4eacf27311e6643d58ff318c79b5215188f5ec107ff2bada4dbb6d"
REQUIREMENTS = "5d7c326c08695a1c433b23f7758911c4e5b96df66356807199157304d882132f"
YOSYS = {
    "bin/yosys": "7c3e3396b38c129dd7485be5a0a0f0da8e495a94c8fd486059e3bea043a588d6",
    "libexec/yosys": "495eae6e14478e1bba84b34104758284e16c3aa8c282bf03aa09fbc1d41d9a1b",
}
TABLE = {
    "ternary_tile.il": "422849dc7dcf0723e254596575c47bc5213c41d0ab1ae98e484b0f541bc75ac5",
    "ternary_tile.v": "e2d9751d30cb6e91110fb50ce22506beaf077ee781e232cee480ddc77e3a6e76",
}


def verify(path, digest):
    with path.open("rb") as f:
        actual = file_digest(f, "sha256").hexdigest()
    if actual != digest:
        raise ValueError(f"{path}: expected {digest}, got {actual}")


def blob(repo, name, digest):
    path = f"{REV}:research/ternary-tile/{name}"
    data = subprocess.check_output(
        ["git", "--no-replace-objects", "--no-lazy-fetch", "-C", repo, "cat-file", "blob", path]
    )
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected contents of {path}")
    return data


def validate(folder):
    for name, digest in TABLE.items():
        verify(folder / name, digest)
    if json.loads((folder / "source.json").read_bytes()) != TABLE:
        raise ValueError("Unexpected generator manifest")
    return folder / "ternary_tile.v"


def export(repo, suite, out):
    protocol = json.loads((HERE / "protocol.json").read_bytes())
    if (protocol["reference_revision"] != REV
            or protocol["reference_rtl_sha256"] != TABLE["ternary_tile.v"]):
        raise ValueError("EXP-070 reference changed")
    generator = blob(repo, "tile.py", GENERATOR)
    requirements = blob(repo, "requirements.txt", REQUIREMENTS)
    if sys.implementation.name != "cpython" or sys.version_info[:3] != (3, 11, 16):
        raise ValueError("Use the EXP-068 replay interpreter, CPython 3.11.16")
    for line in requirements.decode().splitlines():
        name, pin = line.split("==")
        if version(name) != pin:
            raise ValueError(f"Expected {line}")
    suite = suite.resolve(strict=True)
    if (suite / "VERSION").read_text().strip() != "20261216":
        raise ValueError("Expected OSS CAD Suite 20261216 Linux x64")
    for name, digest in YOSYS.items():
        verify(suite / name, digest)
    path = os.pathsep.join((str(suite / "bin"), "/usr/bin", "/bin"))
    if shutil.which("yosys", path=path) != str(suite / "bin/yosys"):
        raise ValueError("Pinned Yosys wrapper is not executable")

    out.mkdir()
    out = out.resolve()
    (out / "tile.py").write_bytes(generator)
    (out / "requirements.txt").write_bytes(requirements)
    # The original exporter emits all three source variants in one command.
    # Do not patch the generator or normalize any bytes in the serial table.
    subprocess.run([sys.executable, "-IB", "tile.py", "--out", "rtl"], cwd=out,
                   env={"HOME": out, "TMPDIR": out, "LANG": "C.UTF-8",
                        "PATH": path},
                   check=True)
    return validate(out / "rtl" / "table")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=HERE.parents[1])
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    print(export(**vars(parser.parse_args())))
