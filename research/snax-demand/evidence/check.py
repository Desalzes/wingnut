"""Check the sealed EXP-077 publication offline.

The exact timing, image tail and no-stall witnesses here describe the sealed captures.
Only the two integer inequalities decide the hypothesis in a valid, complete matrix.
Revalidating events, build provenance and execution requires campaign.py verify.
"""

from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from collect import ARMS, GAPS, LABS, commitment, encode, read, reference, require, rows

VERIFIED = "9540a4fbd06d292a30d30814cd9f4ee8378b40ce83b974d5d9638873e81e4990"
FILES = "7f62f0ff9feccbdedb8cb9ff9f857a6d5977a6a8421dceb1af5539cb9876edea"
INPUTS = "099cef097fa97bc9a46588753c73d4691aac8e11a6f809209f23e4028e0535a2"
SPEC = "fd2cb274e6842a0331e0c4a446a46cc37062b75bddafab3cc1abd737b042bc51"
PARENT_FILES = "f477214c85693a98e6b8201fced93272bfcf3c4af602ddea8a0b6b5856f3c79a"
PHASES = ("ingress", "conversion_and_sync", "configuration", "mover", "poll_tail", "egress")
HARTS = ("logs/trace_chip_00_hart_00000.dasm", "logs/trace_chip_00_hart_00001.dasm")
LOGS = {f"logs/{s}.trace" for s in
        ("wn", "wn_banks", "wn_csr", "wn_dma", "wn_narrow", "wn_owners", "wn_wide")}


def protocol(path, pin):
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == pin, "protocol drift")
    return json.loads(raw)


def history(inputs, registration):
    root = HERE.parents[1]
    spec = protocol(HERE.parent / "protocol.json", SPEC)
    require(registration == SPEC and spec["arms"] == list(ARMS) and spec["primary_gap"] == 4 and
            (spec["chain_stream_percent"], spec["chain_blocking_percent"]) == (102, 90) and
            spec["required_builds"] == spec["trials"] == 2 and spec["attempts_per_build"] == 36,
            "registration")
    require(commitment(inputs) == INPUTS, "build or control binding")
    for relative, pin in inputs["sources"].items():
        require(sha256((root / relative).read_bytes()).hexdigest() == pin, "kit drift: " + relative)
    arms = inputs["arms"]
    require([arms[a]["queues"] for a in ARMS] == [0, 0, 4] and
            all(v["tile"] == spec["wtile_sha256"] and v["geometry"] == arms["S"]["geometry"]
                for v in arms.values()) and len({v["top"] for v in arms.values()}) == 3 and
            all(arms[a]["installation"]["original"] == arms["S"]["top"] for a in ("C", "D")),
            "design binding")
    parent = root / "snax-lookahead"
    prev = protocol(parent / "protocol.json", spec["parent_protocol_sha256"])
    report = read(parent / "evidence/verified.json", spec["parent_result_sha256"])
    files = read(parent / "evidence/files.json", PARENT_FILES)
    old = read(root / "snax-pack-report/stopped.json", prev["prior_report_sha256"])
    require(files["illegal-first-0"] == old["files"], "stopped capture")
    pack = protocol(root / "snax-pack/protocol.json", prev["prior_protocol_sha256"])
    return spec, report, files, pack["layout"]


def setup(v):
    """Compare the common program through tile start, including inbound retirement."""
    owner, dma = v["owner"], v["retirement"]
    return encode([
        {k: x for k, x in owner.items() if k not in
         {"last_activity", "first_tile", "last_tile", "last_edge", "markers"}},
        owner["markers"][:2], v["csr"]["pack"], v["csr"]["tile"]["initial"],
        [v["external"][k] for k in ("start", "descriptor", "first_input", "last_input")],
        dma["inbound"], dma["transfers"][:2], v["accelerator"]["start"],
        v["accelerator"]["mode_we"]])


def traffic(v, files, spec):
    ext, bus, stop = v["external"], v["traffic"], v["shutdown"]
    payload = ext["payload"]
    require(payload == bus["charged"]["payload"] == bus["whole"]["payload"] and
            payload["reads"] == 260 and payload["writes"] == (0 if v["fault"] else 32) and
            payload["write_bytes"] == payload["writes"] * 64 and
            bus["final_sha256"] == files["final.bin"], "payload")
    for side in ("wide", "narrow"):
        channels = [d for k, d in bus["whole"].items()
                    if (k in ("code", "boot", "payload")) == (side == "wide")]
        require(ext[side]["reset_edges"] == [1, 2, 3] and
                all(ext[side][k] == sum(d[k] for d in channels) for k in payload) and
                all(d["stalls"] == d["read_stalls"] + d["write_stalls"] for d in channels),
                "traffic accounting")
    tail = bus["image"]["tail"]
    require(bus["image"]["lookahead"] == 1 and
            [address for _, address in tail] == [0x80002D00, 0x80002D20, 0x80002D40] and
            ext["end"] < tail[0][0] < tail[1][0] < tail[2][0] == ext["wide"]["last_event"] ==
            bus["tohost"] + 1 < stop["poll"], "image tail")
    quiet = stop["end"] - max(stop["last"].values())
    require(quiet >= spec["quiet_edges"] and stop["end"] - stop["poll"] == spec["drain_edges"]
            and stop["end"] == v["owner"]["last_edge"] and
            stop["last"]["wn_wide"] == tail[2][0], "drain")
    return quiet


def timed(v, arm, files, spec, layout):
    ext, acc, banks = v["external"], v["accelerator"], v["banks"]
    dma, owner = v["retirement"], v["owner"]
    start, packed, drained = owner["markers"]
    phases = banks["phases"]
    require(owner["pack_status"] == 3 and owner["stripe_errors"] == [0, 0] and
            owner["packed_sha256"] == files["packed.bin"] == layout["packed"]["sha256"] and
            files["expected.bin"] == layout["y"]["sha256"] and acc["mode"] == 1 and
            acc["setup_edges"] == 64 * 16 and acc["mode_we"] + 1 == acc["start"] and
            banks["reset_edges"] == [1, 2, 3] and banks["markers"] ==
            [[start, 81], [packed, 82], [drained, 83]], "tile, payload or markers")
    require({k: x["words"] for k, x in phases.items()} ==
            dict(dma_in=2080, pack_read=2080, pack_write=2112, tile_read=2112,
                 tile_write=256, dma_out=256) and
            owner["first_tile"] == phases["tile_read"]["first"] and
            owner["last_tile"] == phases["tile_write"]["last"] < acc["done"], "bank traffic")
    if arm == "S":
        require(acc["max_owed"] == acc["max_reserved"] == 8 and acc["max_writer"] == 1,
                "streamer credits")
    else:
        replacements = 2112 - 64 - 1 if arm == "C" else 0
        require(acc["max_owed"] == acc["max_reserved"] == 1 and acc["max_writer"] == 0 and
                acc["replacement_grants"] == acc["replacement_offers"] == replacements and
                acc["read_stalls"] == acc["write_stalls"] == 0 and
                v["reads"]["grant_to_take"] == [[1, 2112]] and
                acc["tile_first"] == owner["first_tile"] + 1 and
                acc["tile_last"] == phases["tile_read"]["last"] + 1 and
                acc["done"] == owner["last_tile"] + 2, "direct retirement or replacement")
    tx = dma["transfers"]
    require([(t["id"], t["beats"]) for t in tx] == [(2, 256), (3, 4), (4, 32)] and
            all(t["last_commit"] <= t["retirement"] == t["last_b"] < t["completed"] for t in tx)
            and dma["inbound"]["target"] == 3 and dma["outbound"]["target"] == 4 and
            max(t["retirement"] for t in tx[:2]) < dma["inbound"]["last_reply"] <
            owner["first_offer"] <= owner["conversion"] < owner["last_return"] < packed and
            drained < tx[2]["retirement"] < dma["outbound"]["last_reply"] < dma["tag"] ==
            ext["end"], "retirement")
    edges = [start, dma["inbound"]["last_reply"], packed, acc["start"], acc["done"], drained, dma["tag"]]
    spans = [b-a for a, b in zip(edges, edges[1:])]
    require(min(spans) > 0 and start == ext["start"] and
            encode(dict(zip(PHASES, spans, strict=True))) == encode(v["phases"]) and
            sum(spans) == ext["elapsed"] == v["elapsed"] == ext["end"] - start, "charged phases")
    if "issue" in v:
        issue = v["issue"]
        require(issue["mode"] == 1 and issue["markers"] == owner["markers"] and
                issue["elf_sha256"] == spec["elf_sha256"] and
                issue["load_sha256"] == spec["load_sha256"] and
                issue["csr_reads"] == v["csr"]["reads"] and len(issue["harts"]) == 2 and
                all(h["sha256"] == files[k] and ext["end"] < h["wfi"] <= v["shutdown"]["end"]
                    for k, h in zip(HARTS, issue["harts"], strict=True)), "hart witness")


def observation(row, obs, files, old, historical, spec, layout):
    name, arm, gap, traced, fault = row
    v, ports = obs["result"], obs["ports"]
    owner, ext = v["owner"], v["external"]
    keys = LOGS | {"sim.txt", "status", "host.bin", "final.bin"}
    if not fault:
        keys |= {"expected.bin", "packed.bin"}
    if traced:
        keys |= set(HARTS)
    require(set(files) == keys and all(re.fullmatch("[0-9a-f]{64}", h) for h in files.values()) and
            files["status"] == sha256(b"3\n" if fault else b"0\n").hexdigest(), "file inventory")
    require(v["mode"] == ext["mode"] == spec["descriptor"] == 1 and
            v["gap"] == ext["gap"] == gap and v["fault"] == fault and
            traced == ("issue" in v) and v["load_sha256"] == spec["load_sha256"], "job label")
    for direction, count in (("read", 2112), ("write", 256)):
        require(ports["arm"] == arm and ports[direction + "_stalls"] == 0 and
                all(ports[direction + k] == (0 if fault else count)
                    for k in ("_offers", "_grants", "_replies")), "port witness")
    c = owner["counts"]
    require(c["reads"] == 2080 and c["writes"] == 2112 and c["returns"] == 4192 and
            c["stalls"] == 0 and c["per_hart"] == [0, 0], "packer")
    quiet = traffic(v, files, spec)
    key = reference(row).replace("-" + arm, "-1")
    baseline = old["observations"][key]
    require(all(files[k] == historical[key][k] for k in ("host.bin", "final.bin")), "host image")
    if fault:
        require(owner["fault_stripe"] == int(fault == "last") and owner["pack_status"] == 7 and
                v["error"] == 3 and v["csr"]["tile"] is None and
                not {"elapsed", "phases", "accelerator", "banks"} & v.keys() and
                encode(v) == encode(baseline), "illegal control")
    else:
        timed(v, arm, files, spec, layout)
        require(setup(v) == setup(baseline), "common setup")
    if arm == "S":
        require(encode(v) == encode(baseline) and files == historical[key], "S history")
    return quiet


def parity(observations, files):
    for arm in ARMS:
        for g in (0, 16):
            key, ref = f"trace-{g}-{arm}", f"gap-{g}-{arm}-0"
            item = observations[key]
            actual = {k: v for k, v in item["result"].items() if k != "issue"}
            require(encode(dict(item, result=actual)) == encode(observations[ref]) and
                    all(files[key][p] == h for p, h in files[ref].items() if p != "sim.txt"),
                    "tracing drift")
        k, ref = f"gap-1-{arm}-0", f"gap-0-{arm}-0"
        item = observations[k]
        v = item["result"]
        actual = dict(v, gap=0, external=dict(v["external"], gap=0))
        require(encode(dict(item, result=actual)) == encode(observations[ref]) and
                all(files[k][p] == h for p, h in files[ref].items() if p != "logs/wn_wide.trace"),
                "bypass drift")


def decision(times):
    keys = [(lab, g, r) for lab in LABS for g in GAPS for r in (0, 1)]
    require(set(times) == set(keys), "incomplete timing matrix")
    cycles = []
    for lab, g, r in keys:
        values = times[lab, g, r]
        require(len(values) == 3 and all(type(v) is int and 0 < v < 5_000_000 for v in values),
                "invalid cycles")
        require(values == times["01", g, 0] and (g != 1 or values == times["01", 0, 0]),
                "lab, reset or bypass drift")
        d, c, s = values
        cycles.append(dict(lab=lab, gap=g, rep=r, D=d, C=c, S=s,
                           stream_minus_direct=s-d, stream_minus_chain=s-c,
                           direct_minus_chain=d-c, within_stream=100*c <= 102*s,
                           beats_blocking=100*c <= 90*d))
    primary = [p["within_stream"] and p["beats_blocking"] for p in cycles if p["gap"] == 4]
    require(len(primary) == 4, "primary count")
    return ("SUPPORTED_IN_TIER" if all(primary) else "FALSIFIED"), cycles


def check(data, bundle):
    """Check the published files, including the exact seals after semantic checks."""
    spec, old, historical, layout = history(bundle["inputs"], data["registration"])
    obs, files, runs = data["observations"], bundle["files"], bundle["runs"]
    jobs = list(rows())
    require(set(obs) == set(files) == {reference(j) for j in jobs} and
            set(data["jobs"]) == {j[0] for j in jobs} and len(runs) == 72, "matrix inventory")
    quiet = [observation(j, obs[reference(j)], files[reference(j)], old, historical, spec, layout)
             for j in jobs if j[0] == reference(j)]
    parity(obs, files)
    timings = {}
    schedule = [(lab, job) for lab in LABS for job in jobs]
    for run, (lab, job) in zip(runs, schedule, strict=True):
        name, arm, gap, traced, fault = job
        ref = reference(job)
        result = obs[ref]["result"]
        item = dict(job=job, files=files[ref], result=result)
        if arm == "S":
            legacy = [name.replace("-S", "-1"), 1, gap, traced, fault]
            require(commitment(dict(item, job=legacy)) == old["jobs"][legacy[0]], "S job")
        require(commitment(item) == data["jobs"][name], "job commitment")
        actual = commitment(dict(item, lab=lab, ports=obs[ref]["ports"]))
        require(run == dict(lab=lab, name=name, sha256=actual), "run order or lab commitment")
        if not traced and not fault:
            timings.setdefault((lab, gap, int(name[-1])), {})[arm] = result["elapsed"]
    grid = {key: tuple(triplet[a] for a in ARMS) for key, triplet in timings.items()}
    outcome, cycles = decision(grid)
    require(encode(data["cycles"]) == encode(cycles) and data["outcome"] == outcome, "decision")
    require(commitment(data) == VERIFIED and commitment(bundle) == FILES, "publication drift")
    return dict(outcome=outcome, runs=len(runs), min_quiet=min(quiet),
                primary_triplets=sum(1 for row in cycles if row["gap"] == 4),
                cycles=[row for row in cycles if row["lab"] == "01" and row["rep"] == 0],
                primary_phases={a: obs[f"gap-4-{a}-0"]["result"]["phases"] for a in ARMS})


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(check(read(HERE / "verified.json", VERIFIED),
                                        read(HERE / "files.json", FILES))))
