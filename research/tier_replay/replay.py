"""Linux, Python 3.11+. Bounded read-only block replay outside the capsule gate."""
import argparse
import hashlib
import json
import mmap
import os
import platform
import random
import resource
import statistics
import tempfile
import time
import zlib
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from timing import paired

MIB = 1 << 20


def routes(kind, blocks, steps, seed):
    rng = random.Random(seed)
    order = list(range(blocks))
    rng.shuffle(order)
    for i in range(steps):
        if kind == "uniform":
            yield rng.randrange(blocks)
        elif kind == "hot" and rng.random() < .8:
            yield rng.randrange(max(1, blocks // 16))
        elif kind == "hot":
            yield rng.randrange(blocks)
        else:
            if kind == "shift" and i == steps // 2:
                rng.shuffle(order)
            yield order[i % blocks]


def read_block(fd, key, size):
    buf = mmap.mmap(-1, size)
    if os.preadv(fd, [buf], key * size) != size:
        buf.close()
        raise IOError("short block read")
    return buf


class Device:
    """Synchronous H2D staging. Device cache persists within one trial only."""
    def __init__(self, torch, capacity):
        self.torch = torch
        self.capacity = capacity
        self.cache = OrderedDict()

    def stage(self, key, buf):
        if len(self.cache) == self.capacity:
            self.cache.popitem(last=False)
        t = self.torch
        self.cache[key] = t.frombuffer(buf, dtype=t.uint8).to("cuda")
        t.cuda.synchronize()


def replay(fd, trace, size, slots, predict, delay_us, device=None):
    # One extra buffer is reserved for a speculative read in BOTH budgets.
    cache = OrderedDict()
    last_next = {}
    confirmed = set()
    previous = pending = None
    counts = Counter(demand_reads=0, speculative_reads=0, useful=0,
                     wasted=0, ram_hits=0, gpu_hits=0, h2d=0)
    waits = []
    with ThreadPoolExecutor(max_workers=1) as worker:
        start = time.perf_counter_ns()
        for key in trace:
            tick = time.perf_counter_ns()
            buf = None
            if pending:
                guess, future = pending
                buf = future.result()
                pending = None
                if guess != key:
                    buf.close()
                    buf = None
                    counts["wasted"] += 1
                else:
                    counts["useful"] += 1
            if device and key in device.cache:
                device.cache.move_to_end(key)
                counts["gpu_hits"] += 1
            else:
                if key in cache:
                    counts["ram_hits"] += 1
                    cache.move_to_end(key)
                else:
                    if len(cache) == slots:
                        cache.popitem(last=False)[1].close()
                    if buf is None:
                        buf = read_block(fd, key, size)
                        counts["demand_reads"] += 1
                    cache[key] = buf
                if device:
                    device.stage(key, cache[key])
                    counts["h2d"] += 1
            waits.append((time.perf_counter_ns() - tick) / 1000)
            if predict:
                if previous is not None:
                    if last_next.get(previous) == key:
                        confirmed.add(previous)
                    else:
                        confirmed.discard(previous)
                    last_next[previous] = key
                previous = key
                guess = last_next.get(key) if key in confirmed else None
                if (guess is not None and guess not in cache
                        and not (device and guess in device.cache)):
                    pending = guess, worker.submit(read_block, fd, guess, size)
                    counts["speculative_reads"] += 1
            if delay_us:
                time.sleep(delay_us / 1e6)
        if pending:
            pending[1].result().close()
            counts["wasted"] += 1
        elapsed = (time.perf_counter_ns() - start) / 1e6
    for buf in cache.values():
        buf.close()
    return dict(counts, wall_ms=elapsed,
                median_wait_us=statistics.median(waits),
                p95_wait_us=sorted(waits)[(95 * len(waits) - 1) // 100],
                file_bytes=size * (counts["demand_reads"] + counts["speculative_reads"]),
                h2d_bytes=size * counts["h2d"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dir", type=Path, default=Path.cwd())
    p.add_argument("--direct", action="store_true", help="require Linux O_DIRECT")
    p.add_argument("--cuda", action="store_true", help="requires CUDA PyTorch")
    p.add_argument("--blocks", type=int, default=64)
    p.add_argument("--block-mib", type=int, default=1)
    p.add_argument("--ram-slots", type=int, default=12)
    p.add_argument("--gpu-slots", type=int, default=4)
    p.add_argument("--steps", type=int, default=512)
    p.add_argument("--trials", type=int, default=3)
    p.add_argument("--delay-us", type=int, default=250)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--trace", type=Path, help="local JSON array of integer block IDs")
    a = p.parse_args()
    if not (1 <= a.ram_slots < a.blocks and 1 <= a.gpu_slots <= a.blocks
            and min(a.block_mib, a.trials, a.steps) > 0 and a.delay_us >= 0):
        p.error("invalid capacity, trial count, step count or delay")
    size = a.block_mib * MIB
    torch = gpu = None
    if a.cuda:
        import torch
        if not torch.cuda.is_available():
            p.error("CUDA unavailable")
        gpu = torch.cuda.get_device_name()
        torch.zeros(1, device="cuda")
        torch.cuda.synchronize()
    if a.trace:
        ids = json.loads(a.trace.read_text())
        if not isinstance(ids, list) or not ids or any(
                type(k) is not int or not 0 <= k < a.blocks for k in ids):
            p.error("trace must be a nonempty array of in-range integer IDs")
        traces = {"local": ids}
    else:
        traces = {k: list(routes(k, a.blocks, a.steps, a.seed))
                  for k in ("cycle", "shift", "hot", "uniform")}
    report = dict(config={k: v for k, v in vars(a).items() if k not in ("dir", "trace")},
                  os=platform.system(), kernel=platform.release(), gpu=gpu,
                  io="direct" if a.direct else "buffered", runs=[])
    with tempfile.TemporaryDirectory(dir=a.dir) as tmp:
        path = Path(tmp) / "blocks"
        checks = []
        rng = random.Random(a.seed)
        with path.open("wb") as out:
            for _ in range(a.blocks):
                data = rng.randbytes(size)
                checks.append(zlib.crc32(data))
                out.write(data)
            del data
            out.flush()
            os.fsync(out.fileno())
        fd = os.open(path, os.O_RDONLY | (os.O_DIRECT if a.direct else 0))
        try:
            for key, expected in enumerate(checks):
                with read_block(fd, key, size) as buf:
                    if zlib.crc32(buf) != expected:
                        raise IOError("block integrity check failed")
            for name, trace in traces.items():
                digest = hashlib.sha256(json.dumps(trace).encode()).hexdigest()
                for trial in range(a.trials):
                    for predict in (bool(trial % 2), not bool(trial % 2)):
                        dev = Device(torch, a.gpu_slots) if a.cuda else None
                        row = replay(fd, trace, size, a.ram_slots, predict, a.delay_us, dev)
                        report["runs"].append(dict(row, workload=name, sha256=digest,
                                                   requests=len(trace), trial=trial,
                                                   policy="predict" if predict else "lru"))
                        del dev
        finally:
            os.close(fd)
    report["summary"] = {}
    for name in traces:
        rows = [r for r in report["runs"] if r["workload"] == name]
        def median(policy, field):
            return statistics.median(r[field] for r in rows if r["policy"] == policy)
        times = {(r["trial"], r["policy"]): r["wall_ms"] for r in rows}
        pairs = [(times[i, "lru"], times[i, "predict"]) for i in range(a.trials)]
        report["summary"][name] = {
            "timing": paired(pairs, any(r["speculative_reads"] for r in rows)),
            "wall_speedup": round(median("lru", "wall_ms") / median("predict", "wall_ms"), 3),
            "extra_read_mib": (median("predict", "file_bytes") - median("lru", "file_bytes")) / MIB}
    report["peak_process_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if torch:
        report["peak_torch_allocated_bytes"] = torch.cuda.max_memory_allocated()
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
