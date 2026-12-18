"""Searchable destination manager used inside Settings > Destinations."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from destinations import DestinationError, DestinationManager
from models import Destination
from ui.dialogs import DestinationDialog
from ui.theme import DARK, LIGHT
from ui.widgets import ErrorBanner, InfoBanner, NumericItem, SectionHeader


class DestinationsScreen(QWidget):
    """CRUD, enable/disable, duplicate, CSV import/export and search."""

    changed = Signal()
    toast_requested = Signal(str)

    def __init__(self, manager: DestinationManager, parent: QWidget | None = None):
        super().__init__(parent)
        self.manager = manager
        self._destinations: list[Destination] = []
        self._dark = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        layout.addWidget(
            SectionHeader(
                "Destinations",
                "The norm scale used for matching and analysis. Exact name → alias → "
                "fuzzy → Groq → manual. Back-load norm is optional.",
            )
        )

        self.error = ErrorBanner()
        layout.addWidget(self.error)
        self.info = InfoBanner()
        layout.addWidget(self.info)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search destinations or aliases…")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search destinations")
        self.search.textChanged.connect(self._reload)
        self.show_inactive = QCheckBox("Show inactive")
        self.show_inactive.setChecked(True)
        self.show_inactive.setToolTip("Include disabled destinations in the list")
        self.show_inactive.toggled.connect(self._reload)
        self.count_label = QLabel("")
        self.count_label.setObjectName("hint")
        search_row.addWidget(self.search, 1)
        search_row.addWidget(self.show_inactive)
        search_row.addWidget(self.count_label)
        layout.addLayout(search_row)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Active", "Destination", "Norm (L)", "Back-load norm (L)", "Aliases"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.setMinimumHeight(300)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.doubleClicked.connect(self._edit_selected)
        layout.addWidget(self.table, 1)

        row_one = QHBoxLayout()
        row_one.setSpacing(8)
        self.add_btn = QPushButton("Add destination")
        self.add_btn.setObjectName("primary")
        self.add_btn.setToolTip("Add a new destination, norm and optional aliases")
        self.add_btn.clicked.connect(self._add)
        self.edit_btn = QPushButton("Edit")
        self.edit_btn.setToolTip("Edit the selected destination")
        self.edit_btn.clicked.connect(self._edit_selected)
        self.duplicate_btn = QPushButton("Duplicate")
        self.duplicate_btn.setToolTip("Copy the selected destination under a new name")
        self.duplicate_btn.clicked.connect(self._duplicate_selected)
        self.toggle_btn = QPushButton("Disable")
        self.toggle_btn.setToolTip("Enable or disable the selected destination")
        self.toggle_btn.clicked.connect(self._toggle_selected)
        self.delete_btn = QPushButton("Delete")
        self.delete_btn.setObjectName("danger")
        self.delete_btn.setToolTip("Delete the selected destination(s) after confirmation")
        self.delete_btn.clicked.connect(self._delete_selected)
        row_one.addWidget(self.add_btn)
        row_one.addWidget(self.edit_btn)
        row_one.addWidget(self.duplicate_btn)
        row_one.addWidget(self.toggle_btn)
        row_one.addWidget(self.delete_btn)
        row_one.addStretch(1)
        layout.addLayout(row_one)

        row_two = QHBoxLayout()
        row_two.setSpacing(8)
        self.import_btn = QPushButton("Import CSV…")
        self.import_btn.setToolTip("Add or update destinations from a CSV file")
        self.import_btn.clicked.connect(self._import_csv)
        self.export_btn = QPushButton("Export CSV…")
        self.export_btn.setToolTip("Write every destination to a CSV file")
        self.export_btn.clicked.connect(self._export_csv)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setObjectName("ghost")
        self.refresh_btn.setToolTip("Reload the destination list")
        self.refresh_btn.clicked.connect(self.refresh)
        row_two.addWidget(self.import_btn)
        row_two.addWidget(self.export_btn)
        row_two.addWidget(self.refresh_btn)
        row_two.addStretch(1)
        layout.addLayout(row_two)

        note = QLabel(
            "Numeric validation and duplicate-name/alias checks run before saving. "
            "Disabling a destination keeps its saved data but removes it from matching."
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.refresh()

    # -- list --------------------------------------------------------------
    def set_dark(self, dark: bool) -> None:
        """Re-render row colours for the active theme."""
        self._dark = dark
        self._reload()

    def refresh(self) -> None:
        self.error.clear()
        self._reload()

    def _reload(self) -> None:
        selected_ids = {d.id for d in self._selected_destinations()}
        try:
            self._destinations = self.manager.list(
                self.search.text(), include_inactive=self.show_inactive.isChecked()
            )
        except Exception as exc:  # noqa: BLE001 - inline error
            self.error.show_message(f"Could not load destinations: {exc}", retry=False)
            self._destinations = []
        colors = DARK if self._dark else LIGHT
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        for row, destination in enumerate(self._destinations):
            self.table.insertRow(row)
            active_item = QTableWidgetItem("Active" if destination.active else "Disabled")
            active_item.setForeground(
                QColor(colors["green"] if destination.active else colors["muted"])
            )
            self.table.setItem(row, 0, active_item)
            name_item = QTableWidgetItem(destination.name)
            name_item.setData(Qt.ItemDataRole.UserRole, destination.id)
            if not destination.active:
                name_item.setForeground(QColor(colors["muted"]))
            self.table.setItem(row, 1, name_item)
            self.table.setItem(
                row, 2, NumericItem(f"{destination.norm_litres:g}", destination.norm_litres)
            )
            backload = destination.back_load_norm_litres
            self.table.setItem(
                row,
                3,
                NumericItem(
                    "global" if backload is None else f"{backload:g}",
                    backload if backload is not None else -1,
                ),
            )
            aliases_item = QTableWidgetItem(", ".join(destination.aliases))
            aliases_item.setToolTip(", ".join(destination.aliases))
            self.table.setItem(row, 4, aliases_item)
            if destination.id in selected_ids:
                self.table.selectRow(row)
        self.table.setSortingEnabled(True)
        self.table.resizeRowsToContents()
        active_count = sum(1 for d in self._destinations if d.active)
        self.count_label.setText(
            f"{len(self._destinations)} shown · {active_count} active"
        )
        self._update_buttons()

    def _selected_destinations(self) -> list[Destination]:
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        selected: list[Destination] = []
        for row in rows:
            item = self.table.item(row, 1)
            if item is None:
                continue
            destination_id = item.data(Qt.ItemDataRole.UserRole)
            for destination in self._destinations:
                if destination.id == destination_id:
                    selected.append(destination)
                    break
        return selected

    def _update_buttons(self) -> None:
        selected = self._selected_destinations()
        one = len(selected) == 1
        self.edit_btn.setEnabled(one)
        self.duplicate_btn.setEnabled(one)
        self.toggle_btn.setEnabled(one)
        self.delete_btn.setEnabled(bool(selected))
        if one:
            self.toggle_btn.setText("Disable" if selected[0].active else "Enable")
        else:
            self.toggle_btn.setText("Enable/Disable")

    # -- actions -----------------------------------------------------------
    def _add(self) -> None:
        dialog = DestinationDialog(self.manager, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.refresh()
        self.changed.emit()
        self.toast_requested.emit("Destination added.")

    def _edit_selected(self) -> None:
        selected = self._selected_destinations()
        if len(selected) != 1:
            self.error.show_message("Select exactly one destination to edit.", retry=False)
            return
        dialog = DestinationDialog(self.manager, destination=selected[0], parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.refresh()
        self.changed.emit()
        self.toast_requested.emit("Destination updated.")

    def _duplicate_selected(self) -> None:
        selected = self._selected_destinations()
        if len(selected) != 1:
            self.error.show_message(
                "Select exactly one destination to duplicate.", retry=False
            )
            return
        source = selected[0]
        dialog = DestinationDialog(
            self.manager,
            initial_name=f"{source.name} copy",
            template=source,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.refresh()
        self.changed.emit()
        self.toast_requested.emit("Destination duplicated. Edit its norm or aliases as needed.")

    def _toggle_selected(self) -> None:
        selected = self._selected_destinations()
        if len(selected) != 1:
            self.error.show_message(
                "Select exactly one destination to enable or disable.", retry=False
            )
            return
        destination = selected[0]
        try:
            self.manager.set_active(destination.id or 0, not destination.active)
        except Exception as exc:  # noqa: BLE001
            self.error.show_message(f"Could not update the destination: {exc}", retry=False)
            return
        self.refresh()
        self.changed.emit()
        state = "enabled" if not destination.active else "disabled"
        self.toast_requested.emit(f"'{destination.name}' {state}.")

    def _delete_selected(self) -> None:
        selected = self._selected_destinations()
        if not selected:
            self.error.show_message(
                "Select at least one destination to delete.", retry=False
            )
            return
        names = ", ".join(d.name for d in selected[:3])
        if len(selected) > 3:
            names += "…"
        answer = QMessageBox.question(
            self,
            "Delete destinations",
            f"Delete {len(selected)} destination(s)?\n\n{names}\n\n"
            "Saved days keep their old results. This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            for destination in selected:
                self.manager.delete(destination.id or 0)
        except Exception as exc:  # noqa: BLE001
            self.error.show_message(f"Could not delete: {exc}", retry=False)
            return
        self.refresh()
        self.changed.emit()
        self.toast_requested.emit(f"Deleted {len(selected)} destination(s).")

    def _import_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import destinations", "", "CSV files (*.csv)"
        )
        if not path:
            return
        try:
            report = self.manager.import_csv(path)
        except (DestinationError, OSError, ValueError) as exc:
            self.error.show_message(f"CSV import failed: {exc}", retry=False)
            return
        message = f"CSV import: {report.summary()}."
        if report.errors:
            message += " " + " ".join(report.errors[:3])
            if len(report.errors) > 3:
                message += f" (+{len(report.errors) - 3} more)"
            self.info.show_message(message)
        else:
            self.info.clear()
            self.toast_requested.emit(message)
        self.refresh()
        if report.added or report.updated:
            self.changed.emit()

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Export destinations", "destinations.csv", "CSV files (*.csv)"
        )
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            count = self.manager.export_csv(path)
        except (DestinationError, OSError, ValueError) as exc:
            self.error.show_message(f"CSV export failed: {exc}", retry=False)
            return
        self.toast_requested.emit(f"Exported {count} destination(s) to {Path(path).name}.")
