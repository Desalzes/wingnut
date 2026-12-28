"""Compare capsule submissions against the base revision on identical holdout instances.

Run from repository root, e.g.:
 python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .runner import evaluate_capsule, meets_improvement_threshold


def _base_file(ref: str, path: str) -> bytes:
    return subprocess.check_output(["git", "show", f"{ref}:{path}"])


def _base_files(ref: str, folder: str) -> list[str]:
    """Names of the files directly inside a capsule folder at the base revision."""
    out = subprocess.check_output(["git", "ls-tree", "--name-only", f"{ref}:{folder}"], text=True)
    return [n for n in out.splitlines() if n]


def _file_sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def compare_holdouts(root: Path, base_ref: str, offsets: list[int]) -> list[dict]:
    """Score each candidate and its base submission on the same seeded instance."""
    results = []
    for capsule in ("CAP-002", "CAP-003"):
        # The baseline is graded by the BASE revision's own referee and metadata, never the
        # candidate's, so the whole capsule folder comes from the base ref. A fixed public
        # champion_score is deliberately NOT used for the gate.
        with tempfile.TemporaryDirectory(prefix="wingnut-holdout-") as tmp:
            baseline_dir = Path(tmp) / "capsules" / capsule
            baseline_dir.mkdir(parents=True)
            for name in _base_files(base_ref, f"capsules/{capsule}"):
                (baseline_dir / name).write_bytes(_base_file(base_ref, f"capsules/{capsule}/{name}"))
            if not (baseline_dir / "referee.py").exists():
                # Only a base revision from before referees moved into capsule folders lacks one.
                # Grade its submission with the candidate's referee so both sides share a grader.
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-ref", default="origin/main",
        help="Trusted Git revision. The scorer imports base referees outside the sandbox.",
    )
    parser.add_argument("--offsets", nargs="+", type=int, default=[1, 77])
    args = parser.parse_args()
    results = compare_holdouts(Path(".").resolve(), args.base_ref, args.offsets)
    print(json.dumps(results, indent=2))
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
