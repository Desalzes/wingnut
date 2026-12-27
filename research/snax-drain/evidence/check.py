"""Recompute the EXP-072 arithmetic and check the portable observations.

The full capture verifier is campaign.py. These checks need neither a
toolchain nor the local build directories, and cannot authenticate raw traces.
"""

from hashlib import sha256
import json
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
GAPS = (0, 1, 4, 16)
PHASES = {"ingress", "conversion", "configuration", "mover", "poll_tail", "egress"}
RETURN = dict(bank=25, row=507, edge=117300, data="0000000000000000")
SHA256 = "655d363783b11133d977abb750f3c8279719e3f390b2a4d8bad0d228ede78acb"


def require(ok, what):
    if not ok:
        raise ValueError(what)


def endpoints(data):
    names = {"illegal", *(f"trace-{g}-{m}" for g in (0, 16) for m in (0, 1))}
    names.update(f"gap-{g}-{m}-{n}" for g in GAPS for m in (0, 1) for n in (1, 2))
    require(set(data["jobs"]) == set(data["shutdown"]) == names, "job set")
    require(all(re.fullmatch("[0-9a-f]{64}", x) for x in data["jobs"].values()), "job digest")
    old = json.loads((HERE.parents[1]/"snax-retire/evidence/stopped.json").read_bytes())
    prior = data["historical"]
    require(len(prior) == 14 and {k:v["sha256"] for k,v in prior.items()} == old["observations"],
            "historical digests")
    stop = old["stopped_at"]
    require({k:v["bank_return"] for k,v in prior.items() if v["bank_return"] is not None}
            == {stop: RETURN}, "historical return")
    terminal = data["shutdown"][stop]
    require(terminal["poll"] == old["witness"]["last_edge"] == RETURN["edge"] - 1 and
            terminal["runtime"]["post_poll_returns"][0] ==
            [RETURN["edge"], RETURN["bank"], 8 * (32 * RETURN["row"] + RETURN["bank"]), 0],
            "missing bank 25 response")
    quiet = []
    for row in data["shutdown"].values():
        require(row["end"] == row["poll"] + 100 and
                set(row["last"]) == {"wn", "wn_banks", "wn_dma", "wn_csr", "wn_narrow", "wn_wide"},
                "observation interval")
        quiet.append(row["end"] - max(row["last"].values()))
    require(min(quiet) >= 16, "late activity")
    return min(quiet)


def check(data):
    quiet = endpoints(data)
    rows = data["observations"]
    require([(r["gap"], r["mode"]) for r in rows] == [(g,m) for g in GAPS for m in (0,1)],
            "observation order")
    by_gap = {(r["gap"],r["mode"]):r for r in rows}
    for (g, m), r in by_gap.items():
        phases = r["phases"]
        require(set(phases) == PHASES and all(type(t) is int and t > 0 for t in phases.values())
                and sum(phases.values()) == r["cycles"], "phase sum")
        require(r["max_owed"] == (1, 8)[m] and r["reads"]["full_bursts"] == 64
                and sum(n for t,n in r["reads"]["grant_to_take"]) == 2112
                and (r["payload"]["reads"], r["payload"]["writes"]) == (260, 32), "traffic")
        send = r["outbound"]
        shutdown = [data["shutdown"][f"gap-{g}-{m}-{n}"] for n in (1,2)]
        require(shutdown[0] == shutdown[1], "reset mismatch")
        require(r["inbound"]["target"] == 3 and send["poll"]["target"] == 4
                and send["last_w"] <= send["last_commit"] < send["response"] < send["completed"]
                <= send["poll"]["last_reply"] < send["tag"] < shutdown[0]["poll"], "retirement")
    pairs = []
    for g in GAPS:
        a, b = (by_gap[g,m] for m in (0,1))
        require(a["outbound"]["tag"] - a["cycles"] == b["outbound"]["tag"] - b["cycles"],
                "different start markers")
        pairs.extend(dict(gap=g, rep=n, demand=a["cycles"], stream=b["cycles"]) for n in (1,2))
    require(pairs == data["cycles"] and all(by_gap[0,m]["cycles"] == by_gap[1,m]["cycles"]
                                            for m in (0,1)), "reset, parity or pairing")
    primary = [p for p in pairs if p["gap"] == 4]
    passed = all(100*p["stream"] <= 90*p["demand"] for p in primary)
    require(data["outcome"] == ("SUPPORTED_IN_TIER" if passed else "FALSIFIED"), "decision")
    return dict(quiet_edges=quiet, primary=primary, outcome=data["outcome"])


if __name__ == "__main__":
    raw = (HERE/"verified.json").read_bytes()
    report = check(json.loads(raw))
    require(sha256(raw).hexdigest() == SHA256, "changed archive")
    print(json.dumps(report, sort_keys=True))
