from __future__ import annotations

from datetime import datetime
import json

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from youtube_downloader.core.progress import byte_label
from youtube_downloader.services.history import Availability, HISTORY_PAGE_SIZE, HistoryPage


_STATUS = {"completed": "Tamamlandı", "failed": "Başarısız", "cancelled": "İptal edildi"}
_AVAILABILITY = {Availability.NONE: "—", Availability.AVAILABLE: "Mevcut", Availability.MISSING: "Bulunamadı",
                 Availability.INACCESSIBLE: "Erişilemiyor", Availability.CHANGED: "Değişmiş",
                 Availability.UNVERIFIED: "Kimlik bilinmiyor"}


class HistoryPanel(QFrame):
    def __init__(self, dispatch):
        super().__init__()
        self.setObjectName("Card")
        self.dispatch = dispatch
        self.idle = True
        self.page = HistoryPage((), 0, False)
        layout = QVBoxLayout(self)
        label = QLabel("İndirme geçmişi")
        label.setObjectName("SectionTitle")
        layout.addWidget(label)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Başlık veya kaynak bağlantısı ara")
        filters.addWidget(self.search, 1)
        self.status = QComboBox()
        for label, key in (("Tüm durumlar", ""), ("Kısmi oynatma listesi", "partial"), *((v, k) for k, v in _STATUS.items())):
            self.status.addItem(label, key)
        filters.addWidget(self.status)
        self.media = QComboBox()
        for label, key in (("Tüm biçimler", ""), ("Videolar", "video"), ("Sesler", "audio"),
                           *((text.upper(), text) for text in ("mp4", "webm", "mkv", "mp3", "m4a", "opus", "wav", "flac"))):
            self.media.addItem(label, key)
        filters.addWidget(self.media)
        layout.addLayout(filters)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Başlık", "Tarih", "Durum", "Biçim", "Çıktı kalitesi", "Boyut", "Dosya"])
        self.table.setColumnWidth(0, 215)
        self.table.setColumnWidth(1, 134)
        self.table.setColumnWidth(4, 138)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._sync)
        layout.addWidget(self.table)

        self.buttons = {}
        for group in ((("previous", "Önceki"), ("next", "Sonraki"), ("refresh", "Yenile"),
                       ("open", "Dosyayı aç"), ("folder", "Klasörü aç")),
                      (("copy", "Bağlantıyı kopyala"), ("remove", "Kaydı kaldır"), ("clear", "Geçmişi temizle"))):
            bar = QHBoxLayout()
            for action, label in group:
                button = QPushButton(label)
                button.setObjectName("Ghost")
                button.clicked.connect(lambda _checked=False, key=action: self._action(key))
                self.buttons[action] = button
                bar.addWidget(button)
            bar.addStretch(1)
            layout.addLayout(bar)
        self.message = QLabel()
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
                   "remove": bool(selected), "clear": True}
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
                self.table.setItem(index, col, QTableWidgetItem(value))
            self.table.item(index, 0).setToolTip("\n".join(filter(None, (row["playlist_title"], row["url"]))))
            self.table.item(index, 2).setToolTip(row["error"] or "")
            self.table.item(index, 4).setToolTip(f"İstenen: {row['requested']}")
            companions = [f"{value['path']} · {byte_label(value['size'])}" for value in json.loads(row["companions"] or "[]")]
            self.table.item(index, 6).setToolTip("\n".join(filter(None, (row["output"], *companions))))
        first = page.offset + 1
        self.message.setText(f"{first}–{page.offset + len(page.rows)}" if page.rows else "Kayıt bulunamadı.")
        self._sync()

    def _action(self, action: str) -> None:
        if not self.buttons[action].isEnabled():
            return
        self.debounce.stop()
        selected = self._selected()
        if action == "copy":
            QApplication.clipboard().setText(selected["url"])
            return
        if action == "clear":
            choice = QMessageBox.question(self, "İndirme geçmişi", "Tüm geçmiş kayıtları silinsin mi? Dosyalar korunur.")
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
