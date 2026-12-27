"""Check the EXP-074 publication without a simulator. No claim of raw trace validation."""

from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from collect import encode, read, require

VERIFIED = "c104bebeac52dff827c254f212b28b315a36b3ca0846d194c52f1d441ddcfa6f"
FILES = "f477214c85693a98e6b8201fced93272bfcf3c4af602ddea8a0b6b5856f3c79a"
PROTOCOL = "d59db85227a8a67f367ced4e1222addfa4992df4989a7ea35f328d132cf78a5c"
GAPS = (0, 1, 4, 16)
PHASES = ("ingress", "conversion_and_sync", "configuration", "mover", "poll_tail", "egress")
HARTS = {f"logs/trace_chip_00_hart_{m:05}.dasm" for m in (0, 1)}


def rows():
    for fault in ("first", "last"):
        for m in (0, 1):
            yield [f"illegal-{fault}-{m}", m, 0, False, fault]
    for g in (0, 16):
        for m in (0, 1):
            yield [f"trace-{g}-{m}", m, g, True, None]
    for g in GAPS:
        for m, r in ((0, 0), (1, 0), (1, 1), (0, 1)):
            yield [f"gap-{g}-{m}-{r}", m, g, False, None]


def observation(row, v, files, spec):
    name, mode, gap, traced, fault = row
    ext, traffic, owner = v["external"], v["traffic"], v["owner"]
    shutdown, dma = v["shutdown"], v["retirement"]
    names = {"host.bin", "final.bin", "status", "sim.txt"} | {
        "logs/wn" + s + ".trace" for s in ("", "_banks", "_csr", "_dma", "_narrow", "_owners", "_wide")}
    if not fault:
        names |= {"expected.bin", "packed.bin"}
    if traced:
        names |= HARTS
    require(set(files) == names and all(re.fullmatch("[0-9a-f]{64}", h) for h in files.values())
            and traffic["final_sha256"] == files["final.bin"], "file inventory")
    require((v["mode"], ext["mode"], v["gap"], ext["gap"], v["fault"]) ==
            (mode, mode, gap, gap, fault) and traced == ("issue" in v) and
            v["load_sha256"] == spec["load_sha256"], "job label")
    # Observed lag is a property of this capture, not a new condition in the protocol.
    tail = traffic["image"]["tail"]
    require(traffic["image"]["lookahead"] == 1 and [a for _, a in tail] ==
            [0x80002D00, 0x80002D20, 0x80002D40] and
            ext["end"] < traffic["tohost"] == tail[2][0] - 1 < shutdown["poll"] and
            tail[0][0] < tail[1][0] < tail[2][0] == ext["wide"]["last_event"], "image tail")
    quiet = shutdown["end"] - max(shutdown["last"].values())
    require(shutdown["end"] - shutdown["poll"] == spec["drain_edges"] and
            quiet >= spec["quiet_edges"] and shutdown["last"]["wn_wide"] == tail[-1][0], "drain")
    p = ext["payload"]
    require(p == traffic["charged"]["payload"] and
            (p["reads"], p["writes"], p["write_bytes"]) == (260, 0 if fault else 32, 0 if fault else 2048)
            and p["stalls"] == p["read_stalls"] + p["write_stalls"], "payload")
    c = owner["counts"]
    require((c["reads"], c["writes"], c["per_hart"]) ==
            ((2080, 2112, [0, 0]) if mode else (4160, 16512, [10336, 10336])) and
            c["returns"] == c["reads"] + c["writes"] and c["stalls"] == 0, "conversion counts")
    require(owner["pack_status"] == (7 if fault else 3) * mode, "packer status")
    if fault:
        stripe = int(fault == "last")
        require(owner["stripe_errors"] == ([0, 3] if stripe and not mode else [3, 0]) and
                owner["fault_stripe"] == stripe and v["error"] == 3 and
                owner["markers"] == [ext["start"]] and "elapsed" not in ext and
                not {"elapsed", "phases", "accelerator"} & v.keys() and
                len(dma["retirements"]) == 2 and max(dma["retirements"]) == dma["last_b"] <
                dma["last_reply"] < owner["first_offer"] <= owner["conversion"], "illegal control")
        return quiet

    acc = v["accelerator"]
    require(owner["stripe_errors"] == [0, 0] and owner["fault_stripe"] is None and
            owner["packed_sha256"] == files["packed.bin"] and acc["mode"] == 1 and
            acc["max_owed"] == acc["max_reserved"] == 8 and acc["setup_edges"] == 1024,
            "common tile")
    transfers = dma["transfers"]
    require([(t["id"], t["beats"]) for t in transfers] == [(2, 256), (3, 4), (4, 32)] and
            all(t["last_commit"] <= t["last_b"] == t["retirement"] < t["completed"]
                for t in transfers), "transfer identity")
    inbound, outbound = dma["inbound"], dma["outbound"]
    require(inbound["target"] == 3 and outbound["target"] == 4 and
            max(t["retirement"] for t in transfers[:2]) < inbound["last_reply"] <
            owner["first_offer"] <= owner["conversion"] <= owner["last_return"] < owner["markers"][1] and
            transfers[-1]["retirement"] < outbound["last_reply"] < dma["tag"] == ext["end"],
            "retirement")
    start, packed, drained = owner["markers"]
    require(start == ext["start"] and v["banks"]["markers"] ==
            [[start, 81], [packed, 82], [drained, 83]], "markers")
    edges = [start, inbound["last_reply"], packed, acc["start"], acc["done"], drained, dma["tag"]]
    spans = [right - left for left, right in zip(edges, edges[1:])]
    require(min(spans) > 0 and dict(zip(PHASES, spans, strict=True)) == v["phases"] and
            sum(spans) == ext["end"] - start == ext["elapsed"] == v["elapsed"] and
            type(v["elapsed"]) is int and v["elapsed"] < 5_000_000, "phase accounting")
    if traced:
        issue = v["issue"]
        require(issue["elf_sha256"] == spec["elf_sha256"] and issue["load_sha256"] ==
                spec["load_sha256"] and len(issue["harts"]) == 2 and
                all(ext["end"] < h["wfi"] <= shutdown["end"] and h["sha256"] == files[p]
                    for p, h in zip(sorted(HARTS), issue["harts"], strict=True)), "hart exit")
    return quiet


def compare(timings):
    require(set(timings) == {(lab, g, r) for lab in ("01", "02") for g in GAPS for r in (0, 1)}
            and all(len(pair) == 2 and all(type(x) is int and 0 < x < 5_000_000 for x in pair)
                    for pair in timings.values()), "incomplete timing grid")
    primary = [pair for (_, g, _), pair in timings.items() if g == 4]
    return "SUPPORTED_IN_TIER" if all(100*h <= 80*s for s, h in primary) else "FALSIFIED"


def check(data, files):
    spec = json.loads((HERE.parent / "protocol.json").read_bytes())
    history = HERE.parents[1] / "snax-pack-report/stopped.json"
    require(sha256((HERE.parent / "protocol.json").read_bytes()).hexdigest() == PROTOCOL and
            spec["converter_primary_fraction"] == [80, 100] and spec["primary_gap"] == 4 and
            data["pair"] == dict(history=spec["prior_report_sha256"], jobs=24,
                                 registration=PROTOCOL), "binding")
    require(files["illegal-first-0"] == read(history, spec["prior_report_sha256"])["files"],
            "historical witness")
    obs = data["observations"]
    keys = {n for n, *_ in rows() if not (n.startswith("gap-") and n.endswith("-1"))}
    require(set(files) == set(obs) == keys and set(data["jobs"]) == {row[0] for row in rows()},
            "matrix inventory")
    quiet = []
    for row in rows():
        name, m, g, traced, fault = row
        key = f"gap-{g}-{m}-0" if name.startswith("gap-") else name
        v = obs[key]
        quiet.append(observation(row, v, files[key], spec))
        item = dict(files=files[key], job=row, result=v)
        require(sha256(encode(item)).hexdigest() == data["jobs"][name], "job commitment")
        if traced:
            ref = f"gap-{g}-{m}-0"
            require({k: x for k, x in v.items() if k != "issue"} == obs[ref] and
                    all(files[key][p] == h for p, h in files[ref].items() if p != "sim.txt"),
                    "instrumentation drift")
    parent = HERE.parents[1] / "snax-pack/protocol.json"
    require(sha256(parent.read_bytes()).hexdigest() == spec["prior_protocol_sha256"], "parent protocol")
    layout = json.loads(parent.read_bytes())["layout"]
    require(all(v["packed.bin"] == layout["packed"]["sha256"] and
                v["expected.bin"] == layout["y"]["sha256"]
                for v in files.values() if "packed.bin" in v), "operand drift")
    for mode in (0, 1):
        zero, one = (f"gap-{g}-{mode}-0" for g in (0, 1))
        normalized = dict(obs[one], gap=0, external=dict(obs[one]["external"], gap=0))
        require(encode(normalized) == encode(obs[zero]) and all(
            files[one][p] == h for p, h in files[zero].items() if p != "logs/wn_wide.trace"),
            "bypass drift")
    timings = {(i, g, r): tuple(obs[f"gap-{g}-{m}-0"]["elapsed"] for m in (0, 1))
               for i in ("01", "02") for g in GAPS for r in (0, 1)}
    pairs = [dict(lab=i, gap=g, rep=r, software=s, hardware=h)
             for (i, g, r), (s, h) in timings.items()]
    decision = compare(timings)
    require(timings["01", 0, 0] == timings["01", 1, 0] and encode(data["cycles"]) == encode(pairs)
            and decision == data["outcome"], "decision or timing drift")
    a, b = [obs[f"gap-4-{m}-0"]["phases"] for m in (0, 1)]
    return dict(outcome=decision, min_quiet=min(quiet),
                software_hardware={str(g): timings["01", g, 0] for g in GAPS},
                saved_by_phase={p: a[p] - b[p] for p in PHASES})


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(check(read(HERE / "verified.json", VERIFIED),
                                        read(HERE / "files.json", FILES))))
