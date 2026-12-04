from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QHeaderView, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from youtube_downloader.ui.components import (
    STATUS_TONE, ActionLayout, TableIndicatorDelegate, action_group, field_label, page_title, scroll_content,
    section_label, surface,
)


def _display_version(banner: str) -> str:
    parts = banner.split()
    if not parts:
        return "—"
    if len(parts) >= 3 and parts[0].lower() in {"ffmpeg", "ffprobe"} and parts[1].lower() == "version":
        version = parts[2]
        release = re.match(r"n?\d+(?:\.\d+)+(?:-rc\d+)?(?=$|[-+])", version, re.IGNORECASE)
        return release.group() if release else version
    if len(parts) >= 2 and parts[0].lower() == "deno":
        return parts[1]
    line = banner.strip().splitlines()[0]
    return line if len(line) <= 42 else line[:41].rstrip() + "…"


class EnginePage(QWidget):
    action_requested = Signal(str)

    def __init__(self):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll, layout = scroll_content()
        outer.addWidget(scroll)
        layout.addWidget(page_title("Motor ve bileşenler"))

        mode = surface()
        options = QVBoxLayout(mode)
        options.setContentsMargins(12, 10, 12, 10)
        options.setSpacing(4)
        options.addWidget(field_label("İndirme motoru"))
        self.mode = section_label("")
        self.mode.setWordWrap(True)
        options.addWidget(self.mode)
        self.standalone_option = QCheckBox("Uygun aktarımlarda bağımsız yt-dlp kullan")
        self.standalone_option.setEnabled(False)
        self.standalone_option.setToolTip("Diğer formatlar ve işlemler gömülü yt-dlp motorunu kullanır.")
        options.addWidget(self.standalone_option)
        self.standalone_option.toggled.connect(self._update_mode)
        self._update_mode()
        layout.addWidget(mode)

        self.table = QTableWidget(0, 4)
        self.table.setAccessibleName("Bileşen sürümleri ve durumu")
        self.table.setHorizontalHeaderLabels(["Bileşen", "Sürüm", "Kaynak", "Durum"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(29)
        self.table.setAlternatingRowColors(True)
        self.table.setItemDelegate(TableIndicatorDelegate(self.table))
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 150)
        for column in (2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setMinimumHeight(240)
        layout.addWidget(self.table, 1)

        self.buttons = {}
        for key, caption in (
            ("refresh", "Durumu yenile"), ("check-engine", "Güncellemeyi denetle"), ("yt-dlp", "yt-dlp kur / güncelle"),
            ("FFmpeg", "FFmpeg / FFprobe kur / onar"), ("Deno", "Deno kur / onar"), ("rollback", "Önceki seçime dön"),
        ):
            button = QPushButton(caption)
            button.clicked.connect(lambda _checked=False, action=key: self.action_requested.emit(action))
            self.buttons[key] = button
        toolbar = ActionLayout()
        toolbar.setSpacing(12)
        for keys in (("refresh", "check-engine"), ("yt-dlp", "FFmpeg", "Deno"), ("rollback",)):
            toolbar.addWidget(action_group(*(self.buttons[key] for key in keys)))
        layout.addLayout(toolbar)
        self.message = QLabel("Bileşen durumu kontrol ediliyor…")
        self.message.setWordWrap(True)
        self.message.setObjectName("Muted")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)

    def _update_mode(self):
        self.mode.setText("Bağımsız yt-dlp tercih ediliyor"
                          if self.standalone_option.isChecked() else "Gömülü yt-dlp tercih ediliyor.")

    def set_admission(self, idle, *, standalone=False, repair=False, rollback=False):
        self.standalone_option.setEnabled(idle and standalone)
        for key, button in self.buttons.items():
            available = rollback if key == "rollback" else repair if key in {"yt-dlp", "FFmpeg", "Deno"} else True
            button.setEnabled(idle and available)
        self.buttons["rollback"].setToolTip("Önceki doğrulanmış seçime dön. İlk kurulumda yönetilen bileşen seçimi kaldırılır."
                                            if rollback else "Geri yüklenebilir bileşen seçimi yok")
        for key in ("yt-dlp", "FFmpeg", "Deno"):
            self.buttons[key].setToolTip("" if repair else "Bu platformda yönetilen kurulum kullanılamıyor")

    def update_components(self, statuses):
        self.table.setRowCount(len(statuses))
        for row, status in enumerate(statuses):
            health = "Hazır" if status.available else "Kullanılamıyor"
            values = (status.name, _display_version(status.version), status.source or "—", health)
            details = "\n".join(filter(None, (status.name, status.version, status.source, health, status.hint, status.path)))
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(details)
                self.table.setItem(row, col, item)
            tone = "success" if status.available else "warning" if status.required else "secondary"
            self.table.item(row, 3).setData(STATUS_TONE, tone)
        self.message.setText("" if statuses else "Bileşen durumu alınamadı.")
