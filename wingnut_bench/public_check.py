"""Check public wins for changed open submissions from a trusted checkout root.

Use a reviewed full base commit. The current scorer and any checkout referees
are trusted. The base supplies data only, plus a contained source with --require-base-gain. A zero exit can mean no open source
changed. No paired checks run here. CAP-006 is outside this check.
"""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from . import _seccomp
from .errors import CapsuleEvaluationError, E_WORKER_CRASH
from .runner import UNSAFE_NO_SANDBOX_ENV, evaluate_capsule, meets_improvement_threshold

OPEN_CAPSULES = ("CAP-001", "CAP-002", "CAP-003")


def _git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], stderr=subprocess.PIPE)


def _base_blob(base, path):
    entry = _git("ls-tree", "--full-tree", base, "--", path)
    if not entry.startswith((b"100644 blob ", b"100755 blob ")):
        raise ValueError(f"missing or nonregular base file: {path}")
    return _git("cat-file", "blob", f"{base}:{path.as_posix()}")


def _read(path):
    if any(p.is_symlink() for p in (*path.parents, path)) or not path.is_file():
        raise ValueError(f"missing or nonregular checkout file: {path}")
    return path.read_bytes()


def _positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def _check_source(path, data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"invalid UTF-8 in {path}") from exc
    if not text.strip() or "\x00" in text:
        raise ValueError(f"invalid source: {path}")


def _verify(name, digest, champion, record):
    if not isinstance(record, dict) or record.get("capsule_id") != name:
        raise ValueError(f"{name}: incorrect public result")
    containment = record.get("containment")
    if not isinstance(containment, dict) or containment.get("enforced") is not True:
        raise ValueError(f"{name}: missing public containment")
    if record.get("submission_sha256") != digest:
        raise ValueError(f"{name}: scored source differs from submission.py")
    if record.get("status") != "VERIFIED_IMPROVEMENT":
        raise ValueError(f"{name}: public win required, got {record.get('status')!r}")
    # The scorer owns the threshold. Reject an inconsistent score direction.
    score = record.get("candidate_score")
    if (not _positive(score) or not _positive(record.get("champion_score"))
            or record["champion_score"] != champion or score >= champion):
        raise ValueError(f"{name}: inconsistent public scores")
    return score


def _score_base(name, original):
    """Score the base source with the checkout's referee and metadata, under containment."""
    with tempfile.TemporaryDirectory(prefix="wingnut-public-") as tmp:
        folder = Path(tmp) / "capsules" / name
        folder.mkdir(parents=True)
        for item in ("capsule.json", "referee.py"):
            source = Path("capsules") / name / item
            if item == "capsule.json" or source.exists():
                (folder / item).write_bytes(_read(source))
        (folder / "submission.py").write_bytes(original)
        record = evaluate_capsule(name, Path(tmp))
    if (record.get("containment") or {}).get("enforced") is not True:
        raise ValueError(f"{name}: missing base containment")
    if record.get("submission_sha256") != hashlib.sha256(original).hexdigest():
        raise ValueError(f"{name}: scored base source differs from the base commit")
    if not _positive(record.get("candidate_score")):
        raise ValueError(f"{name}: invalid base score")
    return record["candidate_score"]


def check_public(base: str, require_base_gain: bool = False) -> dict:
    """Compare actual working files to an exact base. Skip byte-identical sources."""
    if os.environ.get(UNSAFE_NO_SANDBOX_ENV) == "1":
        raise ValueError("public checks require containment")
    if not re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", base):
        raise ValueError("base must be a full Git commit SHA")
    base = base.lower()
    if _git("rev-parse", "--verify", base + "^{commit}").strip() != base.encode():
        raise ValueError("base must identify a commit directly")
    if Path(os.fsdecode(_git("rev-parse", "--show-toplevel").rstrip(b"\n"))) != Path.cwd():
        raise ValueError("run from the trusted repository root")

    files = {}
    rows = []
    for name in OPEN_CAPSULES:
        folder = Path("capsules") / name
        source = folder / "submission.py"
        original = _base_blob(base, source)
        files[source] = current = _read(source)
        _check_source(source, original)
        _check_source(source, current)
        digest = hashlib.sha256(current).hexdigest()
        row = {
            "capsule_id": name,
            "baseline_submission_sha256": hashlib.sha256(original).hexdigest(),
            "candidate_submission_sha256": digest,
            "status": "UNCHANGED",
        }
        if current != original:
            path = folder / "capsule.json"
            files[path] = data = _read(path)
            if data != _base_blob(base, path):
                raise ValueError(f"{path} differs from the base")
            meta = json.loads(data)
            if (not isinstance(meta, dict) or meta.get("capsule_id") != name
                    or meta.get("lower_is_better") is not True or not _positive(meta.get("champion_score"))):
                raise ValueError(f"invalid public metadata: {path}")
            unsupported = _seccomp.unsupported_reason()
            if unsupported:
                raise CapsuleEvaluationError(
                    E_WORKER_CRASH,
                    f"{name}: {unsupported}. Public checks require isolation on Linux x86_64 or aarch64.",
                )
            try:
                record = evaluate_capsule(name, Path.cwd())
            except (SyntaxError, ImportError) as exc:
                raise RuntimeError(f"{name}: trusted scoring code failed to load: {exc}") from exc
            score = _verify(name, digest, meta["champion_score"], record)
            row.update(status=record["status"], containment_enforced=True,
                       champion_score=meta["champion_score"], candidate_score=score)
            if require_base_gain:
                # The record can lag a merged win, so the champion alone is not enough.
                row["base_score"] = base_score = _score_base(name, original)
                if not meets_improvement_threshold(base_score, score, lower_is_better=True):
                    raise ValueError(f"{name}: must beat the base submission by 2%, got {base_score} -> {score}")
        rows.append(row)

    for path, before in files.items():
        if _read(path) != before:
            raise ValueError(f"{path} changed during evaluation")
    return {"scope": "PUBLIC_ONLY", "base_ref": base, "rows": rows}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--base-ref", required=True, help="full SHA of a trusted base commit")
    parser.add_argument("--require-base-gain", action="store_true",
                        help="also require a 2%% gain over the base submission on the public instance")
    args = parser.parse_args(argv)
    try:
        result = check_public(args.base_ref, args.require_base_gain)
    except subprocess.CalledProcessError:
        print("FAIL: cannot read base commit or its files from Git", file=sys.stderr)
        return 1
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
