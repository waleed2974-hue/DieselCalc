"""Saved-day history: open, compare, re-analyze and delete."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.theme import DARK, LIGHT
from ui.widgets import (
    BusyBar,
    EmptyState,
    ErrorBanner,
    NumericItem,
    SectionHeader,
)


def _high_count(entry: dict) -> int:
    results = (entry.get("data", {}) or {}).get("results", []) or []
    count = 0
    for result in results:
        flag = str(result.get("flag", "") or "")
        if flag:
            count += flag == "High"
        else:
            count += str(result.get("status", "") or "") == "Over"
    return count


class HistoryScreen(QWidget):
    """Presentation for saved days. Database work stays in the main window."""

    open_requested = Signal(int)
    reanalyze_requested = Signal(int)
    delete_requested = Signal(list)
    refresh_requested = Signal()
    analyze_requested = Signal()
    retry_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._entries: list[dict] = []
        self._filtered: list[dict] = []
        self._empty_mode = "none"
        self._dark = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        layout.addWidget(
            SectionHeader(
                "History",
                "Every analyzed day is saved locally. Re-analyze applies the current "
                "destination scale; you choose whether to update the saved copy.",
            )
        )

        self.error = ErrorBanner()
        self.error.retry_requested.connect(self.retry_requested.emit)
        layout.addWidget(self.error)
        self.busy = BusyBar()
        layout.addWidget(self.busy)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by day, driver or route…")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Filter saved days")
        self.search.textChanged.connect(self._apply_filter)
        refresh = QPushButton("Refresh")
        refresh.setObjectName("ghost")
        refresh.setToolTip("Reload saved days from the local database")
        refresh.clicked.connect(self.refresh_requested.emit)
        top_row.addWidget(self.search, 1)
        top_row.addWidget(refresh)
        layout.addLayout(top_row)

        self.stack = QStackedWidget()
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Day", "Drivers", "High", "Total actual (L)", "Saved at", "Re-analyzed"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.setMinimumHeight(260)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, 5):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(self.open_selected)
        self.empty = EmptyState()
        self.empty.action_clicked.connect(self._on_empty_action)
        self.stack.addWidget(self.table)
        self.stack.addWidget(self.empty)
        layout.addWidget(self.stack, 3)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.open_btn = QPushButton("Open")
        self.open_btn.setObjectName("primary")
        self.open_btn.setToolTip("Open this saved day without recalculating")
        self.open_btn.clicked.connect(self.open_selected)
        self.reanalyze_btn = QPushButton("Re-analyze")
        self.reanalyze_btn.setToolTip(
            "Recalculate this day with the current destinations, tolerance and settings"
        )
        self.reanalyze_btn.clicked.connect(self.reanalyze_selected)
        self.compare_btn = QPushButton("Compare 2 days")
        self.compare_btn.setToolTip("Select exactly two saved days (Ctrl+click) to compare")
        self.compare_btn.clicked.connect(self.compare_selected)
        self.delete_btn = QPushButton("Delete")
        self.delete_btn.setObjectName("danger")
        self.delete_btn.setToolTip("Delete the selected saved day(s) after confirmation")
        self.delete_btn.clicked.connect(self.delete_selected)
        actions.addWidget(self.open_btn)
        actions.addWidget(self.reanalyze_btn)
        actions.addWidget(self.compare_btn)
        actions.addWidget(self.delete_btn)
        actions.addStretch(1)
        layout.addLayout(actions)

        compare_header = QHBoxLayout()
        compare_title = QLabel("Compare two saved days")
        compare_title.setObjectName("sectionTitle")
        self.compare_label = QLabel(
            "Select exactly two saved days, then click Compare 2 days."
        )
        self.compare_label.setObjectName("hint")
        self.compare_label.setWordWrap(True)
        compare_header.addWidget(compare_title)
        compare_header.addWidget(self.compare_label, 1)
        layout.addLayout(compare_header)

        self.compare_table = QTableWidget(0, 6)
        self.compare_table.setHorizontalHeaderLabels(
            [
                "Driver",
                "Day A actual",
                "Day A norm",
                "Day B actual",
                "Day B norm",
                "Actual change",
            ]
        )
        self.compare_table.verticalHeader().setVisible(False)
        self.compare_table.setAlternatingRowColors(True)
        self.compare_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.compare_table.setSortingEnabled(True)
        self.compare_table.setMinimumHeight(150)
        self.compare_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        layout.addWidget(self.compare_table, 2)

        self.set_entries([])

    # -- data --------------------------------------------------------------
    def set_entries(self, entries: list[dict]) -> None:
        self._entries = list(entries)
        self.error.clear()
        self.compare_table.setRowCount(0)
        self.compare_label.setText(
            "Select exactly two saved days, then click Compare 2 days."
        )
        self._apply_filter()

    def set_dark(self, dark: bool) -> None:
        """Re-render status colours for the active theme."""
        self._dark = dark
        self._apply_filter()

    def set_busy(self, busy: bool, text: str = "Working…") -> None:
        self.busy.start(text) if busy else self.busy.stop()
        for button in (
            self.open_btn,
            self.reanalyze_btn,
            self.compare_btn,
            self.delete_btn,
        ):
            button.setEnabled(not busy)
        self.table.setEnabled(not busy)
        self.search.setEnabled(not busy)

    def show_error(self, message: str, *, retry: bool = True) -> None:
        self.error.show_message(message, retry=retry)

    # -- filtering / table -------------------------------------------------
    def _apply_filter(self) -> None:
        query = self.search.text().strip().lower()
        filtered: list[dict] = []
        for entry in self._entries:
            data = entry.get("data", {}) or {}
            haystack = [str(entry.get("day", "")), str(entry.get("saved_at", ""))]
            for result in data.get("results", []) or []:
                haystack.append(str(result.get("driver", "")))
                haystack.extend(str(t) for t in result.get("trips", []) or [])
            if query and query not in " ".join(haystack).lower():
                continue
            filtered.append(entry)
        self._filtered = filtered
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        for row, entry in enumerate(filtered):
            self.table.insertRow(row)
            day_item = QTableWidgetItem(str(entry.get("day", "")))
            day_item.setData(Qt.ItemDataRole.UserRole, int(entry.get("id", 0)))
            self.table.setItem(row, 0, day_item)
            drivers = int(entry.get("drivers", 0) or 0)
            actual = float(entry.get("actual", 0) or 0)
            high = _high_count(entry)
            self.table.setItem(row, 1, NumericItem(str(drivers), drivers))
            high_item = NumericItem(str(high), high)
            if high:
                high_item.setForeground(
                    QColor((DARK if self._dark else LIGHT)["red"])
                )
            self.table.setItem(row, 2, high_item)
            self.table.setItem(row, 3, NumericItem(f"{actual:,.0f}", actual))
            self.table.setItem(row, 4, QTableWidgetItem(str(entry.get("saved_at", ""))))
            self.table.setItem(
                row,
                5,
                QTableWidgetItem(str(entry.get("reanalyzed_at", "") or "—")),
            )
        self.table.setSortingEnabled(True)
        self.table.resizeRowsToContents()

        if not self._entries:
            self._empty_mode = "none"
            self.empty.set_content(
                "🗂",
                "No saved days yet",
                "Analyze a paste to create the first saved day. Saved days power "
                "History, comparisons and trend prediction.",
                "Go to Analyze",
            )
            self.stack.setCurrentWidget(self.empty)
        elif not filtered:
            self._empty_mode = "filter"
            self.empty.set_content(
                "🔎",
                "No saved days match",
                "Clear the search to see every saved day.",
                "Clear search",
            )
            self.stack.setCurrentWidget(self.empty)
        else:
            self.stack.setCurrentWidget(self.table)

    def _on_empty_action(self) -> None:
        if self._empty_mode == "filter":
            self.search.clear()
        else:
            self.analyze_requested.emit()

    def _selected_entries(self) -> list[dict]:
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        selected: list[dict] = []
        for row in rows:
            item = self.table.item(row, 0)
            if item is None:
                continue
            entry_id = item.data(Qt.ItemDataRole.UserRole)
            for entry in self._filtered:
                if int(entry.get("id", 0)) == entry_id:
                    selected.append(entry)
                    break
        return selected

    # -- actions -----------------------------------------------------------
    def open_selected(self) -> None:
        selected = self._selected_entries()
        if len(selected) != 1:
            self.show_error("Select exactly one saved day to open.", retry=False)
            return
        self.open_requested.emit(int(selected[0].get("id", 0)))

    def reanalyze_selected(self) -> None:
        selected = self._selected_entries()
        if len(selected) != 1:
            self.show_error("Select exactly one saved day to re-analyze.", retry=False)
            return
        self.reanalyze_requested.emit(int(selected[0].get("id", 0)))

    def compare_selected(self) -> None:
        selected = self._selected_entries()
        if len(selected) != 2:
            self.show_error(
                "Select exactly two saved days (Ctrl+click) to compare.", retry=False
            )
            return
        first, second = selected
        a_results = {
            str(r.get("driver", "")): r
            for r in (first.get("data", {}) or {}).get("results", []) or []
        }
        b_results = {
            str(r.get("driver", "")): r
            for r in (second.get("data", {}) or {}).get("results", []) or []
        }
        drivers = sorted(set(a_results) | set(b_results), key=str.lower)
        self.compare_label.setText(
            f"Comparing {first.get('day', '?')} (A) with {second.get('day', '?')} (B). "
            "Positive change means B used more."
        )
        self.compare_table.setSortingEnabled(False)
        self.compare_table.setRowCount(0)
        for row, driver in enumerate(drivers):
            ra = a_results.get(driver, {})
            rb = b_results.get(driver, {})
            a_actual = float(ra.get("actual", 0) or 0)
            b_actual = float(rb.get("actual", 0) or 0)
            a_norm = float(ra.get("norm_max", ra.get("norm", 0)) or 0)
            b_norm = float(rb.get("norm_max", rb.get("norm", 0)) or 0)
            change = b_actual - a_actual
            self.compare_table.insertRow(row)
            self.compare_table.setItem(row, 0, QTableWidgetItem(driver))
            self.compare_table.setItem(row, 1, NumericItem(f"{a_actual:,.0f}", a_actual))
            self.compare_table.setItem(row, 2, NumericItem(f"{a_norm:,.0f}", a_norm))
            self.compare_table.setItem(row, 3, NumericItem(f"{b_actual:,.0f}", b_actual))
            self.compare_table.setItem(row, 4, NumericItem(f"{b_norm:,.0f}", b_norm))
            self.compare_table.setItem(row, 5, NumericItem(f"{change:+,.0f}", change))
        self.compare_table.setSortingEnabled(True)
        self.compare_table.resizeRowsToContents()

    def delete_selected(self) -> None:
        selected = self._selected_entries()
        if not selected:
            self.show_error("Select at least one saved day to delete.", retry=False)
            return
        answer = QMessageBox.question(
            self,
            "Delete saved days",
            f"Delete {len(selected)} saved day(s)? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.delete_requested.emit([int(e.get("id", 0)) for e in selected])
