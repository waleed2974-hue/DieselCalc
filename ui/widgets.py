"""Reusable presentation widgets: steps, cards, badges, banners, toasts, sparklines."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from models import DriverTrend
from ui.theme import DARK, LIGHT, status_color, status_label


class NumericItem(QTableWidgetItem):
    """A table cell that sorts by its numeric value instead of display text."""

    def __init__(self, text: str, value: float | int | None = None):
        super().__init__(text)
        self.value = value

    def __lt__(self, other) -> bool:  # noqa: D401 (Qt comparison)
        if (
            isinstance(other, NumericItem)
            and self.value is not None
            and other.value is not None
        ):
            return self.value < other.value
        return super().__lt__(other)


class StepIndicator(QWidget):
    """Visible three-step indicator: Paste -> Clarify -> Analyze."""

    STEPS = ("1  Paste", "2  Clarify", "3  Analyze")

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self._labels: list[QLabel] = []
        for index, text in enumerate(self.STEPS):
            if index:
                arrow = QLabel("→")
                arrow.setObjectName("muted")
                layout.addWidget(arrow)
            label = QLabel(text)
            label.setObjectName("stepPill")
            label.setProperty("state", "pending")
            label.setToolTip(
                "Step %d of 3: %s" % (index + 1, text.split("  ", 1)[-1])
            )
            self._labels.append(label)
            layout.addWidget(label)
        layout.addStretch(1)
        self.set_current(0)

    def set_current(self, index: int) -> None:
        for i, label in enumerate(self._labels):
            if i < index:
                state = "done"
            elif i == index:
                state = "current"
            else:
                state = "pending"
            label.setProperty("state", state)
            label.style().unpolish(label)
            label.style().polish(label)
            label.update()


class SummaryCard(QFrame):
    """A single KPI card at the top of the results screen."""

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setMinimumWidth(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(4)
        title_label = QLabel(title)
        title_label.setObjectName("cardLabel")
        self.value_label = QLabel("—")
        self.value_label.setObjectName("cardValue")
        self.subtitle_label = QLabel("")
        self.subtitle_label.setObjectName("hint")
        layout.addWidget(title_label)
        layout.addWidget(self.value_label)
        layout.addWidget(self.subtitle_label)

    def set_value(self, value: str, subtitle: str = "") -> None:
        self.value_label.setText(value)
        self.subtitle_label.setText(subtitle)
        self.subtitle_label.setVisible(bool(subtitle))


class StatusBadge(QLabel):
    """Status badge that always includes text + icon, never colour alone."""

    def __init__(self, flag: str = "Normal", parent: QWidget | None = None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.set_status(flag)

    def set_status(self, flag: str) -> None:
        names = {"High": "statusHigh", "Watch": "statusWatch", "Normal": "statusNormal"}
        self.setObjectName(names.get(flag, "statusNormal"))
        self.setText(status_label(flag))
        self.setToolTip(f"Computed status: {flag}")
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()


class ErrorBanner(QFrame):
    """Inline error with an optional retry button (never a modal-only error)."""

    retry_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("bannerError")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)
        icon = QLabel("⚠")
        icon.setToolTip("Error")
        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.retry_button = QPushButton("Retry")
        self.retry_button.setObjectName("ghost")
        self.retry_button.setToolTip("Retry the last action")
        self.retry_button.clicked.connect(self.retry_requested.emit)
        layout.addWidget(icon)
        layout.addWidget(self.message, 1)
        layout.addWidget(self.retry_button)
        self.setVisible(False)

    def show_message(self, text: str, *, retry: bool = True) -> None:
        self.message.setText(str(text or "Something went wrong."))
        self.retry_button.setVisible(retry)
        self.setVisible(True)

    def clear(self) -> None:
        self.message.clear()
        self.setVisible(False)


class InfoBanner(QFrame):
    """Inline guidance/notice with an optional action."""

    action_clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("bannerInfo")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)
        icon = QLabel("ℹ")
        icon.setToolTip("Information")
        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.action_button = QPushButton("")
        self.action_button.setObjectName("ghost")
        self.action_button.clicked.connect(self.action_clicked.emit)
        self.action_button.setVisible(False)
        layout.addWidget(icon)
        layout.addWidget(self.message, 1)
        layout.addWidget(self.action_button)
        self.setVisible(False)

    def show_message(self, text: str, *, action_text: str = "") -> None:
        self.message.setText(str(text or ""))
        self.action_button.setText(action_text)
        self.action_button.setVisible(bool(action_text))
        self.setVisible(True)

    def clear(self) -> None:
        self.setVisible(False)


class Toast(QFrame):
    """Small success/info toast shown briefly at the bottom-right of the window."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setMaximumWidth(460)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(8)
        self.icon = QLabel("✓")
        self.message = QLabel("")
        self.message.setWordWrap(True)
        layout.addWidget(self.icon)
        layout.addWidget(self.message, 1)
        effect = QGraphicsDropShadowEffect(self)
        effect.setBlurRadius(24)
        effect.setOffset(0, 4)
        effect.setColor(QColor(0, 0, 0, 90))
        self.setGraphicsEffect(effect)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text: str, kind: str = "success") -> None:
        icons = {"success": "✓", "info": "ℹ", "warning": "⚠", "error": "⚠"}
        self.icon.setText(icons.get(kind, "ℹ"))
        self.message.setText(str(text or ""))
        self.adjustSize()
        self.reposition()
        self.raise_()
        self.show()
        self._timer.start(3500)

    def reposition(self) -> None:
        parent = self.parentWidget()
        if not parent:
            return
        margin = 24
        x = max(margin, parent.width() - self.width() - margin)
        y = max(margin, parent.height() - self.height() - margin)
        self.move(QPoint(x, y))


class Sparkline(QWidget):
    """Tiny bar sparkline of difference percentages, one bar per saved day."""

    def __init__(self, parent: QWidget | None = None, dark: bool = False):
        super().__init__(parent)
        self.dark = dark
        self._values: list[float] = []
        self._color: str | None = None
        self.setMinimumSize(110, 36)
        self.setMaximumHeight(46)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_values(self, values: list[float], color: str | None = None) -> None:
        self._values = [float(v) for v in values if v is not None]
        self._color = color
        self.setToolTip(
            "Difference from norm by saved day: "
            + (", ".join(f"{v:+.1f}%" for v in self._values) if self._values else "no data")
        )
        self.update()

    def set_dark(self, dark: bool) -> None:
        self.dark = dark
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = DARK if self.dark else LIGHT
        rect = self.rect().adjusted(2, 4, -2, -4)
        if not self._values:
            painter.setPen(QPen(QColor(colors["muted"])))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "—")
            return

        painter.setPen(QPen(QColor(colors["border"]), 1))
        painter.drawLine(rect.left(), rect.center().y(), rect.right(), rect.center().y())

        max_abs = max(abs(v) for v in self._values) or 1.0
        count = len(self._values)
        slot = rect.width() / max(1, count)
        bar_width = max(3.0, min(12.0, slot * 0.55))
        zero_y = rect.center().y()
        half = rect.height() / 2.0
        base_color = QColor(self._color or colors["accent"])
        for index, value in enumerate(self._values):
            height = max(1.0, abs(value) / max_abs * half)
            x = rect.left() + index * slot + (slot - bar_width) / 2.0
            if value >= 0:
                y = zero_y - height
                color = QColor(colors["red"]) if value > 0 else base_color
            else:
                y = zero_y
                color = QColor(colors["green"])
            painter.fillRect(
                int(x), int(y), int(bar_width), int(height), color
            )


class BusyBar(QWidget):
    """Indeterminate progress bar with a text label for Groq calls."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.label = QLabel("Working…")
        self.label.setObjectName("hint")
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setMaximumWidth(180)
        layout.addWidget(self.label)
        layout.addWidget(self.bar)
        layout.addStretch(1)
        self.setVisible(False)

    def start(self, text: str = "Working…") -> None:
        self.label.setText(text)
        self.setVisible(True)

    def stop(self) -> None:
        self.setVisible(False)


class EmptyState(QWidget):
    """Friendly empty state with guidance text and an optional action."""

    action_clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 32, 24, 32)
        layout.setSpacing(8)
        layout.addStretch(1)
        self.icon = QLabel("📄")
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon.setStyleSheet("font-size: 30pt;")
        self.title = QLabel("Nothing here yet")
        self.title.setObjectName("sectionTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body = QLabel("")
        self.body.setObjectName("muted")
        self.body.setWordWrap(True)
        self.body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.setMaximumWidth(560)
        self.action = QPushButton("")
        self.action.setObjectName("primary")
        self.action.clicked.connect(self.action_clicked.emit)
        self.action.setVisible(False)
        layout.addWidget(self.icon)
        layout.addWidget(self.title)
        layout.addWidget(self.body, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.action, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)

    def set_content(
        self,
        icon: str,
        title: str,
        body: str,
        action_text: str = "",
    ) -> None:
        self.icon.setText(icon)
        self.title.setText(title)
        self.body.setText(body)
        self.action.setText(action_text)
        self.action.setVisible(bool(action_text))


class SectionHeader(QWidget):
    """Title + subtitle row, optionally with a trailing widget."""

    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        title_label = QLabel(title)
        title_label.setObjectName("sectionTitle")
        text_layout.addWidget(title_label)
        if subtitle:
            subtitle_label = QLabel(subtitle)
            subtitle_label.setObjectName("hint")
            subtitle_label.setWordWrap(True)
            text_layout.addWidget(subtitle_label)
        layout.addLayout(text_layout, 1)


class IconButton(QPushButton):
    def __init__(
        self, text: str, tooltip: str, parent: QWidget | None = None
    ):
        super().__init__(text, parent)
        self.setObjectName("icon")
        self.setFixedSize(36, 36)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)


class TrendRow(QFrame):
    """One driver in the trend panel: name, sparkline and plain-language label."""

    def __init__(self, dark: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("trendRow")
        self.dark = dark
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(12)
        left = QVBoxLayout()
        left.setSpacing(2)
        self.name_label = QLabel("")
        self.name_label.setStyleSheet("font-weight: 700;")
        self.label = QLabel("")
        self.label.setObjectName("hint")
        self.label.setWordWrap(True)
        left.addWidget(self.name_label)
        left.addWidget(self.label)
        self.sparkline = Sparkline(dark=dark)
        right = QVBoxLayout()
        right.setSpacing(2)
        self.value_label = QLabel("")
        self.value_label.setStyleSheet("font-weight: 700;")
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.risk_label = QLabel("")
        self.risk_label.setObjectName("hint")
        self.risk_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        right.addWidget(self.value_label)
        right.addWidget(self.risk_label)
        layout.addLayout(left, 1)
        layout.addWidget(self.sparkline, 1)
        layout.addLayout(right)
        self.setToolTip("")

    def set_trend(self, trend: DriverTrend) -> None:
        self.name_label.setText(trend.driver)
        self.label.setText(trend.label)
        self.value_label.setText(f"{trend.average_diff_pct:+.1f}% avg")
        self.risk_label.setText(f"risk {trend.risk_score:.0f}")
        if trend.high_days:
            color = status_color(self.dark, "High")
        elif trend.average_diff_pct > 0:
            color = status_color(self.dark, "Watch")
        else:
            color = status_color(self.dark, "Normal")
        self.sparkline.set_values(trend.series, color)
        self.setToolTip(
            f"{trend.driver}: {trend.label}. "
            f"Average difference {trend.average_diff_pct:+.1f}%, "
            f"slope {trend.slope:+.2f}%/day."
        )

    def set_dark(self, dark: bool) -> None:
        self.dark = dark
        self.sparkline.set_dark(dark)
