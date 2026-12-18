"""Tests for additive DB migrations, backups and history preservation."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from db import SCHEMA_VERSION, Database
from models import Analysis, DriverResult, Norm

LEGACY_SCHEMA = """
CREATE TABLE norms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    route TEXT NOT NULL UNIQUE,
    norm REAL NOT NULL,
    aliases TEXT NOT NULL DEFAULT ''
);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE ai_cache (
    line_text TEXT PRIMARY KEY, route TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    analysis_json TEXT NOT NULL,
    saved_at TEXT NOT NULL
);
"""

OLD_RESULT = {
    "driver": "Naresh Kumar",
    "trips": ["Oman", "Dubai DCC"],
    "trip_count": 2,
    "norm": 480.0,
    "actual": 687.0,
    "diff_l": 207.0,
    "diff_pct": 43.12,
    "status": "Over",
    "extras": ["Oman Received Diesel 346 liter"],
}


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.path = self.folder / "legacy.db"
        self.leaked = "synthetic-leaked-value-for-migration-test"
        self.leaked_hash = hashlib.sha256(self.leaked.encode()).hexdigest()
        self._create_legacy_db()

    def tearDown(self):
        self.temp.cleanup()

    def _create_legacy_db(self):
        conn = sqlite3.connect(self.path)
        conn.executescript(LEGACY_SCHEMA)
        conn.execute(
            "INSERT INTO norms (route, norm, aliases) VALUES (?, ?, ?)",
            ("Oman", 300, "oman, muscat"),
        )
        conn.execute(
            "INSERT INTO norms (route, norm, aliases) VALUES (?, ?, ?)",
            ("Dubai DCC", 180, "dcc, dip"),
        )
        conn.execute("INSERT INTO settings VALUES ('tolerance', '7')")
        conn.execute("INSERT INTO settings VALUES ('theme', 'dark')")
        conn.execute("INSERT INTO settings VALUES ('groq_api_key', ?)", (self.leaked,))
        conn.execute("INSERT INTO settings VALUES ('api_key', '')")
        conn.execute("INSERT INTO settings VALUES ('backload_norm_min', '185')")
        conn.execute("INSERT INTO settings VALUES ('backload_norm_max', '195')")
        payload = {
            "results": [OLD_RESULT],
            "extras": [],
            "raw_text": "Naresh Kumar 687 liter\nAlain to Oman",
            "day": "18/11/26",
        }
        conn.execute(
            "INSERT INTO history (day, raw_text, analysis_json, saved_at) VALUES (?, ?, ?, ?)",
            (
                "18/11/26",
                payload["raw_text"],
                json.dumps(payload),
                "2026-11-18T09:00:00",
            ),
        )
        conn.commit()
        conn.close()

    def test_migration_preserves_data_and_backs_up(self):
        with patch("db.LEGACY_KEY_SHA256", self.leaked_hash):
            db = Database(self.path)
        try:
            self.assertIsNotNone(db.backup_file)
            self.assertTrue(db.backup_file.exists())

            # Legacy rows are still present.
            self.assertEqual(
                [n.route for n in db.get_norms()], ["Oman", "Dubai DCC"]
            )
            self.assertEqual(db.get_tolerance(), 7)
            self.assertEqual(db.get_setting("theme"), "dark")
            self.assertEqual(db.get_float_setting("backload_norm_min", 0), 185)
            self.assertEqual(db.get_float_setting("backload_norm_max", 0), 195)

            # Destinations were migrated with aliases.
            destinations = db.list_destinations()
            self.assertEqual([d.name for d in destinations], ["Dubai DCC", "Oman"])
            oman = db.get_destination_by_name("Oman")
            self.assertEqual(oman.norm_litres, 300)
            self.assertEqual(sorted(oman.aliases), ["muscat", "oman"])

            # Version and additive history column.
            version = db.conn.execute(
                "SELECT version FROM schema_version WHERE id = 1"
            ).fetchone()["version"]
            self.assertEqual(version, SCHEMA_VERSION)
            columns = {
                r["name"]
                for r in db.conn.execute("PRAGMA table_info(history)").fetchall()
            }
            self.assertIn("reanalyzed_at", columns)

            # Old saved day still loads.
            history = db.get_history()
            self.assertEqual(len(history), 1)
            analysis = Analysis.from_dict(history[0]["data"])
            self.assertEqual(analysis.results[0].driver, "Naresh Kumar")
            self.assertEqual(analysis.results[0].actual, 687)
            self.assertEqual(analysis.results[0].status, "Over")
            self.assertEqual(analysis.results[0].flag, "")  # old row, defaults apply

            # Leaked/empty keys are gone from live DB and backup.
            self.assertEqual(db.get_setting("groq_api_key", ""), "")
            self.assertEqual(db.get_setting("api_key", ""), "")
            backup = sqlite3.connect(db.backup_file)
            try:
                keys = {r[0] for r in backup.execute("SELECT key FROM settings")}
            finally:
                backup.close()
            self.assertNotIn("groq_api_key", keys)
            self.assertNotIn("api_key", keys)
            # Other backup data is intact.
            backup = sqlite3.connect(db.backup_file)
            try:
                self.assertEqual(
                    backup.execute("SELECT COUNT(*) FROM history").fetchone()[0], 1
                )
            finally:
                backup.close()
        finally:
            db.close()

    def test_migration_purges_leaked_key_bytes(self):
        with patch("db.LEGACY_KEY_SHA256", self.leaked_hash):
            db = Database(self.path)
            backup = db.backup_file
            db.close()
        self.assertIsNotNone(backup)
        for path in (self.path, backup):
            self.assertNotIn(
                self.leaked.encode("utf-8"),
                path.read_bytes(),
                f"leaked key bytes remained in {path.name}",
            )

    def test_second_open_is_idempotent(self):
        with patch("db.LEGACY_KEY_SHA256", self.leaked_hash):
            first = Database(self.path)
            first.close()
            second = Database(self.path)
            try:
                self.assertIsNone(second.backup_file)
                self.assertEqual(
                    second.conn.execute(
                        "SELECT version FROM schema_version WHERE id = 1"
                    ).fetchone()["version"],
                    SCHEMA_VERSION,
                )
                self.assertEqual(len(second.list_destinations()), 2)
            finally:
                second.close()

    def test_new_database_seeds_defaults_without_key(self):
        path = self.folder / "new.db"
        db = Database(path)
        try:
            self.assertEqual(len(db.get_norms()), 7)
            self.assertEqual(len(db.list_destinations()), 7)
            self.assertEqual(db.get_setting("groq_api_key", ""), "")
            self.assertEqual(db.get_watch_margin(), 3)
            self.assertEqual(db.get_trend_window(), 14)
            self.assertEqual(db.get_min_trend_days(), 3)
            self.assertIsNotNone(db.backup_file)  # new file migrates from v0
        finally:
            db.close()

    def test_destination_change_does_not_rewrite_saved_history(self):
        db = Database(self.folder / "history.db")
        try:
            analysis = Analysis(
                results=[
                    DriverResult(
                        "A", ["Oman"], 1, 300, 350, 50, 16.67, "Over",
                        norm_min=300, norm_max=300, flag="High",
                    )
                ],
                extras=[],
                manual_items=[],
                raw_text="A 350 liter\nA to Oman",
                day="01/01/26",
            )
            history_id = db.save_day(analysis)
            destination = db.get_destination_by_name("Oman")
            db.update_destination(
                destination.id,
                name="Oman",
                norm_litres=500,
                back_load_norm_litres=None,
                aliases=destination.aliases,
                active=True,
            )
            saved = db.get_history_entry(history_id)
            self.assertEqual(saved["data"]["results"][0]["norm_max"], 300)

            # Explicit Re-analyze updates the row.
            analysis.results[0].norm_max = 500
            analysis.results[0].norm = 500
            db.update_day(history_id, analysis)
            updated = db.get_history_entry(history_id)
            self.assertEqual(updated["data"]["results"][0]["norm_max"], 500)
            self.assertTrue(updated["reanalyzed_at"])
        finally:
            db.close()

    def test_save_norms_and_alias_compatibility(self):
        db = Database(":memory:")
        try:
            db.save_norms([Norm("Only Route", 99, ["only", "or"])])
            self.assertEqual([n.route for n in db.get_norms()], ["Only Route"])
            self.assertTrue(db.add_alias("Only Route", "extra"))
            self.assertIn("extra", db.get_norms()[0].aliases)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
