"""Enforce the registered controls before evaluating complete matched triplets."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from designs import ARMS, GAPS, INDEX, JOBS, REPORT, measure, require, run_pair


def legacy(row):
    """Exact EXP-074 name of the corresponding mode-1 job."""
    _, _, gap, traced, fault = row
    if fault:
        name = f"illegal-{fault}-1"
    elif traced:
        name = f"trace-{gap}-1"
    else:
        name = f"gap-{gap}-1-{row[0][-1]}"
    return name, 1, gap, traced, fault


def setup(result):
    """Common clocks through programming. Poll count and drain can differ."""
    owner = result["owner"]
    same = {k: owner[k] for k in ("counts", "conversion", "first_offer", "last_grant",
                                  "last_return", "start", "stripe_errors", "stripe_last",
                                  "packed_sha256", "fault_stripe", "pack_status")}
    same["markers"] = owner["markers"][:2]
    same["external"] = {k: result["external"][k]
                        for k in ("start", "descriptor", "first_input", "last_input")}
    same["pack"] = result["csr"]["pack"]
    if result["fault"] is None:
        same.update(initial=result["csr"]["tile"]["initial"],
                    start_tile=result["accelerator"]["start"],
                    mode_we=result["accelerator"]["mode_we"],
                    inbound=result["retirement"]["inbound"],
                    transfers=result["retirement"]["transfers"][:2])
    else:
        same.update(terminal=result["external"]["end"], retirement=result["retirement"])
    return measure.encode(same)


def controls(row, runs, other):
    name, arm, gap, traced, fault = row
    current = runs[name]
    result = current["result"]
    require(current["job"] == row and (result["mode"], result["gap"], result["fault"]) ==
            (1, gap, fault) and ("issue" in result) == traced, "mislabeled job")
    ports = current["ports"]
    require(ports["arm"] == arm, "wrong physical witness")
    if fault:
        require(result["error"] == 3 and "elapsed" not in result and "accelerator" not in result
                and all(v == 0 for k, v in ports.items() if k != "arm"), "illegal completion")
    else:
        acc, counts = result["accelerator"], result["owner"]["counts"]
        require((counts["reads"], counts["writes"], acc["setup_edges"], ports["read_grants"],
                 ports["write_grants"]) == (2080, 2112, 1024, 2112, 256), "wrong transfer budget")
        if arm != "S":
            require((acc["read_stalls"], acc["write_stalls"]) ==
                    (ports["read_stalls"], ports["write_stalls"]), "direct stall mismatch")
    old = legacy(row)
    report = json.loads(REPORT.read_bytes())
    if arm == "S":
        require(run_pair.common(dict(current, job=old)) == report["jobs"][old[0]], "S capture drift")
    key = old[0] if traced or fault else f"gap-{gap}-1-0"
    require(setup(result) == setup(report["observations"][key]), "common program or transfer drift")
    if other is not None:
        require(run_pair.common(current) == run_pair.common(other[name]) and
                current["ports"] == other[name]["ports"], "nonmatching labs")
    if fault or traced:
        return
    rep = int(name[-1])
    if rep == 1:
        measure.same_capture(runs[f"gap-{gap}-{arm}-0"], current)
    if gap in (0, 16):
        measure.same_capture(runs[f"trace-{gap}-{arm}"], current, traced=True)
    if gap == 1:
        measure.same_capture(runs[f"gap-0-{arm}-{rep}"], current, parity=True)


def triplet(d, c, s):
    require(all(type(v) is int and 0 < v < 5_000_000 for v in (d, c, s)), "invalid cycles")
    return dict(D=d, C=c, S=s, stream_minus_direct=s-d, stream_minus_chain=s-c,
                direct_minus_chain=d-c, within_stream=100*c <= 102*s,
                beats_blocking=100*c <= 90*d)


def decision(times):
    require(set(times) == {(i, g, a, r) for i in INDEX for g in GAPS for r in (0, 1)
                           for a in ARMS}, "incomplete timing matrix")
    rows = [dict(lab=i, gap=g, rep=r, **triplet(*(times[i, g, a, r] for a in ARMS)))
            for i in INDEX for g in GAPS for r in (0, 1)]
    for g in GAPS:
        for a in ARMS:
            require(len({times[i, g, a, r] for i in INDEX for r in (0, 1)}) == 1, "reset or lab drift")
            if g == 1:
                require(times["01", 0, a, 0] == times["01", 1, a, 0], "bypass drift")
    primary = [p["within_stream"] and p["beats_blocking"] for p in rows if p["gap"] == 4]
    require(len(primary) == 4, "primary triplets")
    return dict(outcome="SUPPORTED_IN_TIER" if all(primary) else "FALSIFIED", cycles=rows)


def report(labs):
    require(set(labs) == set(INDEX) and all(set(runs) == {j[0] for j in JOBS}
            for runs in labs.values()), "missing lab or job")
    times, hashes, details = {}, {}, {}
    for row in JOBS:
        name, arm, gap, traced, fault = row
        for i in INDEX:
            controls(row, labs[i], labs["01"] if i == "02" else None)
            if not fault and not traced:
                times[i, gap, arm, int(name[-1])] = labs[i][name]["result"]["elapsed"]
        first = labs["01"][name]
        hashes[name] = run_pair.common(first)
        if fault or traced or name.endswith("-0"):
            details[name] = dict(result=first["result"], ports=first["ports"])
    return dict(jobs=hashes, observations=details, **decision(times))
