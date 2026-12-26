"""Collect paired llama-bench trials. Python 3.11+ standard library."""
import argparse
import csv
import hashlib
import json
import math
import os
import platform
import statistics
import subprocess
from pathlib import Path


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def parse(raw, layers, threads):
    rows = json.loads(raw)
    if not isinstance(rows, list) or len(rows) != 2:
        raise ValueError("expected separate prompt and generation results")
    rates = {}
    for row in rows:
        if (row["devices"] != "CUDA0" or row["n_gpu_layers"] != layers
                or row["n_threads"] != threads or not row["build_commit"]):
            raise ValueError("unexpected device, build, thread or layer setting")
        key = {(512, 0): "pp512", (0, 128): "tg128"}[row["n_prompt"], row["n_gen"]]
        samples = row["samples_ts"]
        if key in rates or len(samples) != 5 or not all(
            type(x) in (float, int) and math.isfinite(x) and x > 0 for x in samples
        ):
            raise ValueError("invalid or duplicate measurements")
        rates[key] = samples
    identities = {(r["build_commit"], r["model_type"], r["model_size"]) for r in rows}
    if len(identities) != 1:
        raise ValueError("inconsistent model or build")
    return identities.pop(), rates


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bench", type=Path, required=True)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--gpu", type=int, default=0)
    ap.add_argument("--threads", type=int, default=6)
    args = ap.parse_args()
    if args.gpu < 0 or args.threads < 1:
        ap.error("invalid GPU index or thread count")
    bench, model = args.bench.resolve(strict=True), args.model.resolve(strict=True)
    with model.open("rb") as f:
        if f.read(4) != b"GGUF" or "-of-" in model.stem:
            ap.error("provide a single-file GGUF")
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    fields = ["uuid", "name", "driver_version", "memory.total", "memory.free"]
    smi = subprocess.check_output([
        "nvidia-smi", "-i", str(args.gpu), "--query-gpu=" + ",".join(fields),
        "--format=csv,noheader,nounits"
    ], text=True, timeout=20)
    gpu = dict(zip(fields, next(csv.reader([smi.strip()], skipinitialspace=True)), strict=True))
    if not 15000 <= int(gpu["memory.total"]) <= 17000:
        raise ValueError("expected a 16 GB GPU")
    env = dict(os.environ, CUDA_VISIBLE_DEVICES=gpu["uuid"])
    del gpu["uuid"]
    base = [str(bench), "-m", str(model), "-dev", "CUDA0", "-sm", "none",
            "-mg", "0", "-t", str(args.threads), "-p", "512", "-n", "128",
            "-fa", "on", "-r", "5", "-o", "json", "-ngl"]
    order = [8, 99, 99, 8]
    commands = [base + [str(n)] for n in order]
    save(out / "manifest.json", {
        "gpu_mib": gpu, "platform": platform.platform(), "bench_sha256": digest(bench),
        "gguf_sha256": digest(model), "argv": commands, "gpu_index": args.gpu
    })
    identity = None
    results = {}
    for i, (layers, command) in enumerate(zip(order, commands)):
        raw = out / f"{i}.json"
        with raw.open("w") as stdout, (out / f"{i}.log").open("w") as stderr:
            subprocess.run(command, stdout=stdout, stderr=stderr, env=env,
                           timeout=1800, check=True)
        current, rates = parse(raw.read_text(), layers, args.threads)
        if identity is not None and current != identity:
            raise ValueError("model or build changed between trials")
        identity = current
        for key, values in rates.items():
            results.setdefault(f"ngl{layers}_{key}", []).extend(values)
    summary = {key: {"median_tps": statistics.median(v), "n": len(v),
                     "min_tps": min(v), "max_tps": max(v)} for key, v in results.items()}
    save(out / "summary.json", summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
