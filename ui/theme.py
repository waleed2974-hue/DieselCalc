"""Colour palette, spacing scale, QSS and app icon helpers."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QIcon

from analysis import result_flag
from paths import resource_path

SPACE = 8
RADIUS = 10
FONT_FAMILY = "'Segoe UI', 'Inter', sans-serif"

LIGHT = {
    "bg": "#f3f6fb",
    "surface": "#ffffff",
    "surfaceAlt": "#eef2f8",
    "surfaceHover": "#e2e8f0",
    "border": "#d5dde8",
    "text": "#0f172a",
    "muted": "#475569",
    "accent": "#1d4ed8",
    "accentHover": "#1e40af",
    "onAccent": "#ffffff",
    "selection": "#dbeafe",
    "disabled": "#e2e8f0",
    "green": "#166534",
    "greenBg": "#dcfce7",
    "greenBorder": "#86efac",
    "amber": "#92400e",
    "amberBg": "#fef3c7",
    "amberBorder": "#fcd34d",
    "red": "#b91c1c",
    "redBg": "#fee2e2",
    "redBorder": "#fca5a5",
    "blueBg": "#dbeafe",
    "blueBorder": "#93c5fd",
}

DARK = {
    "bg": "#0f172a",
    "surface": "#1e293b",
    "surfaceAlt": "#273449",
    "surfaceHover": "#334155",
    "border": "#3b4a61",
    "text": "#f1f5f9",
    "muted": "#cbd5e1",
    "accent": "#2563eb",
    "accentHover": "#1d4ed8",
    "onAccent": "#ffffff",
    "selection": "#1e3a8a",
    "disabled": "#334155",
    "green": "#86efac",
    "greenBg": "#052e16",
    "greenBorder": "#166534",
    "amber": "#fcd34d",
    "amberBg": "#451a03",
    "amberBorder": "#92400e",
    "red": "#fca5a5",
    "redBg": "#450a0a",
    "redBorder": "#b91c1c",
    "blueBg": "#172554",
    "blueBorder": "#1e40af",
}

QSS_TEMPLATE = """
QWidget {
    font-family: %(font)s;
    font-size: 10pt;
    color: %(text)s;
}
QMainWindow, QWidget#appRoot, QDialog {
    background: %(bg)s;
}
QFrame#sidebar {
    background: %(surface)s;
    border-right: 1px solid %(border)s;
}
QLabel#appTitle {
    font-size: 15pt;
    font-weight: 700;
    color: %(text)s;
}
QPushButton#nav {
    text-align: left;
    padding: 10px 14px;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    font-weight: 600;
    color: %(muted)s;
}
QPushButton#nav:hover {
    background: %(surfaceAlt)s;
    color: %(text)s;
}
QPushButton#nav[active="true"] {
    background: %(selection)s;
    color: %(accent)s;
    border-color: %(blueBorder)s;
}
QFrame#card, QFrame#panel, QFrame#trendRow {
    background: %(surface)s;
    border: 1px solid %(border)s;
    border-radius: %(radius)spx;
}
QFrame#trendRow:hover {
    background: %(surfaceAlt)s;
}
QLabel#pageTitle {
    font-size: 18pt;
    font-weight: 700;
    color: %(text)s;
}
QLabel#sectionTitle {
    font-size: 12pt;
    font-weight: 700;
    color: %(text)s;
}
QLabel#cardLabel {
    color: %(muted)s;
    font-size: 9pt;
}
QLabel#cardValue {
    font-size: 20pt;
    font-weight: 700;
    color: %(text)s;
}
QLabel#muted, QLabel#hint {
    color: %(muted)s;
}
QLabel#hint {
    font-size: 9pt;
}
QLabel#stepPill {
    color: %(muted)s;
    background: %(surfaceAlt)s;
    border: 1px solid %(border)s;
    border-radius: 12px;
    padding: 6px 12px;
    font-weight: 600;
}
QLabel#stepPill[state="current"] {
    color: %(onAccent)s;
    background: %(accent)s;
    border-color: %(accent)s;
}
QLabel#stepPill[state="done"] {
    color: %(green)s;
    background: %(greenBg)s;
    border-color: %(greenBorder)s;
}
QLabel#statusHigh {
    color: %(red)s;
    background: %(redBg)s;
    border: 1px solid %(redBorder)s;
    border-radius: 9px;
    padding: 3px 8px;
    font-weight: 600;
}
QLabel#statusWatch {
    color: %(amber)s;
    background: %(amberBg)s;
    border: 1px solid %(amberBorder)s;
    border-radius: 9px;
    padding: 3px 8px;
    font-weight: 600;
}
QLabel#statusNormal {
    color: %(green)s;
    background: %(greenBg)s;
    border: 1px solid %(greenBorder)s;
    border-radius: 9px;
    padding: 3px 8px;
    font-weight: 600;
}
QPushButton {
    background: %(surfaceAlt)s;
    border: 1px solid %(border)s;
    border-radius: 8px;
    padding: 8px 14px;
    min-height: 20px;
    color: %(text)s;
}
QPushButton:hover {
    background: %(surfaceHover)s;
}
QPushButton:focus {
    border: 2px solid %(accent)s;
}
QPushButton:disabled {
    background: %(disabled)s;
    color: %(muted)s;
    border-color: %(border)s;
}
QPushButton#primary {
    background: %(accent)s;
    color: %(onAccent)s;
    border: 1px solid %(accent)s;
    font-weight: 600;
}
QPushButton#primary:hover {
    background: %(accentHover)s;
}
QPushButton#primary:disabled {
    background: %(disabled)s;
    color: %(muted)s;
    border-color: %(border)s;
}
QPushButton#danger {
    color: %(red)s;
    border-color: %(redBorder)s;
    background: %(redBg)s;
}
QPushButton#danger:hover {
    background: %(redBorder)s;
    color: %(text)s;
}
QPushButton#ghost {
    background: transparent;
    border: 1px solid transparent;
    color: %(muted)s;
}
QPushButton#ghost:hover {
    background: %(surfaceAlt)s;
    color: %(text)s;
}
QPushButton#icon {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 4px;
    font-size: 13pt;
}
QPushButton#icon:hover {
    background: %(surfaceAlt)s;
}
QLineEdit, QPlainTextEdit, QComboBox, QDateEdit, QDoubleSpinBox, QSpinBox {
    background: %(surface)s;
    border: 1px solid %(border)s;
    border-radius: 8px;
    padding: 7px 9px;
    selection-background-color: %(accent)s;
    selection-color: %(onAccent)s;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QDateEdit:focus,
QDoubleSpinBox:focus, QSpinBox:focus {
    border: 2px solid %(accent)s;
}
QPlainTextEdit {
    font-family: 'Consolas', 'Cascadia Mono', monospace;
    font-size: 10pt;
}
QTextBrowser, QTextEdit {
    background: %(surface)s;
    border: 1px solid %(border)s;
    border-radius: 8px;
    padding: 6px;
    color: %(text)s;
}
QTextBrowser:focus, QTextEdit:focus {
    border: 2px solid %(accent)s;
}
QListWidget {
    background: %(surface)s;
    border: 1px solid %(border)s;
    border-radius: 8px;
    padding: 4px;
}
QListWidget::item {
    padding: 5px;
}
QListWidget::item:selected {
    background: %(selection)s;
    color: %(text)s;
}
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QTableWidget {
    background: %(surface)s;
    alternate-background-color: %(surfaceAlt)s;
    gridline-color: %(border)s;
    border: 1px solid %(border)s;
    border-radius: 8px;
    selection-background-color: %(selection)s;
    selection-color: %(text)s;
}
QTableWidget::item {
    padding: 6px;
}
QHeaderView::section {
    background: %(surfaceAlt)s;
    color: %(text)s;
    padding: 8px;
    border: none;
    border-bottom: 1px solid %(border)s;
    font-weight: 600;
}
QTableCornerButton::section {
    background: %(surfaceAlt)s;
    border: none;
}
QTabWidget::pane {
    border: none;
    background: transparent;
}
QTabBar::tab {
    background: transparent;
    color: %(muted)s;
    padding: 10px 16px;
    border-radius: 8px;
    margin-right: 4px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background: %(surface)s;
    color: %(text)s;
}
QTabBar::tab:hover {
    background: %(surfaceAlt)s;
}
QProgressBar {
    border: 1px solid %(border)s;
    border-radius: 5px;
    background: %(surfaceAlt)s;
    text-align: center;
    min-height: 8px;
    max-height: 8px;
}
QProgressBar::chunk {
    background: %(accent)s;
    border-radius: 4px;
}
QToolTip {
    background: %(surface)s;
    color: %(text)s;
    border: 1px solid %(border)s;
    padding: 6px;
}
QScrollArea {
    border: none;
    background: transparent;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: %(border)s;
    border-radius: 5px;
    min-height: 24px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QFrame#bannerError {
    background: %(redBg)s;
    border: 1px solid %(redBorder)s;
    border-radius: 8px;
}
QFrame#bannerInfo {
    background: %(blueBg)s;
    border: 1px solid %(blueBorder)s;
    border-radius: 8px;
}
QFrame#toast {
    background: %(surface)s;
    border: 1px solid %(border)s;
    border-radius: 10px;
}
QGroupBox {
    font-weight: 600;
    border: 1px solid %(border)s;
    border-radius: 8px;
    margin-top: 10px;
    padding-top: 8px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: %(muted)s;
}
QSplitter::handle {
    background: %(border)s;
}
"""


def stylesheet(dark: bool) -> str:
    """Return the QSS for the selected theme."""
    colors = dict(DARK if dark else LIGHT)
    colors["font"] = FONT_FAMILY
    colors["radius"] = str(RADIUS)
    return QSS_TEMPLATE % colors


STATUS_LABELS = {
    "High": "▲ High",
    "Watch": "! Watch",
    "Normal": "✓ Normal",
}


def status_label(flag: str) -> str:
    return STATUS_LABELS.get(flag, STATUS_LABELS["Normal"])


def status_color(dark: bool, flag: str) -> str:
    colors = DARK if dark else LIGHT
    if flag == "High":
        return colors["red"]
    if flag == "Watch":
        return colors["amber"]
    return colors["green"]


def status_bg(dark: bool, flag: str) -> str:
    colors = DARK if dark else LIGHT
    if flag == "High":
        return colors["redBg"]
    if flag == "Watch":
        return colors["amberBg"]
    return colors["greenBg"]


def flag_of(result) -> str:
    return result_flag(result)


def app_icon() -> QIcon:
    """Load the diesel fuel icon used by the window and taskbar."""
    candidates = (
        ("assets", "app_icon.ico"),
        ("assets", "app_icon.png"),
        ("Diesel Fuel Report Icon.png",),
    )
    for parts in candidates:
        path = resource_path(*parts)
        if Path(path).exists():
            return QIcon(str(path))
    return QIcon()
