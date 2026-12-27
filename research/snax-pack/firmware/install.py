"""Install EXP-073 in WORK immediately after snax-stream/sw/overlay.py."""

import argparse
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = Path("snax_cluster/target/snitch_cluster/sw/apps/wingnut-stream")
ORIGINAL = {
    "Makefile": "312a3e826c41d7458d91452c5c5035ce10c08f0fb014267a05ba3a5265510e21",
    "control.h": "4103dde2fe83515f2728e2efb72138c51cd04cd57c6d0eabd7e804018fded95f",
    "pack.h": "c94c1f25f1834a2d17a7bee4abe0efa95be610e63feb61340ec0d5802fbf74e7",
    "wingnut-stream.c": "3204943a98d263887f3a9b6d20d6d79f93e9d576e7813ebebe2c7a4b71df4118",
}


def source():
    """Keep the original four-file application inventory and one translation unit."""
    body = (HERE / "wingnut-stream.c").read_bytes()
    marker = b'#include "stripe.h"'
    if body.count(marker) != 1:
        raise ValueError("missing or duplicate stripe header")
    stripe = (HERE / "stripe.h").read_bytes().replace(b"#pragma once\n", b"")
    return body.replace(marker, stripe)


def install(work: Path) -> Path:
    app = work.resolve(strict=True) / APP
    if app.resolve(strict=True) != app or {p.name for p in app.iterdir()} != ORIGINAL.keys():
        raise ValueError("expected a fresh EXP-070 overlay")
    for name, expected in ORIGINAL.items():
        p = app / name
        if (p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1 or
                sha256(p.read_bytes()).hexdigest() != expected):
            raise ValueError("unexpected EXP-070 file " + name)
    path = app / "wingnut-stream.c"
    path.write_bytes(source())
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    print(install(parser.parse_args().work))
