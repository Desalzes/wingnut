"""Replace only the generated EXP-074 wrapper in an unbuilt, packed lab."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = "snax_cluster/target/snitch_cluster/"
GEN = TARGET + "generated/snax_alu/"
TOP = GEN + "snax_alu_wrapper.sv"
MANAGER = GEN + "snax_alu_Streamer.sv"  # contains snax_alu_ReqRspManager
TB = TARGET + "test/testharness.sv"
ORIGINAL = "4c6f8779df587ab67522d279a4ab534889a898abc4bce9bef75d9ea474b5eb0d"
RETAIN = {
    MANAGER: "c3595889c72474fb850ad1ede010ee5039fa0209e9884a551ff59ae9eb466b81",
    TB: "599e6ff54e2d4c14ff7bb3194ed9a148333a8c2535eeb2099cab01e2b2c578d8",
    "packer.json": "582887d8a244ca6881904c452056310c7bd6a72f68e0a55a3c99699f4ad8b0bf",
    "observer.json": "2cfec1d046e4dd12467a874086e3e6ae961dbc44f220a919e3216c2c2a78845a",
    "overlay.json": "aced674675d8ec7fa2db183a0717d081ae4a8a76767dc06a7db6a862f981d7dc",
}
BRIDGE = (HERE / "bridge.svh").read_bytes()
DIRECT = (HERE / "wn_direct.sv").read_bytes()
SOURCE = "585ef7d3d64cffd17d03b794c10f995d78e425e96c0e4cf30019cb4d20dbc150"
ARM = {"D": b"0", "C": b"1"}
INSTALLED = {
    "D": "b1152fee8efeda1d2faff365951191db71caa3f836cf072c183ad95fe316c5d8",
    "C": "957d0101f5e1e153a92f86cd64985ad339d6ceb85dad72ecba13d2d345d6b416",
}


def digest(data):
    return sha256(data).hexdigest()


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def convert(top: bytes, arm: str) -> bytes:
    require(arm in ARM, "expected D or C")
    require(digest(top) == ORIGINAL, "expected the packed EXP-074 top")
    begin = top.index(b"  snax_alu_streamer_wrapper #(")
    end = top.index(b"  integer csr_log,", begin)
    old = top.index(b"// SPDX-License-Identifier: Apache-2.0\n// EXP-070.", end)
    tile = top.index(b"endmodule\n", top.index(b"module wn_attachment ", old)) + len(b"endmodule\n")
    result = (top[:begin] + BRIDGE.replace(b"@CHAIN@", ARM[arm]) + b"\n" + top[end:old]
              + DIRECT + top[tile:])
    require(digest(result) == INSTALLED[arm], "changed direct attachment")
    return result


def private(path):
    require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1,
            f"expected a private file {path}")
    return path.read_bytes()


def parent(work):
    require(digest(BRIDGE + DIRECT) == SOURCE, "changed direct source")
    for name, expected in RETAIN.items():
        require(digest(private(work / name)) == expected, f"changed {name}")


def verify(work: Path, arm: str) -> dict:
    require(arm in ARM, "expected D or C")
    work = work.resolve(strict=True)
    parent(work)
    actual = digest(private(work / TOP))
    require(actual == INSTALLED[arm], "different direct top or arm")
    return dict(arm=arm, original=ORIGINAL, installed=actual, manager=RETAIN[MANAGER],
                bench=RETAIN[TB], packer=RETAIN["packer.json"], source=SOURCE)


def install(work: Path, arm: str) -> dict:
    work = work.resolve(strict=True)
    target = work / TARGET
    require(not (target / "bin/snitch_cluster.vlt").exists()
            and not any((target / "work-vlt").glob("Vtestharness*")), "use an unbuilt copy")
    parent(work)
    updated = convert(private(work / TOP), arm)
    (work / TOP).write_bytes(updated)
    return verify(work, arm)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("arm", choices=ARM)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    print(json.dumps((verify if args.verify else install)(args.work, args.arm), sort_keys=True))
