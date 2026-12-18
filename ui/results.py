"""Step 3: summary cards, results table, AI insight, charts and trend panel."""

from __future__ import annotations

import html
from pathlib import Path

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from analysis import result_flag
from export import export_csv as write_csv
from export import export_excel as write_excel
from export import save_charts_png as write_chart_pngs
from models import Analysis, DriverResult, TrendReport
from ui.charts import actual_norm_figure, diff_figure
from ui.theme import DARK, LIGHT, status_color, status_label
from ui.widgets import (
    BusyBar,
    EmptyState,
    ErrorBanner,
    InfoBanner,
    NumericItem,
    SectionHeader,
    SummaryCard,
    TrendRow,
)

STATUS_RANK = {"High": 0, "Watch": 1, "Normal": 2}


def _diff_l(result: DriverResult) -> float:
    if result.flag in STATUS_RANK:
        return result.diff_l_vs_norm
    return result.diff_l


def _diff_pct(result: DriverResult) -> float:
    if result.flag in STATUS_RANK:
        return result.diff_pct_vs_norm
    return result.diff_pct


def _norm_max(result: DriverResult) -> float:
    return result.norm_max or result.norm


def _norm_text(result: DriverResult) -> str:
    low = result.norm_min or result.norm
    high = _norm_max(result)
    if low and high and abs(low - high) > 0.01:
        return f"{low:,.0f}–{high:,.0f}"
    return f"{high:,.0f}"


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()


class ResultsScreen(QWidget):
    """Read-only presentation of one calculated analysis."""

    fix_routes_requested = Signal()
    new_analysis_requested = Signal()
    save_requested = Signal()
    open_trends_requested = Signal()
    toast_requested = Signal(str)
    retry_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._analysis: Analysis | None = None
        self._results: list[DriverResult] = []
        self._visible: list[DriverResult] = []
        self._trend_report: TrendReport | None = None
        self._dark = False
        self._figures: list = []
        self._saved = False
        self._empty_mode = "none"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        outer.addWidget(
            SectionHeader(
                "Step 3 · Analyze",
                "Calculated locally against your destination scale. AI only explains "
                "the numbers; it never changes them.",
            )
        )

        self.error = ErrorBanner()
        self.error.retry_requested.connect(self.retry_requested.emit)
        outer.addWidget(self.error)
        self.busy = BusyBar()
        outer.addWidget(self.busy)

        self.fix_banner = InfoBanner()
        self.fix_banner.action_clicked.connect(self.fix_routes_requested.emit)
        outer.addWidget(self.fix_banner)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setContentsMargins(0, 0, 4, 0)
        self.content_layout.setSpacing(12)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # Summary cards -----------------------------------------------------
        card_row = QHBoxLayout()
        card_row.setSpacing(8)
        self.card_actual = SummaryCard("Total actual")
        self.card_norm = SummaryCard("Total norm")
        self.card_diff = SummaryCard("Difference")
        self.card_high = SummaryCard("High drivers")
        self.card_worst = SummaryCard("Highest consumer")
        for card in (
            self.card_actual,
            self.card_norm,
            self.card_diff,
            self.card_high,
            self.card_worst,
        ):
            card_row.addWidget(card)
        self.content_layout.addLayout(card_row)

        # Filter row --------------------------------------------------------
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by driver, route or note…")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Filter results")
        self.search.textChanged.connect(self._apply_filter)
        self.status_filter = QComboBox()
        self.status_filter.addItems(["All statuses", "High", "Watch", "Normal"])
        self.status_filter.setAccessibleName("Filter results by status")
        self.status_filter.currentIndexChanged.connect(self._apply_filter)
        self.count_label = QLabel("")
        self.count_label.setObjectName("hint")
        filter_row.addWidget(self.search, 1)
        filter_row.addWidget(self.status_filter)
        filter_row.addWidget(self.count_label)
        self.content_layout.addLayout(filter_row)

        # Results table -----------------------------------------------------
        self.table_stack = QStackedWidget()
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["Driver", "Trips", "Norm (L)", "Actual (L)", "Diff (L)", "Diff %", "Status", "Notes"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setMinimumHeight(260)
        self.table.setSortingEnabled(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, 7):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._show_details)
        self.empty = EmptyState()
        self.empty.action_clicked.connect(self._on_empty_action)
        self.table_stack.addWidget(self.table)
        self.table_stack.addWidget(self.empty)
        self.content_layout.addWidget(self.table_stack)

        # Selected-driver details ------------------------------------------
        details_card = QFrame()
        details_card.setObjectName("card")
        details_layout = QVBoxLayout(details_card)
        details_layout.setContentsMargins(14, 12, 14, 12)
        details_layout.setSpacing(6)
        details_title = QLabel("Selected driver")
        details_title.setObjectName("sectionTitle")
        details_layout.addWidget(details_title)
        self.details = QTextBrowser()
        self.details.setOpenExternalLinks(False)
        self.details.setMinimumHeight(96)
        self.details.setMaximumHeight(150)
        self.details.setHtml(self._placeholder_details())
        details_layout.addWidget(self.details)
        self.content_layout.addWidget(details_card)

        # AI + trend panels -------------------------------------------------
        panel_row = QHBoxLayout()
        panel_row.setSpacing(8)

        ai_card = QFrame()
        ai_card.setObjectName("card")
        ai_layout = QVBoxLayout(ai_card)
        ai_layout.setContentsMargins(14, 12, 14, 12)
        ai_layout.setSpacing(6)
        ai_title = QLabel("AI insight")
        ai_title.setObjectName("sectionTitle")
        ai_layout.addWidget(ai_title)
        ai_note = QLabel(
            "AI-generated explanation only. The status and litres beside each "
            "driver are calculated locally."
        )
        ai_note.setObjectName("hint")
        ai_note.setWordWrap(True)
        ai_layout.addWidget(ai_note)
        self.ai_view = QTextBrowser()
        self.ai_view.setOpenExternalLinks(False)
        self.ai_view.setMinimumHeight(150)
        ai_layout.addWidget(self.ai_view)
        panel_row.addWidget(ai_card, 3)

        trend_card = QFrame()
        trend_card.setObjectName("card")
        trend_layout = QVBoxLayout(trend_card)
        trend_layout.setContentsMargins(14, 12, 14, 12)
        trend_layout.setSpacing(6)
        trend_title = QLabel("Trend watch")
        trend_title.setObjectName("sectionTitle")
        trend_layout.addWidget(trend_title)
        self.trend_note = QLabel("From saved days.")
        self.trend_note.setObjectName("hint")
        self.trend_note.setWordWrap(True)
        trend_layout.addWidget(self.trend_note)
        self.trend_body = QVBoxLayout()
        self.trend_body.setSpacing(6)
        trend_layout.addLayout(self.trend_body)
        self.trend_button = QPushButton("View all trends →")
        self.trend_button.setObjectName("ghost")
        self.trend_button.setToolTip("Open the full risk-sorted trend view")
        self.trend_button.clicked.connect(self.open_trends_requested.emit)
        trend_layout.addWidget(self.trend_button, alignment=Qt.AlignmentFlag.AlignLeft)
        trend_layout.addStretch(1)
        panel_row.addWidget(trend_card, 2)
        self.content_layout.addLayout(panel_row)

        # Charts ------------------------------------------------------------
        chart_row = QHBoxLayout()
        chart_row.setSpacing(8)
        self.chart_actual_host = self._chart_card("Actual vs norm", chart_row)
        self.chart_diff_host = self._chart_card("Difference from norm", chart_row)
        self.content_layout.addLayout(chart_row)

        # Actions -----------------------------------------------------------
        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.excel_btn = QPushButton("Export Excel")
        self.excel_btn.setToolTip("Write the results table to an .xlsx file")
        self.excel_btn.clicked.connect(self.export_excel)
        self.csv_btn = QPushButton("Export CSV")
        self.csv_btn.setToolTip("Write the results table to a CSV file")
        self.csv_btn.clicked.connect(self.export_csv)
        self.chart_btn = QPushButton("Save charts PNG")
        self.chart_btn.setToolTip("Save both charts as PNG images")
        self.chart_btn.clicked.connect(self.save_charts)
        self.save_btn = QPushButton("Save to History")
        self.save_btn.setToolTip("Save this preview as a new saved day")
        self.save_btn.clicked.connect(self.save_requested.emit)
        self.save_btn.setVisible(False)
        self.new_btn = QPushButton("New analysis")
        self.new_btn.setObjectName("primary")
        self.new_btn.setToolTip("Go back to Step 1 with the paste kept for editing")
        self.new_btn.clicked.connect(self.new_analysis_requested.emit)
        action_row.addWidget(self.excel_btn)
        action_row.addWidget(self.csv_btn)
        action_row.addWidget(self.chart_btn)
        action_row.addWidget(self.save_btn)
        action_row.addStretch(1)
        self.saved_label = QLabel("")
        self.saved_label.setObjectName("hint")
        action_row.addWidget(self.saved_label)
        action_row.addWidget(self.new_btn)
        self.content_layout.addLayout(action_row)
        self._controls = [
            self.excel_btn,
            self.csv_btn,
            self.chart_btn,
            self.save_btn,
            self.new_btn,
        ]

    @staticmethod
    def _chart_card(title: str, row: QHBoxLayout) -> QWidget:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)
        label = QLabel(title)
        label.setObjectName("hint")
        layout.addWidget(label)
        host = QWidget()
        host.setMinimumHeight(240)
        layout.addWidget(host, 1)
        row.addWidget(card, 1)
        return host

    # -- data --------------------------------------------------------------
    def set_results(self, analysis: Analysis) -> None:
        self._analysis = analysis
        self._results = list(analysis.results)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.status_filter.blockSignals(True)
        self.status_filter.setCurrentIndex(0)
        self.status_filter.blockSignals(False)
        self.error.clear()

        total_actual = sum(r.actual for r in self._results)
        total_norm = sum(_norm_max(r) for r in self._results)
        total_diff = sum(_diff_l(r) for r in self._results)
        high_count = sum(1 for r in self._results if result_flag(r) == "High")
        worst = max(self._results, key=lambda r: r.actual, default=None)
        self.card_actual.set_value(f"{total_actual:,.0f} L", f"{len(self._results)} driver(s)")
        self.card_norm.set_value(f"{total_norm:,.0f} L", "sum of norm maximums")
        self.card_diff.set_value(
            f"{total_diff:+,.0f} L",
            f"{(total_diff / total_norm * 100):+.1f}% vs norm" if total_norm else "no norm",
        )
        self.card_high.set_value(str(high_count), "over tolerance")
        self.card_worst.set_value(
            worst.driver if worst else "—",
            f"{worst.actual:,.0f} L" if worst else "",
        )

        self._fill_table()
        self._render_ai(analysis)
        self._render_charts()

        items = analysis.manual_items
        if items:
            self.fix_banner.show_message(
                f"{len(items)} trip line(s) could not be matched to the scale. "
                "Fix them once and the alias is reused next time.",
                action_text="Fix routes",
            )
        else:
            self.fix_banner.clear()

        self.table_stack.setCurrentWidget(
            self.table if self._visible else self.empty
        )
        if not self._results:
            self._empty_mode = "none"
            self.empty.set_content(
                "📄",
                "No drivers found",
                "The text did not contain a driver line with litres. Check the paste "
                "or edit the clarified text, then try again.",
                "Back to Step 1",
            )
        self.details.clear()

    def set_trends(self, report: TrendReport) -> None:
        self._trend_report = report
        _clear_layout(self.trend_body)
        if report.insufficient:
            label = QLabel(report.message)
            label.setWordWrap(True)
            label.setObjectName("hint")
            self.trend_body.addWidget(label)
            self.trend_note.setText("Not enough saved days for a prediction.")
            self.trend_button.setVisible(False)
            return
        if not report.drivers:
            label = QLabel(report.message)
            label.setWordWrap(True)
            label.setObjectName("hint")
            self.trend_body.addWidget(label)
            self.trend_note.setText(f"Using the last {report.used_days} saved days.")
            self.trend_button.setVisible(True)
            return
        self.trend_note.setText(
            f"Likely high consumers · last {report.used_days} saved days. "
            "Risk-sorted from saved days."
        )
        for trend in report.drivers[:3]:
            row = TrendRow(dark=self._dark)
            row.set_trend(trend)
            self.trend_body.addWidget(row)
        self.trend_button.setVisible(True)

    def set_saved(self, saved: bool, label: str = "") -> None:
        self._saved = saved
        self.save_btn.setVisible(not saved)
        self.saved_label.setText(label)

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        if self._analysis:
            self._render_charts()
            self._render_ai(self._analysis)
            if self._trend_report is not None:
                self.set_trends(self._trend_report)
        self._show_details()

    def _muted(self) -> str:
        return (DARK if self._dark else LIGHT)["muted"]

    def _amber(self) -> str:
        return (DARK if self._dark else LIGHT)["amber"]

    def _placeholder_details(self) -> str:
        return (
            f"<span style='color:{self._muted()}'>Select a driver row to see the norm "
            "range, warnings and the trips that contributed most to the overage.</span>"
        )

    def set_busy(self, busy: bool, text: str = "Working…") -> None:
        self.busy.start(text) if busy else self.busy.stop()
        for control in self._controls:
            control.setEnabled(not busy)
        self.table.setEnabled(not busy)
        self.save_btn.setVisible(not busy and not self._saved)

    def show_error(self, message: str, *, retry: bool = True) -> None:
        self.error.show_message(message, retry=retry)

    def clear(self) -> None:
        self._analysis = None
        self._results = []
        self._visible = []
        self._trend_report = None
        self._figures = []
        self.table.setRowCount(0)
        self.ai_view.clear()
        self.details.clear()
        self.fix_banner.clear()
        self.error.clear()
        self.busy.stop()
        self.saved_label.clear()
        self.save_btn.setVisible(False)
        _clear_layout(self.trend_body)
        for host in (self.chart_actual_host, self.chart_diff_host):
            _clear_layout(host.layout() or QVBoxLayout(host))

    # -- table -------------------------------------------------------------
    def _fill_table(self) -> None:
        ordered = sorted(
            self._results,
            key=lambda r: (
                STATUS_RANK.get(result_flag(r), 9),
                -_diff_pct(r),
                r.driver.lower(),
            ),
        )
        self._visible = ordered
        self._populate(ordered)

    def _populate(self, results: list[DriverResult]) -> None:
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        for row, result in enumerate(results):
            self.table.insertRow(row)
            driver_item = QTableWidgetItem(result.driver)
            driver_item.setData(Qt.ItemDataRole.UserRole, self._results.index(result))
            self.table.setItem(row, 0, driver_item)
            self.table.setItem(row, 1, NumericItem(str(result.trip_count), result.trip_count))
            self.table.setItem(row, 2, NumericItem(_norm_text(result), _norm_max(result)))
            self.table.setItem(row, 3, NumericItem(f"{result.actual:,.0f}", result.actual))
            diff_l = _diff_l(result)
            diff_pct = _diff_pct(result)
            self.table.setItem(row, 4, NumericItem(f"{diff_l:+,.0f}", diff_l))
            self.table.setItem(row, 5, NumericItem(f"{diff_pct:+.1f}%", diff_pct))
            flag = result_flag(result)
            status_item = NumericItem(status_label(flag), STATUS_RANK.get(flag, 9))
            status_item.setForeground(QColor(status_color(self._dark, flag)))
            status_item.setToolTip(
                f"{flag}: High is above norm + tolerance; Watch is just below that limit."
            )
            self.table.setItem(row, 6, status_item)
            notes = result.notes or ""
            if result.warnings:
                notes = (notes + " · " if notes else "") + " · ".join(result.warnings)
            notes_item = QTableWidgetItem(notes)
            notes_item.setToolTip(notes)
            self.table.setItem(row, 7, notes_item)
        self.table.setSortingEnabled(True)
        # Status rank is High=0, Watch=1, Normal=2, so ascending puts High first.
        self.table.sortItems(6, Qt.SortOrder.AscendingOrder)
        if self.table.rowCount():
            self.table.selectRow(0)
        self.table.resizeRowsToContents()
        self._update_count()

    def _apply_filter(self) -> None:
        query = self.search.text().strip().lower()
        wanted = self.status_filter.currentText()
        visible: list[DriverResult] = []
        for result in self._results:
            flag = result_flag(result)
            if wanted in ("High", "Watch", "Normal") and flag != wanted:
                continue
            haystack = " ".join(
                [result.driver, " ".join(result.trips), result.notes]
                + result.warnings
            ).lower()
            if query and query not in haystack:
                continue
            visible.append(result)
        self._visible = visible
        self._populate(visible)
        if not visible:
            self._empty_mode = "filter"
            self.empty.set_content(
                "🔎",
                "No drivers match",
                "Clear the search or status filter to see the calculated drivers.",
                "Clear filters",
            )
            self.table_stack.setCurrentWidget(self.empty)
        elif self._results:
            self.table_stack.setCurrentWidget(self.table)
        self._show_details()

    def _update_count(self) -> None:
        total = len(self._results)
        shown = len(self._visible)
        if total:
            self.count_label.setText(f"Showing {shown} of {total}")
        else:
            self.count_label.setText("")

    def _on_empty_action(self) -> None:
        if self._empty_mode == "filter":
            self.search.clear()
            self.status_filter.setCurrentIndex(0)
        else:
            self.new_analysis_requested.emit()

    def _selected_result(self) -> DriverResult | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        if item is None:
            return None
        index = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(index, int) and 0 <= index < len(self._results):
            return self._results[index]
        return None

    def _show_details(self) -> None:
        result = self._selected_result()
        if result is None:
            self.details.setHtml(self._placeholder_details())
            return
        flag = result_flag(result)
        color = status_color(self._dark, flag)
        parts = [
            f"<p><b>{html.escape(result.driver)}</b> &nbsp; "
            f"<span style='color:{color}'><b>{html.escape(status_label(flag))}</b></span></p>",
            "<p>"
            f"Actual <b>{result.actual:,.1f} L</b> · "
            f"Norm <b>{_norm_text(result)} L</b> · "
            f"Difference <b>{_diff_l(result):+,.1f} L ({_diff_pct(result):+.1f}%)</b>"
            "</p>",
        ]
        if result.high_limit:
            parts.append(
                f"<p>High above <b>{result.high_limit:,.1f} L</b> · "
                f"Watch starts at <b>{result.watch_limit:,.1f} L</b>.</p>"
            )
        if result.notes:
            parts.append(f"<p>{html.escape(result.notes)}</p>")
        if result.warnings:
            parts.append(
                f"<p style='color:{self._amber()}'>⚠ "
                + "<br>".join(html.escape(w) for w in result.warnings)
                + "</p>"
            )
        if result.top_trips:
            parts.append("<p><b>Top contributing trips</b> (estimated by norm share):</p><ul>")
            for trip in result.top_trips:
                parts.append(f"<li>{html.escape(trip)}</li>")
            parts.append("</ul>")
        elif flag == "High":
            parts.append("<p>No individual trip overage could be attributed.</p>")
        if result.extras:
            parts.append(
                "<p><b>Extras</b> (not used in the calculation):<br>"
                + "<br>".join(html.escape(e) for e in result.extras)
                + "</p>"
            )
        if result.trips:
            parts.append(
                "<p><b>Trips</b>: " + html.escape(", ".join(result.trips)) + "</p>"
            )
        self.details.setHtml("".join(parts))

    # -- AI / charts -------------------------------------------------------
    def _render_ai(self, analysis: Analysis) -> None:
        results = {r.driver: result_flag(r) for r in analysis.results}
        lines: list[str] = []
        for insight in analysis.ai_insights:
            computed = results.get(insight.name)
            if computed is None:
                continue
            if insight.status.strip().lower() != computed.lower():
                continue  # never present an AI status that conflicts with the maths
            reason = html.escape(insight.reason.strip())
            if not reason:
                continue
            lines.append(
                f"<p><b>{html.escape(insight.name)}</b> — computed {computed}<br>{reason}</p>"
            )
            if insight.top_trips:
                lines.append(
                    "<p style='margin-left:12px'>Trips: "
                    + html.escape("; ".join(insight.top_trips))
                    + "</p>"
                )
        if lines:
            model = html.escape(analysis.ai_model) if analysis.ai_model else "Groq"
            self.ai_view.setHtml(
                f"<p style='color:{self._muted()}'>Generated by {model}. "
                "Explanation only; statuses and litres are local.</p>"
                + "".join(lines)
            )
        else:
            self.ai_view.setHtml(
                f"<p style='color:{self._muted()}'>No AI explanation was returned. "
                "Deterministic statuses and numbers are shown unchanged.</p>"
                "<p>Known routes still analyze fully offline. Add a Groq key in "
                "Settings for plain-language explanations and route fallback.</p>"
            )

    def _render_charts(self) -> None:
        self._figures = [
            actual_norm_figure(self._results, self._dark),
            diff_figure(self._results, self._dark),
        ]
        for host, figure in zip(
            (self.chart_actual_host, self.chart_diff_host), self._figures
        ):
            layout = host.layout()
            if layout is None:
                layout = QVBoxLayout(host)
                layout.setContentsMargins(0, 0, 0, 0)
            _clear_layout(layout)
            canvas = FigureCanvasQTAgg(figure)
            canvas.setMinimumHeight(230)
            layout.addWidget(canvas)
            canvas.draw()

    # -- exports -----------------------------------------------------------
    def export_excel(self) -> None:
        if not self._results:
            self.show_error("There are no results to export yet.", retry=False)
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Excel", "diesel_results.xlsx", "Excel files (*.xlsx)"
        )
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            write_excel(self._results, path)
        except Exception as exc:  # noqa: BLE001 - shown inline
            self.show_error(f"Excel export failed: {exc}", retry=False)
            return
        self.toast_requested.emit(f"Excel saved: {Path(path).name}")

    def export_csv(self) -> None:
        if not self._results:
            self.show_error("There are no results to export yet.", retry=False)
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export CSV", "diesel_results.csv", "CSV files (*.csv)"
        )
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            write_csv(self._results, path)
        except Exception as exc:  # noqa: BLE001
            self.show_error(f"CSV export failed: {exc}", retry=False)
            return
        self.toast_requested.emit(f"CSV saved: {Path(path).name}")

    def save_charts(self) -> None:
        if not self._figures:
            self.show_error("Analyze a day first to create charts.", retry=False)
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save charts", "diesel_charts.png", "PNG files (*.png)"
        )
        if not path:
            return
        try:
            saved = write_chart_pngs(self._figures, path)
        except Exception as exc:  # noqa: BLE001
            self.show_error(f"Chart export failed: {exc}", retry=False)
            return
        self.toast_requested.emit(
            f"Saved {len(saved)} chart(s) as {Path(saved[0]).name}…"
        )
