"""Run a single Snitch ELF, save its raw traces and read the result via testbench IPC."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import tempfile


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def watchdog(signum, frame):
    raise TimeoutError("Simulator did not complete its FIFO handshake and run")


def run(binary, app, out, gap=1, latency=1, stock=False):
    binary, app, out = (path.resolve() for path in (binary, app, out))
    manifest = json.loads((app / "manifest.json").read_text())
    elf = app / "axpy.elf"
    if sha256(elf) != manifest["sha256"]["axpy.elf"] or manifest["n"] != 2560:
        raise ValueError("Unexpected program or input length")
    if stock and (gap, latency) != (1, 1):
        raise ValueError("Stock model supports only the unmodified interface")
    out.mkdir(parents=True)
    (out / "logs").mkdir()
    request = {"binary_sha256": sha256(binary), "elf_sha256": sha256(elf),
               "stock": stock, "gap": gap, "latency": latency}
    (out / "request.json").write_text(json.dumps(request, indent=2) + "\n")
    old = signal.signal(signal.SIGALRM, watchdog)
    try:
        with tempfile.TemporaryDirectory() as tmp, (out / "sim.log").open("xb") as log:
            tx, rx = Path(tmp) / "tx", Path(tmp) / "rx"
            os.mkfifo(tx)
            os.mkfifo(rx)
            cmd = [binary, elf, f"--ipc,{tx},{rx}"]
            if not stock:
                cmd.extend([f"+wingnut_gap={gap}", f"+wingnut_latency={latency}"])
            process = subprocess.Popen(cmd, cwd=out, stdout=log, stderr=subprocess.STDOUT)
            signal.alarm(120)
            try:
                with tx.open("wb", buffering=0) as send, rx.open("rb") as receive:
                    # Pinned Snitch testbench opcodes. Wait for the exit code, then
                    # read the simulated memory while the IPC connection is open.
                    send.write(struct.pack("<QQQ", 2, 0, 0))
                    if receive.read(4) != bytes(4):
                        raise RuntimeError("Program failed or produced no exit code")
                    size = manifest["n"] * 8
                    for name in ("x", "y", "z"):
                        send.write(struct.pack("<QQQ", 0, manifest["symbols"][name], size))
                        payload = receive.read(size)
                        if len(payload) != size:
                            raise RuntimeError(f"Truncated {name} readback")
                        (out / f"{name}.bin").write_bytes(payload)
                if process.wait(timeout=20) != 0:
                    raise RuntimeError(f"Simulator exited with status {process.returncode}")
            finally:
                signal.alarm(0)
                if process.poll() is None:
                    process.kill()
                    process.wait()
    finally:
        signal.signal(signal.SIGALRM, old)
    (out / "completed.json").write_text(json.dumps(
        {key: sha256(out / f"{key}.bin") for key in ("x", "y", "z")}, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "app", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--stock", action="store_true")
    parser.add_argument("--gap", type=int, default=1, choices=(1, 4, 16))
    parser.add_argument("--latency", type=int, default=1, choices=(1, 8, 32))
    run(**vars(parser.parse_args()))
