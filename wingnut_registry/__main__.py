"""CLI entrypoint for inspecting and verifying Wingnut experiment receipts."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

from .core import ExperimentRegistry, _artifact_rows, _verify_artifact_rows


def _verify(db: Path, root: Path) -> list[str]:
    # Capture one snapshot, including committed WAL entries. Release it before hashing.
    with closing(sqlite3.connect(db.absolute().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        runs = conn.execute("SELECT receipt_id, receipt_json FROM runs").fetchall()
        if not runs:
            return ["no recorded runs"]
        rows = _artifact_rows(conn)

    # A receipt may declare zero artifacts or repeat a path. Preserve multiplicity.
    expected = Counter()
    for receipt_id, payload in runs:
        try:
            receipt = json.loads(payload)
            if receipt["schema_version"] != "wingnut-experiment-receipt/1":
                return [f"{receipt_id}: unsupported receipt schema"]
            if receipt["receipt_id"] != receipt_id:
                return [f"{receipt_id}: receipt ID mismatch"]
            artifacts = receipt["artifacts"]
            if not isinstance(artifacts, list):
                raise ValueError("expected artifact array")
            for art in artifacts:
                path, digest, size = art["path"], art["sha256"], art["bytes"]
                if not isinstance(path, str) or not re.fullmatch("[0-9a-f]{64}", digest):
                    raise ValueError("invalid artifact path or digest")
                # JSON Schema accepts integral numbers such as 2.0, but not true.
                if isinstance(size, float) and size.is_integer():
                    size = int(size)
                if type(size) is not int or size < 0:
                    raise ValueError("expected nonnegative byte count")
                expected[receipt_id, path, digest, size] += 1
        except (KeyError, TypeError, ValueError):
            return [f"{receipt_id}: invalid receipt artifact inventory"]
    actual = Counter(rows)
    if expected != actual:
        receipt_id, path, _, _ = next(iter((expected - actual) or (actual - expected)))
        return [f"{receipt_id}: artifact inventory mismatch on {path}"]
    if not actual:
        return ["no registered artifacts"]
    return _verify_artifact_rows(root, rows)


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
