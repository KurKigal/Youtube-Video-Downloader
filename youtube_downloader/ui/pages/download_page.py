from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QBoxLayout, QCheckBox, QComboBox, QFrame, QGridLayout, QHeaderView,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QTableWidget, QVBoxLayout, QWidget,
)

from youtube_downloader.core.models import AudioFormat, MediaType, VideoProfile
from youtube_downloader.ui.advanced_options import AdvancedOptionsPanel
from youtube_downloader.ui.components import add_field, field_label, page_title, scroll_content, section_label, surface


class ThumbnailLabel(QLabel):
    def __init__(self, text: str = "Önizleme"):
        super().__init__(text)
        self._source_pixmap: QPixmap | None = None
        self.setObjectName("Thumbnail")
        self.setAccessibleName("Medya küçük resmi")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(144)
        self.setMaximumHeight(224)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)

    def set_image_bytes(self, payload: bytes | None) -> None:
        if not payload:
            self._source_pixmap = None
            self.clear()
            self.setText("Önizleme")
            return
        pixmap = QPixmap()
        if pixmap.loadFromData(payload):
            self._source_pixmap = pixmap
            self._render_pixmap()
        else:
            self.set_image_bytes(None)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        super().resizeEvent(event)
        self._render_pixmap()

    def _render_pixmap(self) -> None:
        if not self._source_pixmap or self._source_pixmap.isNull():
            return
        target = self.contentsRect().size()
        if target.width() <= 0 or target.height() <= 0:
            return
        self.setPixmap(
            self._source_pixmap.scaled(
                target,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )


class DownloadPage(QWidget):
    analyze_requested = Signal()
    download_requested = Signal()
    enqueue_requested = Signal()
    folder_requested = Signal()
    options_changed = Signal()
    quality_changed = Signal()
    authentication_changed = Signal()
    estimate_changed = Signal()
    filter_changed = Signal()
    select_playlist = Signal(bool, str)

    def __init__(self, save_path, *, queue_available: bool):
        super().__init__()
        self._stacked = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.scroll, outer = scroll_content()
        layout.addWidget(self.scroll)
        outer.addWidget(page_title("Yeni indirme"))
        url_card = surface()
        url_layout = QHBoxLayout(url_card)
        url_layout.setContentsMargins(12, 12, 12, 12)
        url_layout.setSpacing(8)
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("YouTube video, Shorts veya playlist bağlantısını yapıştır…")
        self.url_input.setAccessibleName("YouTube bağlantısı")
        self.url_input.setClearButtonEnabled(True)
        self.url_input.returnPressed.connect(self.analyze_requested)
        self.analyze_button = QPushButton("Analiz Et")
        self.analyze_button.setObjectName("Primary")
        self.analyze_button.setMinimumWidth(112)
        self.analyze_button.clicked.connect(self.analyze_requested)
        url_layout.addWidget(self.url_input, 1)
        self.paste_button = QPushButton("Yapıştır")
        self.paste_button.setToolTip("Panodaki bağlantıyı al")
        self.paste_button.clicked.connect(self._paste_url)
        url_layout.addWidget(self.paste_button)
        url_layout.addWidget(self.analyze_button)
        QWidget.setTabOrder(self.url_input, self.paste_button)
        QWidget.setTabOrder(self.paste_button, self.analyze_button)
        outer.addWidget(url_card)

        self.body_layout = QGridLayout()
        self.body_layout.setHorizontalSpacing(12)
        self.body_layout.setVerticalSpacing(12)
        outer.addLayout(self.body_layout)

        self.preview_card = surface()
        self.preview_layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, self.preview_card)
        self.preview_layout.setContentsMargins(12, 12, 12, 12)
        self.preview_layout.setSpacing(12)
        self.thumbnail = ThumbnailLabel()
        self.thumbnail.setFixedHeight(204)
        self.preview_layout.addWidget(self.thumbnail)
        summary = QVBoxLayout()
        summary.setSpacing(6)

        self.media_title = QLabel("Henüz bağlantı analiz edilmedi")
        self.media_title.setObjectName("MediaTitle")
        self.media_title.setTextFormat(Qt.TextFormat.PlainText)
        self.media_title.setWordWrap(True)
        self.media_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.media_meta = QLabel("Bağlantıyı yapıştırıp Analiz Et'e bas.")
        self.media_meta.setObjectName("Muted")
        self.media_meta.setTextFormat(Qt.TextFormat.PlainText)
        self.media_meta.setWordWrap(True)
        summary.addWidget(self.media_title)
        summary.addWidget(self.media_meta)
        self.estimate = QLabel()
        self.estimate.setObjectName("Muted")
        self.estimate.setWordWrap(True)
        summary.addWidget(self.estimate)
        self.preview_layout.addLayout(summary, 1)
        self.body_layout.addWidget(self.preview_card, 0, 0, Qt.AlignmentFlag.AlignTop)

        self.options_card = surface()
        self.options_card.setMinimumWidth(0)
        options = QVBoxLayout(self.options_card)
        options.setContentsMargins(12, 12, 12, 12)
        options.setSpacing(0)
        options.addWidget(section_label("İndirme ayarları"))
        options.addSpacing(6)

        self.media_type = QComboBox()
        self.media_type.addItem("Video", MediaType.VIDEO)
        self.media_type.addItem("Sadece ses", MediaType.AUDIO)
        self.media_type.currentIndexChanged.connect(lambda: self.options_changed.emit())
        add_field(options, "Tür", self.media_type)

        self.quality_combo = QComboBox()
        self.quality_combo.setEnabled(False)
        self.quality_label = add_field(options, "Kalite", self.quality_combo)
        self.quality_fallback = QCheckBox("Alternatif kaliteye izin ver")
        self.quality_fallback.setToolTip("Tam seçim yoksa aynı çözünürlük veya daha düşük kalite denenir. Gerçek kalite sonuçta gösterilir.")
        self.quality_fallback.hide()
        options.addWidget(self.quality_fallback)
        self.quality_combo.currentIndexChanged.connect(lambda: self.quality_changed.emit())

        self.profile_combo = QComboBox()
        self.profile_combo.addItem("Uyumlu MP4 · H.264/AAC çıktı", VideoProfile.COMPATIBLE_MP4)
        self.profile_combo.addItem("En iyi kalite · kaynak codec'leri", VideoProfile.BEST_QUALITY)
        self.profile_combo.addItem("Orijinale yakın · minimum müdahale", VideoProfile.ORIGINAL)
        self.profile_label = add_field(options, "Video profili", self.profile_combo)

        self.audio_combo = QComboBox()
        self.audio_combo.addItem("MP3", AudioFormat.MP3)
        self.audio_combo.addItem("M4A", AudioFormat.M4A)
        self.audio_combo.addItem("Opus", AudioFormat.OPUS)
        self.audio_combo.addItem("FLAC", AudioFormat.FLAC)
        self.audio_combo.addItem("WAV", AudioFormat.WAV)
        self.audio_combo.addItem("En iyi ses · dönüştürme yok", AudioFormat.BEST)
        self.audio_label = add_field(options, "Ses formatı", self.audio_combo)
        self.audio_combo.currentIndexChanged.connect(lambda: self.options_changed.emit())

        self.cookies_combo = QComboBox()
        self.cookies_combo.addItem("Oturum kullanma", None)
        self.cookies_combo.addItem("Chrome çerezleri", "chrome")
        self.cookies_combo.addItem("Edge çerezleri", "edge")
        self.cookies_combo.addItem("Firefox çerezleri", "firefox")
        self.cookies_combo.addItem("Brave çerezleri", "brave")
        self.cookies_combo.currentIndexChanged.connect(lambda: self.authentication_changed.emit())
        add_field(options, "Oturum / kısıtlı videolar", self.cookies_combo)
        self.advanced_options = AdvancedOptionsPanel()
        self.advanced_options.changed.connect(self.estimate_changed)
        self.profile_combo.currentIndexChanged.connect(lambda: self.estimate_changed.emit())
        self.quality_fallback.toggled.connect(lambda: self.estimate_changed.emit())
        options.addWidget(self.advanced_options)

        self.footer = QFrame()
        self.footer.setObjectName("DownloadActions")
        path_row = QHBoxLayout(self.footer)
        path_row.setContentsMargins(16, 8, 16, 8)
        path_row.setSpacing(8)
        path_label = field_label("Kayıt konumu")
        path_row.addWidget(path_label)
        self.path_display = QLineEdit(str(save_path))
        self.path_display.setReadOnly(True)
        self.path_display.setAccessibleName("Kayıt konumu")
        path_label.setBuddy(self.path_display)
        self.path_display.setToolTip(str(save_path))
        browse = QPushButton("Klasör seç")
        browse.setMinimumWidth(96)
        browse.clicked.connect(self.folder_requested)
        path_row.addWidget(self.path_display, 1)
        path_row.addWidget(browse)
        self.download_button = QPushButton("İndir")
        self.download_button.setObjectName("Primary")
        self.download_button.setMinimumWidth(76)
        self.download_button.setEnabled(False)
        self.download_button.clicked.connect(self.download_requested)
        self.enqueue_button = QPushButton("Kuyruğa ekle")
        self.enqueue_button.setObjectName("Secondary")
        self.enqueue_button.setVisible(queue_available)
        self.enqueue_button.setEnabled(False)
        self.enqueue_button.clicked.connect(self.enqueue_requested)
        path_row.addWidget(self.enqueue_button)
        path_row.addWidget(self.download_button)
        layout.addWidget(self.footer)

        self.body_layout.addWidget(self.options_card, 0, 1, Qt.AlignmentFlag.AlignTop)
        self.body_layout.setColumnStretch(0, 3)
        self.body_layout.setColumnStretch(1, 2)
        self.body_layout.setColumnMinimumWidth(1, 330)

        self.playlist_card = surface()
        playlist_layout = QVBoxLayout(self.playlist_card)
        playlist_layout.setContentsMargins(12, 12, 12, 12)
        playlist_layout.setSpacing(8)

        playlist_header = QHBoxLayout()
        self.playlist_title = section_label("Playlist")
        playlist_header.addWidget(self.playlist_title)
        playlist_header.addStretch(1)
        select_all = QPushButton("Tümünü seç")
        select_all.setObjectName("Ghost")
        select_all.clicked.connect(lambda: self.select_playlist.emit(True, "all"))
        clear_all = QPushButton("Seçimi temizle")
        clear_all.setObjectName("Ghost")
        clear_all.clicked.connect(lambda: self.select_playlist.emit(False, "all"))
        playlist_header.addWidget(select_all)
        playlist_header.addWidget(clear_all)
        playlist_layout.addLayout(playlist_header)

        filters = QHBoxLayout()
        self.playlist_search = QLineEdit()
        self.playlist_search.setAccessibleName("Oynatma listesinde ara")
        self.playlist_search.setPlaceholderText("Başlık veya kanal ara")
        filters.addWidget(self.playlist_search, 1)
        self.playlist_availability = QComboBox()
        self.playlist_availability.setAccessibleName("Oynatma listesi erişim filtresi")
        for label, state in (("Tüm öğeler", ""), ("Erişilebilir", "available"), ("Erişim bilinmiyor", "unknown"),
                             ("İndirilemez", "blocked")):
            self.playlist_availability.addItem(label, state)
        filters.addWidget(self.playlist_availability)
        self.playlist_range = QLineEdit()
        self.playlist_range.setAccessibleName("Oynatma listesi sıra aralığı")
        self.playlist_range.setPlaceholderText("Sıra 2-8")
        self.playlist_range.setMaximumWidth(105)
        filters.addWidget(self.playlist_range)
        playlist_layout.addLayout(filters)
        selection = QHBoxLayout()
        for label, mode in (("Yalnız görünenleri seç", "visible"), ("Erişilebilirleri seç", "available")):
            button = QPushButton(label)
            button.setObjectName("Ghost")
            button.clicked.connect(lambda _checked=False, scope=mode: self.select_playlist.emit(True, scope))
            selection.addWidget(button)
        selection.addStretch(1)
        playlist_layout.addLayout(selection)

        self.playlist_table = QTableWidget(0, 3)
        self.playlist_table.setHorizontalHeaderLabels(["Seç", "Başlık", "Kanal"])
        self.playlist_table.horizontalHeader().setStretchLastSection(False)
        self.playlist_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.playlist_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.playlist_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.playlist_table.setColumnWidth(2, 112)
        self.playlist_table.setAccessibleName("Oynatma listesi öğeleri")
        self.playlist_table.verticalHeader().setVisible(False)
        self.playlist_table.setAlternatingRowColors(True)
        self.playlist_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.playlist_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.playlist_table.setMaximumHeight(220)
        self.playlist_search.textChanged.connect(lambda: self.filter_changed.emit())
        self.playlist_range.textChanged.connect(lambda: self.filter_changed.emit())
        self.playlist_availability.currentIndexChanged.connect(lambda: self.filter_changed.emit())
        self.playlist_table.itemChanged.connect(lambda: self.estimate_changed.emit())
        playlist_layout.addWidget(self.playlist_table)
        self.playlist_card.hide()
        outer.addWidget(self.playlist_card)
        outer.addStretch()


    def _paste_url(self):
        self.url_input.setText(QApplication.clipboard().text().strip())
        self.url_input.setFocus()

    def resizeEvent(self, event):  # noqa: N802 - Qt API name
        super().resizeEvent(event)
        stacked = event.size().width() < 700
        if stacked == self._stacked:
            return
        self._stacked = stacked
        self.preview_layout.setDirection(QBoxLayout.Direction.LeftToRight if stacked else QBoxLayout.Direction.TopToBottom)
        self.thumbnail.setMinimumWidth(168 if stacked else 0)
        self.thumbnail.setMaximumWidth(168 if stacked else 16777215)
        self.thumbnail.setFixedHeight(94 if stacked else 204)
        self.thumbnail.setSizePolicy(QSizePolicy.Policy.Expanding if stacked else QSizePolicy.Policy.Ignored,
                                     QSizePolicy.Policy.Fixed)
        self.body_layout.addWidget(self.preview_card, 0, 0, 1, 2 if stacked else 1, Qt.AlignmentFlag.AlignTop)
        self.body_layout.addWidget(self.options_card, 1 if stacked else 0, 0 if stacked else 1,
                                   1, 2 if stacked else 1, Qt.AlignmentFlag.AlignTop)
        self.body_layout.setColumnStretch(0, 1 if stacked else 3)
        self.body_layout.setColumnStretch(1, 0 if stacked else 2)
        self.body_layout.setColumnMinimumWidth(1, 0 if stacked else 330)
