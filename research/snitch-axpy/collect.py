"""Read every raw capture and construct a compact, replayable measurement table."""

import argparse
import csv
import hashlib
import json
from pathlib import Path

import app
import bus
import dma
import grid
import harts
from simulate import sha256


def verify_run(folder, application, case, binary_hash):
    """Cross-check software, hart, backend and backing-port observations."""
    manifest = json.loads((application / "manifest.json").read_text())
    if (manifest["snitch"] != grid.PROTOCOL["source"] or manifest["source_sha256"] != app.PINS
            or (manifest["kernel"], manifest["tile"], manifest["buffers"])
            != (case.kernel, case.tile, case.buffers)):
        raise ValueError(f"Unexpected application for {case.name}")
    expected = {"binary_sha256": binary_hash, "elf_sha256": manifest["sha256"]["axpy.elf"],
                "stock": case.phase == "stock", "gap": case.gap, "latency": case.latency}
    request = json.loads((folder / "request.json").read_text())
    if (request != expected or request["stock"] is not expected["stock"]
            or type(request["gap"]) is not int or type(request["latency"]) is not int
            or folder.name != case.name or folder.is_symlink() or (folder / "wingnut-tcdm.log").exists()):
        raise ValueError(f"Unexpected request or run directory for {case.name}")
    vectors = grid.verify_vectors(folder)
    job = harts.analyze(folder, application)
    cores, mover = job["harts"][:8], job["harts"][8]
    copies = dma.analyze(folder, job, case.tile)
    port = bus.analyze(folder, application, (job["start_ps"], job["stop_ps"]))
    if not (job["start_ps"] <= copies["first_request_ps"]
            < copies["last_response_ps"] <= mover["final_barrier_ps"] < job["stop_ps"]):
        raise ValueError("DMA outside the job or after the final barrier")
    if not port["stock"]:
        if not (copies["first_request_ps"] <= port["argument_ps"] < port["first_vector_ps"]
                < port["last_vector_response_ps"] <= copies["last_response_ps"]
                and port["vector_bytes"] + port["argument_payload_bytes"] == copies["payload_bytes"]):
            raise ValueError("Backend and backing-port transfers disagree")
    # Fixed sequence of ten digests, independent of path names, ELF debug
    # paths and the temporary IPC filenames printed by the simulator.
    traces = [folder / "logs" / f"trace_hart_{i:05d}.dasm" for i in range(9)] + [folder / dma.FILE]
    digest = hashlib.sha256(b"".join(bytes.fromhex(sha256(path)) for path in traces)).hexdigest()
    compute = [c["compute_cycles"] for c in cores]
    return dict(
        name=case.name, model=expected["binary_sha256"], elf=expected["elf_sha256"],
        traces=digest, wide=port.get("trace_sha256", ""), output=vectors["z"],
        start_ps=job["start_ps"], stop_ps=job["stop_ps"], cycles=job["job_cycles"],
        min_compute=min(compute), max_compute=max(compute),
        dma_in=mover["dma_in_cycles"], dma_out=mover["dma_out_cycles"],
        fpu_fmas=sum(c["fpu_fmas"] for c in cores), frep=sum(c["frep"] for c in cores),
        dma_requests=copies["requests"], dma_payload=copies["payload_bytes"],
        dma_request_wait=copies["request_wait"], dma_read_wait=copies["read_wait"],
        dma_write_wait=copies["write_wait"], vector_bytes=port.get("vector_bytes", ""),
        other_bytes=port.get("other_bytes", ""), text_reads=port.get("text_read_bytes", ""),
        job_other_bytes=port.get("job_other_bytes", ""), job_text_reads=port.get("job_text_reads", ""),
        wide_wait=port.get("stall_cycles", ""), vector_wait=port.get("vector_stall_cycles", ""))


def collect(source, models, apps, captures, out):
    app.check_source(source)
    binaries = {"stock": source / "target/sim/build/bin/snitch_cluster_bin.vlt",
                "control": models / "model-1/snitch_cluster_bin.vlt",
                "matrix": models / "model-32/snitch_cluster_bin.vlt"}
    cases = [case for phase in grid.PHASES for case in grid.cases(phase)]
    if {p.name for p in captures.iterdir()} != {c.name for c in cases}:
        raise ValueError("Missing or unexpected observation")
    hashes = {phase: grid.check_model(binary, phase) for phase, binary in binaries.items()}
    rows, placements = [], set()
    for case in cases:
        print(case.name, flush=True)
        application = apps / case.variant
        manifest = json.loads((application / "manifest.json").read_text())
        placements.add(tuple(manifest["symbols"][s] for s in ("x", "y", "z", "args")))
        rows.append(verify_run(captures / case.name, application, case, hashes[case.phase]))
    if len(placements) != 1:
        raise ValueError("Input, output or argument addresses shifted between applications")
    from summarize import summarize
    result = summarize(rows)
    out.mkdir(parents=True)
    with (out / "runs.csv").open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (out / "comparison.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "models", "apps", "captures", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    collect(**vars(parser.parse_args()))
