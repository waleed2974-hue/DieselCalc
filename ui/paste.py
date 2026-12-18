"""Step 1: paste screen."""

from __future__ import annotations

from PySide6.QtCore import QDate, Signal
from PySide6.QtWidgets import (
    QDateEdit,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.widgets import BusyBar, ErrorBanner, InfoBanner, SectionHeader

SAMPLE_TEXT = (
    "Khurram Shahzad 430 liter\n"
    "Al Ain Coca-Cola to DIP Techno Park\n"
    "Back Load can pack to Al Ain\n"
    "Al Ain Coca-Cola to DIP\n"
    "Back Load crown to Al Ain"
)


class PasteScreen(QWidget):
    clarify_requested = Signal()
    analyze_raw_requested = Signal()
    open_settings_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.ai_available = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        layout.addWidget(
            SectionHeader(
                "Step 1 · Paste",
                "Paste the raw WhatsApp diesel message. Clarify lets Groq clean it; "
                "you can always edit the result before analyzing.",
            )
        )

        self.key_banner = InfoBanner()
        self.key_banner.action_clicked.connect(self.open_settings_requested.emit)
        layout.addWidget(self.key_banner)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        card_layout.setSpacing(10)

        date_row = QHBoxLayout()
        date_row.addWidget(QLabel("Day:"))
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd/MM/yy")
        self.date_edit.setDate(QDate.currentDate())
        self.date_edit.setToolTip("The saved day used in History and Trends")
        date_row.addWidget(self.date_edit)
        date_row.addStretch(1)
        date_row.addWidget(QLabel("Ctrl+Enter analyzes from any step"))
        card_layout.addLayout(date_row)

        self.paste_box = QPlainTextEdit()
        self.paste_box.setPlaceholderText(SAMPLE_TEXT)
        self.paste_box.setMinimumHeight(240)
        self.paste_box.setAccessibleName("Raw WhatsApp diesel message")
        card_layout.addWidget(self.paste_box, 1)
        layout.addWidget(card, 1)

        actions = QHBoxLayout()
        self.clarify_btn = QPushButton("Clarify with Groq AI")
        self.clarify_btn.setObjectName("primary")
        self.clarify_btn.setToolTip("Send the whole paste to Groq and get a clean, editable pattern")
        self.clarify_btn.clicked.connect(self.clarify_requested.emit)
        self.analyze_btn = QPushButton("Analyze raw text")
        self.analyze_btn.setToolTip("Parse and calculate without sending anything to Groq")
        self.analyze_btn.clicked.connect(self.analyze_raw_requested.emit)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setObjectName("ghost")
        self.clear_btn.setToolTip("Clear the paste and any AI preview")
        self.clear_btn.clicked.connect(self.clear)
        actions.addWidget(self.clarify_btn)
        actions.addWidget(self.analyze_btn)
        actions.addWidget(self.clear_btn)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.busy = BusyBar()
        layout.addWidget(self.busy)
        self.error = ErrorBanner()
        self.error.retry_requested.connect(self._retry)
        layout.addWidget(self.error)

        guide = QLabel(
            "Known routes and aliases are matched locally. Only unknown trip lines "
            "are sent to Groq, and each answer is cached in SQLite. If a line still "
            "cannot be mapped, you can fix it manually or add the route to the scale."
        )
        guide.setObjectName("hint")
        guide.setWordWrap(True)
        layout.addWidget(guide)

        self.set_ai_available(False)

    # -- state -------------------------------------------------------------
    def text(self) -> str:
        return self.paste_box.toPlainText().strip()

    def set_text(self, text: str) -> None:
        self.paste_box.setPlainText(text)

    def date_text(self) -> str:
        return self.date_edit.date().toString("dd/MM/yy")

    def set_date_text(self, text: str) -> None:
        for fmt in ("dd/MM/yy", "dd/MM/yyyy", "yyyy-MM-dd"):
            value = QDate.fromString(str(text or ""), fmt)
            if value.isValid():
                self.date_edit.setDate(value)
                return

    def clear(self) -> None:
        self.paste_box.clear()
        self.error.clear()
        self.busy.stop()

    def set_ai_available(self, available: bool) -> None:
        self.ai_available = available
        if available:
            self.clarify_btn.setObjectName("primary")
            self.analyze_btn.setObjectName("")
            self.clarify_btn.setEnabled(True)
            self.clarify_btn.setToolTip(
                "Send the whole paste to Groq and get a clean, editable pattern"
            )
            self.key_banner.clear()
        else:
            self.clarify_btn.setObjectName("")
            self.analyze_btn.setObjectName("primary")
            self.clarify_btn.setEnabled(False)
            self.clarify_btn.setToolTip("Add a Groq API key in Settings to use AI cleanup")
            self.key_banner.show_message(
                "No Groq API key is configured. Known routes still analyze fully offline. "
                "Add a key in Settings for AI cleanup, route fallback and explanations.",
                action_text="Add key",
            )
        for button in (self.clarify_btn, self.analyze_btn):
            button.style().unpolish(button)
            button.style().polish(button)

    def set_busy(self, busy: bool, text: str = "Working…") -> None:
        self.busy.start(text) if busy else self.busy.stop()
        self.clarify_btn.setEnabled(not busy and self.ai_available)
        self.analyze_btn.setEnabled(not busy)
        self.clear_btn.setEnabled(not busy)
        self.paste_box.setReadOnly(busy)

    def show_error(self, message: str, *, retry: bool = True) -> None:
        self.error.show_message(message, retry=retry)

    def clear_error(self) -> None:
        self.error.clear()

    def primary_action(self) -> None:
        if self.ai_available and self.clarify_btn.isEnabled():
            self.clarify_requested.emit()
        else:
            self.analyze_raw_requested.emit()

    def _retry(self) -> None:
        self.primary_action()

    def focus_input(self) -> None:
        self.paste_box.setFocus()
