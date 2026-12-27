"""Canonical packed-trit host image and independent signed-dot oracle for EXP-070."""

from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from random import Random
import struct

HERE = Path(__file__).resolve().parent
SPEC = json.loads((HERE / "protocol.json").read_bytes())
BASE = 0x81000000
LENGTH = 0x6800
TAG = 0x51A70001
SLOTS = {"weights": 0x1000, "x": 0x5000, "y": 0x6000}
CODES = tuple(sum((v % 3) << (2*i) for i, v in enumerate(row))
              for row in product((-1, 0, 1), repeat=4))


def decode(b):
    values = [(b >> i) & 3 for i in range(0, 8, 2)]
    if not 0 <= b <= 255 or 3 in values:
        raise ValueError("illegal trit")
    return tuple((0, 1, -1)[v] for v in values)


def mask(b):
    return sum((1 << i if t > 0 else 16 << i if t < 0 else 0)
               for i, t in enumerate(decode(b)))


def oracle(weights, x):
    if len(weights) != 16384 or len(x) != 256:
        raise ValueError("wrong fixture shape")
    lanes = struct.unpack("256b", x)
    results = []
    for start in range(0, len(weights), 64):
        trits = (v for code in weights[start:start+64] for v in decode(code))
        results.append(sum(a * b for a, b in zip(lanes, trits, strict=True)))
    records = (x[4*i:4*i+4] + bytes(4) + bytes(map(mask, weights[i::64])) for i in range(64))
    return b"".join(records), struct.pack("<256q", *results)


def fixture():
    rng = Random(SPEC["fixture_seed"])
    x = bytes(rng.randrange(-128, 128) & 255 for _ in range(256))
    weights = bytearray(rng.choice(CODES) for _ in range(16384))
    for row, byte in enumerate(CODES):
        weights[64 * row] = byte
    packed, y = oracle(weights, x)
    arrays = dict(weights=bytes(weights), x=x, packed=packed, y=y)
    for k, data in arrays.items():
        expected = SPEC["layout"][k]
        if len(data) != expected["bytes"] or sha256(data).hexdigest() != expected["sha256"]:
            raise ValueError(f"registered {k} mismatch")
    return arrays


def image(mode, complete=False):
    if type(mode) is not int or mode not in (0, 1):
        raise ValueError("invalid mode")
    buffers = fixture()
    data = bytearray([0xa5]) * LENGTH
    struct.pack_into("<I", data, 0, mode)
    if complete:
        struct.pack_into("<I", data, 0x40, TAG)
    for k, offset in SLOTS.items():
        if k != "y" or complete:
            data[offset:offset + len(buffers[k])] = buffers[k]
    return bytes(data)


def stage(directory, mode):
    buffers = fixture()
    for filename, data in [("host.bin", image(mode)), ("packed.bin", buffers["packed"]),
                           ("expected.bin", buffers["y"])]:
        with (directory / filename).open("xb") as handle:
            handle.write(data)
