from __future__ import annotations

import sys
from dataclasses import dataclass
from string import Template

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette

from youtube_downloader.services.settings import ThemeMode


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
    header: str
    disabled: str
    success: str
    warning: str
    error: str


THEMES = {
    "dark": Theme("#181A1D", "#212428", "#34383E", "#E2E4E7", "#A1A7AF", "#7C9FCE", "#181A1D",
                  "#717984", "#30363E", "#303D50", "#25292E", "#1C1F23", "#91C7A4", "#E1B675", "#F2A1A1"),
    "light": Theme("#EDF0F4", "#FCFCFD", "#BEC8D3", "#25282D", "#566373", "#426B9C", "#FFFFFF",
                   "#748193", "#E4EBF3", "#D6E4F4", "#E2E8EF", "#E7EBF0", "#286342", "#795316", "#9B3838"),
}


_STYLE = Template("""
QWidget { color: $text; }
QMainWindow, QWidget#Workspace, QScrollArea, QScrollArea > QWidget > QWidget {
    background: $background;
}
QFrame#Sidebar, QFrame#DownloadActions { background: $surface; }
QFrame#Activity { background: $header; }
QFrame#Sidebar { border-right: 1px solid $border; }
QFrame#Activity, QFrame#DownloadActions { border-top: 1px solid $border; }
QFrame#Surface, QLabel#Thumbnail { border: 1px solid $border; border-radius: 8px; }
QFrame#Surface { background: $surface; }
QLabel#Thumbnail { background: $background; color: $secondary; }
QLabel#PageTitle { font-size: 19px; font-weight: 600; }
QLabel#Section, QLabel#MediaTitle { font-weight: 600; }
QLabel#GroupLabel { color: $secondary; font-weight: 600; padding-top: 3px; }
QLabel#FieldLabel, QLabel#Muted, QLabel#EngineStatus { color: $secondary; }
QLabel#EngineStatus, QLabel#ActivityStatus { border-left: 2px solid $control; padding-left: 6px; }
QLabel#EngineStatus:focus { border: 1px solid $accent; border-radius: 4px; padding-left: 7px; }
QLabel#EngineStatus[state="ready"] { color: $success; }
QLabel#EngineStatus[state="warning"] { color: $warning; }
QLabel#EngineStatus[state="warning"], QLabel#ActivityStatus[state="warning"] { border-left-color: $warning; }
QLabel#EngineStatus[state="ready"], QLabel#ActivityStatus[state="success"] { border-left-color: $success; }
QLabel#ActivityStatus { font-weight: 600; }
QLabel#ActivityStatus[state="active"] { border-left-color: $accent; }
QLabel#ActivityStatus[state="error"] { border-left-color: $error; }

QPushButton, QToolButton, QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background: $surface;
    border: 1px solid $control;
    border-radius: 6px;
    padding: 4px 8px;
    min-height: 20px;
}
QComboBox { padding-right: 20px; }
QComboBox QAbstractItemView { border: 1px solid $control; padding: 2px; }
QPushButton:hover:enabled, QToolButton:hover:enabled, QComboBox:hover:enabled { background: $hover; }
QPushButton:pressed, QToolButton:pressed, QPushButton:checked { background: $selection; }
QPushButton#Primary { background: $accent; color: $on_accent; border-color: $accent; font-weight: 600; }
QPushButton#Secondary:enabled { border-color: $accent; }
QPushButton#Primary:hover, QPushButton#Primary:pressed { border: 2px solid $on_accent; padding: 3px 7px; }
QPushButton#Danger:enabled { color: $error; }
QPushButton:focus:enabled, QLineEdit:focus:enabled, QPlainTextEdit:focus:enabled,
QSpinBox:focus:enabled { border: 2px solid $accent; padding: 3px 7px; }
QComboBox:focus:enabled { border: 2px solid $accent; padding: 3px 19px 3px 7px; }
QToolButton:focus, QAbstractItemView:focus { border-color: $accent; }
QPushButton#Primary:focus:enabled { border: 2px solid $on_accent; padding: 3px 7px; }
QPushButton:disabled, QToolButton:disabled, QLineEdit:disabled, QPlainTextEdit:disabled,
QComboBox:disabled, QSpinBox:disabled, QPushButton#Primary:disabled {
    background: $disabled; border-color: $border; color: $secondary;
}
QCheckBox { spacing: 6px; min-height: 22px; border: 1px solid transparent; }
QCheckBox:focus { border-color: $accent; border-radius: 6px; }
QCheckBox:disabled { color: $secondary; }
QCheckBox::indicator:unchecked { background: $surface; border: 1px solid $control; border-radius: 3px; }
QCheckBox::indicator:unchecked:hover:enabled { background: $hover; border-color: $accent; }
QCheckBox::indicator:unchecked:disabled { background: $disabled; border-color: $border; }
QToolButton#Navigation { border-color: transparent; text-align: left; }
QToolButton#Navigation:checked { background: $selection; border-color: $accent; }
QToolButton#Navigation:focus { border-color: $accent; }
QToolButton#Navigation:checked:focus { border-color: $text; }
QToolButton#Navigation:disabled { color: $secondary; }

QAbstractItemView { background: $surface; border: 1px solid $border; border-radius: 6px; alternate-background-color: $background; }
QAbstractItemView::item { padding: 0 6px; }
QTreeView::item { min-height: 26px; }
QAbstractItemView::item:selected { background: $selection; color: $text; border-bottom: 1px solid $accent; }
QHeaderView::section { background: $header; color: $text; font-weight: 600; padding: 6px 7px; border: 0;
    border-right: 1px solid $border; border-bottom: 1px solid $border; }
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
    if app.style().objectName().casefold() != "fusion":
        app.setStyle("Fusion")
    font = QFont("Segoe UI") if sys.platform == "win32" else QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
    font.setPointSize(10)
    if app.font() != font:
        app.setFont(font)


class ThemeController(QObject):
    def __init__(self, window, apply, *, hints=None):
        super().__init__(window)
        self._hints = hints if hints is not None else QGuiApplication.styleHints()
        self._apply = apply
        self.mode = ThemeMode.SYSTEM
        if changed := getattr(self._hints, "colorSchemeChanged", None):
            changed.connect(self._system_changed)

    def set_mode(self, mode: ThemeMode) -> None:
        self.mode = mode
        if mode is ThemeMode.SYSTEM:
            scheme = getattr(self._hints, "colorScheme", lambda: Qt.ColorScheme.Unknown)()
            self._system_changed(scheme)
        else:
            self._apply(mode.value)

    def _system_changed(self, scheme):
        if self.mode is ThemeMode.SYSTEM:
            dark = scheme == Qt.ColorScheme.Dark or (
                scheme == Qt.ColorScheme.Unknown and QGuiApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128
            )
            self._apply("dark" if dark else "light")


def apply_theme(window, name: str) -> Theme:
    theme = THEMES[name]
    window.setProperty("themeName", name)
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
