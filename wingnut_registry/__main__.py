"""CLI entrypoint for inspecting and verifying Wingnut experiment receipts."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing, nullcontext
from pathlib import Path

from .core import ExperimentRegistry


class _Reader(ExperimentRegistry):
    """Reuse the artifact checker without initializing or reopening the registry."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def _connect(self):
        return nullcontext(self.connection)


def _verify(db: Path, root: Path) -> list[str]:
    # One read transaction includes committed WAL entries and cannot create or repair a DB.
    with closing(sqlite3.connect(db.absolute().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")
        runs = conn.execute("SELECT receipt_id, receipt_json FROM runs").fetchall()
        if not runs:
            return ["no recorded runs"]

        # A receipt may declare zero artifacts or repeat a path. Check the whole
        # inventory so a deleted row cannot silently remove a file from verification.
        expected = Counter()
        for receipt_id, payload in runs:
            try:
                artifacts = json.loads(payload)["artifacts"]
                if not isinstance(artifacts, list):
                    raise ValueError("expected artifact array")
                for art in artifacts:
                    expected[receipt_id, art["path"], art["sha256"]] += 1
            except (KeyError, TypeError, ValueError):
                return [f"{receipt_id}: invalid receipt artifact inventory"]
        actual = Counter(map(tuple, conn.execute("SELECT receipt_id, rel_path, sha256 FROM artifacts")))
        if expected != actual:
            receipt_id, path, _ = next(iter((expected - actual) or (actual - expected)))
            return [f"{receipt_id}: artifact inventory mismatch on {path}"]
        if not actual:
            return ["no registered artifacts"]
        return _Reader(conn).verify_artifacts(root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wingnut_registry", description="Wingnut experiment registry CLI")
    parser.add_argument(
        "--db",
        default="results/wingnut_registry.sqlite",
        help="Path to SQLite registry file (default: results/wingnut_registry.sqlite)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="List recorded experiment runs")
    verify_p = sub.add_parser(
        "verify", help="Re-hash all registered artifacts in an existing registry (at least one required)"
    )
    verify_p.add_argument("--root", default=".", help="Repository root for relative artifact paths")

    args = parser.parse_args(argv)
    if args.cmd == "list":
        reg = ExperimentRegistry(args.db)
        print(json.dumps(reg.list_runs(), indent=2))
        return 0
    if args.cmd == "verify":
        try:
            errors = _verify(Path(args.db), Path(args.root))
        except (sqlite3.Error, OSError, ValueError) as exc:
            errors = [f"{args.db}: {exc}"]
        if errors:
            for err in errors:
                print(f"ERROR: {err}", file=sys.stderr)
            return 1
        print("OK: All registered artifacts verified cleanly.")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
