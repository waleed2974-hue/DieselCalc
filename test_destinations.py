"""Tests for destinations.py: CRUD, validation, matching and CSV."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from db import Database
from destinations import (
    DestinationError,
    DestinationManager,
    DestinationMatcher,
)
from models import Destination


class DestinationManagerTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.manager = DestinationManager(self.db)

    def tearDown(self):
        self.db.close()

    def test_add_update_delete(self):
        dest = self.manager.add("New Route", 123.5, 60, ["nr", "new route"], True)
        self.assertIsNotNone(dest.id)
        self.assertEqual(dest.norm_litres, 123.5)
        self.assertEqual(dest.back_load_norm_litres, 60)
        self.assertEqual(dest.aliases, ["nr", "new route"])

        updated = self.manager.update(
            dest.id,
            name="New Route 2",
            norm_litres=130,
            back_load_norm_litres=None,
            aliases=["nr2"],
            active=False,
        )
        self.assertEqual(updated.name, "New Route 2")
        self.assertIsNone(updated.back_load_norm_litres)
        self.assertFalse(updated.active)

        self.manager.delete(dest.id)
        self.assertIsNone(self.manager.get(dest.id))

    def test_duplicate_name_is_case_insensitive(self):
        with self.assertRaises(DestinationError):
            self.manager.add("dubai dcc", 190)

    def test_numeric_validation(self):
        with self.assertRaises(DestinationError):
            self.manager.add("Bad", -1)
        with self.assertRaises(DestinationError):
            self.manager.add("Bad", "not a number")  # type: ignore[arg-type]
        with self.assertRaises(DestinationError):
            self.manager.add("Bad", 10, -5)
        with self.assertRaises(DestinationError):
            self.manager.add("Bad", float("nan"))

    def test_empty_name_and_long_name(self):
        with self.assertRaises(DestinationError):
            self.manager.add("  ", 10)
        with self.assertRaises(DestinationError):
            self.manager.add("x" * 121, 10)

    def test_alias_conflict_is_rejected(self):
        with self.assertRaises(DestinationError):
            self.manager.add("Oman Test", 100, aliases=["Muscat"])

    def test_inactive_destination_is_not_used(self):
        dest = self.manager.add("Inactive Route", 100, aliases=["inactive alias"])
        self.manager.set_active(dest.id, False)
        self.assertIsNone(self.manager.matcher().match("Inactive Route"))
        self.assertIsNone(self.manager.matcher().match("inactive alias"))
        self.assertNotIn("Inactive Route", [n.route for n in self.manager.norms()])
        # The legacy API still lists it so the old Settings screen can show it.
        self.assertEqual(len(self.db.get_norms()), 8)


class MatcherTests(unittest.TestCase):
    def setUp(self):
        self.destinations = [
            Destination(1, "DIP", 180, aliases=["dip techno park"], active=True),
            Destination(2, "Dubai DCC", 180, aliases=["dip", "dcc"], active=True),
            Destination(3, "Oman", 300, aliases=["muscat"], active=True),
            Destination(4, "Off Route", 100, aliases=["off"], active=False),
        ]
        self.matcher = DestinationMatcher(self.destinations)

    def test_exact_name_wins_over_alias(self):
        match = self.matcher.match("DIP")
        self.assertEqual(match.route, "DIP")
        self.assertEqual(match.method, "exact")

    def test_alias_match(self):
        match = self.matcher.match("Muscat")
        self.assertEqual(match.route, "Oman")
        self.assertEqual(match.method, "alias")

    def test_fuzzy_match(self):
        match = self.matcher.match("MUsccat")
        self.assertEqual(match.route, "Oman")
        self.assertEqual(match.method, "fuzzy")

    def test_substring_is_strong_hint(self):
        match = self.matcher.match("DIP Techno Park Gate 2")
        self.assertEqual(match.route, "DIP")
        self.assertEqual(match.method, "fuzzy")

    def test_inactive_is_ignored(self):
        self.assertIsNone(self.matcher.match("Off Route"))

    def test_unknown_is_none(self):
        self.assertIsNone(self.matcher.match("Atlantis"))
        self.assertIsNone(self.matcher.match(""))


class CsvTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.manager = DestinationManager(self.db)
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_export_and_import_roundtrip(self):
        self.manager.add("Route One", 100, 50, ["one", "r1"], True)
        self.manager.add("Route Two", 200, None, ["two"], False)
        path = self.folder / "destinations.csv"
        self.assertEqual(self.manager.export_csv(path), len(self.manager.list()))

        other = DestinationManager(Database(":memory:"))
        try:
            for existing in other.list():
                other.delete(existing.id)
            report = other.import_csv(path)
            self.assertEqual(report.added, 9)  # 7 defaults + 2 custom routes
            self.assertEqual(report.errors, [])
            one = other.get_by_name("Route One")
            self.assertEqual(one.norm_litres, 100)
            self.assertEqual(one.back_load_norm_litres, 50)
            self.assertEqual(one.aliases, ["one", "r1"])
            self.assertTrue(one.active)
            two = other.get_by_name("Route Two")
            self.assertFalse(two.active)
            self.assertIsNone(two.back_load_norm_litres)
        finally:
            other.db.close()

    def test_import_skips_duplicates_by_default(self):
        self.manager.add("Existing", 100)
        path = self.folder / "dupes.csv"
        path.write_text(
            "name,norm_litres,back_load_norm_litres,aliases,active\n"
            "Existing,120,,,1\n"
            "Fresh,90,,,1\n"
            "Fresh,95,,,1\n",
            encoding="utf-8",
        )
        report = self.manager.import_csv(path)
        self.assertEqual(report.added, 1)
        self.assertEqual(report.skipped, 2)
        self.assertEqual(self.manager.get_by_name("Existing").norm_litres, 100)

    def test_import_can_update_existing(self):
        self.manager.add("Existing", 100)
        path = self.folder / "update.csv"
        path.write_text(
            "name,norm_litres,back_load_norm_litres,aliases,active\n"
            "Existing,120,80,ex,1\n",
            encoding="utf-8",
        )
        report = self.manager.import_csv(path, update_existing=True)
        self.assertEqual(report.updated, 1)
        existing = self.manager.get_by_name("Existing")
        self.assertEqual(existing.norm_litres, 120)
        self.assertEqual(existing.back_load_norm_litres, 80)

    def test_import_reports_bad_rows(self):
        path = self.folder / "bad.csv"
        path.write_text(
            "name,norm_litres,back_load_norm_litres,aliases,active\n"
            "Good,100,,,1\n"
            "Bad,not-a-number,,,1\n"
            ",50,,,1\n",
            encoding="utf-8",
        )
        report = self.manager.import_csv(path)
        self.assertEqual(report.added, 1)
        self.assertEqual(report.skipped, 2)
        self.assertGreaterEqual(len(report.errors), 2)

    def test_missing_columns_raise(self):
        path = self.folder / "bad_header.csv"
        path.write_text("foo,bar\n1,2\n", encoding="utf-8")
        with self.assertRaises(DestinationError):
            self.manager.import_csv(path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
