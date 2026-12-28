"""CLI entrypoint for wingnut_bench capsule evaluation and leaderboard rendering."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .runner import evaluate_all_capsules, evaluate_capsule, render_leaderboard_markdown


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wingnut_bench", description="Wingnut Challenge Capsule CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    eval_p = sub.add_parser("evaluate", help="Evaluate one or all challenge capsules")
    eval_p.add_argument("capsule_id", nargs="?", default=None, help="Capsule ID (e.g. CAP-001) or omit with --all")
    eval_p.add_argument("--all", action="store_true", help="Evaluate all capsules")
    root_help = "Trusted checkout. The scorer imports referee.py from this root outside the sandbox."
    eval_p.add_argument("--root", default=".", help=root_help)
    eval_p.add_argument(
        "--holdout-offset", type=int, default=0,
        help="Seed offset for an unpaired diagnostic against the public champion (default: 0)",
    )
    eval_p.add_argument("--strict", action="store_true", help="Fail non-zero on any regression vs champion")

    lb_p = sub.add_parser("render-leaderboard", help="Regenerate LEADERBOARD.md from capsule baselines & leaderboard log")
    lb_p.add_argument("--root", default=".", help=root_help)
    lb_p.add_argument("--write", action="store_true", help="Write output directly to LEADERBOARD.md")

    args = parser.parse_args(argv)
    root = Path(args.root)

    if args.cmd == "evaluate":
        if args.all:
            results = evaluate_all_capsules(root, holdout_seed_offset=args.holdout_offset)
        elif args.capsule_id:
            results = [evaluate_capsule(args.capsule_id, root, holdout_seed_offset=args.holdout_offset)]
        else:
            parser.error("Provide a capsule_id (e.g. CAP-001) or --all")
            return 2

        if args.holdout_offset:
            print(
                f"WARNING: requested --holdout-offset {args.holdout_offset} is an unpaired diagnostic. "
                "Status compares against the public champion without checking the PR base.\n"
                "For a public paired example, replace <trusted-full-sha> with the reviewed PR "
                "base commit and run this from the checkout root.\n"
                "python3 -m wingnut_bench.holdout_gate --base-ref <trusted-full-sha> --offsets 1 77\n"
                "The paired gate does not cover CAP-001.",
                file=sys.stderr,
            )
        print(json.dumps(results if args.all else results[0], indent=2))
        for r in results:
            if not r["containment"]["enforced"]:
                print(
                    f"WARNING: {r['capsule_id']} was scored WITHOUT containment ({r['containment']['mode']}); "
                    "this is not a verified result.",
                    file=sys.stderr,
                )
        if args.strict:
            for r in results:
                if not r["containment"]["enforced"]:
                    print(f"ERROR: {r['capsule_id']} was not scored under containment.", file=sys.stderr)
                    return 1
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
            print(md, end="")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
