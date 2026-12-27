"""Compare raw and selectively compressed LRU with identical cache payload limits."""
import argparse
import json
import os
import random
import stat
import tempfile
import time
import zlib
from collections import OrderedDict
from pathlib import Path

from replay import read_block, routes
from timing import paired


def encode(data, codec):
    if codec == "zero":
        # Retain one byte even for all-zero blocks so capacity is finite.
        tail = data.lstrip(b"\0") or b"\0"
        return tail if len(tail) <= len(data) * .875 else data
    # Avoid full compression of blocks whose prefix looks incompressible.
    prefix = data[:4096]
    if len(zlib.compress(prefix, 1)) <= len(prefix) * .875:
        packed = zlib.compress(data, 1)
        if len(packed) <= len(data) * .875:
            return packed
    return data


def trial(fd, trace, size, budget, compress, checks, codec):
    cache = OrderedDict()
    used = peak = reads = admissions = decodes = 0
    start = time.perf_counter_ns()
    for key in trace:
        if key in cache:
            cache.move_to_end(key)
            stored = cache[key]
            if len(stored) < size:
                data = stored.rjust(size, b"\0") if codec == "zero" else zlib.decompress(stored)
                decodes += 1
            else:
                data = stored
        else:
            with read_block(fd, key, size) as buf:
                data = buf[:]
            reads += 1
            stored = encode(data, codec) if compress else data
            admissions += len(stored) < size
            while used + len(stored) > budget:
                used -= len(cache.popitem(last=False)[1])
            cache[key] = stored
            used += len(stored)
            peak = max(peak, used)
        if len(data) != size or zlib.crc32(data) != checks[key]:
            raise IOError("block mismatch or source changed during replay")
        del data, stored
    return dict(wall_ms=(time.perf_counter_ns() - start) / 1e6,
                file_bytes=reads * size, peak_payload=peak,
                compressed_inserts=admissions, decodes=decodes)


def compare(fd, a):
    size = a.kib * 1024
    checks = []
    for k in range(a.blocks):
        with read_block(fd, k, size) as buf:
            checks.append(zlib.crc32(buf))
    trace = list(routes(a.workload, a.blocks, a.steps, a.seed))
    runs = []
    pairs = []
    for i in range(a.trials):
        times = {}
        for compress in (bool(i % 2), not bool(i % 2)):
            row = trial(fd, trace, size, a.slots * size, compress, checks, a.codec)
            runs.append(dict(row, trial=i, policy="adaptive" if compress else "raw"))
            times[compress] = row["wall_ms"]
        pairs.append((times[False], times[True]))
    first = {r["policy"]: r for r in runs[:2]}
    return dict(runs=runs, timing=paired(pairs, bool(first["adaptive"]["compressed_inserts"])),
                saved_bytes_per_trial=first["raw"]["file_bytes"] - first["adaptive"]["file_bytes"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--codec", choices=["zero", "zlib"], default="zlib")
    p.add_argument("--file", type=Path, help="read only the first N full blocks")
    p.add_argument("--dir", type=Path, default=Path.cwd())
    p.add_argument("--direct", action="store_true")
    p.add_argument("--workload", choices=["cycle", "shift", "hot", "uniform"], default="cycle")
    p.add_argument("--blocks", type=int, default=32)
    p.add_argument("--slots", type=int, default=12)
    p.add_argument("--steps", type=int, default=128)
    p.add_argument("--kib", type=int, default=128)
    p.add_argument("--trials", type=int, default=6)
    p.add_argument("--seed", type=int, default=42)
    a = p.parse_args()
    if not (0 < a.slots < a.blocks and min(a.kib, a.trials, a.steps) > 0 and a.kib % 4 == 0):
        p.error("require positive sizes, slots < blocks, and KiB divisible by 4")
    size = a.kib * 1024
    report = {"config": {k: v for k, v in vars(a).items() if k not in ("file", "dir")}}
    for kind in (["local"] if a.file else ["random", "sparse", "mixed"]):
        with tempfile.TemporaryDirectory(dir=a.dir) as tmp:
            path = a.file or Path(tmp) / "blocks"
            if not a.file:
                rng = random.Random(a.seed)
                with path.open("wb") as out:
                    for key in range(a.blocks):
                        sparse = kind == "sparse" or (kind == "mixed" and key % 2 == 0)
                        n = size // 4 if sparse else size
                        out.write(bytes(size - n) + rng.randbytes(n))
                    out.flush()
                    os.fsync(out.fileno())
            if not path.is_file():
                p.error("expected a regular file")
            fd = os.open(path, os.O_RDONLY | (os.O_DIRECT if a.direct else 0))
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size < size * a.blocks:
                    p.error("expected a regular file with enough complete blocks")
                report[kind] = compare(fd, a)
            finally:
                os.close(fd)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
