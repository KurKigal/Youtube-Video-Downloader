from __future__ import annotations

import sys
from dataclasses import dataclass
from string import Template

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette


@dataclass(frozen=True, slots=True)
class Theme:
    background: str
    surface: str
    border: str
    text: str
    secondary: str
    accent: str
    on_accent: str
    control: str
    hover: str
    selection: str
    success: str
    warning: str
    error: str


THEMES = {
    "dark": Theme("#181A1D", "#212428", "#34383E", "#E2E4E7", "#A1A7AF", "#7C9FCE", "#181A1D",
                  "#717984", "#30363E", "#303D50", "#91C7A4", "#E1B675", "#F2A1A1"),
    "light": Theme("#F2F3F5", "#FAFAFB", "#D8DCE1", "#25282D", "#656C76", "#426B9C", "#FFFFFF",
                   "#7B828D", "#E7EBF0", "#DCE7F4", "#286342", "#795316", "#9B3838"),
}


_STYLE = Template("""
QWidget { color: $text; }
QMainWindow, QWidget#Workspace, QScrollArea, QScrollArea > QWidget > QWidget {
    background: $background;
}
QFrame#Sidebar, QFrame#Activity, QFrame#DownloadActions { background: $surface; }
QFrame#Sidebar { border-right: 1px solid $border; }
QFrame#Activity, QFrame#DownloadActions { border-top: 1px solid $border; }
QFrame#Surface, QLabel#Thumbnail { border: 1px solid $border; border-radius: 8px; }
QFrame#Surface { background: $surface; }
QLabel#Thumbnail { background: $background; color: $secondary; }
QLabel#PageTitle { font-size: 19px; font-weight: 600; }
QLabel#Section, QLabel#MediaTitle { font-weight: 600; }
QLabel#FieldLabel, QLabel#Muted, QLabel#EngineStatus { color: $secondary; }
QLabel#EngineStatus[state="ready"] { color: $success; }
QLabel#EngineStatus[state="warning"] { color: $warning; }
QLabel#EngineStatus[state="error"] { color: $error; }

QPushButton, QToolButton, QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background: $surface;
    border: 1px solid $control;
    border-radius: 6px;
    padding: 4px 8px;
    min-height: 20px;
}
QComboBox { padding-right: 20px; }
QComboBox QAbstractItemView { border: 1px solid $control; padding: 2px; }
QPushButton:hover, QToolButton:hover, QComboBox:hover { background: $hover; }
QPushButton:pressed, QToolButton:pressed, QPushButton:checked { background: $selection; }
QPushButton#Primary { background: $accent; color: $on_accent; border-color: $accent; font-weight: 600; }
QPushButton#Primary:hover, QPushButton#Primary:pressed { border: 2px solid $on_accent; padding: 3px 7px; }
QPushButton#Danger:enabled { color: $error; }
QPushButton:focus, QToolButton:focus, QLineEdit:focus, QPlainTextEdit:focus,
QComboBox:focus, QSpinBox:focus, QAbstractItemView:focus { border-color: $accent; }
QPushButton#Primary:focus:enabled { border: 2px solid $on_accent; padding: 3px 7px; }
QPushButton:disabled, QToolButton:disabled, QLineEdit:disabled, QPlainTextEdit:disabled,
QComboBox:disabled, QSpinBox:disabled, QPushButton#Primary:disabled {
    background: $background; border-color: $border; color: $secondary;
}
QCheckBox { spacing: 6px; min-height: 22px; border: 1px solid transparent; }
QCheckBox:focus { border-color: $accent; border-radius: 6px; }
QToolButton#Navigation { border-color: transparent; text-align: left; }
QToolButton#Navigation:checked { background: $selection; border-color: $accent; }
QToolButton#Navigation:focus { border-color: $accent; }
QToolButton#Navigation:checked:focus { border-color: $text; }
QToolButton#Navigation:disabled { color: $secondary; }

QAbstractItemView { background: $surface; border: 1px solid $border; border-radius: 6px; alternate-background-color: $background; }
QAbstractItemView::item { padding: 0 4px; }
QTreeView::item { min-height: 26px; }
QAbstractItemView::item:selected { background: $selection; color: $text; border-bottom: 1px solid $accent; }
QHeaderView::section { background: $background; color: $secondary; padding: 5px 6px; border: 0;
    border-bottom: 1px solid $border; }
QProgressBar { background: $background; border: 1px solid $control; border-radius: 5px; min-height: 8px; }
QProgressBar::chunk { background: $accent; border-radius: 4px; }
QScrollBar { background: $background; border: none; }
QScrollBar:vertical { width: 11px; margin: 0; }
QScrollBar:horizontal { height: 11px; margin: 0; }
QScrollBar::handle { background: $control; border: 2px solid $background; border-radius: 5px; }
QScrollBar::handle:vertical { min-height: 28px; }
QScrollBar::handle:horizontal { min-width: 28px; }
QScrollBar::handle:hover { background: $accent; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QToolTip { background: $surface; color: $text; border: 1px solid $control; padding: 4px; }
""")


def configure_application(app):
    app.setStyle("Fusion")
    font = QFont("Segoe UI") if sys.platform == "win32" else QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
    font.setPointSize(10)
    app.setFont(font)


def apply_theme(window, name: str) -> Theme:
    theme = THEMES[name]
    palette = QPalette()
    roles = QPalette.ColorRole
    for role, color in (
        (roles.Window, theme.background), (roles.Base, theme.surface), (roles.AlternateBase, theme.background),
        (roles.Button, theme.surface), (roles.Text, theme.text), (roles.ButtonText, theme.text),
        (roles.WindowText, theme.text), (roles.Highlight, theme.selection), (roles.HighlightedText, theme.text),
        (roles.PlaceholderText, theme.secondary), (roles.ToolTipBase, theme.surface), (roles.ToolTipText, theme.text),
        (roles.Link, theme.accent), (roles.Mid, theme.control),
    ):
        palette.setColor(role, QColor(color))
    palette.setColor(QPalette.ColorGroup.Disabled, roles.ButtonText, QColor(theme.secondary))
    palette.setColor(QPalette.ColorGroup.Disabled, roles.WindowText, QColor(theme.secondary))
    window.setPalette(palette)
    window.setStyleSheet(_STYLE.substitute({field: getattr(theme, field) for field in theme.__dataclass_fields__}))
    return theme
