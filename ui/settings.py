"""General settings: norms rules, trends and Groq configuration."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ui.widgets import ErrorBanner, SectionHeader


class SettingsScreen(QWidget):
    """Validates settings locally and emits one plain dictionary to save."""

    settings_saved = Signal(dict)
    reload_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)

        outer.addWidget(
            SectionHeader(
                "Settings",
                "These values apply to the next analysis. Saved days keep their "
                "original results until you re-analyze them.",
            )
        )

        self.error = ErrorBanner()
        outer.addWidget(self.error)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(10)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # Status rules ------------------------------------------------------
        rules = QGroupBox("Status rules")
        rules_form = QFormLayout(rules)
        rules_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        rules_form.setSpacing(8)
        self.tolerance_spin = self._percent_spin()
        self.watch_spin = self._percent_spin()
        rules_form.addRow("Tolerance above norm:", self.tolerance_spin)
        rules_form.addRow("Watch margin below High limit:", self.watch_spin)
        rules_help = QLabel(
            "High = actual above norm + tolerance. Watch = within the margin just "
            "below that High limit. Everything else is Normal."
        )
        rules_help.setObjectName("hint")
        rules_help.setWordWrap(True)
        rules_form.addRow("", rules_help)
        layout.addWidget(rules)

        # Back-load / waiting ----------------------------------------------
        extras = QGroupBox("Back loads and waiting")
        extras_form = QFormLayout(extras)
        extras_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        extras_form.setSpacing(8)
        self.backload_min_spin = self._litre_spin()
        self.backload_max_spin = self._litre_spin()
        self.wait_allowance_spin = self._litre_spin()
        self.wait_per_spin = QDoubleSpinBox()
        self.wait_per_spin.setRange(0.1, 1000)
        self.wait_per_spin.setDecimals(1)
        self.wait_per_spin.setSuffix(" h")
        extras_form.addRow("Global back-load minimum:", self.backload_min_spin)
        extras_form.addRow("Global back-load maximum:", self.backload_max_spin)
        extras_form.addRow("Waiting allowance:", self.wait_allowance_spin)
        extras_form.addRow("Waiting allowance per:", self.wait_per_spin)
        extras_help = QLabel(
            "A destination-specific back-load norm overrides the global range. "
            "Waiting adds allowance × wait hours ÷ hours-per-allowance to the trip norm."
        )
        extras_help.setObjectName("hint")
        extras_help.setWordWrap(True)
        extras_form.addRow("", extras_help)
        layout.addWidget(extras)

        # Trends ------------------------------------------------------------
        trends = QGroupBox("Trend prediction")
        trends_form = QFormLayout(trends)
        trends_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        trends_form.setSpacing(8)
        self.trend_window_spin = QSpinBox()
        self.trend_window_spin.setRange(1, 365)
        self.trend_window_spin.setSuffix(" saved days")
        self.min_trend_spin = QSpinBox()
        self.min_trend_spin.setRange(1, 30)
        self.min_trend_spin.setSuffix(" saved days")
        trends_form.addRow("Window:", self.trend_window_spin)
        trends_form.addRow("Minimum days needed:", self.min_trend_spin)
        trends_help = QLabel(
            "Days are distinct saved days. If there are fewer than the minimum, "
            "Trends shows a clear insufficient-data message instead of guessing."
        )
        trends_help.setObjectName("hint")
        trends_help.setWordWrap(True)
        trends_form.addRow("", trends_help)
        layout.addWidget(trends)

        # Groq --------------------------------------------------------------
        groq = QGroupBox("Groq AI")
        groq_form = QFormLayout(groq)
        groq_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        groq_form.setSpacing(8)
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Leave blank to use GROQ_API_KEY")
        self.key_edit.setAccessibleName("Groq API key")
        self.remove_key_check = QCheckBox("Remove the saved key")
        self.remove_key_check.setToolTip(
            "Delete the key stored in the local database; an environment key is not affected"
        )
        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText("openai/gpt-oss-120b")
        self.ai_status = QLabel("")
        self.ai_status.setObjectName("hint")
        self.ai_status.setWordWrap(True)
        groq_form.addRow("API key:", self.key_edit)
        groq_form.addRow("", self.remove_key_check)
        groq_form.addRow("Model:", self.model_edit)
        groq_form.addRow("Status:", self.ai_status)
        groq_help = QLabel(
            "The key is stored only in the local SQLite database and is never "
            "logged, exported or written into the source. Leave the key field blank "
            "to keep the current key. If a key was ever shared or committed, rotate it."
        )
        groq_help.setObjectName("hint")
        groq_help.setWordWrap(True)
        groq_form.addRow("", groq_help)
        layout.addWidget(groq)

        # Data --------------------------------------------------------------
        data = QGroupBox("Data")
        data_layout = QVBoxLayout(data)
        self.db_label = QLabel("")
        self.db_label.setObjectName("hint")
        self.db_label.setWordWrap(True)
        self.db_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        data_layout.addWidget(self.db_label)
        data_help = QLabel(
            "Database upgrades are additive. A backup is written before the first "
            "migration, and saved days are never dropped or rewritten automatically. "
            "The theme is changed from the top bar and saved immediately."
        )
        data_help.setObjectName("hint")
        data_help.setWordWrap(True)
        data_layout.addWidget(data_help)
        layout.addWidget(data)

        buttons = QHBoxLayout()
        self.reload_btn = QPushButton("Reload")
        self.reload_btn.setObjectName("ghost")
        self.reload_btn.setToolTip("Discard edits and load the saved settings")
        self.reload_btn.clicked.connect(self.reload_requested.emit)
        self.save_btn = QPushButton("Save settings")
        self.save_btn.setObjectName("primary")
        self.save_btn.setToolTip("Validate and save these settings locally")
        self.save_btn.clicked.connect(self._save)
        buttons.addWidget(self.reload_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.save_btn)
        layout.addLayout(buttons)
        layout.addStretch(1)

    @staticmethod
    def _percent_spin() -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0, 100)
        spin.setDecimals(1)
        spin.setSuffix(" %")
        return spin

    @staticmethod
    def _litre_spin() -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0, 100000)
        spin.setDecimals(1)
        spin.setSuffix(" L")
        return spin

    # -- data --------------------------------------------------------------
    def set_values(
        self,
        values: dict,
        *,
        has_saved_key: bool,
        env_key: bool,
        db_path: str = "",
    ) -> None:
        self.error.clear()
        self.tolerance_spin.setValue(float(values.get("tolerance", 5)))
        self.watch_spin.setValue(float(values.get("watch_margin_pct", 3)))
        self.backload_min_spin.setValue(float(values.get("backload_norm_min", 190)))
        self.backload_max_spin.setValue(float(values.get("backload_norm_max", 200)))
        self.wait_allowance_spin.setValue(
            float(values.get("wait_allowance_liters", 32))
        )
        self.wait_per_spin.setValue(float(values.get("wait_per_hours", 12)))
        self.trend_window_spin.setValue(int(values.get("trend_window_days", 14)))
        self.min_trend_spin.setValue(int(values.get("min_trend_days", 3)))
        self.model_edit.setText(str(values.get("groq_model", "")))
        self.key_edit.clear()
        self.remove_key_check.setChecked(False)
        if has_saved_key:
            self.key_edit.setPlaceholderText(
                "A saved key is set — leave blank to keep it"
            )
        elif env_key:
            self.key_edit.setPlaceholderText(
                "Using GROQ_API_KEY from the environment — leave blank"
            )
        else:
            self.key_edit.setPlaceholderText("gsk_… or leave blank to use GROQ_API_KEY")
        if has_saved_key:
            self.ai_status.setText("AI ready · a key is saved in this database.")
        elif env_key:
            self.ai_status.setText("AI ready · using GROQ_API_KEY from the environment.")
        else:
            self.ai_status.setText(
                "AI offline · known routes still analyze fully offline. "
                "Add a key for Clarify, route fallback and explanations."
            )
        self.db_label.setText(f"Database: {db_path or 'local SQLite database'}")

    def _save(self) -> None:
        tolerance = self.tolerance_spin.value()
        watch = self.watch_spin.value()
        backload_min = self.backload_min_spin.value()
        backload_max = self.backload_max_spin.value()
        wait_allowance = self.wait_allowance_spin.value()
        wait_per = self.wait_per_spin.value()
        window = self.trend_window_spin.value()
        min_days = self.min_trend_spin.value()
        key = self.key_edit.text().strip()
        remove_key = self.remove_key_check.isChecked()

        if backload_min > backload_max:
            self.error.show_message(
                "Global back-load minimum cannot be greater than the maximum.",
                retry=False,
            )
            return
        if wait_allowance > 0 and wait_per <= 0:
            self.error.show_message(
                "Waiting allowance per must be greater than zero.", retry=False
            )
            return
        if min_days > window:
            self.error.show_message(
                "Minimum trend days cannot be greater than the trend window.",
                retry=False,
            )
            return
        if key and remove_key:
            self.error.show_message(
                "Enter a new key or tick Remove the saved key, not both.", retry=False
            )
            return

        self.error.clear()
        self.settings_saved.emit(
            {
                "tolerance": tolerance,
                "watch_margin_pct": watch,
                "backload_norm_min": backload_min,
                "backload_norm_max": backload_max,
                "wait_allowance_liters": wait_allowance,
                "wait_per_hours": wait_per,
                "trend_window_days": window,
                "min_trend_days": min_days,
                "groq_model": self.model_edit.text().strip(),
                "groq_api_key": key,
                "remove_saved_key": remove_key,
            }
        )

    def show_error(self, message: str) -> None:
        self.error.show_message(message, retry=False)
