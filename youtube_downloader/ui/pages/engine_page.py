from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QHeaderView, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from youtube_downloader.ui.components import ActionLayout, page_title, scroll_content, section_label, surface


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
        options.setContentsMargins(12, 8, 12, 8)
        options.addWidget(section_label("İndirme motoru"))
        self.standalone_option = QCheckBox("Uygun aktarımlarda bağımsız yt-dlp kullan")
        self.standalone_option.setEnabled(False)
        options.addWidget(self.standalone_option)
        self.mode = QLabel()
        self.mode.setWordWrap(True)
        self.mode.setObjectName("Muted")
        options.addWidget(self.mode)
        self.standalone_option.toggled.connect(self._update_mode)
        self._update_mode()
        layout.addWidget(mode)

        self.table = QTableWidget(0, 4)
        self.table.setAccessibleName("Bileşen sürümleri ve durumu")
        self.table.setHorizontalHeaderLabels(["Bileşen", "Sürüm", "Kaynak", "Durum"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        self.table.setColumnWidth(0, 155)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column in (2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setMinimumHeight(240)
        layout.addWidget(self.table, 1)

        self.buttons = {}
        for group in (("refresh", "check-engine", "yt-dlp"), ("FFmpeg", "Deno", "rollback")):
            bar = ActionLayout()
            captions = {"refresh": "Durumu yenile", "check-engine": "Güncellemeyi denetle", "yt-dlp": "yt-dlp kur / güncelle",
                        "FFmpeg": "FFmpeg / FFprobe kur / onar", "Deno": "Deno kur / onar", "rollback": "Önceki seçime dön"}
            for key in group:
                button = QPushButton(captions[key])
                button.clicked.connect(lambda _checked=False, action=key: self.action_requested.emit(action))
                self.buttons[key] = button
                bar.addWidget(button)
            layout.addLayout(bar)
        self.message = QLabel("Bileşen durumu kontrol ediliyor…")
        self.message.setWordWrap(True)
        self.message.setObjectName("Muted")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)

    def _update_mode(self):
        self.mode.setText("Bağımsız motor tercih ediliyor. Diğer formatlar ve işlemler gömülü motoru kullanır."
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
            values = (status.name, status.version or "—", status.source or "—", "Hazır" if status.available else "Kullanılamıyor")
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip("\n".join(filter(None, (value, status.hint, status.path))))
                self.table.setItem(row, col, item)
        self.message.setText("" if statuses else "Bileşen durumu alınamadı.")
