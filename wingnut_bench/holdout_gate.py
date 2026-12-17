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


SEEDED_CAPSULES: tuple[str, ...] = ("CAP-002", "CAP-003", "CAP-006")


def _base_file(ref: str, path: str) -> bytes:
    return subprocess.check_output(
        ["git", "show", f"{ref}:{path}"],
        stderr=subprocess.DEVNULL,
    )


def compare_holdouts(
    root: Path,
    base_ref: str,
    offsets: list[int],
    capsules: tuple[str, ...] = SEEDED_CAPSULES,
) -> list[dict]:
    """Score each candidate and its base submission on the same seeded instance."""
    results = []
    for capsule in capsules:
        try:
            baseline_source = _base_file(base_ref, f"capsules/{capsule}/submission.py")
            baseline_meta = _base_file(base_ref, f"capsules/{capsule}/capsule.json")
        except subprocess.CalledProcessError:
            # Brand-new capsule seeded in this PR (does not exist on base_ref yet):
            # verify that the new capsule evaluates cleanly on every requested holdout offset.
            for offset in offsets:
                if offset == 0:
                    raise ValueError("Holdout offsets must be nonzero")
                evaluate_capsule(capsule, root, holdout_seed_offset=offset)
            continue
        # A fixed public champion_score is deliberately NOT used for the gate.
        # Baseline metadata comes from the base revision for reproducibility.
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
                base_score = baseline["candidate_score"]
                score = candidate["candidate_score"]
                if base_score <= 0:
                    raise ValueError("Baseline score must be positive")
                improvement = (base_score - score) / base_score
                results.append({
                    "capsule_id": capsule,
                    "offset": offset,
                    "base_ref": base_ref,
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-ref", default="origin/main")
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
            print(f"FAIL: unchanged {item['capsule_id']} mis-scored", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
