from __future__ import annotations

from datetime import datetime
import json

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QFrame, QHeaderView, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from youtube_downloader.core.progress import byte_label
from youtube_downloader.services.history import Availability, HISTORY_PAGE_SIZE, HistoryPage
from youtube_downloader.ui.components import ActionLayout, page_title


_STATUS = {"completed": "Tamamlandı", "failed": "Başarısız", "cancelled": "İptal edildi"}
_AVAILABILITY = {Availability.NONE: "—", Availability.AVAILABLE: "Mevcut", Availability.MISSING: "Bulunamadı",
                 Availability.INACCESSIBLE: "Erişilemiyor", Availability.CHANGED: "Değişmiş",
                 Availability.UNVERIFIED: "Kimlik bilinmiyor"}


class HistoryPanel(QFrame):
    def __init__(self, dispatch):
        super().__init__()
        self.dispatch = dispatch
        self.idle = True
        self.page = HistoryPage((), 0, False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(page_title("Geçmiş"))
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Başlık veya kaynak bağlantısı ara")
        self.search.setAccessibleName("Geçmişte ara")
        filters.addWidget(self.search, 1)
        self.status = QComboBox()
        self.status.setAccessibleName("Geçmiş durum filtresi")
        for label, key in (("Tüm durumlar", ""), ("Kısmi oynatma listesi", "partial"), *((v, k) for k, v in _STATUS.items())):
            self.status.addItem(label, key)
        filters.addWidget(self.status)
        self.media = QComboBox()
        self.media.setAccessibleName("Geçmiş biçim filtresi")
        for label, key in (("Tüm biçimler", ""), ("Videolar", "video"), ("Sesler", "audio"),
                           *((text.upper(), text) for text in ("mp4", "webm", "mkv", "mp3", "m4a", "opus", "wav", "flac"))):
            self.media.addItem(label, key)
        filters.addWidget(self.media)
        layout.addLayout(filters)

        self.table = QTableWidget(0, 7)
        self.table.setAccessibleName("İndirme geçmişi kayıtları")
        self.table.setHorizontalHeaderLabels(["Başlık", "Tarih", "Durum", "Biçim", "Kalite", "Boyut", "Dosya"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 116), (2, 90), (3, 56), (4, 98), (5, 68), (6, 84)):
            self.table.setColumnWidth(column, width)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._sync)
        layout.addWidget(self.table)

        self.buttons = {}
        for group in ((("previous", "Önceki"), ("next", "Sonraki"), ("refresh", "Yenile"),
                       ("open", "Dosyayı aç"), ("folder", "Klasörü aç")),
                      (("details", "Kayıt ayrıntıları"), ("copy", "Bağlantıyı kopyala"),
                       ("remove", "Kaydı kaldır"), ("clear", "Geçmişi temizle"))):
            bar = ActionLayout()
            for action, label in group:
                button = QPushButton(label)
                button.clicked.connect(lambda _checked=False, key=action: self._action(key))
                self.buttons[action] = button
                bar.addWidget(button)
            layout.addLayout(bar)
        self.message = QLabel("Geçmiş henüz yüklenmedi.")
        self.message.setObjectName("Muted")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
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
            stamp = datetime.fromisoformat(row["ended_at"]).astimezone().strftime("%d.%m.%Y %H:%M")
            state = _STATUS[row["status"]] + (" · Kısmi liste" if row["partial"] else "")
            title = f"{row['position']}. {row['title']}" if row["position"] is not None else row["title"]
            values = (title, stamp, state, row["format"].upper() or "—", row["actual"] or "—",
                      byte_label(row["size"]) if row["size"] else "—", _AVAILABILITY[row["availability"]])
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.table.setItem(index, col, item)
            self.table.item(index, 0).setToolTip("\n".join(filter(None, (title, row["playlist_title"], row["url"]))))
            self.table.item(index, 2).setToolTip("\n".join(filter(None, (state, row["error"]))))
            self.table.item(index, 4).setToolTip(f"{values[4]}\nİstenen: {row['requested']}")
            self.table.item(index, 6).setToolTip("\n".join((values[6], *self._artifact_lines(row))))
        first = page.offset + 1
        self.message.setText(f"{first}–{page.offset + len(page.rows)}" if page.rows else "Kayıt bulunamadı.")
        self._sync()

    @staticmethod
    def _artifact_lines(row):
        companions = json.loads(row["companions"] or "[]")
        return [row["output"] or "Kayıtlı çıktı yok", *(f"{item['path']} · {byte_label(item['size'])}" for item in companions)]

    def _action(self, action: str) -> None:
        if not self.buttons[action].isEnabled():
            return
        self.debounce.stop()
        selected = self._selected()
        if action == "copy":
            QApplication.clipboard().setText(selected["url"])
            return
        if action == "details":
            box = QMessageBox(self)
            box.setWindowTitle("Kayıt ayrıntıları")
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setText(selected["title"])
            row = self.table.currentRow()
            box.setInformativeText(" · ".join(self.table.item(row, col).text() for col in range(1, 7)))
            box.setDetailedText("\n".join(self._artifact_lines(selected)))
            box.exec()
            return
        if action in {"remove", "clear"}:
            message = ("Tüm geçmiş kayıtları silinsin mi? Dosyalar korunur." if action == "clear"
                       else "Seçili geçmiş kaydı kaldırılsın mı? Dosyalar korunur.")
            choice = QMessageBox.question(
                self, "İndirme geçmişi", message, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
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
