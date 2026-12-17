"""CLI entrypoint for wingnut_bench capsule evaluation and leaderboard rendering."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .errors import CapsuleEvaluationError
from .runner import evaluate_capsule, render_leaderboard_markdown


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wingnut_bench", description="Wingnut Challenge Capsule CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    eval_p = sub.add_parser("evaluate", help="Evaluate one or all challenge capsules")
    eval_p.add_argument("capsule_id", nargs="?", default=None, help="Capsule ID (e.g. CAP-001) or omit with --all")
    eval_p.add_argument("--all", action="store_true", help="Evaluate all capsules")
    eval_p.add_argument("--root", default=".", help="Repository root")
    eval_p.add_argument("--holdout-offset", type=int, default=0, help="Seed offset for CI holdout evaluation")
    eval_p.add_argument("--strict", action="store_true", help="Fail non-zero on any regression vs champion")

    lb_p = sub.add_parser("render-leaderboard", help="Regenerate LEADERBOARD.md from capsule baselines & ledger")
    lb_p.add_argument("--root", default=".", help="Repository root")
    lb_p.add_argument("--write", action="store_true", help="Write output directly to LEADERBOARD.md")

    args = parser.parse_args(argv)
    root = Path(args.root)

    if args.cmd == "evaluate":
        if args.all:
            caps_dir = root / "capsules"
            cap_ids = sorted(p.name for p in caps_dir.iterdir() if p.is_dir() and (p / "capsule.json").exists())
        elif args.capsule_id:
            cap_ids = [args.capsule_id]
        else:
            parser.error("Provide a capsule_id (e.g. CAP-001) or --all")
            return 2

        results = []
        rejected = False
        for cap_id in cap_ids:
            try:
                results.append(evaluate_capsule(cap_id, root, holdout_seed_offset=args.holdout_offset))
            except CapsuleEvaluationError as exc:
                rejected = True
                results.append({
                    "capsule_id": cap_id,
                    "status": "REJECTED",
                    "error_code": exc.code,
                    "error": exc.detail,
                })
                print(f"ERROR: {cap_id} rejected with {exc.code}: {exc.detail}", file=sys.stderr)

        print(json.dumps(results if args.all else results[0], indent=2))
        if rejected:
            return 1
        if args.strict:
            for r in results:
                if r["status"] == "REGRESSION_VS_CHAMPION":
                    print(f"ERROR: {r['capsule_id']} regressed against champion baseline.", file=sys.stderr)
                    return 1
        return 0

    if args.cmd == "render-leaderboard":
        md = render_leaderboard_markdown(root)
        if args.write:
            (root / "LEADERBOARD.md").write_text(md, encoding="utf-8")
            print("Wrote LEADERBOARD.md")
        else:
            print(md)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
