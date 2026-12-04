from __future__ import annotations

from datetime import datetime
import json

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QFrame, QHeaderView, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)
from youtube_downloader.ui.localization import bind, choice, joined, labeled, legacy, legacy_quality, m, measure, render, table_item, table_text

from youtube_downloader.services.history import Availability, HISTORY_PAGE_SIZE, HistoryPage
from youtube_downloader.ui.components import STATUS_TONE, ActionLayout, TableIndicatorDelegate, action_group, page_title


_STATUS = {"completed": m("Tamamlandı"), "failed": m("Başarısız"), "cancelled": m("İptal edildi")}
_TONE = {"completed": "success", "failed": "error", "cancelled": "secondary"}
_AVAILABILITY = {Availability.NONE: "—", Availability.AVAILABLE: m("Mevcut"), Availability.MISSING: m("Bulunamadı"),
                 Availability.INACCESSIBLE: m("Erişilemiyor"), Availability.CHANGED: m("Değişmiş"),
                 Availability.UNVERIFIED: m("Kimlik bilinmiyor")}


class HistoryPanel(QFrame):
    def __init__(self, dispatch):
        super().__init__()
        self.dispatch = dispatch
        self.idle = True
        self.page = HistoryPage((), 0, False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(page_title(m("Geçmiş")))
        filters = QHBoxLayout()
        self.search = QLineEdit()
        bind(self.search, m("Başlık veya kaynak bağlantısı ara"), 'setPlaceholderText')
        bind(self.search, m("Geçmişte ara"), 'setAccessibleName')
        filters.addWidget(self.search, 1)
        self.status = QComboBox()
        bind(self.status, m("Geçmiş durum filtresi"), 'setAccessibleName')
        for label, key in ((m("Tüm durumlar"), ""), (m("Kısmi oynatma listesi"), "partial"), *((v, k) for k, v in _STATUS.items())):
            choice(self.status, label, key)
        filters.addWidget(self.status)
        self.media = QComboBox()
        bind(self.media, m("Geçmiş biçim filtresi"), 'setAccessibleName')
        for label, key in ((m("Tüm biçimler"), ""), (m("Videolar"), "video"), (m("Sesler"), "audio"),
                           *((text.upper(), text) for text in ("mp4", "webm", "mkv", "mp3", "m4a", "opus", "wav", "flac"))):
            choice(self.media, label, key)
        filters.addWidget(self.media)
        layout.addLayout(filters)

        self.table = QTableWidget(0, 7)
        bind(self.table, m("İndirme geçmişi kayıtları"), 'setAccessibleName')
        bind(self.table, [m("Başlık"), m("Tarih"), m("Durum"), m("Biçim"), m("Kalite"), m("Boyut"), m("Dosya")], 'setHorizontalHeaderLabels')
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(29)
        self.table.setAlternatingRowColors(True)
        self.table.setItemDelegate(TableIndicatorDelegate(self.table))
        self.table.setShowGrid(False)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeaderItem(5).setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        for column, width in ((1, 121), (2, 102), (4, 102), (6, 86)):
            self.table.setColumnWidth(column, width)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._sync)
        layout.addWidget(self.table)

        self.buttons = {}
        for action, label in (
            ("previous", m("Önceki")), ("next", m("Sonraki")), ("refresh", m("Yenile")),
            ("open", m("Dosyayı aç")), ("folder", m("Klasörü aç")), ("details", m("Kayıt ayrıntıları")),
            ("copy", m("Bağlantıyı kopyala")), ("remove", m("Kaydı kaldır")), ("clear", m("Geçmişi temizle")),
        ):
            button = labeled(QPushButton, label)
            button.clicked.connect(lambda _checked=False, key=action: self._action(key))
            self.buttons[action] = button
        self.message = labeled(QLabel, m("Geçmiş henüz yüklenmedi."))
        self.message.setObjectName("Muted")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        pagination = QHBoxLayout()
        pagination.addWidget(self.message, 1)
        pagination.addWidget(action_group(*(self.buttons[key] for key in ("previous", "next", "refresh"))))
        layout.addLayout(pagination)
        actions = ActionLayout()
        actions.setSpacing(12)
        for keys in (("open", "folder"), ("details", "copy"), ("remove", "clear")):
            actions.addWidget(action_group(*(self.buttons[key] for key in keys)))
        layout.addLayout(actions)
        self.debounce = QTimer(self)
        self.debounce.setInterval(250)
        self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(lambda: self.dispatch("refresh") if self.isVisible() else None)
        self.search.textChanged.connect(lambda: self.debounce.start())
        self.status.currentIndexChanged.connect(lambda: self.debounce.start())
        self.media.currentIndexChanged.connect(lambda: self.debounce.start())
        self._sync()

    def _selected(self) -> dict:
        index = self.table.currentRow()
        return self.page.rows[index] if 0 <= index < len(self.page.rows) else {}

    def set_admission(self, idle: bool) -> None:
        self.idle = idle
        self._sync()

    def _sync(self) -> None:
        selected = self._selected()
        options = {"previous": self.page.offset > 0, "next": self.page.more, "refresh": True,
                   "open": selected.get("availability") is Availability.AVAILABLE,
                   "folder": bool(selected.get("output")), "copy": bool(selected.get("url")),
                   "details": bool(selected), "remove": bool(selected), "clear": True}
        for widget in (self.search, self.status, self.media):
            widget.setEnabled(self.idle)
        for key, available in options.items():
            self.buttons[key].setEnabled(self.idle and available)

    def update_page(self, page: HistoryPage) -> None:
        self.table.clearSelection()
        self.table.setCurrentCell(-1, -1)
        self.page = page
        self.table.setRowCount(len(page.rows))
        for index, row in enumerate(page.rows):
            stamp = measure(datetime.fromisoformat(row["ended_at"]).astimezone(), "date")
            state = joined(" · ", (_STATUS[row["status"]], m("Kısmi liste") if row["partial"] else ""))
            title = f"{row['position']}. {row['title']}" if row["position"] is not None else row["title"]
            values = (title, stamp, state, row["format"].upper() or "—", legacy_quality(row["actual"]) or "—",
                      measure(row["size"], "size") if row["size"] else "—", _AVAILABILITY[row["availability"]])
            for col, value in enumerate(values):
                item = table_item(value)
                table_text(item, value, tooltip=True)
                self.table.setItem(index, col, item)
            self.table.item(index, 2).setData(STATUS_TONE, "warning" if row["partial"] else _TONE[row["status"]])
            self.table.item(index, 5).setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            table_text(self.table.item(index, 0), "\n".join(filter(None, (title, row["playlist_title"], row["url"]))), tooltip=True)
            table_text(self.table.item(index, 2), joined("\n", (state, legacy(row["error"]))), tooltip=True)
            table_text(self.table.item(index, 4), m("{0}\nİstenen: {1}", values[4], legacy_quality(row["requested"])), tooltip=True)
            table_text(self.table.item(index, 6), joined("\n", (values[6], *self._artifact_lines(row))), tooltip=True)
        first = page.offset + 1
        bind(self.message, f"{first}–{page.offset + len(page.rows)}" if page.rows else m("Kayıt bulunamadı."))
        self._sync()

    @staticmethod
    def _artifact_lines(row):
        companions = json.loads(row["companions"] or "[]")
        return [row["output"] or m("Kayıtlı çıktı yok"), *(joined(" · ", (item["path"], measure(item["size"], "size"))) for item in companions)]

    def _action(self, action: str) -> None:
        if not self.buttons[action].isEnabled():
            return
        self.debounce.stop()
        selected = self._selected()
        if action == "copy":
            bind(QApplication.clipboard(), selected["url"])
            return
        if action == "details":
            box = QMessageBox(self)
            bind(box, m("Kayıt ayrıntıları"), 'setWindowTitle')
            box.setTextFormat(Qt.TextFormat.PlainText)
            bind(box, selected["title"])
            row = self.table.currentRow()
            bind(box, " · ".join(self.table.item(row, col).text() for col in range(1, 7)), 'setInformativeText')
            bind(box, joined("\n", self._artifact_lines(selected)), 'setDetailedText')
            box.exec()
            return
        if action in {"remove", "clear"}:
            message = (m("Tüm geçmiş kayıtları silinsin mi? Dosyalar korunur.") if action == "clear"
                       else m("Seçili geçmiş kaydı kaldırılsın mı? Dosyalar korunur."))
            choice = QMessageBox.question(
                self, render(m("İndirme geçmişi")), render(message), QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                return
        offset = self.page.offset
        if action == "previous":
            offset -= HISTORY_PAGE_SIZE
        elif action == "next":
            offset += HISTORY_PAGE_SIZE
        elif action not in {"open", "folder"}:
            offset = 0
        self.dispatch(action, selected.get("id"), offset)
