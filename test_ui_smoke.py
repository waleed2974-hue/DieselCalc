"""Offscreen UI smoke tests: the window builds, analyzes and saves locally.

These tests never call Groq.  They use a temporary SQLite file so the real
AppData database is untouched.
"""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from pipeline import analyze_text  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.paste import SAMPLE_TEXT  # noqa: E402


class UiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.temp_dir.name) / "smoke.db")
        self._env_key = os.environ.pop("GROQ_API_KEY", None)
        self.window = MainWindow(self.db_path)
        self.window.show()
        self.app.processEvents()

    def tearDown(self) -> None:
        self.window.close()
        self.app.processEvents()
        if self._env_key is not None:
            os.environ["GROQ_API_KEY"] = self._env_key
        self.temp_dir.cleanup()

    def _wait_for_worker(self, timeout: float = 15.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            worker = self.window._worker
            if worker is None or not worker.isRunning():
                break
            time.sleep(0.02)
        for _ in range(20):
            self.app.processEvents()
            time.sleep(0.01)
        self.assertIsNone(self.window._worker, "worker did not finish")

    def test_defaults_and_no_seeded_key(self) -> None:
        self.assertEqual(len(self.window.db.get_norms()), 7)
        self.assertEqual(self.window.db.get_setting("groq_api_key", ""), "")
        self.assertEqual(self.window.db.get_setting("theme", ""), "light")
        self.assertIn("offline", self.window.ai_pill.text().lower())
        self.assertEqual(self.window.pages.currentIndex(), 0)
        self.assertIs(self.window.flow.currentWidget(), self.window.paste)

    def test_local_analysis_saves_and_reopens(self) -> None:
        analysis = analyze_text(
            SAMPLE_TEXT,
            self.window.db,
            day="27/11/26",
            use_ai=False,
        )
        self.assertTrue(analysis.results)
        self.window._analysis_context = {"mode": "new"}
        self.window._analysis_success(analysis)
        self.app.processEvents()

        self.assertIsNotNone(self.window.current_history_id)
        self.assertIs(self.window.flow.currentWidget(), self.window.results)
        self.assertEqual(self.window.results.table.rowCount(), len(analysis.results))
        self.assertIn("Saved", self.window.results.saved_label.text())
        self.assertEqual(len(self.window.db.get_history()), 1)
        self.assertIsNotNone(self.window._trend_report)

        history_id = self.window.current_history_id
        self.window._on_new_analysis()
        self.assertIs(self.window.flow.currentWidget(), self.window.paste)
        self.window._open_history_entry(history_id)
        self.app.processEvents()
        self.assertIs(self.window.flow.currentWidget(), self.window.results)
        self.assertEqual(self.window.results.table.rowCount(), len(analysis.results))

    def test_filters_clear_and_empty_state(self) -> None:
        analysis = analyze_text(
            SAMPLE_TEXT, self.window.db, day="27/11/26", use_ai=False
        )
        self.window._analysis_context = {"mode": "new"}
        self.window._analysis_success(analysis)
        self.app.processEvents()
        present = analysis.results[0].flag
        missing = "Watch" if present != "Watch" else "Normal"
        self.window.results.status_filter.setCurrentText(missing)
        self.app.processEvents()
        self.assertEqual(self.window.results.table.rowCount(), 0)
        self.assertIs(
            self.window.results.table_stack.currentWidget(), self.window.results.empty
        )
        self.window.results._on_empty_action()
        self.app.processEvents()
        self.assertEqual(
            self.window.results.table.rowCount(), len(analysis.results)
        )

    def test_settings_are_validated_and_saved(self) -> None:
        self.window._save_settings(
            {
                "tolerance": 6.5,
                "watch_margin_pct": 4.0,
                "backload_norm_min": 190,
                "backload_norm_max": 200,
                "wait_allowance_liters": 32,
                "wait_per_hours": 12,
                "trend_window_days": 7,
                "min_trend_days": 3,
                "groq_model": "openai/gpt-oss-120b",
                "groq_api_key": "",
                "remove_saved_key": False,
            }
        )
        self.assertEqual(self.window.db.get_tolerance(), 6.5)
        self.assertEqual(self.window.db.get_watch_margin(), 4.0)
        self.assertEqual(self.window.db.get_trend_window(), 7)
        self.assertEqual(self.window.db.get_setting("groq_api_key", ""), "")

    def test_theme_toggle_persists(self) -> None:
        self.window._toggle_theme()
        self.assertEqual(self.window.db.get_setting("theme", ""), "dark")
        self.window._toggle_theme()
        self.assertEqual(self.window.db.get_setting("theme", ""), "light")

    def test_reanalyze_updates_saved_day(self) -> None:
        analysis = analyze_text(
            SAMPLE_TEXT, self.window.db, day="27/11/26", use_ai=False
        )
        self.window._analysis_context = {"mode": "new"}
        self.window._analysis_success(analysis)
        self.app.processEvents()
        history_id = self.window.current_history_id
        self.assertIsNotNone(history_id)

        destination = self.window.manager.get_by_name("Dubai DCC")
        self.assertIsNotNone(destination)
        self.window.manager.update(
            destination.id or 0,
            name=destination.name,
            norm_litres=250,
            back_load_norm_litres=destination.back_load_norm_litres,
            aliases=destination.aliases,
            active=True,
        )
        with patch(
            "ui.main_window.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            self.window._reanalyze_history(history_id)
            self._wait_for_worker()
        entry = self.window.db.get_history_entry(history_id)
        self.assertIsNotNone(entry)
        self.assertTrue(entry["reanalyzed_at"])
        self.assertEqual(len(self.window.db.get_history()), 1)
        self.assertEqual(self.window.current_history_id, history_id)

    def test_three_saved_days_produce_trend_rows(self) -> None:
        for day in ("25/11/26", "26/11/26", "27/11/26"):
            analysis = analyze_text(
                SAMPLE_TEXT, self.window.db, day=day, use_ai=False
            )
            self.window._analysis_context = {"mode": "new"}
            self.window._analysis_success(analysis)
            self.app.processEvents()
        self.assertEqual(len(self.window.db.get_history()), 3)
        self.assertIsNotNone(self.window._trend_report)
        self.assertFalse(self.window._trend_report.insufficient)
        self.assertTrue(self.window._trend_report.drivers)
        self.assertIs(
            self.window.trends.stack.currentWidget(), self.window.trends.scroll
        )

    def test_destinations_refresh_and_search(self) -> None:
        self.assertEqual(self.window.destinations_screen.table.rowCount(), 7)
        self.window.manager.add("Test Yard", 123, None, ["ty"], True)
        self.window.destinations_screen.refresh()
        self.app.processEvents()
        self.assertEqual(self.window.destinations_screen.table.rowCount(), 8)
        self.window.destinations_screen.search.setText("Test Yard")
        self.app.processEvents()
        self.assertEqual(self.window.destinations_screen.table.rowCount(), 1)
        self.window.destinations_screen.search.clear()
        self.app.processEvents()


if __name__ == "__main__":
    unittest.main(verbosity=2)
