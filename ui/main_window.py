"""Main window: sidebar navigation and the three-step analysis flow."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from analysis import compute_trends
from db import Database
from destinations import DestinationManager
from groq_client import (
    AI_MODEL,
    AiError,
    analyze_with_groq,
    clarify_with_groq,
    get_groq_api_key,
    get_groq_model,
    summarize_trend_with_groq,
)
from models import Analysis, TrendReport
from paths import database_path
from pipeline import analyze_text, reanalyze_saved
from ui.clarify import ClarifyScreen
from ui.destinations import DestinationsScreen
from ui.dialogs import ManualFixDialog
from ui.history import HistoryScreen
from ui.paste import PasteScreen
from ui.results import ResultsScreen
from ui.settings import SettingsScreen
from ui.theme import app_icon, stylesheet
from ui.trends import TrendsScreen
from ui.widgets import StepIndicator, Toast
from ui.workers import Worker


# ---------------------------------------------------------------------------
# Background jobs.  Each worker opens its own SQLite connection so the GUI
# thread's connection is never used across threads.
# ---------------------------------------------------------------------------

def _explain_results(
    analysis: Analysis,
    api_key: str,
    model: str,
    tolerance: float,
    watch: float,
) -> None:
    if not api_key or not analysis.results:
        return
    try:
        insight = analyze_with_groq(
            analysis.results,
            api_key=api_key,
            model=model,
            tolerance_pct=tolerance,
            watch_margin_pct=watch,
        )
    except AiError:
        # Deterministic results stay valid; the AI panel explains the fallback.
        return
    analysis.ai_insights = insight.drivers
    analysis.ai_model = insight.model or model


def _analysis_worker(
    db_path: str,
    text: str,
    day: str,
    raw_text: str,
    clarified_text: str,
    api_key: str,
    model: str,
    tolerance: float,
    watch: float,
) -> Analysis:
    db = Database(db_path, migrate=False, seed=False)
    try:
        analysis = analyze_text(
            text,
            db,
            day=day,
            use_ai=bool(api_key),
            api_key=api_key,
            ai_model=model,
        )
        analysis.raw_text = raw_text
        analysis.clarified_text = clarified_text
        _explain_results(analysis, api_key, model, tolerance, watch)
        return analysis
    finally:
        db.close()


def _reanalyze_worker(
    db_path: str,
    entry: dict,
    api_key: str,
    model: str,
    tolerance: float,
    watch: float,
) -> Analysis:
    db = Database(db_path, migrate=False, seed=False)
    try:
        analysis = reanalyze_saved(
            db,
            entry,
            use_ai=bool(api_key),
            api_key=api_key,
            ai_model=model,
        )
        _explain_results(analysis, api_key, model, tolerance, watch)
        return analysis
    finally:
        db.close()


def _clarify_worker(raw_text: str, api_key: str, model: str):
    return clarify_with_groq(raw_text, api_key, model)


def _trend_summary_worker(report: TrendReport, api_key: str, model: str) -> str:
    return summarize_trend_with_groq(report, api_key=api_key, model=model)


class MainWindow(QMainWindow):
    """The app shell.  All database work happens on the GUI thread or in a
    worker with its own connection; screens only present and collect input."""

    def __init__(self, db_path: str | Path | None = None):
        super().__init__()
        self.db = Database(db_path or database_path())
        self.manager = DestinationManager(self.db)
        self.current_analysis: Analysis | None = None
        self.current_history_id: int | None = None
        self.dark = self.db.get_setting("theme", "light") == "dark"
        self._worker: Worker | None = None
        self._last_retry = None
        self._analysis_context: dict = {}
        self._trend_report: TrendReport | None = None
        self._closed = False

        self.setWindowTitle("Driver Diesel Analyzer")
        self.setMinimumSize(1100, 700)
        icon = app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)

        self._build_ui()
        self._load_window_size()
        self._apply_theme()
        self._refresh_ai_state()
        self._load_settings()
        self.refresh_history()

        self._shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        self._shortcut.activated.connect(self._analyze_shortcut)
        self._toast = Toast(self)
        self._toast.hide()

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("appRoot")
        self.setCentralWidget(root)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Sidebar -----------------------------------------------------------
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(210)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(16, 20, 16, 16)
        side_layout.setSpacing(6)

        brand = QHBoxLayout()
        brand.setSpacing(8)
        icon = app_icon()
        if not icon.isNull():
            logo = QLabel()
            logo.setPixmap(icon.pixmap(30, 30))
            logo.setToolTip("Driver Diesel Analyzer")
            brand.addWidget(logo)
        title = QLabel("Diesel\nAnalyzer")
        title.setObjectName("appTitle")
        title.setToolTip("Driver Diesel Analyzer")
        brand.addWidget(title, 1)
        side_layout.addLayout(brand)
        subtitle = QLabel("WhatsApp paste → norm check")
        subtitle.setObjectName("hint")
        subtitle.setWordWrap(True)
        side_layout.addWidget(subtitle)
        side_layout.addSpacing(18)

        self.nav_buttons: list[QPushButton] = []
        for text, tooltip in (
            ("▶  Analyze", "Paste, clarify and analyze a day"),
            ("🕘  History", "Open, compare or re-analyze saved days"),
            ("📈  Trends", "See likely high consumers from saved days"),
            ("⚙  Settings", "Status rules, trends, Groq and destinations"),
        ):
            button = QPushButton(text)
            button.setObjectName("nav")
            button.setToolTip(tooltip)
            button.setAccessibleName(tooltip)
            button.clicked.connect(
                lambda _checked=False, index=len(self.nav_buttons): self._navigate(index)
            )
            self.nav_buttons.append(button)
            side_layout.addWidget(button)
        side_layout.addStretch(1)
        footer = QLabel("Local-first · SQLite\nGroq is optional")
        footer.setObjectName("hint")
        footer.setWordWrap(True)
        side_layout.addWidget(footer)
        root_layout.addWidget(sidebar)

        # Main area ---------------------------------------------------------
        main = QWidget()
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(12)

        topbar = QHBoxLayout()
        topbar.setSpacing(8)
        top_hint = QLabel("Norm comparison · saved days · risk trends")
        top_hint.setObjectName("hint")
        topbar.addWidget(top_hint)
        topbar.addStretch(1)
        self.ai_pill = QLabel("AI offline")
        self.ai_pill.setToolTip("No Groq API key configured")
        topbar.addWidget(self.ai_pill)
        self.theme_button = QPushButton("🌙 Dark theme")
        self.theme_button.setObjectName("ghost")
        self.theme_button.setToolTip("Switch between the light and dark theme (saved)")
        self.theme_button.clicked.connect(self._toggle_theme)
        topbar.addWidget(self.theme_button)
        main_layout.addLayout(topbar)

        self.pages = QStackedWidget()

        # Analyze page ------------------------------------------------------
        self.analyze_page = QWidget()
        analyze_layout = QVBoxLayout(self.analyze_page)
        analyze_layout.setContentsMargins(0, 0, 0, 0)
        analyze_layout.setSpacing(10)
        self.steps = StepIndicator()
        analyze_layout.addWidget(self.steps)
        self.flow = QStackedWidget()
        self.paste = PasteScreen()
        self.clarify = ClarifyScreen()
        self.results = ResultsScreen()
        self.flow.addWidget(self.paste)
        self.flow.addWidget(self.clarify)
        self.flow.addWidget(self.results)
        analyze_layout.addWidget(self.flow, 1)
        self.pages.addWidget(self.analyze_page)

        self.history = HistoryScreen()
        self.pages.addWidget(self.history)
        self.trends = TrendsScreen()
        self.pages.addWidget(self.trends)

        settings_page = QWidget()
        settings_layout = QVBoxLayout(settings_page)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        settings_layout.setSpacing(0)
        self.settings_tabs = QTabWidget()
        self.settings_screen = SettingsScreen()
        self.destinations_screen = DestinationsScreen(self.manager)
        self.settings_tabs.addTab(self.settings_screen, "General")
        self.settings_tabs.addTab(self.destinations_screen, "Destinations")
        self.settings_tabs.currentChanged.connect(self._settings_tab_changed)
        settings_layout.addWidget(self.settings_tabs)
        self.pages.addWidget(settings_page)

        main_layout.addWidget(self.pages, 1)
        root_layout.addWidget(main, 1)

        # Connections -------------------------------------------------------
        self.paste.clarify_requested.connect(self._on_clarify)
        self.paste.analyze_raw_requested.connect(self._on_analyze_raw)
        self.paste.open_settings_requested.connect(self._open_settings)

        self.clarify.analyze_requested.connect(self._on_analyze_clarified)
        self.clarify.reclarify_requested.connect(self._on_reclarify)
        self.clarify.back_requested.connect(self._show_paste)
        self.clarify.retry_requested.connect(self._retry_last)

        self.results.fix_routes_requested.connect(self._on_fix_routes)
        self.results.new_analysis_requested.connect(self._on_new_analysis)
        self.results.save_requested.connect(self._on_save_current)
        self.results.open_trends_requested.connect(self._open_trends)
        self.results.toast_requested.connect(self._show_toast)
        self.results.retry_requested.connect(self._retry_last)

        self.history.open_requested.connect(self._open_history_entry)
        self.history.reanalyze_requested.connect(self._reanalyze_history)
        self.history.delete_requested.connect(self._delete_history)
        self.history.refresh_requested.connect(self.refresh_history)
        self.history.analyze_requested.connect(self._show_paste)
        self.history.retry_requested.connect(self._retry_last)

        self.trends.refresh_requested.connect(self.refresh_history)
        self.trends.ai_summary_requested.connect(self._on_ai_trend_summary)
        self.trends.open_history_requested.connect(self._open_history)
        self.trends.retry_requested.connect(self._retry_last)

        self.settings_screen.settings_saved.connect(self._save_settings)
        self.settings_screen.reload_requested.connect(self._load_settings)
        self.destinations_screen.changed.connect(self._on_destinations_changed)
        self.destinations_screen.toast_requested.connect(self._show_toast)

        self._navigate(0)

    # -- navigation / theme ------------------------------------------------
    def _navigate(self, index: int) -> None:
        if not 0 <= index < self.pages.count():
            return
        self.pages.setCurrentIndex(index)
        for position, button in enumerate(self.nav_buttons):
            button.setProperty("active", "true" if position == index else "false")
            button.style().unpolish(button)
            button.style().polish(button)
            button.update()
        if index == 1:
            self.refresh_history()
        elif index == 2:
            self.refresh_history()
        elif index == 3:
            self._load_settings()
            self.destinations_screen.refresh()

    def _show_paste(self) -> None:
        self.flow.setCurrentWidget(self.paste)
        self.steps.set_current(0)
        self._navigate(0)
        self.paste.focus_input()

    def _show_clarify(self) -> None:
        self.flow.setCurrentWidget(self.clarify)
        self.steps.set_current(1)
        self._navigate(0)
        self.clarify.focus_input()

    def _show_results(self) -> None:
        self.flow.setCurrentWidget(self.results)
        self.steps.set_current(2)
        self._navigate(0)

    def _open_settings(self) -> None:
        self._navigate(3)
        self.settings_tabs.setCurrentIndex(0)
        self.settings_screen.key_edit.setFocus()

    def _open_history(self) -> None:
        self._navigate(1)

    def _open_trends(self) -> None:
        self._navigate(2)

    def _settings_tab_changed(self, index: int) -> None:
        if index == 1:
            self.destinations_screen.refresh()

    def _toggle_theme(self) -> None:
        self.dark = not self.dark
        self.db.set_setting("theme", "dark" if self.dark else "light")
        self._apply_theme()

    def _apply_theme(self) -> None:
        application = QApplication.instance()
        if application is not None:
            application.setStyleSheet(stylesheet(self.dark))
        self.theme_button.setText(
            "☀ Light theme" if self.dark else "🌙 Dark theme"
        )
        self.results.set_dark(self.dark)
        self.trends.set_dark(self.dark)
        self.history.set_dark(self.dark)
        self.destinations_screen.set_dark(self.dark)
        self._refresh_ai_state()

    def _load_window_size(self) -> None:
        width = self.db.get_int_setting("window_width", 1280)
        height = self.db.get_int_setting("window_height", 860)
        screen = QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            width = min(width, available.width())
            height = min(height, available.height())
        self.resize(max(1100, width), max(700, height))

    # -- AI availability ---------------------------------------------------
    def _refresh_ai_state(self) -> None:
        available = bool(get_groq_api_key(self.db))
        self.paste.set_ai_available(available)
        self.trends.set_ai_available(available)
        self.ai_pill.setObjectName("statusNormal" if available else "statusWatch")
        self.ai_pill.setText("✓ AI ready" if available else "! AI offline")
        if available:
            self.ai_pill.setToolTip(
                "Groq key configured. Clarify, route fallback and explanations are available."
            )
        else:
            self.ai_pill.setToolTip(
                "No Groq API key. Known routes still analyze fully offline; add a key "
                "in Settings for Clarify, route fallback and explanations."
            )
        self.ai_pill.style().unpolish(self.ai_pill)
        self.ai_pill.style().polish(self.ai_pill)
        self.ai_pill.update()

    # -- worker plumbing ---------------------------------------------------
    def _busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def _run_worker(self, fn, on_success, on_error) -> None:
        if self._busy():
            return
        worker = Worker(fn)
        self._worker = worker
        worker.succeeded.connect(on_success)
        worker.failed.connect(on_error)
        worker.finished.connect(self._worker_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _worker_finished(self) -> None:
        self._worker = None

    def _retry_last(self) -> None:
        if self._busy():
            return
        action = self._last_retry
        if callable(action):
            action()

    # -- clarify -----------------------------------------------------------
    def _on_clarify(self) -> None:
        if self._busy():
            return
        raw = self.paste.text()
        if not raw:
            self.paste.show_error("Paste some WhatsApp diesel messages first.", retry=False)
            return
        key = get_groq_api_key(self.db)
        model = get_groq_model(self.db)
        if not key:
            self.paste.show_error(
                "No Groq API key. Add one in Settings, or use Analyze raw text for "
                "a fully offline analysis.",
                retry=False,
            )
            return
        self.paste.clear_error()
        self.paste.set_busy(True, "Clarifying with Groq…")
        self._last_retry = self._on_clarify
        self._run_worker(
            lambda: _clarify_worker(raw, key, model),
            lambda result: self._clarify_success(raw, result),
            lambda message: self._clarify_error(message, "paste"),
        )

    def _clarify_success(self, raw: str, result) -> None:
        self.paste.set_busy(False)
        self.paste.clear_error()
        self.clarify.set_result(
            result.text,
            driver_count=result.driver_count,
            trip_count=result.trip_count,
            model=result.model,
        )
        self._last_retry = None
        self._show_clarify()

    def _clarify_error(self, message: str, source: str) -> None:
        text = f"Clarify failed: {message}"
        if source == "clarify":
            self.clarify.set_busy(False)
            self.clarify.show_error(text, retry=True)
            self._last_retry = self._on_reclarify
        else:
            self.paste.set_busy(False)
            self.paste.show_error(text, retry=True)
            self._last_retry = self._on_clarify

    def _on_reclarify(self) -> None:
        if self._busy():
            return
        raw = self.paste.text()
        if not raw:
            self.clarify.show_error("The original paste is empty.", retry=False)
            return
        key = get_groq_api_key(self.db)
        model = get_groq_model(self.db)
        if not key:
            self.clarify.show_error(
                "No Groq API key. Add one in Settings or edit the text manually.",
                retry=False,
            )
            return
        self.clarify.clear_error()
        self.clarify.set_busy(True, "Re-clarifying with Groq…")
        self._last_retry = self._on_reclarify
        self._run_worker(
            lambda: _clarify_worker(raw, key, model),
            lambda result: self._clarify_success(raw, result),
            lambda message: self._clarify_error(message, "clarify"),
        )

    # -- analysis ----------------------------------------------------------
    def _on_analyze_raw(self) -> None:
        raw = self.paste.text()
        self._start_analysis(raw, raw, "", "paste", {"mode": "new"})

    def _on_analyze_clarified(self, text: str) -> None:
        raw = self.paste.text()
        if not text.strip():
            self.clarify.show_error("The clarified text is empty.", retry=False)
            return
        self._start_analysis(text, raw, text, "clarify", {"mode": "new"})

    def _start_analysis(
        self,
        text: str,
        raw: str,
        clarified: str,
        source: str,
        context: dict,
        *,
        day: str | None = None,
    ) -> None:
        if self._busy():
            return
        if not text.strip():
            if source == "results":
                self.results.show_error("There is no text to analyze.", retry=False)
            else:
                self.paste.show_error("Paste some WhatsApp diesel messages first.", retry=False)
            return
        key = get_groq_api_key(self.db)
        model = get_groq_model(self.db)
        tolerance = self.db.get_tolerance()
        watch = self.db.get_watch_margin()
        analysis_day = day or self.paste.date_text()
        self._analysis_context = dict(context)
        if source == "clarify":
            self.clarify.clear_error()
            self.clarify.set_busy(True, "Analyzing locally and asking Groq…" if key else "Analyzing…")
        elif source == "results":
            self.results.clear_error()
            self.results.set_busy(True, "Re-analyzing with the updated scale…")
        else:
            self.paste.clear_error()
            self.paste.set_busy(True, "Analyzing locally and asking Groq…" if key else "Analyzing…")
        self._last_retry = lambda: self._start_analysis(
            text, raw, clarified, source, context, day=analysis_day
        )
        self._run_worker(
            lambda: _analysis_worker(
                self.db.path,
                text,
                analysis_day,
                raw,
                clarified,
                key,
                model,
                tolerance,
                watch,
            ),
            self._analysis_success,
            lambda message: self._analysis_error(message, source),
        )

    def _clear_busy(self) -> None:
        self.paste.set_busy(False)
        self.clarify.set_busy(False)
        self.results.set_busy(False)
        self.history.set_busy(False)

    def _analysis_error(self, message: str, source: str) -> None:
        self._clear_busy()
        text = f"Analysis failed: {message}"
        if source == "results":
            self.results.show_error(text, retry=True)
        elif source == "clarify":
            self.clarify.show_error(text, retry=True)
        else:
            self.paste.show_error(text, retry=True)

    def _analysis_success(self, analysis: Analysis) -> None:
        self._clear_busy()
        context = self._analysis_context or {"mode": "new"}
        mode = context.get("mode", "new")
        saved = True
        saved_label = ""

        if mode == "update" and context.get("history_id"):
            history_id = int(context["history_id"])
            self.db.update_day(history_id, analysis)
            self.current_history_id = history_id
            saved_label = f"Updated saved day · {analysis.day}"
            self.refresh_history()
        elif mode == "history_preview" and context.get("history_id"):
            history_id = int(context["history_id"])
            answer = QMessageBox.question(
                self,
                "Update saved day",
                f"Update saved day {analysis.day} with these recalculated results?\n\n"
                "The saved day count stays the same; the original raw paste is kept.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.db.update_day(history_id, analysis)
                self.current_history_id = history_id
                saved_label = f"Updated saved day · {analysis.day}"
                self.refresh_history()
            else:
                saved = False
                self.current_history_id = None
                saved_label = "Preview only — not saved"
        else:
            history_id = self.db.save_day(analysis)
            self.current_history_id = history_id
            saved_label = f"Saved to History · {analysis.day}"
            self.refresh_history()

        self.current_analysis = analysis
        self.results.set_results(analysis)
        self.results.set_saved(saved, saved_label)
        self.results.set_trends(self._trend_report or TrendReport())
        self._show_results()
        self._last_retry = None
        high = sum(1 for r in analysis.results if r.flag == "High")
        message = f"Analyzed {len(analysis.results)} driver(s)"
        if high:
            message += f" · {high} High"
        if analysis.manual_items:
            message += f" · {len(analysis.manual_items)} route(s) need fixing"
        self._show_toast(message + ".")

    # -- manual fixes ------------------------------------------------------
    def _on_fix_routes(self) -> None:
        if self._busy() or self.current_analysis is None:
            return
        items = self.current_analysis.manual_items
        if not items:
            return
        dialog = ManualFixDialog(self.manager, items, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.destinations_screen.refresh()
        analysis = self.current_analysis
        text = analysis.clarified_text.strip() or analysis.raw_text.strip()
        if not text:
            self.results.show_error("The saved day has no text to re-analyze.", retry=False)
            return
        context = (
            {"mode": "update", "history_id": self.current_history_id}
            if self.current_history_id
            else {"mode": "new"}
        )
        self._start_analysis(
            text,
            analysis.raw_text,
            analysis.clarified_text,
            "results",
            context,
            day=analysis.day or self.paste.date_text(),
        )

    # -- history -----------------------------------------------------------
    def refresh_history(self) -> None:
        entries = self.db.get_history()
        self.history.set_entries(entries)
        self._update_trends(entries)

    def _update_trends(self, entries: list[dict]) -> None:
        report = compute_trends(
            entries,
            window_days=self.db.get_trend_window(),
            min_days=self.db.get_min_trend_days(),
        )
        self._trend_report = report
        self.trends.set_report(report)
        if self.current_analysis is not None:
            self.results.set_trends(report)

    def _open_history_entry(self, history_id: int) -> None:
        entry = self.db.get_history_entry(history_id)
        if not entry:
            self.history.show_error("That saved day no longer exists.", retry=False)
            return
        analysis = Analysis.from_dict(entry.get("data", {}) or {})
        analysis.day = str(entry.get("day", "") or analysis.day)
        self.current_analysis = analysis
        self.current_history_id = history_id
        self.results.set_results(analysis)
        self.results.set_saved(True, f"Opened saved day · {analysis.day}")
        if self._trend_report is not None:
            self.results.set_trends(self._trend_report)
        self.history.error.clear()
        self._show_results()

    def _reanalyze_history(self, history_id: int) -> None:
        if self._busy():
            return
        entry = self.db.get_history_entry(history_id)
        if not entry:
            self.history.show_error("That saved day no longer exists.", retry=False)
            return
        key = get_groq_api_key(self.db)
        model = get_groq_model(self.db)
        tolerance = self.db.get_tolerance()
        watch = self.db.get_watch_margin()
        self._analysis_context = {"mode": "history_preview", "history_id": history_id}
        self.history.error.clear()
        self.history.set_busy(True, f"Re-analyzing {entry.get('day', 'saved day')}…")
        self._last_retry = lambda: self._reanalyze_history(history_id)
        self._run_worker(
            lambda: _reanalyze_worker(
                self.db.path, entry, key, model, tolerance, watch
            ),
            self._analysis_success,
            lambda message: self._history_reanalyze_error(message),
        )

    def _history_reanalyze_error(self, message: str) -> None:
        self.history.set_busy(False)
        self.history.show_error(f"Re-analyze failed: {message}", retry=True)

    def _delete_history(self, history_ids: list[int]) -> None:
        if not history_ids:
            return
        for history_id in history_ids:
            self.db.delete_day(history_id)
            if self.current_history_id == history_id:
                self.current_history_id = None
                self.results.set_saved(False, "Saved copy deleted — preview only")
        self.refresh_history()
        self._show_toast(f"Deleted {len(history_ids)} saved day(s).")

    def _on_save_current(self) -> None:
        if self.current_analysis is None:
            self._show_toast("Analyze a day first.")
            return
        if self.current_history_id is not None:
            self._show_toast("This day is already saved.")
            return
        history_id = self.db.save_day(self.current_analysis)
        self.current_history_id = history_id
        self.results.set_saved(
            True, f"Saved to History · {self.current_analysis.day}"
        )
        self.refresh_history()
        self._show_toast("Saved to History.")

    # -- new analysis ------------------------------------------------------
    def _on_new_analysis(self) -> None:
        self.current_analysis = None
        self.current_history_id = None
        self.results.clear()
        self.clarify.clear()
        self._show_paste()
        self._show_toast("Paste a new day, then Clarify or Analyze.")

    def _analyze_shortcut(self) -> None:
        if self._busy():
            return
        if self.pages.currentWidget() is not self.analyze_page:
            return
        if self.flow.currentWidget() is self.clarify:
            self._on_analyze_clarified(self.clarify.text())
        elif self.flow.currentWidget() is self.paste:
            self._on_analyze_raw()

    # -- trends AI ---------------------------------------------------------
    def _on_ai_trend_summary(self) -> None:
        if self._busy() or self._trend_report is None:
            return
        if not self._trend_report.drivers:
            self.trends.show_error(
                "There are no likely high consumers to summarize.", retry=False
            )
            return
        key = get_groq_api_key(self.db)
        model = get_groq_model(self.db)
        if not key:
            self.trends.show_error(
                "No Groq API key. Add one in Settings to use the AI trend summary.",
                retry=False,
            )
            return
        self.trends.error.clear()
        self.trends.set_ai_busy(True)
        self._last_retry = self._on_ai_trend_summary
        self._run_worker(
            lambda: _trend_summary_worker(self._trend_report, key, model),
            lambda text: self._trend_summary_success(text, model),
            self._trend_summary_error,
        )

    def _trend_summary_success(self, text: str, model: str) -> None:
        self.trends.set_ai_busy(False)
        self.trends.set_ai_summary(text, model)
        self._last_retry = None

    def _trend_summary_error(self, message: str) -> None:
        self.trends.set_ai_busy(False)
        self.trends.show_error(f"AI trend summary failed: {message}", retry=True)

    # -- settings ----------------------------------------------------------
    def _load_settings(self) -> None:
        values = {
            "tolerance": self.db.get_tolerance(),
            "watch_margin_pct": self.db.get_watch_margin(),
            "backload_norm_min": self.db.get_float_setting("backload_norm_min", 190),
            "backload_norm_max": self.db.get_float_setting("backload_norm_max", 200),
            "wait_allowance_liters": self.db.get_float_setting(
                "wait_allowance_liters", 32
            ),
            "wait_per_hours": self.db.get_float_setting("wait_per_hours", 12),
            "trend_window_days": self.db.get_trend_window(),
            "min_trend_days": self.db.get_min_trend_days(),
            "groq_model": get_groq_model(self.db),
        }
        has_saved_key = bool(self.db.get_setting("groq_api_key", "").strip())
        env_key = bool(os.environ.get("GROQ_API_KEY", "").strip())
        self.settings_screen.set_values(
            values,
            has_saved_key=has_saved_key,
            env_key=env_key,
            db_path=str(self.db.path),
        )

    def _save_settings(self, payload: dict) -> None:
        key = str(payload.get("groq_api_key", "") or "").strip()
        remove_key = bool(payload.get("remove_saved_key", False))
        for name in (
            "tolerance",
            "watch_margin_pct",
            "backload_norm_min",
            "backload_norm_max",
            "wait_allowance_liters",
            "wait_per_hours",
            "trend_window_days",
            "min_trend_days",
        ):
            self.db.set_setting(name, str(payload[name]))
        model = str(payload.get("groq_model", "") or "").strip() or AI_MODEL
        self.db.set_setting("groq_model", model)
        if key:
            self.db.set_setting("groq_api_key", key)
        elif remove_key:
            self.db.delete_setting("groq_api_key")
        self._refresh_ai_state()
        self._load_settings()
        self.refresh_history()
        self._show_toast("Settings saved. Analyze again to apply status rule changes.")

    def _on_destinations_changed(self) -> None:
        # The destinations screen refreshes itself.  Existing saved days keep
        # their results; the next Analyze uses the new scale.
        self._load_settings()

    # -- misc --------------------------------------------------------------
    def _show_toast(self, message: str) -> None:
        if not message:
            return
        self._toast.show_message(message)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        if hasattr(self, "_toast"):
            self._toast.reposition()

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt name)
        if self._busy():
            QMessageBox.information(
                self,
                "AI request in progress",
                "A background AI request is still running. Please wait for it to "
                "finish before closing the app.",
            )
            event.ignore()
            return
        if not self._closed:
            self.db.set_setting("window_width", str(self.width()))
            self.db.set_setting("window_height", str(self.height()))
            self._closed = True
            self.db.close()
        event.accept()
