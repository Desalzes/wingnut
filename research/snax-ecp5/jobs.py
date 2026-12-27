"""Synthetic host script and independent byte/word expectations for EXP-075."""

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from source import PACK, SPEC, STREAM, pin, require

sys.path.insert(0, str(STREAM))
import host

RESET, TX, WRITE, POLL_PACK, POLL_TILE, HALT = range(6)
FIRST, LAST = 4, 5
MASK = (1 << 64) - 1
P, Y, N = 0x4100 // 8, 0x8300 // 8, 4448
READ_CSR, WRITE_CSR = 2 << 13, 3 << 13
SETTINGS = (0x10004100, 0, 8, 2112, 8, 0x10008300, 0, 8, 256, 8)


def cases(variant):
    require(variant in ("A", "B"), "variant")
    # An accepted frame after each fault proves recovery by reset.
    return (0, 1) if variant == "A" else (0, 1, FIRST, 2, LAST, 3)


def transpose(weights, x):
    # Unzip the two bits of each trit. Preserve both bits even for invalid 11.
    def unzip(b):
        return sum(((b >> k) & 1) << (k // 2 + (k % 2) * 4) for k in range(8))
    return b"".join(x[g*4:g*4+4] + bytes(4) + bytes(map(unzip, weights[g::64])) for g in range(64))


@lru_cache(maxsize=1)
def fixture():
    layout = json.loads(pin(PACK / "protocol.json", SPEC["fixture_protocol_sha256"]))["layout"]
    arrays = host.fixture()
    require(set(arrays) == set(layout) and
            all(sha256(data).hexdigest() == layout[k]["sha256"] and len(data) == layout[k]["bytes"]
                for k, data in arrays.items()), "fixture identity")
    w, x = arrays["weights"], arrays["x"]
    require(transpose(w, x) == arrays["packed"], "direct bit transpose")
    signed = tuple(n - 256 if n >= 128 else n for n in x)
    def dot(row):
        return sum(signed[k] * (0, 1, -1)[(w[64*row + k//4] >> (2*(k % 4))) & 3]
                   for k in range(256))
    result = struct.pack("<256q", *(dot(row) for row in range(256)))
    require(result == arrays["y"], "direct signed matrix product")
    return w, x, result


@lru_cache(maxsize=6)
def memory(case):
    require(case in cases("B"), "case")
    w, x, y = fixture()
    if case == FIRST:
        w = bytes([w[0] | 3]) + w[1:]
    if case == LAST:
        w = w[:-1] + bytes([w[-1] | 192])
    raw = w + x + transpose(w, x) + y
    after = list(struct.unpack("<4448Q", raw))
    if case in (FIRST, LAST):
        # The packer must finish the same traffic but prevent lookup and writeback.
        for i in range(Y, N):
            after[i] ^= MASK
    before = after.copy()
    if case >= 2:
        for i in range(P, Y):
            before[i] ^= MASK
    if case not in (FIRST, LAST):
        for i in range(Y, N):
            before[i] ^= MASK
    return tuple(before), tuple(after)


def operations(variant):
    for case in cases(variant):
        yield RESET, case, 0, 0, 0
        old, new = memory(case)
        # Every malformed header gets a reply, never a payload request.
        invalid = [N, (1 << 13) + N, 1 << 15, 1 << 32, READ_CSR + 17,
                   WRITE_CSR + 14, WRITE_CSR + 15 + (1 << 32), READ_CSR + 11]
        # Same number of commands keeps grant phases aligned in A and B.
        invalid.append(READ_CSR + (16 if variant == "A" else 15))
        for h in invalid:
            yield TX, h, 0, 0, 1
        for i, word in enumerate(old):
            yield WRITE, (1 << 13) + i, word, 0, 0
        # Repeat invalid memory writes after initialization so an alias
        # cannot be hidden by the host fill.
        for h in ((1 << 13) + N, (1 << 13) + (1 << 32) + 7, (1 << 15) + (1 << 13)):
            yield TX, h, 0, 0, 1
        for i, word in enumerate(old):
            yield TX, i, 0, word, 0
        fault = case in (FIRST, LAST)
        if case >= 2:
            yield TX, READ_CSR + 16, 0, 0, 0
            yield TX, READ_CSR + 14, 0, 0, 1
            yield TX, WRITE_CSR + 15 + (1 << 32), 0, 0, 0
            yield TX, 0, 0, 0, 1
            yield TX, 1 << 13, 0, 0, 1
            yield POLL_PACK, READ_CSR + 16, 0, 7 if fault else 3, 0
            if fault:
                yield TX, READ_CSR + 14, 0, 0, 1
                yield TX, WRITE_CSR + 10 + (1 << 32), 0, 0, 1
            else:
                for i in range(P, Y):
                    yield TX, i, 0, new[i], 0
        if not fault:
            yield TX, READ_CSR + 14, 0, 0, 0
            yield TX, READ_CSR + 11, 0, 0, 0
            yield TX, WRITE_CSR, 0, 0, 1
            for i, v in enumerate(SETTINGS):
                yield TX, WRITE_CSR + i + (v << 32), 0, 0, 0
            for k in (13, 10):
                yield TX, WRITE_CSR + k + (1 << 32), 0, 0, 0
            yield TX, 0, 0, 0, 1
            yield TX, 1 << 13, 0, 0, 1
            yield POLL_TILE, READ_CSR + 14, 0, 11, 0
            yield TX, READ_CSR + 11, 0, 0, 0
        yield TX, 1 << 13, 0, 0, 1
        yield TX, WRITE_CSR + 10 + (1 << 32), 0, 0, 1
        for i, word in enumerate(new):
            yield TX, i, 0, word, 0
    yield HALT, 0, 0, 0, 0


def program(variant):
    return "".join(f"{op} {h:016x} {d:016x} {r:016x} {err}\n"
                   for op, h, d, r, err in operations(variant)).encode("ascii")
