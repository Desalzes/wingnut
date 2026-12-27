"""Enumerate and capture a registered Snitch AXPY experiment one phase at a time."""

import argparse
from dataclasses import dataclass
from itertools import product
import json
from pathlib import Path
import struct

from simulate import run, sha256

PROTOCOL = json.loads(Path(__file__).with_name("protocol.json").read_text())
PHASES = ("stock", "control", "matrix")


@dataclass(frozen=True)
class Case:
    phase: str
    gap: int
    latency: int
    tile: int
    kernel: str
    buffers: int
    replay: int

    @property
    def variant(self):
        return f"t{self.tile}-{self.kernel}-b{self.buffers}"

    @property
    def name(self):
        prefix = f"g{self.gap}-l{self.latency}" if self.phase == "matrix" else self.phase
        return f"{prefix}-{self.variant}-r{self.replay}"

    @property
    def depth(self):
        if self.phase == "matrix":
            return PROTOCOL["bridge_buffer_depth"]
        return PROTOCOL["stock_control"]["bridge_buffer_depth"]


def cases(phase):
    if phase not in PHASES:
        raise ValueError(f"Unknown phase {phase!r}")
    p = PROTOCOL
    ctrl = p["stock_control"]
    settings = p["gap_latency"] if phase == "matrix" else [(ctrl["gap"], ctrl["latency"])]
    tiles = p["tiles"] if phase == "matrix" else [ctrl["tile"]]
    for replay, (gap, latency), tile, buffers, kernel in product(
            range(1, p["replays"] + 1), settings, tiles, p["buffers"], p["kernels"]):
        yield Case(phase, gap, latency, tile, kernel, buffers, replay)


def reference():
    # These dyadic operands and both operations have exact binary64 results.
    n = PROTOCOL["n"]
    x = [(2*i + 1) / 8192 for i in range(n)]
    y = [(i - n) / 8192 for i in range(n)]
    z = [1.5 * a + b for a, b in zip(x, y)]
    return {k: struct.pack(f"<{n}d", *v) for k, v in zip("xyz", (x, y, z))}


def verify_vectors(folder):
    hashes = {}
    for key, expected in reference().items():
        path = folder / f"{key}.bin"
        if path.read_bytes() != expected:
            raise ValueError(f"Incorrect {key} in {folder.name}")
        hashes[key] = sha256(path)
    if json.loads((folder / "completed.json").read_text()) != hashes:
        raise ValueError(f"Invalid completion manifest in {folder.name}")
    return hashes


def check_model(binary, phase):
    digest = sha256(binary)
    if phase != "stock":
        manifest = json.loads((binary.parent / "model.json").read_text())
        if ("observer_sha256" in manifest or manifest["revision"] != PROTOCOL["source"]
                or manifest["depth"] != next(cases(phase)).depth
                or manifest["binary_sha256"] != digest
                or manifest["overlay_sha256"] != sha256(binary.parent / "tb_memory_axi.sv")):
            raise ValueError(f"Mismatched {phase} model")
    return digest


def capture(phase, binary, apps, out):
    check_model(binary, phase)
    for case in cases(phase):
        print(case.name, flush=True)
        folder = out / case.name
        # run() creates a new directory. Never reuse or replace an earlier observation.
        run(binary, apps / case.variant, folder, case.gap, case.latency, phase == "stock")
        verify_vectors(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=PHASES)
    for option in ("binary", "apps", "out"):
        parser.add_argument(f"--{option}", type=Path, required=True)
    capture(**vars(parser.parse_args()))
