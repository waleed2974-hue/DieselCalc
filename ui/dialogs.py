"""Dialogs for destination editing and manual route fixes."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QAbstractItemView,
    QHeaderView,
)

from destinations import DestinationError, DestinationManager
from models import Destination, UnmatchedLine
from ui.widgets import ErrorBanner


class DestinationDialog(QDialog):
    """Add/edit one destination with duplicate and numeric validation."""

    def __init__(
        self,
        manager: DestinationManager,
        destination: Destination | None = None,
        *,
        initial_name: str = "",
        template: Destination | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.manager = manager
        self.destination = destination
        # A template pre-fills the fields for "Duplicate" without editing the
        # original destination.
        self.template = template
        self.result_destination: Destination | None = None
        self.setWindowTitle("Edit destination" if destination else "Add destination")
        self.setMinimumWidth(500)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        title = QLabel("Edit destination" if destination else "Add destination")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        hint = QLabel(
            "Norm litres are required. Back-load norm is optional; when blank the "
            "global back-load range from Settings is used."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setSpacing(10)
        source = destination or template
        initial = initial_name or (source.name if source else "")
        self.name_edit = QLineEdit(initial)
        self.name_edit.setPlaceholderText("e.g. Al Ain Coca-Cola to DIP")
        self.norm_spin = QDoubleSpinBox()
        self.norm_spin.setRange(0, 1_000_000)
        self.norm_spin.setDecimals(1)
        self.norm_spin.setSuffix(" L")
        self.norm_spin.setValue(source.norm_litres if source else 0)
        self.backload_check = QCheckBox("Use a destination-specific back-load norm")
        self.backload_spin = QDoubleSpinBox()
        self.backload_spin.setRange(0, 1_000_000)
        self.backload_spin.setDecimals(1)
        self.backload_spin.setSuffix(" L")
        has_backload = bool(source and source.back_load_norm_litres is not None)
        self.backload_check.setChecked(has_backload)
        self.backload_spin.setValue(
            source.back_load_norm_litres
            if source and source.back_load_norm_litres is not None
            else 0
        )
        self.backload_spin.setEnabled(has_backload)
        self.backload_check.toggled.connect(self.backload_spin.setEnabled)
        self.aliases_edit = QLineEdit(
            ", ".join(source.aliases) if source and not template else ""
        )
        self.aliases_edit.setPlaceholderText("DIP, DIP Techno Park (comma separated)")
        self.active_check = QCheckBox("Active (use in matching and analysis)")
        self.active_check.setChecked(source.active if source else True)

        form.addRow("Route name:", self.name_edit)
        form.addRow("Norm litres:", self.norm_spin)
        form.addRow("", self.backload_check)
        form.addRow("Back-load norm:", self.backload_spin)
        form.addRow("Aliases:", self.aliases_edit)
        form.addRow("", self.active_check)
        layout.addLayout(form)

        self.error = ErrorBanner()
        layout.addWidget(self.error)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save destination")
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

        self.name_edit.setFocus()

    def _aliases(self) -> list[str]:
        return [
            part.strip()
            for part in self.aliases_edit.text().replace(";", ",").split(",")
            if part.strip()
        ]

    def _save(self) -> None:
        backload = (
            self.backload_spin.value() if self.backload_check.isChecked() else None
        )
        try:
            if self.destination:
                self.result_destination = self.manager.update(
                    self.destination.id or 0,
                    name=self.name_edit.text(),
                    norm_litres=self.norm_spin.value(),
                    back_load_norm_litres=backload,
                    aliases=self._aliases(),
                    active=self.active_check.isChecked(),
                )
            else:
                self.result_destination = self.manager.add(
                    self.name_edit.text(),
                    self.norm_spin.value(),
                    backload,
                    self._aliases(),
                    self.active_check.isChecked(),
                )
        except DestinationError as exc:
            self.error.show_message(str(exc), retry=False)
            return
        self.accept()


class ManualFixDialog(QDialog):
    """Map unmatched lines to routes, optionally adding a proposed new route."""

    def __init__(
        self,
        manager: DestinationManager,
        items: list[UnmatchedLine],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.manager = manager
        self.items = list(items)
        self.saved_count = 0
        self.setWindowTitle("Fix unmatched routes")
        self.setMinimumSize(900, 480)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        title = QLabel("Fix unmatched routes")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        hint = QLabel(
            "Matching order: exact name → alias → fuzzy → Groq → manual. "
            "Choose a route for each line; the destination text is saved as an alias "
            "so the same line matches next time. A proposed new route can be added to "
            "the scale with its own norm."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            ["Unmatched line", "Driver", "Map to route", "New alias (optional)"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        self.error = ErrorBanner()
        layout.addWidget(self.error)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        apply = QPushButton("Apply fixes and re-analyze")
        apply.setObjectName("primary")
        apply.clicked.connect(self._apply)
        buttons.addWidget(cancel)
        buttons.addWidget(apply)
        layout.addLayout(buttons)

        self._fill_table()

    def _routes(self) -> list[str]:
        return [d.name for d in self.manager.list(include_inactive=False)]

    def _fill_table(self) -> None:
        self.table.setRowCount(0)
        routes = self._routes()
        for row, item in enumerate(self.items):
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(item.line))
            self.table.setItem(row, 1, QTableWidgetItem(item.driver))
            combo = QComboBox()
            combo.addItem("— choose a route —", None)
            for route in routes:
                combo.addItem(route, ("route", route))
            if item.ai_route in routes:
                combo.setCurrentText(item.ai_route)
            if item.proposed_route:
                combo.addItem(
                    f"＋ Add new: {item.proposed_route}",
                    ("new", item.proposed_route),
                )
            self.table.setCellWidget(row, 2, combo)
            alias = QLineEdit(item.destination)
            alias.setPlaceholderText("Alias saved for this route")
            self.table.setCellWidget(row, 3, alias)

    def _add_route_to_combos(self, route: str) -> None:
        for row in range(self.table.rowCount()):
            combo = self.table.cellWidget(row, 2)
            if not isinstance(combo, QComboBox):
                continue
            exists = any(
                combo.itemData(i) == ("route", route) for i in range(combo.count())
            )
            if not exists:
                combo.addItem(route, ("route", route))

    def _apply(self) -> None:
        errors: list[str] = []
        saved = 0
        for row, item in enumerate(self.items):
            combo = self.table.cellWidget(row, 2)
            if not isinstance(combo, QComboBox):
                continue
            data = combo.currentData()
            if not data:
                continue
            if isinstance(data, tuple) and data[0] == "new":
                dialog = DestinationDialog(
                    self.manager,
                    initial_name=data[1],
                    parent=self,
                )
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    continue
                if dialog.result_destination:
                    route = dialog.result_destination.name
                    self._add_route_to_combos(route)
                    combo.setCurrentText(route)
                else:
                    continue
            else:
                route = str(data[1]) if isinstance(data, tuple) else str(data)

            alias_widget = self.table.cellWidget(row, 3)
            alias = alias_widget.text().strip() if isinstance(alias_widget, QLineEdit) else ""
            alias = alias or item.destination
            destination = self.manager.get_by_name(route)
            if not destination:
                errors.append(f"Route '{route}' no longer exists.")
                continue
            aliases = list(destination.aliases)
            if alias and alias.lower() not in {a.lower() for a in aliases}:
                aliases.append(alias)
            try:
                self.manager.update(
                    destination.id or 0,
                    name=destination.name,
                    norm_litres=destination.norm_litres,
                    back_load_norm_litres=destination.back_load_norm_litres,
                    aliases=aliases,
                    active=destination.active,
                )
                saved += 1
            except DestinationError as exc:
                errors.append(str(exc))

        if errors:
            self.error.show_message(" ".join(errors[:4]), retry=False)
            return
        if not saved:
            self.error.show_message(
                "Choose at least one route (or add a proposed new route) first.",
                retry=False,
            )
            return
        self.saved_count = saved
        self.accept()
