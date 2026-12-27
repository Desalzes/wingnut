"""Compare capsule submissions against the base revision on identical holdout instances.

Run from repository root, e.g.:
 python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from .runner import evaluate_capsule

SEEDED_CAPSULES = ("CAP-002", "CAP-003", "CAP-006")
PUBLISHED_OFFSETS = (1, 77)


def _base_file(ref: str, path: str) -> bytes:
    return subprocess.check_output(["git", "show", f"{ref}:{path}"])


def compare_holdouts(root: Path, base_ref: str, offsets: list[int]) -> list[dict]:
    """Score each candidate and its base submission on the same seeded instance."""
    results = []
    for capsule in SEEDED_CAPSULES:
        baseline_source = _base_file(base_ref, f"capsules/{capsule}/submission.py")
        # A fixed public champion_score is deliberately NOT used for the gate.
        # Baseline metadata comes from the base revision for reproducibility.
        baseline_meta = _base_file(base_ref, f"capsules/{capsule}/capsule.json")
        with tempfile.TemporaryDirectory(prefix="wingnut-holdout-") as tmp:
            baseline_dir = Path(tmp) / "capsules" / capsule
            baseline_dir.mkdir(parents=True)
            (baseline_dir / "submission.py").write_bytes(baseline_source)
            (baseline_dir / "capsule.json").write_bytes(baseline_meta)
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
                results.append({
                    "capsule_id": capsule,
                    "offset": offset,
                    "base_ref": base_ref,
                    "containment_enforced": True,
                    "baseline_submission_sha256": baseline["submission_sha256"],
                    "candidate_submission_sha256": candidate["submission_sha256"],
                    "baseline_score": base_score,
                    "candidate_score": score,
                    "relative_improvement_pct": round(100 * improvement, 3),
                    "status": ("VERIFIED_IMPROVEMENT" if improvement >= 0.02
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
    parser.add_argument("--base-ref", default="origin/main")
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
            print(f"FAIL: unchanged {item['capsule_id']} mis-scored", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
