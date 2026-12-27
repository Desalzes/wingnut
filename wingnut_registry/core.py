"""Zero-dependency SQLite WAL registry for Wingnut hypotheses, runs, and receipts.

Modeled on Desalzes/Calc_Theory's experiment_registry and Project Cairn's
Verifier receipt discipline so experiments remain auditable without paid SaaS
dependencies.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import platform
import sqlite3
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

VALID_EVIDENCE_TIERS = (
    "LITERATURE_CLAIM",
    "ANALYTICAL_MODEL",
    "SOFTWARE_TRACE_SIM",
    "CYCLE_ACCURATE_RTL_SIM",
    "SYNTHESIS_PNR_ESTIMATE",
    "FPGA_MEASURED",
    "SILICON_MEASURED",
)

VALID_OUTCOMES = (
    "SUPPORTED_IN_TIER",
    "PARTIALLY_SUPPORTED",
    "FALSIFIED",
    "INCONCLUSIVE",
)


def sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class ExperimentRegistry:
    """SQLite WAL-backed registry enforcing matched-condition comparisons."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # SQLite's context manager ends the transaction but leaves the handle open.
        with closing(sqlite3.connect(str(self.db_path))) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            with conn:
                yield conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS hypotheses (
                    hypothesis_id TEXT PRIMARY KEY,
                    track TEXT NOT NULL,
                    title TEXT NOT NULL,
                    baseline TEXT NOT NULL,
                    falsification_criterion TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'PROPOSED',
                    created_utc TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS runs (
                    receipt_id TEXT PRIMARY KEY,
                    experiment_id TEXT NOT NULL,
                    hypothesis_id TEXT NOT NULL,
                    track TEXT NOT NULL,
                    evidence_tier TEXT NOT NULL,
                    workload_id TEXT NOT NULL,
                    deterministic_seed INTEGER NOT NULL,
                    outcome TEXT NOT NULL,
                    receipt_json TEXT NOT NULL,
                    created_utc TEXT NOT NULL,
                    FOREIGN KEY (hypothesis_id) REFERENCES hypotheses(hypothesis_id)
                );

                CREATE TABLE IF NOT EXISTS artifacts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    receipt_id TEXT NOT NULL,
                    rel_path TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    bytes INTEGER NOT NULL,
                    FOREIGN KEY (receipt_id) REFERENCES runs(receipt_id)
                );
                """
            )

    def register_hypothesis(
        self,
        hypothesis_id: str,
        track: str,
        title: str,
        baseline: str,
        falsification_criterion: str,
        status: str = "PROPOSED",
    ) -> None:
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO hypotheses (
                    hypothesis_id, track, title, baseline, falsification_criterion, status, created_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(hypothesis_id) DO UPDATE SET
                    track=excluded.track,
                    title=excluded.title,
                    baseline=excluded.baseline,
                    falsification_criterion=excluded.falsification_criterion,
                    status=excluded.status
                """,
                (hypothesis_id, track, title, baseline, falsification_criterion, status, now),
            )

    def record_run(
        self,
        *,
        experiment_id: str,
        hypothesis_id: str,
        track: str,
        evidence_tier: str,
        deterministic_seed: int,
        matched_baseline: Dict[str, Any],
        metrics: Dict[str, Any],
        negative_controls: List[Dict[str, Any]],
        falsification_criterion: str,
        outcome: str,
        notes: str,
        artifact_paths: Optional[List[Path | str]] = None,
        repo_root: Optional[Path | str] = None,
        git_commit: Optional[str] = None,
    ) -> Dict[str, Any]:
        if evidence_tier not in VALID_EVIDENCE_TIERS:
            raise ValueError(f"Invalid evidence_tier: {evidence_tier}")
        if outcome not in VALID_OUTCOMES:
            raise ValueError(f"Invalid outcome: {outcome}")
        if not negative_controls:
            raise ValueError("At least one negative control is required per receipt.")
        if not all(nc.get("expected_failure_detected") is True for nc in negative_controls):
            raise ValueError("All negative controls must detect their injected fault/violation.")

        now = dt.datetime.now(dt.timezone.utc).isoformat()
        # Hash relative inputs under the same root used for verification.
        # Accept either spelling of a linked checkout, preserving artifact
        # symlinks by name so a replay checks the link in its own checkout.
        root = Path(repo_root or ".").absolute()
        roots = (root, root.resolve())
        artifacts_meta: List[Dict[str, Any]] = []
        for p in artifact_paths or []:
            stored = Path(p)
            fp = root / stored
            # A directory before ".." can be a symlink. Use the filesystem
            # for parent steps and leave the final file name intact.
            resolved = fp.parent.resolve(strict=True) / fp.name
            # Prefer the given spelling. Fall back to the resolved parent when
            # only the artifact path, not the root, goes through a link.
            candidates = (resolved,) if ".." in stored.parts else (fp, resolved)
            match = next(((c, b) for c in candidates for b in roots if c.is_relative_to(b)), None)
            if match:
                stored = match[0].relative_to(match[1])
            artifacts_meta.append(
                {
                    "path": str(stored),
                    "sha256": sha256_file(fp),
                    "bytes": os.path.getsize(fp),
                }
            )

        digest_seed = f"{experiment_id}:{hypothesis_id}:{evidence_tier}:{deterministic_seed}:{now}"
        receipt_id = f"rcpt-{hashlib.sha256(digest_seed.encode('utf-8')).hexdigest()[:16]}"

        receipt: Dict[str, Any] = {
            "schema_version": "wingnut-experiment-receipt/1",
            "receipt_id": receipt_id,
            "experiment_id": experiment_id,
            "hypothesis_id": hypothesis_id,
            "track": track,
            "evidence_tier": evidence_tier,
            "timestamp_utc": now,
            "git_commit": git_commit,
            "environment": {
                "python_version": sys.version.split()[0],
                "platform": platform.platform(),
                "deterministic_seed": deterministic_seed,
            },
            "matched_baseline": matched_baseline,
            "metrics": metrics,
            "negative_controls": negative_controls,
            "falsification_evaluation": {
                "criterion": falsification_criterion,
                "outcome": outcome,
                "notes": notes,
            },
            "artifacts": artifacts_meta,
        }

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    receipt_id, experiment_id, hypothesis_id, track, evidence_tier,
                    workload_id, deterministic_seed, outcome, receipt_json, created_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    receipt_id,
                    experiment_id,
                    hypothesis_id,
                    track,
                    evidence_tier,
                    matched_baseline["workload_id"],
                    deterministic_seed,
                    outcome,
                    json.dumps(receipt, indent=2, sort_keys=True),
                    now,
                ),
            )
            for art in artifacts_meta:
                conn.execute(
                    """
                    INSERT INTO artifacts (receipt_id, rel_path, sha256, bytes)
                    VALUES (?, ?, ?, ?)
                    """,
                    (receipt_id, art["path"], art["sha256"], art["bytes"]),
                )
            conn.execute(
                "UPDATE hypotheses SET status = ? WHERE hypothesis_id = ?",
                (outcome, hypothesis_id),
            )
        return receipt

    def verify_artifacts(self, repo_root: Path | str) -> List[str]:
        """Re-hash all registered artifacts and return any mismatch errors."""
        root = Path(repo_root)
        errors: List[str] = []
        with self._connect() as conn:
            rows = conn.execute("SELECT receipt_id, rel_path, sha256 FROM artifacts").fetchall()
        for row in rows:
            target = root / row["rel_path"]
            if not target.exists():
                errors.append(f"{row['receipt_id']}: missing artifact {row['rel_path']}")
                continue
            actual = sha256_file(target)
            if actual != row["sha256"]:
                errors.append(
                    f"{row['receipt_id']}: sha256 mismatch on {row['rel_path']} "
                    f"(expected {row['sha256']}, got {actual})"
                )
        return errors

    def list_runs(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT receipt_id, experiment_id, hypothesis_id, track, evidence_tier,
                       workload_id, deterministic_seed, outcome, created_utc
                FROM runs ORDER BY created_utc ASC
                """
            ).fetchall()
        return [dict(r) for r in rows]
