"""Causal CPU cache experiment. Run from research/tier_replay on Linux."""
import argparse
import json
import os
import random
import tempfile
import time
import zlib
from collections import Counter, OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from compression import encode
from replay import read_block
from timing import paired


class LRU:
    def __init__(self, limit):
        self.limit = limit
        self.items = OrderedDict()
        self.used = self.peak = 0

    def put(self, key, value, length):
        if key in self.items:
            self.used -= self.items.pop(key)[1]
        while self.used + length > self.limit:
            self.used -= self.items.popitem(last=False)[1][1]
        self.items[key] = value, length
        self.used += length
        self.peak = max(self.peak, self.used)


class Selector:
    """Two metadata-only LRU histories and an online successor predictor."""
    def __init__(self, size, slots, overlap):
        self.size = size
        self.overlap = overlap
        self.raw = LRU(size * slots)
        self.packed = LRU(size * slots)
        self.recent = deque(maxlen=16)
        self.next = {}
        self.previous = self.guess = None
        self.cooldown = 0
        self.mode = "raw"

    def observe(self, key, length):
        miss = key not in self.raw.items
        saved = miss and key in self.packed.items
        self.recent.append((saved, self.guess == key and miss))
        self.raw.put(key, None, self.size)
        self.packed.put(key, None, length)
        if self.previous is not None:
            self.next[self.previous] = key
        self.previous = key
        self.guess = self.next.get(key)
        self.cooldown = max(0, self.cooldown - 1)
        savings, matches = map(sum, zip(*self.recent))
        if savings >= 4:
            self.mode = "zero"
        elif self.overlap and not self.cooldown and matches >= 12:
            self.mode = "predict"
        else:
            self.mode = "raw"

    def reject(self):
        self.cooldown = 17
        self.mode = "raw"


def fetch(fd, key, size):
    with read_block(fd, key, size) as buf:
        return buf[:]


def run(fd, checks, trace, size, slots, delay_us, auto):
    cache = LRU(size * slots)
    selector = Selector(size, slots, delay_us > 0)
    counts = Counter(reads=0, wasted=0, useful=0, hits=0, switches=0)
    changes = []
    lengths = {}
    pending = None
    with ThreadPoolExecutor(max_workers=1) as pool:
        start = time.perf_counter_ns()
        for index, key in enumerate(trace):
            mode = selector.mode
            data = None
            if pending:
                guess, future = pending
                data = future.result()
                pending = None
                if guess != key:
                    data = None
                    counts["wasted"] += 1
                    selector.reject()
                else:
                    counts["useful"] += 1
                del future
            if key in cache.items:
                counts["hits"] += 1
                stored, _ = cache.items[key]
                cache.items.move_to_end(key)
                data = stored.rjust(size, b'\0')
                del stored
            else:
                if data is None:
                    data = fetch(fd, key, size)
                    counts["reads"] += 1
                stored = encode(data, "zero") if mode == "zero" else data
                cache.put(key, stored, len(stored))
                del stored
            if zlib.crc32(data) != checks[key]:
                raise IOError("cache content mismatch")
            if auto:
                # Stable backing blocks need one size probe each.
                if key not in lengths:
                    length = max(1, len(data.lstrip(b'\0')))
                    lengths[key] = length if length <= .875 * size else size
                selector.observe(key, lengths[key])
                if selector.mode != mode:
                    changes.append([index + 1, selector.mode])
                    counts["switches"] += 1
                guess = selector.guess
                if selector.mode == "predict" and guess is not None and guess not in cache.items:
                    pending = guess, pool.submit(fetch, fd, guess, size)
                    counts["reads"] += 1
            del data
            if delay_us:
                time.sleep(delay_us / 1e6)
        if pending:
            pending[1].result()
            counts["wasted"] += 1
        wall = (time.perf_counter_ns() - start) / 1e6
    return dict(counts, wall_ms=wall, peak_payload=cache.peak, changes=changes,
                file_bytes=counts["reads"] * size)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dir", type=Path, default=Path.cwd())
    p.add_argument("--direct", action="store_true")
    p.add_argument("--slots", type=int, default=12)
    p.add_argument("--delay-us", type=int, default=250)
    p.add_argument("--trials", type=int, default=6)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--trace", type=Path, help="JSON block IDs 0..63")
    p.add_argument("--file", type=Path, help="stable regular file, first 8 MiB read-only")
    a = p.parse_args()
    if not (1 <= a.slots <= 64 and a.delay_us >= 0 and a.trials > 0):
        p.error("invalid slots, delay or trials")
    size = 128 * 1024
    rng = random.Random(a.seed)
    if a.trace:
        trace = json.loads(a.trace.read_text())
        if not isinstance(trace, list) or not trace or any(
                type(k) is not int or not 0 <= k < 64 for k in trace):
            p.error("expected nonempty array of integer IDs 0..63")
    else:
        trace = list(range(32)) * 6 + list(range(32, 64)) * 6
        trace += rng.choices(range(32, 64), k=192) + [32, 33, 34, 35] * 48
    runs, pairs = [], []
    with tempfile.TemporaryDirectory(dir=a.dir) as tmp:
        path = a.file or Path(tmp) / "blocks"
        if not a.file:
            with path.open("wb") as out:
                for k in range(64):
                    n = size // 4 if k < 32 else size
                    out.write(bytes(size - n) + rng.randbytes(n))
                out.flush()
                os.fsync(out.fileno())
        if not path.is_file() or path.stat().st_size < 64 * size:
            p.error("need a regular file of at least 8 MiB")
        fd = os.open(path, os.O_RDONLY | (os.O_DIRECT if a.direct else 0))
        try:
            checks = [zlib.crc32(fetch(fd, k, size)) for k in range(64)]
            for i in range(a.trials):
                times = {}
                for auto in (bool(i % 2), not bool(i % 2)):
                    row = run(fd, checks, trace, size, a.slots, a.delay_us, auto)
                    runs.append(dict(row, trial=i, policy="auto" if auto else "raw"))
                    times[auto] = row["wall_ms"]
                pairs.append((times[False], times[True]))
        finally:
            os.close(fd)
    print(json.dumps(dict(runs=runs, requests=len(trace), local_file=bool(a.file),
                          local_trace=bool(a.trace), block_bytes=size,
                          config={k:v for k,v in vars(a).items() if k not in ("dir","trace","file")},
                          timing=paired(pairs, any(r["switches"] for r in runs))), indent=2))


if __name__ == "__main__":
    main()
