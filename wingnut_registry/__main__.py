"""CLI entrypoint for inspecting and verifying Wingnut experiment receipts."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .core import ExperimentRegistry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wingnut_registry", description="Wingnut experiment registry CLI")
    parser.add_argument(
        "--db",
        default="results/wingnut_registry.sqlite",
        help="Path to SQLite registry file (default: results/wingnut_registry.sqlite)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="List recorded experiment runs")
    verify_p = sub.add_parser("verify", help="Re-hash all registered experiment artifacts")
    verify_p.add_argument("--root", default=".", help="Repository root for relative artifact paths")

    args = parser.parse_args(argv)
    reg = ExperimentRegistry(args.db)
    if args.cmd == "list":
        print(json.dumps(reg.list_runs(), indent=2))
        return 0
    if args.cmd == "verify":
        errors = reg.verify_artifacts(Path(args.root))
        if errors:
            for err in errors:
                print(f"ERROR: {err}", file=sys.stderr)
            return 1
        print("OK: All registered artifacts verified cleanly.")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
