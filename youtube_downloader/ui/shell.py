from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)
from youtube_downloader.ui.localization import bind, labeled, m

from youtube_downloader.ui.themes import apply_theme


_NAVIGATION = (
    ("download", m("Yeni indirme")), ("queue", m("İndirmeler")), ("history", m("Geçmiş")),
    ("engine", m("Motor ve bileşenler")), ("settings", m("Ayarlar")),
)

_ICON_LINES = {
    "download": (((8, 2), (8, 10)), ((5, 7), (8, 10), (11, 7)), ((2, 10), (2, 14), (14, 14), (14, 10))),
    "queue": (((5, 4), (14, 4)), ((5, 8), (14, 8)), ((5, 12), (14, 12)),
              ((2, 4), (2.2, 4)), ((2, 8), (2.2, 8)), ((2, 12), (2.2, 12))),
    "history": (((2, 3), (2, 7), (6, 7)), ((8, 5), (8, 8), (11, 9.5))),
    "engine": (((4, 4), (12, 4), (12, 12), (4, 12), (4, 4)), ((6, 6), (10, 6), (10, 10), (6, 10), (6, 6)),
               ((6, 2), (6, 4)), ((10, 2), (10, 4)), ((6, 12), (6, 14)), ((10, 12), (10, 14)),
               ((2, 6), (4, 6)), ((2, 10), (4, 10)), ((12, 6), (14, 6)), ((12, 10), (14, 10))),
    "settings": (((2, 4), (6, 4)), ((9, 4), (14, 4)), ((6, 2), (6, 6)), ((2, 8), (10, 8)),
                 ((13, 8), (14, 8)), ((10, 6), (10, 10)), ((2, 12), (4, 12)), ((7, 12), (14, 12)), ((4, 10), (4, 14))),
}


def _navigation_icon(name, color):
    icon = QIcon()
    for scale in (1, 2, 3):
        pixmap = QPixmap(16 * scale, 16 * scale)
        pixmap.setDevicePixelRatio(scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        with QPainter(pixmap) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(color), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            for start, *points in _ICON_LINES[name]:
                path = QPainterPath(QPointF(*start))
                for point in points:
                    path.lineTo(QPointF(*point))
                painter.drawPath(path)
            if name == "history":
                painter.drawArc(QRectF(2, 2, 12, 12), 218 * 16, 301 * 16)
        icon.addPixmap(pixmap)
    return icon


class DesktopShell(QWidget):
    page_changed = Signal(str)

    def __init__(self, pages, activity):
        super().__init__()
        self.setObjectName("Workspace")
        self.pages = pages
        self.navigation = {}
        self._readiness = m("Motor kontrol edilmedi")
        self._readiness_detail = None
        self._compact = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        nav = QVBoxLayout(self.sidebar)
        nav.setContentsMargins(8, 16, 8, 12)
        nav.setSpacing(4)
        group = QButtonGroup(self)
        group.setExclusive(True)
        self.stack = QStackedWidget()
        for key, caption in _NAVIGATION:
            button = QToolButton()
            button.setObjectName("Navigation")
            bind(button, caption)
            bind(button, caption, 'setAccessibleName')
            bind(button, caption, 'setToolTip')
            button.setCheckable(True)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.clicked.connect(lambda _checked=False, page=key: self.navigate(page))
            nav.addWidget(button)
            group.addButton(button)
            self.navigation[key] = button
            button.setEnabled(key in pages)
            if key in pages:
                self.stack.addWidget(pages[key])
        nav.addStretch()
        self.readiness = QLabel()
        self.readiness.setObjectName("EngineStatus")
        self.readiness.setWordWrap(True)
        self.readiness.setTextFormat(Qt.TextFormat.PlainText)
        nav.addWidget(self.readiness)
        self.set_readiness(self._readiness)
        layout.addWidget(self.sidebar)
        body = QVBoxLayout()
        body.setSpacing(0)
        body.addWidget(self.stack, 1)
        body.addWidget(activity)
        layout.addLayout(body, 1)
        self.navigation["download"].setChecked(True)

    @property
    def current_page(self):
        return next(key for key, page in self.pages.items() if page is self.stack.currentWidget())

    def navigate(self, key):
        page = self.pages.get(key)
        if page is None or page is self.stack.currentWidget():
            return
        self.navigation[key].setChecked(True)
        self.stack.setCurrentWidget(page)
        self.page_changed.emit(key)

    def set_readiness(self, text, state="", *, detail=None):
        self._readiness = text
        self._readiness_detail = detail
        explanation = detail or text
        bind(self.readiness, explanation, 'setAccessibleName')
        bind(self.readiness, explanation, 'setToolTip')
        bind(self.readiness, explanation, 'setWhatsThis')
        self.readiness.setProperty("state", state)
        symbol = {"ready": "✓", "warning": "!"}.get(state, "·")
        bind(self.readiness, symbol if self._compact else text)
        self.readiness.style().unpolish(self.readiness)
        self.readiness.style().polish(self.readiness)

    def set_theme(self, window, name):
        theme = apply_theme(window, name)
        for key, button in self.navigation.items():
            button.setIcon(_navigation_icon(key, theme.text if button.isEnabled() else theme.secondary))

    def resizeEvent(self, event):  # noqa: N802 - Qt API name
        super().resizeEvent(event)
        compact = event.size().width() < 850
        if compact == self._compact:
            return
        self._compact = compact
        for button in self.navigation.values():
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly if compact
                                      else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.sidebar.setMaximumWidth(52 if compact else 16777215)
        self.readiness.setAlignment(Qt.AlignmentFlag.AlignCenter if compact else Qt.AlignmentFlag.AlignLeft)
        self.readiness.setFocusPolicy(Qt.FocusPolicy.TabFocus if compact else Qt.FocusPolicy.NoFocus)
        self.refresh_readiness()

    def refresh_readiness(self):
        self.set_readiness(self._readiness, self.readiness.property("state"), detail=self._readiness_detail)


class ActivityPanel(QFrame):
    def __init__(self, cancel, retry_failed, retry_cancelled):
        super().__init__()
        self.setObjectName("Activity")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(3)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.status_label = labeled(QLabel, m("Etkin işlem yok"))
        self.status_label.setObjectName("ActivityStatus")
        self.status_label.setWordWrap(True)
        row.addWidget(self.status_label, 1)
        self.progress = QProgressBar()
        bind(self.progress, m("Aktif işlem ilerlemesi"), 'setAccessibleName')
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedWidth(104)
        self.progress.setFixedHeight(12)
        row.addWidget(self.progress)
        self.progress_percent = QLabel()
        self.progress_percent.setObjectName("Muted")
        row.addWidget(self.progress_percent)
        self.metrics = QLabel()
        self.metrics.setObjectName("Muted")
        row.addWidget(self.metrics)
        self.cancel_button = labeled(QPushButton, m("İptal"))
        self.cancel_button.setObjectName("Danger")
        self.cancel_button.clicked.connect(cancel)
        row.addWidget(self.cancel_button)
        self.details_button = labeled(QPushButton, m("Ayrıntılar"))
        self.details_button.setCheckable(True)
        self.details_button.hide()
        row.addWidget(self.details_button)
        layout.addLayout(row)

        self.progress_item = QLabel()
        self.progress_item.setObjectName("Muted")
        self.progress_item.setTextFormat(Qt.TextFormat.PlainText)
        self.progress_item.setWordWrap(True)
        self.progress_item.hide()
        layout.addWidget(self.progress_item)
        detail = QScrollArea()
        detail.setFrameShape(QFrame.Shape.NoFrame)
        detail.setWidgetResizable(True)
        detail.setFixedHeight(84)
        self.progress_detail = QLabel()
        self.progress_detail.setObjectName("Muted")
        self.progress_detail.setTextFormat(Qt.TextFormat.PlainText)
        self.progress_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.progress_detail.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.progress_detail.setWordWrap(True)
        detail.setWidget(self.progress_detail)
        detail.hide()
        self.details_button.toggled.connect(detail.setVisible)
        layout.addWidget(detail)

        retries = QHBoxLayout()
        self.retry_failed_button = labeled(QPushButton, m("Başarısız öğeleri yeniden dene"))
        self.retry_failed_button.clicked.connect(retry_failed)
        self.retry_cancelled_button = labeled(QPushButton, m("İptal edilen öğeleri yeniden dene"))
        self.retry_cancelled_button.clicked.connect(retry_cancelled)
        for button in (self.retry_failed_button, self.retry_cancelled_button):
            button.hide()
            retries.addWidget(button)
        retries.addStretch()
        layout.addLayout(retries)

    def set_detail(self, text=""):
        bind(self.progress_detail, text)
        self.details_button.setVisible(bool(text))
        if not text:
            self.details_button.setChecked(False)

    def set_status(self, text, tone="idle", *, topic=None):
        bind(self.status_label, text)
        self.status_label.setProperty("topic", topic)
        if self.status_label.property("state") != tone:
            self.status_label.setProperty("state", tone)
            self.status_label.style().unpolish(self.status_label)
            self.status_label.style().polish(self.status_label)

    def set_item(self, text="", *, tooltip=""):
        bind(self.progress_item, text)
        bind(self.progress_item, tooltip or text, 'setToolTip')
        self.progress_item.setVisible(bool(text))

    def begin(self, text):
        self.set_status(text, "active")
        self.set_item()
        self.set_detail()
        self.clear_transfer()

    def clear_transfer(self):
        self.progress.setRange(0, 0)
        bind(self.progress_percent, "")
        bind(self.metrics, "")
