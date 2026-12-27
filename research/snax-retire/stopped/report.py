"""Replay the retained EXP-071 stop. Never launch a model or score a comparison."""

import argparse
from contextlib import redirect_stderr
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import batch
import compare
import measure
from external import banks
from external.trace import require


STOP = 13
LABEL = "gap-4-0-1"
ERROR = "missing final bank return"
ORDER = "ecd2b359447db8dd836d0608c69e4a47b9f7ae80475ca73104391001dd6851db"
PORTABLE = "b27891e23727e37442736aa12688a24f1c110a37501c27b2975ac07c4315364b"


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def binding(first, second):
    pair = compare.bind(first, second, freeze=False)
    measure.receipt(first[0] / "retire-started.json", pair["first"], False)
    marker = second[0] / "retire-started.json"
    require(not marker.is_symlink() and not marker.exists(), "second launch marker")
    require({p.name for p in second[2].iterdir()} == {"frozen.json"}, "second capture changed")
    return pair


def observations(out):
    """Exclude only checkout-dependent paths and receipts checked by the frozen verifier."""
    require(digest(batch.JOBS) == ORDER and batch.JOBS[STOP][0] == LABEL, "changed order")
    jobs = batch.JOBS[:STOP+1]
    require({p.name for p in out.iterdir()} == {j[0] for j in jobs} | {"frozen.json"},
            "unexpected first capture shape")
    groups = {}
    for name, _, _, traced in jobs:
        run = out / name
        files = batch.inventory(run, name == "illegal", traced)
        expected = {s.partition("/")[0] for s in files}
        if name != LABEL:
            expected.add("receipt.json")
        require({p.name for p in run.iterdir()} == expected, "unexpected trial shape")
        files.pop("logs/.rtlbinary")
        groups[name] = digest(files)
    require(digest(groups) == PORTABLE, "different raw observations")
    return groups


def replay(first):
    progress = StringIO()
    try:
        with redirect_stderr(progress):
            batch.matrix(*first, "verify")
    except ValueError as exc:
        frames = [f for f, _ in traceback.walk_tb(exc.__traceback__)]
        path = (batch.matrix, batch.trial, batch.observe.check, banks.check, banks.events, require)
        if str(exc) != ERROR or [f.f_code for f in frames[1:]] != [fn.__code__ for fn in path]:
            raise
        require(frames[2].f_locals["job"] == batch.JOBS[STOP], "wrong failed job")
    else:
        raise ValueError("expected frozen bank verifier rejection")
    names = [job[0] for job in batch.JOBS[:STOP]]
    require(progress.getvalue() == "".join(f"verified {name}\n" for name in names),
            "unexpected verified prefix")
    return names


def witness(logs):
    """Cross-check the terminal observation independently of the verifier exception."""
    narrow = (logs / "wn_narrow.trace").read_bytes().splitlines()
    watched = [line for line in narrow if line.startswith(b"REQ ") and
               line.split()[5] in (b"000081000040", b"000080002e00")]
    require(watched == [
        b"REQ 117137 1 1 1 000081000040 0f 0000000051a70001 0000000000000000",
        b"REQ 117295 1 1 1 000080002e00 0f 0000000000000001 0000000000000000",
    ] and narrow[-1] == watched[-1], "different success tag or tohost")

    pending = {}
    rows = (logs / "wn_banks.trace").read_bytes().splitlines()
    require(rows[-2:] == [b"B 117299 25 507 0 0f 0000000000000000", b"END 117299"],
            "different final read or footer")
    for row in rows[:-1]:
        kind, edge, *fields = row.split()
        if kind == b"B":
            bank, address, write = map(int, fields[:3])
            require(bank not in pending, "unreturned earlier read")
            if not write:
                pending[bank] = (int(edge)+1, address)
        elif kind == b"D":
            due = pending.pop(int(fields[0]), None)
            require(due and due[0] == int(edge), "unexpected or late bank response")
        else:
            require(kind in (b"RESET", b"M"), "unexpected bank event")
    require(pending == {25: (117300, 507)}, "unexpected pending reads")
    return dict(tag=117137, tohost=117295, last_edge=117299, bank=25, row=507,
                byte_enable="0f", return_due=117300)


def check(first, second):
    require(not any(p.is_symlink() for p in (*first, *second)), "linked input")
    first, second = [tuple(p.resolve(strict=True) for p in row) for row in (first, second)]
    pair = binding(first, second)
    groups = observations(first[2])
    verified = replay(first)
    terminal = witness(first[2] / LABEL / "logs")
    require(binding(first, second) == pair and observations(first[2]) == groups, "capture changed")
    return dict(outcome="INCONCLUSIVE", stopped_at=LABEL, reason=ERROR, verified=verified,
                second_launched=False, witness=terminal, observations=groups,
                portable_sha256=digest(groups))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("--first", "--second"):
        parser.add_argument(flag, type=Path, nargs=3, metavar=("WORK", "CHECKS", "OUT"), required=True)
    print(json.dumps(check(**vars(parser.parse_args())), sort_keys=True, separators=(",", ":")))
