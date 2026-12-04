from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import QFrame, QLabel, QLayout, QScrollArea, QVBoxLayout, QWidget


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


def page_title(text):
    label = QLabel(text)
    label.setObjectName("PageTitle")
    return label


def section_label(text):
    label = QLabel(text)
    label.setObjectName("Section")
    return label


def field_label(text):
    label = QLabel(text)
    label.setObjectName("FieldLabel")
    return label


def add_field(layout, text, widget):
    label = field_label(text)
    label.setBuddy(widget)
    widget.setAccessibleName(text)
    layout.addWidget(label)
    layout.addSpacing(4)
    layout.addWidget(widget)
    layout.addSpacing(8)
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
