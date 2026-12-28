"""Compare capsule submissions against the base revision on identical holdout instances.

Run from repository root, e.g.:
 python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .runner import evaluate_capsule, meets_improvement_threshold

SEEDED_CAPSULES = ("CAP-002", "CAP-003", "CAP-006")
PUBLISHED_OFFSETS = (1, 77)


def _resolve_base_ref(ref: str) -> str:
    """Pin every lookup and result row to one commit or fixture tree, peeling tags."""
    return subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{}}"], text=True
    ).strip()


def _base_file(ref: str, path: str) -> bytes:
    return subprocess.check_output(["git", "show", f"{ref}:{path}"])


def _legacy_base(ref: str) -> bool:
    """Only the old inline grader can use the checkout's referees for both sides."""
    paths = subprocess.check_output([
        "git", "ls-tree", "-rz", "--name-only", "--full-tree", ref, "--",
        "wingnut_bench/_referee.py", "capsules",
    ]).split(b"\0")
    if b"wingnut_bench/_referee.py" in paths or any(p.endswith(b"/referee.py") for p in paths):
        return False
    runner = _base_file(ref, "wingnut_bench/runner.py")
    return b"def _verify_and_score_cap002(" in runner and b"def _verify_and_score_cap003(" in runner


def _base_files(ref: str, folder: str) -> list[str]:
    """List regular files recursively, preserving Git paths without quoting."""
    out = subprocess.check_output(["git", "ls-tree", "-rz", f"{ref}:{folder}"])
    names = []
    for entry in out.split(b"\0"):
        if not entry:
            continue
        metadata, raw_path = entry.split(b"\t", 1)
        mode, kind, _ = metadata.split()
        name = os.fsdecode(raw_path)
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            raise ValueError(f"Unsupported base capsule entry: {name!r}")
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError(f"Invalid base capsule path: {name!r}")
        names.append(name)
    return names


def _file_sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def compare_holdouts(root: Path, base_ref: str, offsets: list[int]) -> list[dict]:
    """Score each candidate and its base submission on the same seeded instance."""
    base_ref = _resolve_base_ref(base_ref)
    results = []
    for capsule in SEEDED_CAPSULES:
        # Use the complete base capsule and compare same-seed scores independently
        # of the public champion.
        with tempfile.TemporaryDirectory(prefix="wingnut-holdout-") as tmp:
            baseline_dir = Path(tmp) / "capsules" / capsule
            baseline_dir.mkdir(parents=True)
            for name in _base_files(base_ref, f"capsules/{capsule}"):
                target = baseline_dir / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(_base_file(base_ref, f"capsules/{capsule}/{name}"))
            if not (baseline_dir / "referee.py").exists():
                if not _legacy_base(base_ref):
                    raise ValueError(f"Base {base_ref} lacks {capsule}/referee.py after referee migration")
                print(f"Legacy base {base_ref}: using checkout referee for {capsule}", file=sys.stderr)
                shutil.copyfile(root / "capsules" / capsule / "referee.py", baseline_dir / "referee.py")
            referees = [_file_sha256(folder / "referee.py")
                        for folder in (baseline_dir, root / "capsules" / capsule)]
            for offset in offsets:
                if offset == 0:
                    raise ValueError("Holdout offsets must be nonzero")
                baseline = evaluate_capsule(capsule, tmp, holdout_seed_offset=offset)
                candidate = evaluate_capsule(capsule, root, holdout_seed_offset=offset)
                # A score from an unsandboxed run is not a verified one, so the gate
                # refuses to compare it rather than let it through on its number.
                for label, scored in (("baseline", baseline), ("candidate", candidate)):
                    if not scored.get("containment", {}).get("enforced"):
                        raise ValueError(
                            f"{capsule} {label} at offset {offset} was not scored under containment; "
                            "the holdout gate refuses unsandboxed results"
                        )
                base_score = baseline["candidate_score"]
                score = candidate["candidate_score"]
                if base_score <= 0:
                    raise ValueError("Baseline score must be positive")
                improvement = (base_score - score) / base_score
                passes = meets_improvement_threshold(base_score, score, lower_is_better=True)
                results.append({
                    "capsule_id": capsule,
                    "offset": offset,
                    "base_ref": base_ref,
                    "containment_enforced": True,
                    "baseline_submission_sha256": baseline["submission_sha256"],
                    "candidate_submission_sha256": candidate["submission_sha256"],
                    "baseline_referee_sha256": referees[0],
                    "candidate_referee_sha256": referees[1],
                    "baseline_score": base_score,
                    "candidate_score": score,
                    "relative_improvement_pct": round(100 * improvement, 3),
                    "status": ("VERIFIED_IMPROVEMENT" if passes
                               else "MATCHES_BASELINE" if abs(improvement) <= 1e-9
                               else "MARGINAL_GAIN_BELOW_2PCT_THRESHOLD" if improvement > 0
                               else "REGRESSION_VS_BASELINE"),
                })
    return results


def _check_coverage(root: Path, results: list[dict], offsets: list[int]) -> None:
    """Require a complete comparison and bind any EPFL win to the public source."""
    expected = {(capsule, offset) for capsule in SEEDED_CAPSULES for offset in offsets}
    actual = {(r["capsule_id"], r["offset"]) for r in results}
    if not offsets or len(set(offsets)) != len(offsets) or actual != expected or len(results) != len(expected):
        raise ValueError("incomplete or duplicate same-seed comparison rows")

    epfl = [r for r in results if r["capsule_id"] == "CAP-006"]
    sources = {(r["baseline_submission_sha256"], r["candidate_submission_sha256"]) for r in epfl}
    if len(sources) != 1:
        raise ValueError("CAP-006 source changed between comparisons")
    baseline, candidate = sources.pop()
    if baseline == candidate:
        return
    if not set(PUBLISHED_OFFSETS).issubset(offsets):
        raise ValueError("a CAP-006 change requires both published offsets")

    public = evaluate_capsule("CAP-006", root)
    if not public.get("containment", {}).get("enforced"):
        raise ValueError("CAP-006 public evaluation lacks containment")
    if public["submission_sha256"] != candidate:
        raise ValueError("CAP-006 public and paired sources differ")
    if public["status"] != "VERIFIED_IMPROVEMENT":
        raise ValueError("CAP-006 change must also improve the public score by at least 2%")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-ref", default="origin/main",
        help="Trusted Git revision. The scorer imports base referees outside the sandbox.",
    )
    parser.add_argument("--offsets", nargs="+", type=int, default=list(PUBLISHED_OFFSETS))
    args = parser.parse_args()
    root = Path(".").resolve()
    results = compare_holdouts(root, args.base_ref, args.offsets)
    print(json.dumps(results, indent=2))
    try:
        _check_coverage(root, results, args.offsets)
    except ValueError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    # No changed submission should get a free pass on any tested seed.
    # A genuine candidate must improve >=2% on every selected holdout.
    for item in results:
        if item["baseline_submission_sha256"] != item["candidate_submission_sha256"]:
            if item["status"] != "VERIFIED_IMPROVEMENT":
                print(f"FAIL: {item['capsule_id']} offset {item['offset']}: {item['status']}", file=sys.stderr)
                return 1
        elif item["status"] != "MATCHES_BASELINE":
            graders = (item.get("baseline_referee_sha256"), item.get("candidate_referee_sha256"))
            if all(graders) and graders[0] != graders[1]:
                # A grader correction can rescore identical source. It wins nothing here.
                print(f"NOTE: {item['capsule_id']} offset {item['offset']}: the changed referee rescored "
                      "the unchanged submission. Maintainer review required.", file=sys.stderr)
                continue
            print(f"FAIL: unchanged {item['capsule_id']} mis-scored", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
