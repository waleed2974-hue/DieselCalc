"""Step 2: review and edit the AI-clarified pattern before analysis."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.widgets import BusyBar, ErrorBanner, SectionHeader


class ClarifyScreen(QWidget):
    """Editable clarified text with exactly one primary action: Analyze."""

    analyze_requested = Signal(str)
    reclarify_requested = Signal()
    back_requested = Signal()
    retry_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        layout.addWidget(
            SectionHeader(
                "Step 2 · Clarify",
                "Review the cleaned pattern. Every line is editable, and Analyze "
                "uses exactly this text. AI never changes the norm or the maths.",
            )
        )

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        card_layout.setSpacing(10)

        self.summary_label = QLabel("Clarified text")
        self.summary_label.setObjectName("hint")
        self.summary_label.setWordWrap(True)
        card_layout.addWidget(self.summary_label)

        self.text_box = QPlainTextEdit()
        self.text_box.setMinimumHeight(280)
        self.text_box.setPlaceholderText("Clarified trips will appear here.")
        self.text_box.setAccessibleName("Editable clarified trip text")
        self.text_box.setToolTip(
            "Edit any line if the AI missed or merged a trip. "
            "Analyze parses this exact text."
        )
        card_layout.addWidget(self.text_box, 1)
        layout.addWidget(card, 1)

        actions = QHBoxLayout()
        self.back_btn = QPushButton("← Back to paste")
        self.back_btn.setObjectName("ghost")
        self.back_btn.setToolTip("Return to the raw paste without losing it")
        self.back_btn.clicked.connect(self.back_requested.emit)
        self.reclarify_btn = QPushButton("Re-clarify")
        self.reclarify_btn.setToolTip(
            "Ask Groq to clean the original raw paste again (replaces your edits)"
        )
        self.reclarify_btn.clicked.connect(self.reclarify_requested.emit)
        self.analyze_btn = QPushButton("Analyze")
        self.analyze_btn.setObjectName("primary")
        self.analyze_btn.setToolTip("Parse this text and calculate every driver (Ctrl+Enter)")
        self.analyze_btn.clicked.connect(
            lambda: self.analyze_requested.emit(self.text())
        )
        actions.addWidget(self.back_btn)
        actions.addWidget(self.reclarify_btn)
        actions.addStretch(1)
        actions.addWidget(self.analyze_btn)
        layout.addLayout(actions)

        self.busy = BusyBar()
        layout.addWidget(self.busy)
        self.error = ErrorBanner()
        self.error.retry_requested.connect(self.retry_requested.emit)
        layout.addWidget(self.error)

        note = QLabel(
            "Pattern: Name <litres> liter / Origin to Destination / "
            "Back Load ... / Wait ... hours. Unknown routes can be fixed after "
            "analysis; the original paste is kept in History."
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        layout.addWidget(note)

    # -- state -------------------------------------------------------------
    def text(self) -> str:
        return self.text_box.toPlainText().strip()

    def set_result(
        self,
        text: str,
        *,
        driver_count: int = 0,
        trip_count: int = 0,
        model: str = "",
    ) -> None:
        self.text_box.setPlainText(text)
        details = []
        if driver_count:
            details.append(f"{driver_count} driver(s)")
        if trip_count:
            details.append(f"{trip_count} trip(s)")
        if model:
            details.append(f"formatted by {model}")
        suffix = " · ".join(details)
        self.summary_label.setText(
            ("Clarified text · " + suffix) if suffix else "Clarified text"
        )
        self.clear_error()

    def set_busy(self, busy: bool, text: str = "Working…") -> None:
        self.busy.start(text) if busy else self.busy.stop()
        self.back_btn.setEnabled(not busy)
        self.reclarify_btn.setEnabled(not busy)
        self.analyze_btn.setEnabled(not busy)
        self.text_box.setReadOnly(busy)

    def show_error(self, message: str, *, retry: bool = True) -> None:
        self.error.show_message(message, retry=retry)

    def clear_error(self) -> None:
        self.error.clear()

    def clear(self) -> None:
        self.text_box.clear()
        self.summary_label.setText("Clarified text")
        self.clear_error()
        self.busy.stop()

    def focus_input(self) -> None:
        self.text_box.setFocus()
