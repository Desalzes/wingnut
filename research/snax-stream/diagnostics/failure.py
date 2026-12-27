"""Reproduce the EXP-070 stop. This reader cannot accept a timed result."""

import argparse
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import sys
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import identity
import measure
from diagnostics import visibility
from external import trace
from external.trace import require

LABEL = "gap-16-0-1"
ERROR = "payload outside job at 120759"
PORTABLE = "a6e0195bc7b426c23c7dc7210acd9e5784eacce94b46edbf51d4fd79dfbd6d23"
STOP = 15


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def shape(batch):
    names = [job[0] for job in measure.JOBS]
    require(len(names) == 19 and names[STOP] == LABEL, "changed job order")
    require({p.name for p in batch.iterdir()} == set(names[:STOP+1]) | {"frozen.json"},
            "expected an incomplete matrix with no summary")
    last = batch / LABEL
    files = measure.raw_files(last, False, False)
    require({p.name for p in last.iterdir()} == {p.split("/")[0] for p in files},
            "unexpected file or receipt on failed trial")
    return names


def inventory(batch, names):
    # The program path and receipts bind the local checkout. The regular reader
    # verifies them in place. Only raw location-independent observations go here.
    results = {}
    for name, mode, gap, traced in measure.JOBS[:STOP+1]:
        files = measure.raw_files(batch / name, name == "illegal", traced)
        files.pop("logs/.rtlbinary")
        results[name] = digest(files)
    require(list(results) == names[:STOP+1] and digest(results) == PORTABLE,
            "observations differ from the stopped batch")
    return results


def replay(work, checks, batch, names):
    stdout = StringIO()
    try:
        with redirect_stdout(stdout):
            measure.matrix(work, checks, batch, "verify")
    except ValueError as error:
        frame = traceback.extract_tb(error.__traceback__)[-2:]
        if str(error) != ERROR or [f.name for f in frame] != ["wide", "require"] or not all(
                Path(f.filename).resolve() == Path(trace.__file__).resolve() for f in frame):
            raise
    else:
        raise ValueError("verifier did not reject the failed job")
    require(stdout.getvalue().splitlines() == [f"verified {name}" for name in names[:STOP]],
            "unexpected verified prefix")


def check(work, checks, batch):
    work, checks, batch = (p.resolve(strict=True) for p in (work, checks, batch))
    names = shape(batch)
    groups = inventory(batch, names)
    replay(work, checks, batch, names)
    witness = visibility.check(batch / LABEL)
    frozen = measure.freeze(work, checks)
    measure.receipt(batch / "frozen.json", frozen, False)
    require(shape(batch) == names and inventory(batch, names) == groups, "capture changed")
    return dict(outcome="INCONCLUSIVE", stopped_at=LABEL, reason=ERROR, verified=names[:STOP],
                unattempted=names[STOP+1:], witness=witness, observations=groups,
                portable_sha256=digest(groups), frozen_sha256=identity.digest(batch / "frozen.json"),
                model_sha256=frozen["hardware"]["model_sha256"],
                load_sha256=frozen["hardware"]["load_sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("work", "checks", "batch"):
        parser.add_argument(key, type=Path)
    print(json.dumps(check(**vars(parser.parse_args())), indent=2, sort_keys=True))
