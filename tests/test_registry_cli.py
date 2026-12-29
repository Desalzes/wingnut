"""CLI evidence checks on private SQLite registries only."""

import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from wingnut_registry import ExperimentRegistry
from wingnut_registry.__main__ import main


class RegistryCLI(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.db = self.root / "registry ?#" / "runs.sqlite"
        self.art = self.root / "sample.json"
        self.art.write_text("{}")

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--db", str(self.db), *args])
        return code, out.getvalue(), err.getvalue()

    def verify(self, error=None):
        code, out, err = self.cli("verify", "--root", str(self.root))
        if error is None:
            self.assertEqual((code, err), (0, ""))
            self.assertIn("OK:", out)
        else:
            self.assertEqual((code, out), (1, ""))
            self.assertIn(error, err)

    def record(self, paths=None):
        reg = ExperimentRegistry(self.db)
        reg.register_hypothesis("h", "track", "title", "base", "criterion")
        return reg.record_run(
            experiment_id="e", hypothesis_id="h", track="track",
            evidence_tier="SOFTWARE_TRACE_SIM", deterministic_seed=1,
            matched_baseline={"workload_id": "w"}, metrics={},
            negative_controls=[{"expected_failure_detected": True}],
            falsification_criterion="criterion", outcome="INCONCLUSIVE", notes="",
            artifact_paths=paths, repo_root=self.root,
        )["receipt_id"]

    def test_missing_database_does_not_create_a_directory(self):
        self.verify("ERROR:")
        self.assertFalse(self.db.parent.exists())

    def test_empty_corrupt_and_unrelated_databases_are_not_initialized(self):
        self.db.parent.mkdir()
        for data in (b"", b"not sqlite"):
            with self.subTest(data=data):
                self.db.write_bytes(data)
                self.verify("ERROR:")
                self.assertEqual(self.db.read_bytes(), data)
        other = self.db.parent / "other.sqlite"
        with closing(sqlite3.connect(other)) as conn:
            conn.execute("CREATE TABLE unrelated (value TEXT)")
        self.db = other
        before = self.db.read_bytes()
        self.verify("ERROR:")
        self.assertEqual(self.db.read_bytes(), before)

    def test_list_initialization_metadata_only_and_mixed_runs(self):
        code, out, err = self.cli("list")
        self.assertEqual((code, json.loads(out), err), (0, [], ""))
        self.verify("no recorded runs")
        self.record()
        self.verify("no registered artifacts")
        self.record([self.art])
        self.verify()
        self.assertEqual(len(json.loads(self.cli("list")[1])), 2)

    def test_missing_and_changed_files(self):
        self.record([self.art])
        self.art.write_text("changed")
        self.verify("sha256 mismatch")
        self.art.rename(self.root / "moved")
        self.verify("missing artifact")

    def test_partial_registry_is_not_repaired(self):
        self.record([self.art])
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("DROP TABLE artifacts")
            conn.commit()
        before = self.db.read_bytes()
        self.verify("no such table")
        self.assertEqual(self.db.read_bytes(), before)

    def test_unreadable_receipt_inventory(self):
        receipt = self.record()
        self.record([self.art])
        with closing(sqlite3.connect(self.db)) as conn:
            for payload in ("invalid", "{}", '{"artifacts": {}}'):
                with self.subTest(payload=payload):
                    conn.execute("UPDATE runs SET receipt_json = ? WHERE receipt_id = ?", (payload, receipt))
                    conn.commit()
                    self.verify("invalid receipt artifact inventory")

    def test_missing_run_with_surviving_artifacts(self):
        first = self.record([self.art])
        self.record([self.art])
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("DELETE FROM runs WHERE receipt_id = ?", (first,))
            conn.commit()
        self.verify(first)

    def test_swapped_receipts_with_identical_files(self):
        first = self.record([self.art])
        second = self.record([self.art])
        with closing(sqlite3.connect(self.db)) as db:
            payload = db.execute("SELECT receipt_json FROM runs WHERE receipt_id=?", (first,)).fetchone()[0]
            db.execute("UPDATE runs SET receipt_json=? WHERE receipt_id=?", (payload, second))
            db.commit()
        self.verify("receipt ID mismatch")

    def test_unsupported_schema_and_invalid_receipt_sizes(self):
        self.art.write_bytes(b"x")
        self.record([self.art])
        with closing(sqlite3.connect(self.db)) as db:
            data = json.loads(db.execute("SELECT receipt_json FROM runs").fetchone()[0])

            def store(payload):
                db.execute("UPDATE runs SET receipt_json=?", (json.dumps(payload),))
                db.commit()

            store({**data, "schema_version": "wingnut-experiment-receipt/2"})
            self.verify("unsupported receipt schema")
            item = data["artifacts"][0]
            del item["bytes"]
            store(data)
            self.verify("invalid receipt artifact inventory")
            for value in (True, -1, 1.5, "1"):
                with self.subTest(value=value):
                    item["bytes"] = value
                    store(data)
                    self.verify("invalid receipt artifact inventory")

    def test_empty_artifact_v1_number_and_invalid_digest(self):
        self.art.write_bytes(b"")
        self.record([self.art])
        with closing(sqlite3.connect(self.db)) as db:
            payload = json.loads(db.execute("SELECT receipt_json FROM runs").fetchone()[0])
            item = payload["artifacts"][0]
            item["bytes"] = 0.0
            db.execute("UPDATE runs SET receipt_json=?", (json.dumps(payload),))
            db.commit()
            self.verify()
            item["sha256"] = "incomplete"
            db.execute("UPDATE runs SET receipt_json=?", (json.dumps(payload),))
            db.execute("UPDATE artifacts SET sha256='incomplete'")
            db.commit()
        self.verify("invalid receipt artifact inventory")

    def test_inventory_disagreement_then_stale_byte_count(self):
        self.record([self.art])
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("UPDATE artifacts SET bytes=3")
            db.commit()
            self.verify("artifact inventory mismatch")
            payload = json.loads(db.execute("SELECT receipt_json FROM runs").fetchone()[0])
            payload["artifacts"][0]["bytes"] = 3
            db.execute("UPDATE runs SET receipt_json=?", (json.dumps(payload),))
            db.commit()
        self.verify("byte count mismatch")
        errors = ExperimentRegistry(self.db).verify_artifacts(self.root)
        self.assertEqual(len(errors), 1)
        self.assertIn("byte count mismatch", errors[0])

    def test_repeated_artifacts_are_hashed_once_per_path(self):
        self.record([self.art, self.art])
        self.record([self.art])
        with patch("wingnut_registry.core.hashlib.sha256", wraps=hashlib.sha256) as digest:
            self.verify()
        digest.assert_called_once()

    def test_directory_in_place_of_artifact_reports_file_error(self):
        self.record([self.art, self.art])
        self.art.rename(self.root / "moved")
        self.art.mkdir()
        with patch("builtins.open", wraps=open) as read:
            self.verify("cannot read artifact sample.json")
        read.assert_called_once_with(self.art, "rb")

    def test_read_committed_wal_and_detect_one_missing_duplicate(self):
        receipt = self.record([self.art, self.art])
        with closing(sqlite3.connect(self.db)) as writer:
            writer.execute("DELETE FROM artifacts WHERE id = (SELECT MIN(id) FROM artifacts)")
            self.verify()  # No dirty reads.
            writer.commit()
            self.assertGreater(Path(str(self.db) + "-wal").stat().st_size, 0)
            self.verify(receipt)


if __name__ == "__main__":
    unittest.main()
