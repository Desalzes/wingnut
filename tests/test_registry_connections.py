"""Check registry connection lifetimes without relying on garbage collection."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wingnut_registry import ExperimentRegistry


class RegistryConnections(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "registry.sqlite"

    def assert_closed(self, conn):
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_commit_and_rollback_before_close(self):
        registry = ExperimentRegistry(self.path)
        with registry._connect() as writer:
            writer.execute("CREATE TABLE probe (id INTEGER PRIMARY KEY)")
            writer.execute("INSERT INTO probe VALUES (1)")
        self.assert_closed(writer)

        with self.assertRaises(sqlite3.IntegrityError):
            with registry._connect() as failed:
                failed.execute("INSERT INTO probe VALUES (2)")
                failed.execute("INSERT INTO probe VALUES (1)")
        self.assert_closed(failed)

        with registry._connect() as reader:
            self.assertEqual([row["id"] for row in reader.execute("SELECT id FROM probe")], [1])
        self.assert_closed(reader)

    def test_initialization_error_closes_connection(self):
        self.path.write_bytes(b"not a SQLite database")
        conn = sqlite3.connect(self.path)
        self.addCleanup(conn.close)
        with patch("wingnut_registry.core.sqlite3.connect", return_value=conn):
            with self.assertRaises(sqlite3.DatabaseError):
                ExperimentRegistry(self.path)
        self.assert_closed(conn)
