from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLayout, QScrollArea, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QVBoxLayout, QWidget,
)
from youtube_downloader.ui.localization import bind, labeled, m

from youtube_downloader.ui.themes import THEMES


STATUS_TONE = Qt.ItemDataRole.UserRole + 1
TRANSFER_PERCENT = Qt.ItemDataRole.UserRole + 2


class TableIndicatorDelegate(QStyledItemDelegate):
    """Draw a status dot or a known transfer fraction beside the existing cell text."""

    def sizeHint(self, option, index):  # noqa: N802 - Qt API name
        size = super().sizeHint(option, index)
        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        padding = 26 if index.data(STATUS_TONE) is not None else 14
        size.setWidth(max(size.width(), option.fontMetrics.horizontalAdvance(text) + padding))
        return size

    def paint(self, painter, option, index):
        tone, percent = index.data(STATUS_TONE), index.data(TRANSFER_PERCENT)
        if tone is None and percent is None:
            super().paint(painter, option, index)
            return

        cell = QStyleOptionViewItem(option)
        self.initStyleOption(cell, index)
        view = cell.widget
        theme = THEMES[view.window().property("themeName") or "dark"]
        rect = cell.rect.adjusted(7, 0, -7, 0)
        text = cell.text
        cell.text = ""
        style = view.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, cell, painter, view)
        painter.save()
        painter.setFont(cell.font)
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        metrics = painter.fontMetrics()
        if tone is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(getattr(theme, tone)))
            painter.drawEllipse(QRectF(rect.x(), rect.center().y() - 3, 6, 6))
            rect.adjust(12, 0, 0, 0)
        elif percent is not None:
            width = min(48, rect.width() - metrics.horizontalAdvance(text) - 10)
            if width >= 20:
                track = QRectF(rect.x(), rect.center().y() - 3, width, 7)
                painter.setPen(QColor(theme.control))
                painter.setBrush(QColor(theme.header))
                painter.drawRoundedRect(track, 3, 3)
                fill_width = (width - 2) * percent / 100
                if fill_width >= 1:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(theme.accent))
                    painter.drawRoundedRect(QRectF(track.x() + 1, track.y() + 1, fill_width, 5), 2, 2)
                rect.adjust(width + 8, 0, 0, 0)
        selected = bool(cell.state & QStyle.StateFlag.State_Selected)
        role = QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text
        cell.palette.setColor(role, QColor(theme.text))
        text = metrics.elidedText(text, cell.textElideMode, max(0, rect.width()))
        style.drawItemText(painter, rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                           cell.palette, True, text, role)
        painter.restore()


class ActionLayout(QLayout):
    """Lay out a group of buttons in tab order, wrapping at the available width."""

    def __init__(self):
        super().__init__()
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(6)

    def addItem(self, item):  # noqa: N802 - Qt API name
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):  # noqa: N802 - Qt API name
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):  # noqa: N802 - Qt API name
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def minimumSize(self):  # noqa: N802 - Qt API name
        size = QSize(0, 0)
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def sizeHint(self):  # noqa: N802 - Qt API name
        return self.minimumSize()

    def expandingDirections(self):  # noqa: N802 - Qt API name
        return Qt.Orientation(0)

    def hasHeightForWidth(self):  # noqa: N802 - Qt API name
        return True

    def heightForWidth(self, width):  # noqa: N802 - Qt API name
        return self._place(QRect(0, 0, width, 0), measure=True)

    def setGeometry(self, rect):  # noqa: N802 - Qt API name
        super().setGeometry(rect)
        self._place(rect, measure=False)

    def _place(self, rect, *, measure):
        x, y = rect.x(), rect.y()
        row_height = 0
        spacing = self.spacing()
        for item in self._items:
            if item.isEmpty():
                continue
            size = item.sizeHint()
            if x != rect.x() and x + size.width() > rect.right() + 1:
                x = rect.x()
                y += row_height + spacing
                row_height = 0
            if not measure:
                item.setGeometry(QRect(x, y, size.width(), size.height()))
            x += size.width() + spacing
            row_height = max(row_height, size.height())
        return y + row_height - rect.y()


def action_group(*buttons):
    group = QWidget()
    layout = QHBoxLayout(group)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    for button in buttons:
        layout.addWidget(button)
    return group


def page_title(text):
    label = labeled(QLabel, text)
    label.setObjectName("PageTitle")
    return label


def section_label(text):
    label = labeled(QLabel, text)
    label.setObjectName("Section")
    return label


def field_label(text):
    label = labeled(QLabel, text)
    label.setObjectName("FieldLabel")
    return label


def add_field(layout, text, widget):
    label = field_label(text)
    label.setBuddy(widget)
    bind(widget, text, 'setAccessibleName')
    layout.addWidget(label)
    layout.addSpacing(4)
    layout.addWidget(widget)
    layout.addSpacing(6)
    return label


def surface():
    frame = QFrame()
    frame.setObjectName("Surface")
    return frame


def scroll_content():
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    content = QWidget()
    scroll.setWidget(content)
    layout = QVBoxLayout(content)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(12)
    return scroll, layout
