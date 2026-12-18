"""Risk-sorted driver trends from saved days, with an optional AI summary."""

from __future__ import annotations

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from models import TrendReport
from ui.theme import DARK, LIGHT
from ui.widgets import (
    BusyBar,
    EmptyState,
    ErrorBanner,
    SectionHeader,
    SummaryCard,
    TrendRow,
)


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()


class TrendsScreen(QWidget):
    """Likely high consumers, sorted by deterministic risk score."""

    refresh_requested = Signal()
    ai_summary_requested = Signal()
    open_history_requested = Signal()
    retry_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._report: TrendReport | None = None
        self._dark = False
        self._ai_available = False
        self._ai_state = "placeholder"
        self._ai_text = ""
        self._ai_model = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        layout.addWidget(
            SectionHeader(
                "Trends",
                "Uses saved days only. The window is the last N saved days, not "
                "calendar days, so gaps in the data do not hide a trend.",
            )
        )

        self.error = ErrorBanner()
        self.error.retry_requested.connect(self.retry_requested.emit)
        layout.addWidget(self.error)
        self.busy = BusyBar()
        layout.addWidget(self.busy)

        card_row = QHBoxLayout()
        card_row.setSpacing(8)
        self.card_saved = SummaryCard("Saved days")
        self.card_window = SummaryCard("Window")
        self.card_risk = SummaryCard("Likely high")
        self.card_min = SummaryCard("Minimum days")
        for card in (
            self.card_saved,
            self.card_window,
            self.card_risk,
            self.card_min,
        ):
            card_row.addWidget(card)
        layout.addLayout(card_row)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setObjectName("primary")
        self.refresh_btn.setToolTip("Recompute trends from the saved days")
        self.refresh_btn.clicked.connect(self.refresh_requested.emit)
        self.ai_btn = QPushButton("AI trend summary")
        self.ai_btn.setToolTip(
            "Ask Groq for a one-paragraph summary of the already-computed trends"
        )
        self.ai_btn.clicked.connect(self.ai_summary_requested.emit)
        self.history_btn = QPushButton("Open History")
        self.history_btn.setObjectName("ghost")
        self.history_btn.setToolTip("Review or add saved days")
        self.history_btn.clicked.connect(self.open_history_requested.emit)
        actions.addWidget(self.refresh_btn)
        actions.addWidget(self.ai_btn)
        actions.addWidget(self.history_btn)
        actions.addStretch(1)
        layout.addLayout(actions)

        title = QLabel("Likely high consumers")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        self.risk_note = QLabel(
            "Risk score = average difference + 10 per High day + upward slope. "
            "Higher is more urgent."
        )
        self.risk_note.setObjectName("hint")
        self.risk_note.setWordWrap(True)
        layout.addWidget(self.risk_note)

        self.stack = QStackedWidget()
        self.empty = EmptyState()
        self.empty.action_clicked.connect(self._on_empty_action)
        self.empty_mode = "history"
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        self.rows_layout = QVBoxLayout(body)
        self.rows_layout.setContentsMargins(0, 0, 4, 0)
        self.rows_layout.setSpacing(6)
        self.rows_layout.addStretch(1)
        scroll.setWidget(body)
        self.scroll = scroll
        self.stack.addWidget(scroll)
        self.stack.addWidget(self.empty)
        layout.addWidget(self.stack, 1)

        ai_card = QFrame()
        ai_card.setObjectName("card")
        ai_layout = QVBoxLayout(ai_card)
        ai_layout.setContentsMargins(14, 12, 14, 12)
        ai_layout.setSpacing(6)
        ai_title = QLabel("AI trend summary")
        ai_title.setObjectName("sectionTitle")
        ai_layout.addWidget(ai_title)
        self.ai_note = QLabel(
            "Optional and AI-generated. It summarizes the computed statistics; "
            "it never changes risk scores or saved results."
        )
        self.ai_note.setObjectName("hint")
        self.ai_note.setWordWrap(True)
        ai_layout.addWidget(self.ai_note)
        self.ai_view = QTextBrowser()
        self.ai_view.setOpenExternalLinks(False)
        self.ai_view.setMinimumHeight(90)
        self.ai_view.setMaximumHeight(150)
        self._render_ai()
        ai_layout.addWidget(self.ai_view)
        layout.addWidget(ai_card)

        self.set_ai_available(False)
        self.set_report(TrendReport(message="No saved days yet.", min_days=3))

    # -- data --------------------------------------------------------------
    def set_report(self, report: TrendReport) -> None:
        self._report = report
        self.error.clear()
        self.card_saved.set_value(str(report.saved_days), "distinct saved days")
        self.card_window.set_value(f"{report.window_days}", f"used {report.used_days}")
        self.card_risk.set_value(
            str(len(report.drivers)), "drivers trending high" if report.drivers else "none"
        )
        self.card_min.set_value(str(report.min_days), "needed for a prediction")
        self._ai_state = "placeholder"
        self._ai_text = ""
        self._ai_model = ""
        self._render_ai()
        self._render_rows()
        self._update_ai_button()

    def _render_rows(self) -> None:
        _clear_layout(self.rows_layout)
        report = self._report
        if report is None or report.insufficient:
            self.empty_mode = "history"
            self.empty.set_content(
                "📈",
                "Not enough saved days",
                report.message if report else "Analyze and save more days first.",
                "Open History",
            )
            self.stack.setCurrentWidget(self.empty)
            self.rows_layout.addStretch(1)
            return
        if not report.drivers:
            self.empty_mode = "history"
            self.empty.set_content(
                "✅",
                "No likely high consumers",
                report.message,
                "Open History",
            )
            self.stack.setCurrentWidget(self.empty)
            self.rows_layout.addStretch(1)
            return
        for trend in report.drivers:
            row = TrendRow(dark=self._dark)
            row.set_trend(trend)
            self.rows_layout.addWidget(row)
        self.rows_layout.addStretch(1)
        self.stack.setCurrentWidget(self.scroll)

    def _on_empty_action(self) -> None:
        self.open_history_requested.emit()

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        self._render_ai()
        if self._report is not None:
            self._render_rows()

    def set_ai_available(self, available: bool) -> None:
        self._ai_available = available
        self._update_ai_button()

    def _update_ai_button(self) -> None:
        has_drivers = bool(self._report and self._report.drivers)
        self.ai_btn.setEnabled(self._ai_available and has_drivers)
        if not self._ai_available:
            self.ai_btn.setToolTip(
                "Add a Groq API key in Settings to generate an AI trend summary"
            )
        elif not has_drivers:
            self.ai_btn.setToolTip("There are no likely high consumers to summarize")
        else:
            self.ai_btn.setToolTip(
                "Ask Groq for a one-paragraph summary of the already-computed trends"
            )

    def set_ai_busy(self, busy: bool) -> None:
        self.busy.start("Summarizing trends with Groq…") if busy else self.busy.stop()
        self.ai_btn.setEnabled(not busy and self._ai_available and bool(
            self._report and self._report.drivers
        ))
        self.refresh_btn.setEnabled(not busy)

    def set_ai_summary(self, text: str, model: str = "") -> None:
        self._ai_text = (text or "").strip()
        self._ai_model = model
        self._ai_state = "summary" if self._ai_text else "empty"
        self._render_ai()

    def _render_ai(self) -> None:
        muted = (DARK if self._dark else LIGHT)["muted"]
        if self._ai_state == "summary" and self._ai_text:
            label = (
                f"AI-generated summary · {html.escape(self._ai_model)}"
                if self._ai_model
                else "AI-generated summary"
            )
            self.ai_view.setHtml(
                f"<p style='color:{muted}'>{label}</p>"
                f"<p>{html.escape(self._ai_text)}</p>"
            )
            return
        if self._ai_state == "empty":
            self.ai_view.setHtml(
                f"<p style='color:{muted}'>Groq returned no summary. "
                "The computed trends above are unchanged.</p>"
            )
            return
        self.ai_view.setHtml(
            f"<span style='color:{muted}'>Add a Groq key and click "
            "<b>AI trend summary</b> for a plain-language overview.</span>"
        )

    def show_error(self, message: str, *, retry: bool = True) -> None:
        self.error.show_message(message, retry=retry)
