"""Install and inspect the EXP-071 completed-ID waits in a fresh external lab."""

import argparse
from hashlib import sha256
from pathlib import Path


APP = Path("snax_cluster/target/snitch_cluster/sw/apps/wingnut-stream")
SOURCE_SHA256 = "3204943a98d263887f3a9b6d20d6d79f93e9d576e7813ebebe2c7a4b71df4118"


def install(work: Path) -> Path:
    app = work.resolve(strict=True) / APP
    source = app / "wingnut-stream.c"
    if app.resolve(strict=True) != app or source.is_symlink() or not source.is_file():
        raise ValueError("expected a regular external wingnut-stream.c")
    if source.stat().st_nlink != 1 or {p.name for p in app.iterdir()} != {
        "Makefile", "wingnut-stream.c", "control.h", "pack.h"
    }:
        raise ValueError("expected the freshly installed EXP-070 application")
    data = source.read_bytes()
    old = b"snrt_dma_wait_all();"
    if sha256(data).hexdigest() != SOURCE_SHA256 or data.count(old) != 2:
        raise ValueError("unexpected EXP-070 source or already installed")
    # DMSTATI t0, 0 reads channel zero's completed ID. Only the read repeats.
    for expected in (3, 4):
        wait = (
            f'asm volatile("li t1, {expected}\\n\\t"\n'
            '                     "1: .word 0x080002ab\\n\\t"\n'
            '                     "bne t0, t1, 1b" ::: "t0", "t1", "memory");'
        )
        data = data.replace(old, wait.encode("ascii"), 1)
    source.write_bytes(data)
    return source


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install"])
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    print(install(args.path))
