# SPDX-License-Identifier: Apache-2.0
"""CLI entrypoint for `python3 -m wingnut_formal`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .runner import evaluate_all_formal_capsules, evaluate_formal_capsule, verify_seed_suite


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="wingnut_formal",
        description="Wingnut Verified Hardware Kernel (Lean 4.37+ & Amaranth/Yosys/Z3)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_seed = sub.add_parser("verify-seed", help="Run Layer 1 Lean 4 + Layer 2 RTL + mutant canary suite")
    p_seed.add_argument("--root", default=".", help="Repository root path")

    p_eval = sub.add_parser("evaluate", help="Evaluate formal Challenge Capsules (CAP-004, CAP-005)")
    p_eval.add_argument("capsule_id", nargs="?", default=None, help="Capsule ID (e.g. CAP-004 or CAP-005)")
    p_eval.add_argument("--all", action="store_true", help="Evaluate all formal capsules")
    p_eval.add_argument("--root", default=".", help="Repository root path")

    args = parser.parse_args()
    root = Path(args.root).resolve()

    if args.cmd == "verify-seed":
        out = verify_seed_suite(repo_root=root)
        print(json.dumps(out, indent=2))
        return 0

    if args.cmd == "evaluate":
        if args.all:
            out = evaluate_all_formal_capsules(repo_root=root)
        elif args.capsule_id:
            out = evaluate_formal_capsule(args.capsule_id, repo_root=root)
        else:
            parser.error("Provide a capsule_id (CAP-004 / CAP-005) or --all")
            return 2
        print(json.dumps(out, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
