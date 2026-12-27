"""Install only the EXP-070 application in a fresh SNAX build tree."""

import argparse
from pathlib import Path
import shutil


def apply(SX: Path) -> Path:
    apps = SX.resolve(strict=True) / "target/snitch_cluster/sw/apps"
    if not (apps / "common.mk").is_file():
        raise ValueError("missing SNAX application makefile")
    destination = apps / "wingnut-stream"
    destination.mkdir()
    for name in ("Makefile", "wingnut-stream.c", "pack.h", "control.h"):
        shutil.copyfile(Path(__file__).with_name(name), destination / name)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("SX", type=Path)
    print(apply(parser.parse_args().SX))
