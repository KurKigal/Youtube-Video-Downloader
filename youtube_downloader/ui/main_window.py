from __future__ import annotations

import os
from dataclasses import dataclass, replace
from math import isfinite
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QEvent, Qt, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QFont, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from youtube_downloader.core.batch import AttemptKind, DownloadAttempt, DownloadAttemptResult, DownloadBatch
from youtube_downloader.core.download_queue import QueueAddition, QueueEntry
from youtube_downloader.core.errors import ErrorCode, classify_error, redact_technical_detail
from youtube_downloader.core.operation import CancellationToken
from youtube_downloader.core.results import BatchState, summarize_results
from youtube_downloader.core.models import (
    AudioFormat, CapabilityEvidence, DownloadRequest, EntryAvailability, MediaType, ProgressStage,
    QualityIntent, QualityOption, VideoProfile,
)
from youtube_downloader.core.urls import normalize_youtube_url
from youtube_downloader.core.progress import byte_label
from youtube_downloader.services.analyzer import MediaAnalyzer
from youtube_downloader.services.capacity import estimate_transfer
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.services.component_manager import ManagedComponentService
from youtube_downloader.services.downloader import YtDlpBackend
from youtube_downloader.services.engine_config import EngineConfig
from youtube_downloader.services.history import HistoryService
from youtube_downloader.services.queue_manager import QueueManager, QueueProgress
from youtube_downloader.services.queue_store import QueueStore
from youtube_downloader.ui.queue_panel import QueuePanel
from youtube_downloader.ui.history_panel import HistoryPanel
from youtube_downloader.ui.advanced_options import AdvancedOptionsPanel
from youtube_downloader.ui.workers import (
    AnalysisWorker, DependencyRepairWorker, DownloadWorker,
    HistoryOutcome, HistoryWorker, OperationKind, OperationOutcome, OperationState, QueueOutcome, QueueWorker,
)


APP_STYLE = """
QMainWindow, QWidget#Root, QScrollArea, QScrollArea > QWidget > QWidget {
    background: #080d14;
}
QWidget {
    color: #edf2f8;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}
QLabel { background: transparent; }
QFrame#Card {
    background: #101722;
    border: 1px solid #202b3a;
    border-radius: 16px;
}
QLabel#Title {
    color: #f8fafc;
    font-size: 26px;
    font-weight: 700;
}
QLabel#Subtitle, QLabel#Muted {
    color: #8f9caf;
}
QLabel#Section {
    color: #f5f8fc;
    font-size: 15px;
    font-weight: 700;
}
QLabel#FieldLabel {
    color: #aab5c5;
    font-size: 12px;
    font-weight: 600;
}
QLabel#MediaTitle {
    color: #f5f8fc;
    font-size: 16px;
    font-weight: 650;
}
QLabel#EngineStatus {
    background: #0c1917;
    border: 1px solid #1e4b3e;
    border-radius: 12px;
    color: #76e4b4;
    padding: 7px 11px;
    font-size: 12px;
    font-weight: 600;
}
QLabel#EngineStatus[state="warning"] {
    background: #201710;
    border-color: #67411d;
    color: #ffb66e;
}
QLabel#Thumbnail {
    background: #0a1018;
    border: 1px solid #1a2533;
    border-radius: 13px;
    color: #5f6c7d;
}
QLineEdit, QComboBox {
    background: #0b121c;
    border: 1px solid #29384b;
    border-radius: 10px;
    padding: 9px 12px;
    min-height: 24px;
    selection-background-color: #2f75e8;
}
QLineEdit:hover, QComboBox:hover {
    border-color: #3b4d65;
}
QLineEdit:focus, QComboBox:focus {
    border-color: #4b8cff;
}
QLineEdit:read-only {
    color: #a8b4c5;
    background: #0a1018;
}
QComboBox::drop-down {
    border: 0;
    width: 30px;
}
QComboBox QAbstractItemView {
    background: #111927;
    color: #edf2f8;
    border: 1px solid #2b394d;
    selection-background-color: #244f8f;
    outline: 0;
    padding: 4px;
}
QPushButton {
    background: #172231;
    border: 1px solid #2b3a4f;
    border-radius: 10px;
    color: #e7edf5;
    padding: 9px 15px;
    min-height: 24px;
    font-weight: 600;
}
QPushButton:hover {
    background: #1d2b3e;
    border-color: #3c506b;
}
QPushButton:pressed {
    background: #121d2b;
}
QPushButton#Primary {
    background: #3d7eff;
    border-color: #4c8cff;
    color: white;
    font-weight: 700;
}
QPushButton#Primary:hover {
    background: #4b89ff;
}
QPushButton#Danger {
    background: #24161a;
    border-color: #63313a;
    color: #ff8d9b;
}
QPushButton#Ghost {
    background: transparent;
    border-color: #29384b;
    color: #aeb9c9;
    padding: 6px 10px;
    min-height: 20px;
    font-size: 12px;
}
QPushButton:disabled {
    background: #101722;
    border-color: #1c2634;
    color: #566274;
}
QProgressBar {
    background: #0a1018;
    border: 1px solid #263447;
    border-radius: 6px;
    min-height: 10px;
    max-height: 10px;
    text-align: center;
}
QProgressBar::chunk {
    background: #3d7eff;
    border-radius: 5px;
}
QTableWidget {
    background: #0b121c;
    alternate-background-color: #0d1520;
    border: 1px solid #29384b;
    border-radius: 10px;
    gridline-color: #1c2735;
    selection-background-color: #1d447a;
    selection-color: #ffffff;
}
QHeaderView::section {
    background: #121b28;
    color: #9eabbd;
    border: 0;
    border-bottom: 1px solid #29384b;
    padding: 8px;
    font-weight: 600;
}
QScrollBar:vertical {
    background: #080d14;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #263447;
    min-height: 30px;
    border-radius: 5px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""


class ThumbnailLabel(QLabel):
    def __init__(self, text: str = "Önizleme"):
        super().__init__(text)
        self._source_pixmap: QPixmap | None = None
        self.setObjectName("Thumbnail")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(360, 203)
        self.setMaximumHeight(320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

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


@dataclass(slots=True)
class ActiveOperation:
    operation_id: str
    kind: OperationKind
    token: CancellationToken
    thread: QThread | None = None
    worker: object = None
    terminal: OperationOutcome | None = None


class MainWindow(QMainWindow):
    operation_settled = Signal(object)

    def __init__(self, queue_store: QueueStore | None = None):
        super().__init__()
        self.setWindowTitle("YouTube Downloader V2")
        self.setMinimumSize(720, 560)
        self._body_is_stacked = False

        self.dependencies = DependencyService()
        self.analyzer = MediaAnalyzer(self.dependencies)
        self.backend = YtDlpBackend(self.dependencies)
        self.repair_service = ManagedComponentService(self.dependencies)
        self.queue_store = queue_store
        self.queue_panel: QueuePanel | None = None
        self.history = HistoryService(queue_store) if queue_store is not None else None
        self.history_panel: HistoryPanel | None = None
        self.analysis = None
        self._analysis_config = EngineConfig()
        self._download_batch: DownloadBatch | None = None
        self._active_operation: ActiveOperation | None = None
        self._last_operation_outcome: OperationOutcome | None = None
        self._closing = False
        self._close_prompt_open = False
        self._pending_presentation: OperationOutcome | None = None
        self._startup_repair_prompt_shown = False
        self._retry_action_after_repair: str | DownloadAttempt | None = None
        self._dependency_statuses = {}
        self.save_path = Path.home() / "Downloads"
        if not self.save_path.exists():
            self.save_path = Path.home()

        self._build_ui()
        self._refresh_dependencies()
        self._sync_operation_controls()
        QApplication.instance().installEventFilter(self)

    def _build_ui(self) -> None:
        scroll = QScrollArea()
        self.main_scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setCentralWidget(scroll)

        root = QWidget()
        root.setObjectName("Root")
        scroll.setWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(30, 24, 30, 26)
        outer.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(16)
        title_box = QVBoxLayout()
        title_box.setSpacing(4)
        title = QLabel("YouTube Downloader")
        title.setObjectName("Title")
        subtitle = QLabel("Video ve sesi doğru kaliteyle indir. Format seçimini ve dönüştürmeyi uygulama yönetsin.")
        subtitle.setObjectName("Subtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch(1)
        self.engine_label = QLabel("Motor kontrol ediliyor…")
        self.engine_label.setObjectName("EngineStatus")
        self.engine_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.engine_label, 0, Qt.AlignmentFlag.AlignTop)
        self.components_button = QPushButton("Bileşenler")
        self.components_button.setObjectName("Ghost")
        self.components_button.clicked.connect(self._manage_components)
        header.addWidget(self.components_button, 0, Qt.AlignmentFlag.AlignTop)
        if self.history is not None:
            self.history_button = QPushButton("Geçmiş")
            self.history_button.setObjectName("Ghost")
            self.history_button.clicked.connect(self._toggle_history)
            header.addWidget(self.history_button, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(header)

        url_card = self._card()
        url_layout = QHBoxLayout(url_card)
        url_layout.setContentsMargins(16, 14, 16, 14)
        url_layout.setSpacing(10)
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("YouTube video, Shorts veya playlist bağlantısını yapıştır…")
        self.url_input.setClearButtonEnabled(True)
        self.url_input.returnPressed.connect(self.analyze_url)
        self.analyze_button = QPushButton("Analiz Et")
        self.analyze_button.setObjectName("Primary")
        self.analyze_button.setMinimumWidth(112)
        self.analyze_button.clicked.connect(self.analyze_url)
        url_layout.addWidget(self.url_input, 1)
        url_layout.addWidget(self.analyze_button)
        outer.addWidget(url_card)

        self.body_layout = QGridLayout()
        self.body_layout.setHorizontalSpacing(16)
        self.body_layout.setVerticalSpacing(16)
        outer.addLayout(self.body_layout)

        self.preview_card = self._card()
        preview_layout = QVBoxLayout(self.preview_card)
        preview_layout.setContentsMargins(18, 18, 18, 18)
        preview_layout.setSpacing(12)
        self.thumbnail = ThumbnailLabel()
        preview_layout.addWidget(self.thumbnail, 1)

        self.media_title = QLabel("Henüz bağlantı analiz edilmedi")
        self.media_title.setObjectName("MediaTitle")
        self.media_title.setWordWrap(True)
        self.media_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.media_meta = QLabel("Bağlantıyı yapıştırıp Analiz Et'e bas.")
        self.media_meta.setObjectName("Muted")
        self.media_meta.setWordWrap(True)
        preview_layout.addWidget(self.media_title)
        preview_layout.addWidget(self.media_meta)
        self.body_layout.addWidget(self.preview_card, 0, 0)

        self.options_card = self._card()
        self.options_card.setMinimumWidth(0)
        options = QVBoxLayout(self.options_card)
        options.setContentsMargins(18, 18, 18, 18)
        options.setSpacing(0)
        options.addWidget(self._section_label("İndirme ayarları"))
        options.addSpacing(14)

        self.media_type = QComboBox()
        self.media_type.addItem("Video", MediaType.VIDEO)
        self.media_type.addItem("Sadece ses", MediaType.AUDIO)
        self.media_type.currentIndexChanged.connect(self._sync_option_visibility)
        self._add_field(options, "Tür", self.media_type)

        self.quality_combo = QComboBox()
        self.quality_combo.setEnabled(False)
        self.quality_label = self._add_field(options, "Kalite", self.quality_combo)
        self.quality_fallback = QCheckBox("Tam seçim yoksa aynı çözünürlükte veya daha düşük kaliteye izin ver")
        self.quality_fallback.setToolTip("Alternatif kullanılırsa seçilen kaynak ve çıktı kalitesi sonuçta gösterilir.")
        self.quality_fallback.hide()
        options.addWidget(self.quality_fallback)
        self.quality_combo.currentIndexChanged.connect(self._quality_changed)

        self.profile_combo = QComboBox()
        self.profile_combo.addItem("Uyumlu MP4 · H.264/AAC çıktı", VideoProfile.COMPATIBLE_MP4)
        self.profile_combo.addItem("En iyi kalite · kaynak codec'leri", VideoProfile.BEST_QUALITY)
        self.profile_combo.addItem("Orijinale yakın · minimum müdahale", VideoProfile.ORIGINAL)
        self.profile_label = self._add_field(options, "Video profili", self.profile_combo)

        self.audio_combo = QComboBox()
        self.audio_combo.addItem("MP3", AudioFormat.MP3)
        self.audio_combo.addItem("M4A", AudioFormat.M4A)
        self.audio_combo.addItem("Opus", AudioFormat.OPUS)
        self.audio_combo.addItem("FLAC", AudioFormat.FLAC)
        self.audio_combo.addItem("WAV", AudioFormat.WAV)
        self.audio_combo.addItem("En iyi ses · dönüştürme yok", AudioFormat.BEST)
        self.audio_label = self._add_field(options, "Ses formatı", self.audio_combo)
        self.audio_combo.currentIndexChanged.connect(self._sync_option_visibility)

        self.cookies_combo = QComboBox()
        self.cookies_combo.addItem("Oturum kullanma", None)
        self.cookies_combo.addItem("Chrome çerezleri", "chrome")
        self.cookies_combo.addItem("Edge çerezleri", "edge")
        self.cookies_combo.addItem("Firefox çerezleri", "firefox")
        self.cookies_combo.addItem("Brave çerezleri", "brave")
        self.cookies_combo.currentIndexChanged.connect(self._authentication_changed)
        self._add_field(options, "Oturum / kısıtlı videolar", self.cookies_combo)
        self.standalone_option = QCheckBox("Bağımsız yt-dlp motorunu kullan")
        self.standalone_option.setToolTip("Uygun doğrudan aktarımlar baştan başlar. Diğer formatlarda gömülü motor kullanılır.")
        self.standalone_option.toggled.connect(self._authentication_changed)
        options.addWidget(self.standalone_option)
        self.advanced_options = AdvancedOptionsPanel()
        self.advanced_options.changed.connect(self._update_size_estimate)
        self.profile_combo.currentIndexChanged.connect(self._update_size_estimate)
        self.quality_fallback.toggled.connect(self._update_size_estimate)
        options.addWidget(self.advanced_options)

        path_label = self._field_label("Kayıt konumu")
        options.addWidget(path_label)
        options.addSpacing(6)
        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        self.path_display = QLineEdit(str(self.save_path))
        self.path_display.setReadOnly(True)
        self.path_display.setToolTip(str(self.save_path))
        browse = QPushButton("Klasör seç")
        browse.setMinimumWidth(96)
        browse.clicked.connect(self.choose_folder)
        path_row.addWidget(self.path_display, 1)
        path_row.addWidget(browse)
        options.addLayout(path_row)
        options.addSpacing(16)

        self.download_button = QPushButton("İndir")
        self.download_button.setObjectName("Primary")
        self.download_button.setMinimumHeight(42)
        self.download_button.setEnabled(False)
        self.download_button.clicked.connect(self.start_download)
        options.addWidget(self.download_button)
        options.addStretch(1)

        self.body_layout.addWidget(self.options_card, 0, 1)
        self.body_layout.setColumnStretch(0, 3)
        self.body_layout.setColumnStretch(1, 2)
        self.body_layout.setColumnMinimumWidth(1, 330)

        self.playlist_card = self._card()
        playlist_layout = QVBoxLayout(self.playlist_card)
        playlist_layout.setContentsMargins(16, 16, 16, 16)
        playlist_layout.setSpacing(10)

        playlist_header = QHBoxLayout()
        self.playlist_title = self._section_label("Playlist")
        playlist_header.addWidget(self.playlist_title)
        playlist_header.addStretch(1)
        select_all = QPushButton("Tümünü seç")
        select_all.setObjectName("Ghost")
        select_all.clicked.connect(lambda: self._set_playlist_checks(True))
        clear_all = QPushButton("Seçimi temizle")
        clear_all.setObjectName("Ghost")
        clear_all.clicked.connect(lambda: self._set_playlist_checks(False))
        playlist_header.addWidget(select_all)
        playlist_header.addWidget(clear_all)
        playlist_layout.addLayout(playlist_header)

        filters = QHBoxLayout()
        self.playlist_search = QLineEdit()
        self.playlist_search.setPlaceholderText("Başlık veya kanal ara")
        filters.addWidget(self.playlist_search, 1)
        self.playlist_availability = QComboBox()
        for label, state in (("Tüm öğeler", ""), ("Erişilebilir", "available"), ("Erişim bilinmiyor", "unknown"),
                             ("İndirilemez", "blocked")):
            self.playlist_availability.addItem(label, state)
        filters.addWidget(self.playlist_availability)
        self.playlist_range = QLineEdit()
        self.playlist_range.setPlaceholderText("Sıra 2-8")
        self.playlist_range.setMaximumWidth(105)
        filters.addWidget(self.playlist_range)
        playlist_layout.addLayout(filters)
        selection = QHBoxLayout()
        for label, mode in (("Yalnız görünenleri seç", "visible"), ("Erişilebilirleri seç", "available")):
            button = QPushButton(label)
            button.setObjectName("Ghost")
            button.clicked.connect(lambda _checked=False, scope=mode: self._set_playlist_checks(True, scope))
            selection.addWidget(button)
        selection.addStretch(1)
        playlist_layout.addLayout(selection)

        self.playlist_table = QTableWidget(0, 3)
        self.playlist_table.setHorizontalHeaderLabels(["Seç", "Başlık", "Kanal"])
        self.playlist_table.horizontalHeader().setStretchLastSection(False)
        self.playlist_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.playlist_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.playlist_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.playlist_table.verticalHeader().setVisible(False)
        self.playlist_table.setAlternatingRowColors(True)
        self.playlist_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.playlist_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.playlist_table.setMaximumHeight(220)
        self.playlist_search.textChanged.connect(self._filter_playlist)
        self.playlist_range.textChanged.connect(self._filter_playlist)
        self.playlist_availability.currentIndexChanged.connect(self._filter_playlist)
        self.playlist_table.itemChanged.connect(self._update_size_estimate)
        playlist_layout.addWidget(self.playlist_table)
        self.playlist_card.hide()
        outer.addWidget(self.playlist_card)

        progress_card = self._card()
        progress_layout = QVBoxLayout(progress_card)
        progress_layout.setContentsMargins(16, 14, 16, 14)
        progress_layout.setSpacing(8)

        progress_header = QHBoxLayout()
        progress_header.setSpacing(10)
        self.status_label = QLabel("Hazır")
        self.status_label.setObjectName("Section")
        self.progress_percent = QLabel("0%")
        self.progress_percent.setObjectName("Muted")
        self.cancel_button = QPushButton("İptal")
        self.cancel_button.setObjectName("Danger")
        self.cancel_button.setEnabled(False)
        self.cancel_button.setMinimumWidth(92)
        self.cancel_button.clicked.connect(self.cancel_download)
        progress_header.addWidget(self.status_label)
        progress_header.addStretch(1)
        progress_header.addWidget(self.progress_percent)
        progress_header.addWidget(self.cancel_button)
        progress_layout.addLayout(progress_header)

        self.progress_item = QLabel("Henüz aktif indirme yok")
        self.progress_item.setObjectName("Muted")
        self.progress_item.setWordWrap(True)
        progress_layout.addWidget(self.progress_item)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        progress_layout.addWidget(self.progress)

        self.progress_detail = QLabel("")
        self.progress_detail.setObjectName("Muted")
        self.progress_detail.setTextFormat(Qt.TextFormat.PlainText)
        self.progress_detail.setWordWrap(True)
        progress_layout.addWidget(self.progress_detail)
        retry_layout = QHBoxLayout()
        self.retry_failed_button = QPushButton("Başarısız öğeleri yeniden dene")
        self.retry_failed_button.clicked.connect(lambda: self._retry_download(AttemptKind.FAILED))
        self.retry_cancelled_button = QPushButton("İptal edilen öğeleri yeniden dene")
        self.retry_cancelled_button.clicked.connect(lambda: self._retry_download(AttemptKind.CANCELLED))
        for button in (self.retry_failed_button, self.retry_cancelled_button):
            button.setObjectName("Ghost")
            button.hide()
            retry_layout.addWidget(button)
        retry_layout.addStretch(1)
        progress_layout.addLayout(retry_layout)
        outer.addWidget(progress_card)
        if self.queue_store is not None:
            self.queue_panel = QueuePanel(self._queue_action)
            outer.addWidget(self.queue_panel)
            self.history_panel = HistoryPanel(self._history_action)
            self.history_panel.hide()
            outer.addWidget(self.history_panel)
        outer.addStretch(1)

        self._sync_option_visibility()
        self._apply_responsive_layout(self.width())

    def _apply_initial_window_size(self) -> None:
        screen = QApplication.primaryScreen()
        if not screen:
            self.resize(1180, 790)
            return
        available = screen.availableGeometry()
        width = min(1180, max(720, int(available.width() * 0.90)))
        height = min(790, max(560, int(available.height() * 0.88)))
        self.resize(width, height)
        self.move(
            available.x() + max(0, (available.width() - width) // 2),
            available.y() + max(0, (available.height() - height) // 2),
        )

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_responsive_layout(event.size().width())

    def _apply_responsive_layout(self, width: int) -> None:
        should_stack = width < 980
        if should_stack == self._body_is_stacked:
            return
        self._body_is_stacked = should_stack
        if should_stack:
            self.body_layout.addWidget(self.preview_card, 0, 0, 1, 2)
            self.body_layout.addWidget(self.options_card, 1, 0, 1, 2)
            self.body_layout.setColumnStretch(0, 1)
            self.body_layout.setColumnStretch(1, 0)
            self.body_layout.setColumnMinimumWidth(1, 0)
            self.thumbnail.setMinimumSize(300, 169)
        else:
            self.body_layout.addWidget(self.preview_card, 0, 0)
            self.body_layout.addWidget(self.options_card, 0, 1)
            self.body_layout.setColumnStretch(0, 3)
            self.body_layout.setColumnStretch(1, 2)
            self.body_layout.setColumnMinimumWidth(1, 330)
            self.thumbnail.setMinimumSize(360, 203)

    @staticmethod
    def _card() -> QFrame:
        frame = QFrame()
        frame.setObjectName("Card")
        return frame

    @staticmethod
    def _section_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("Section")
        return label

    @staticmethod
    def _field_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("FieldLabel")
        return label

    def _add_field(self, layout: QVBoxLayout, label_text: str, widget: QWidget) -> QLabel:
        label = self._field_label(label_text)
        layout.addWidget(label)
        layout.addSpacing(6)
        layout.addWidget(widget)
        layout.addSpacing(12)
        return label

    def _refresh_dependencies(self) -> list[str]:
        statuses = self.dependencies.check_all()
        self._dependency_statuses = {item.name: item for item in statuses}
        standalone = self._dependency_statuses.get("Bağımsız yt-dlp")
        self.standalone_option.setEnabled(bool(standalone and standalone.available))
        if not self.standalone_option.isEnabled():
            self.standalone_option.setChecked(False)
        missing = [item.name for item in statuses if item.required and not item.available]
        if missing:
            self.engine_label.setProperty("state", "warning")
            self.engine_label.setText("● Eksik: " + ", ".join(missing))
        else:
            self.engine_label.setProperty("state", "ready")
            self.engine_label.setText("● Motor hazır")
        self.engine_label.style().unpolish(self.engine_label)
        self.engine_label.style().polish(self.engine_label)
        return missing

    def _can_start_operation(self) -> bool:
        return self._active_operation is None and not self._closing and not self._close_prompt_open

    def _sync_operation_controls(self) -> None:
        idle = self._can_start_operation()
        self.url_input.setEnabled(idle)
        self.analyze_button.setEnabled(idle)
        self.components_button.setEnabled(idle)
        self.options_card.setEnabled(idle)
        self.playlist_card.setEnabled(idle)
        self.download_button.setEnabled(idle and self._analysis_auth_matches())
        active = self._active_operation
        self.cancel_button.setEnabled(bool(active and active.terminal is None
                                           and not active.token.cancelled and not self._closing))
        if self.queue_panel is not None:
            self.queue_panel.set_admission(idle, cancel=bool(
                active and isinstance(active.worker, QueueWorker) and active.worker.run_tasks
                and active.terminal is None and not active.token.cancelled and not self._closing
            ), selection=self._analysis_auth_matches())
        if self.history_panel is not None:
            self.history_button.setEnabled(idle)
            self.history_panel.set_admission(idle)
        for kind, button in ((AttemptKind.FAILED, self.retry_failed_button),
                             (AttemptKind.CANCELLED, self.retry_cancelled_button)):
            attempt = self._download_batch.plan(kind) if self._download_batch else None
            allowed = attempt is not None and self._retry_auth_matches(attempt)
            button.setVisible(attempt is not None)
            button.setEnabled(idle and allowed)
            button.setToolTip("" if allowed or attempt is None else "Özgün oturum seçimini geri yükleyin.")

    def _start_operation(self, kind: OperationKind, factory) -> bool:
        if not self._can_start_operation():
            return False
        active = ActiveOperation(uuid4().hex, kind, CancellationToken())
        self._active_operation = active
        self._sync_operation_controls()
        try:
            thread = QThread(self)
            active.thread = thread
            worker = factory(active.operation_id, active.token)
            active.worker = worker
            if self.queue_store is not None and not isinstance(worker, (QueueWorker, HistoryWorker)):
                worker.runner = self.queue_store.runner
            self._sync_operation_controls()
            worker.moveToThread(thread)
            # started is emitted by the new native thread. Explicit delivery also
            # preserves affinity for Python subclasses overriding a Qt slot.
            thread.started.connect(worker.execute, Qt.ConnectionType.DirectConnection)
            worker.progress.connect(self._operation_progress, Qt.ConnectionType.QueuedConnection)
            worker.terminal.connect(self._operation_terminal, Qt.ConnectionType.QueuedConnection)
            # quit() is thread-safe; no GUI event is required to let the worker exit.
            worker.terminal.connect(thread.quit, Qt.ConnectionType.DirectConnection)
            thread.finished.connect(worker.deleteLater)
            thread.finished.connect(self._operation_thread_finished, Qt.ConnectionType.QueuedConnection)
            thread.start()
            return True
        except Exception as exc:
            active.terminal = OperationOutcome(active.operation_id, kind, OperationState.FAILED, error=exc)
            if active.thread is not None and active.thread.isRunning():
                active.token.cancel()
                active.thread.quit()
                return False  # retain ownership until native completion
            self._finish_stopped_operation(active.operation_id)
            return False

    @Slot(str, object)
    def _operation_progress(self, operation_id: str, progress) -> None:
        active = self._active_operation
        if (active is None or operation_id != active.operation_id or active.terminal is not None
                or active.token.cancelled or self._closing):
            return
        if isinstance(progress, QueueProgress) and self.queue_panel is not None:
            self.queue_panel.update_progress(progress)
            if progress.progress is not None:
                self._download_progress(progress.progress)
        elif active.kind is OperationKind.REPAIR:
            self._repair_progress(progress)
        elif active.kind is OperationKind.DOWNLOAD:
            self._download_progress(progress)

    @Slot(object)
    def _operation_terminal(self, outcome: OperationOutcome) -> None:
        active = self._active_operation
        if active is None or outcome.operation_id != active.operation_id or active.terminal is not None:
            return
        active.terminal = outcome
        self._sync_operation_controls()

    @Slot()
    def _operation_thread_finished(self) -> None:
        active = self._active_operation
        if active is None or self.sender() is not active.thread:
            return
        self._finish_stopped_operation(active.operation_id)

    def _finish_stopped_operation(self, operation_id: str) -> None:
        active = self._active_operation
        if active is None or active.operation_id != operation_id:
            return
        if active.thread is not None and not active.thread.wait(0):
            # finished may precede native thread-local cleanup. Poll without blocking Qt.
            QTimer.singleShot(10, lambda: self._finish_stopped_operation(operation_id))
            return
        outcome = active.terminal or getattr(active.worker, "outcome", None)
        if outcome is None:
            outcome = OperationOutcome(operation_id, active.kind, OperationState.FAILED,
                                       error=RuntimeError("Worker exited without a terminal outcome"))
        if isinstance(outcome.payload, DownloadAttemptResult) and self._download_batch is not None:
            recorded = self._download_batch.apply(outcome.payload)
            if recorded is not None:
                self._download_batch = recorded
        self._active_operation = None
        if active.thread is not None:
            active.thread.deleteLater()
        self._last_operation_outcome = outcome
        self._sync_operation_controls()
        self.operation_settled.emit(outcome)
        if self._active_operation is not None or self._last_operation_outcome is not outcome:
            return  # a synchronous subscriber accepted newer work
        if self._closing:
            self._retry_action_after_repair = None
            QTimer.singleShot(0, self.close)
        elif self._close_prompt_open:
            self._pending_presentation = outcome
        else:
            self._present_operation_outcome(outcome)

    def _present_operation_outcome(self, outcome: OperationOutcome) -> None:
        try:
            if isinstance(outcome.payload, HistoryOutcome) and self.history_panel is not None:
                payload = outcome.payload
                if payload.page is not None:
                    self.history_panel.update_page(payload.page)
                if payload.message:
                    self.history_panel.message.setText(payload.message)
                elif payload.target and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(payload.target))):
                    self.history_panel.message.setText("Dosya veya klasör açılamadı.")
            elif isinstance(outcome.payload, QueueOutcome) and self.queue_panel is not None:
                payload = outcome.payload
                if payload.tasks is not None:
                    self.queue_panel.update_tasks(payload.tasks)
                if payload.clear_input:
                    self.queue_panel.input.clear()
                self.queue_panel.message.setText(payload.message)
                if payload.ran_tasks:
                    self.status_label.setText("Kuyruk çalışması sona erdi")
                    self.progress.setRange(0, 100)
                    self.progress.setValue(0)
                    self.progress_percent.clear()
                    self.progress_item.setText("Öğe sonuçları indirme kuyruğunda gösteriliyor")
                    self.progress_detail.setText(payload.message)
                    self._refresh_visible_history()
            elif outcome.kind is OperationKind.DOWNLOAD:
                if isinstance(outcome.payload, DownloadAttemptResult):
                    completed = outcome.payload
                    batch = self._download_batch
                    if (batch is not None and batch.batch_id == completed.attempt.batch_id
                            and batch.revision == completed.attempt.revision + 1):
                        self._download_finished(list(batch.results), missing_committed=completed.missing_committed)
                        if completed.history_warning:
                            detail = self.progress_detail.text()
                            self.progress_detail.setText("\n".join(filter(None, (detail, completed.history_warning))))
                        self._refresh_visible_history()
                elif outcome.error is not None:
                    error = classify_error(outcome.error)
                    self.status_label.setText("İndirme başarısız")
                    self.progress.setRange(0, 100)
                    self.progress.setValue(0)
                    self.progress_percent.setText("0%")
                    self.progress_item.setText(error.user_message)
                    self.progress_detail.setText(error.technical_message)
                else:
                    self._download_finished(list(outcome.payload or ()))
            elif outcome.state is OperationState.CANCELLED:
                self._retry_action_after_repair = None
                self.progress.setRange(0, 100)
                self.progress_percent.setText("İptal")
                self.status_label.setText("İşlem iptal edildi")
                self.progress_item.setText("İşlem durduruldu; kullanıcı dosyaları korundu")
                self.progress_detail.clear()
            elif outcome.kind is OperationKind.ANALYSIS and outcome.state is OperationState.COMPLETED:
                self._analysis_finished(*outcome.payload)
            elif outcome.kind is OperationKind.REPAIR and outcome.payload is not None:
                self._repair_finished(outcome.payload)
            elif outcome.kind is OperationKind.ANALYSIS:
                self._analysis_failed(outcome.error or RuntimeError("Analysis failed"))
            else:
                self._repair_failed(outcome.error or RuntimeError("Operation failed"))
        except Exception as exc:
            # Presentation failure cannot retain a finished thread or change committed files.
            error = classify_error(exc)
            self.status_label.setText("Sonuç gösterilemedi")
            self.progress_item.setText(error.user_message)
            self.progress_detail.setText(error.technical_message)
        finally:
            self._sync_operation_controls()

    def _missing_runtime_components(self) -> set[str]:
        self._refresh_dependencies()
        return {
            name for name in ("FFmpeg", "FFprobe", "Deno")
            if name in self._dependency_statuses and not self._dependency_statuses[name].available
        }

    def _manage_components(self) -> None:
        if not self._can_start_operation():
            return
        menu = QMenu(self)
        status = menu.addAction("Sürüm ve bileşen durumu")
        menu.addSeparator()
        actions = {
            menu.addAction("yt-dlp güncellemesini denetle"): {"check-engine"},
            menu.addAction("yt-dlp kur / güncelle"): {"yt-dlp"},
            menu.addAction("FFmpeg / FFprobe kur / onar"): {"FFmpeg"},
            menu.addAction("Deno kur / onar"): {"Deno"},
            menu.addAction("Önceki nesle dön"): {"rollback"},
        }
        choice = menu.exec(self.components_button.mapToGlobal(self.components_button.rect().bottomLeft()))
        if choice in actions:
            self._start_dependency_repair(actions[choice])
        elif choice is status:
            self._show_component_status()

    def _show_component_status(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Motor bileşenleri")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText("\n".join(
            f"{item.name} · {item.version or 'sürüm bilinmiyor'} · {item.source or 'kaynak yok'} · "
            f"{'hazır' if item.available else 'hazır değil'}" + (f" · {item.hint}" if item.hint else "")
            for item in self._dependency_statuses.values()
        ))
        paths = [f"{item.name} · {item.path}" for item in self._dependency_statuses.values() if item.path]
        if paths:
            box.setDetailedText("\n".join(paths))
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()

    def maybe_offer_dependency_repair(self) -> None:
        if not self._can_start_operation() or self._startup_repair_prompt_shown or os.name != "nt":
            return
        self._startup_repair_prompt_shown = True
        missing = self._missing_runtime_components()
        if not missing:
            return
        self._ask_dependency_repair(
            missing,
            title="Gerekli bileşenler eksik",
            message=(
                "Uygulamanın tüm video ve ses özelliklerini kullanabilmesi için "
                f"{', '.join(sorted(missing))} gerekiyor.\n\n"
                "Bileşenler kullanıcı hesabınıza otomatik kurulabilir; yönetici izni gerekmez."
            ),
        )

    def _ask_dependency_repair(
        self,
        components: set[str],
        *,
        title: str,
        message: str,
        retry_action: str | DownloadAttempt | None = None,
        technical_detail: str = "",
    ) -> bool:
        if not self._can_start_operation():
            return False
        if os.name != "nt":
            QMessageBox.warning(self, title, message)
            return False

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(message)
        box.setInformativeText(
            "Otomatik kurulum dosyaları doğrulandıktan sonra "
            "%LOCALAPPDATA%\\YouTube-Downloader-V2\\components klasörüne yerleştirir."
        )
        if technical_detail:
            box.setDetailedText(redact_technical_detail(technical_detail))
        install_button = box.addButton("Otomatik Kur / Onar", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Şimdi Değil", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() == install_button:
            self._start_dependency_repair(components, retry_action=retry_action)
            return True
        return False

    def _start_dependency_repair(self, components: set[str], retry_action: str | DownloadAttempt | None = None) -> None:
        if not self._can_start_operation():
            return

        self._retry_action_after_repair = retry_action
        self.analyze_button.setEnabled(False)
        self.download_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.engine_label.setProperty("state", "warning")
        self.engine_label.setText("● Bileşenler kuruluyor…")
        self.engine_label.style().unpolish(self.engine_label)
        self.engine_label.style().polish(self.engine_label)
        self.status_label.setText("Sistem bileşenleri hazırlanıyor")
        self.progress_item.setText("Güvenli indirme ve doğrulama başlatılıyor…")
        self.progress_detail.setText("Bu işlem internet hızına göre birkaç dakika sürebilir.")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress_percent.setText("0%")

        self._start_operation(
            OperationKind.REPAIR,
            lambda operation_id, token: DependencyRepairWorker(
                self.repair_service, set(components), operation_id, token),
        )

    def _repair_progress(self, progress) -> None:
        self.status_label.setText(f"{progress.component} hazırlanıyor")
        self.progress_item.setText(progress.message)
        self.progress.setValue(int(progress.percent))
        self.progress_percent.setText(f"{int(progress.percent)}%")

    def _repair_finished(self, result) -> None:
        self.backend.refresh_runtime_dependencies()
        missing = self._refresh_dependencies()
        self.analyze_button.setEnabled(True)
        self.download_button.setEnabled(bool(self.analysis))
        self.cancel_button.setEnabled(False)

        if result.success:
            if not result.installed and result.details:
                self.status_label.setText("Bileşen işlemi tamamlandı")
                self.progress_item.setText(redact_technical_detail(result.details))
                self.progress_detail.clear()
                self.progress.setValue(100)
                self.progress_percent.setText("100%")
                return
            self.status_label.setText("Sistem bileşenleri hazır")
            self.progress_item.setText("Kurulum ve doğrulama tamamlandı")
            self.progress.setValue(100)
            self.progress_percent.setText("100%")
            installed = ", ".join(result.installed) or "Bileşenler"
            detail = redact_technical_detail(result.details) if result.details else ""
            self.progress_detail.setText(f"Hazır: {installed}" + (f" · {detail[:240]}" if detail else ""))
            retry = self._retry_action_after_repair
            self._retry_action_after_repair = None
            if retry is not None:
                self._schedule_retry(retry, 150)
            elif not missing:
                QMessageBox.information(self, "Bileşenler hazır", "Gerekli sistem bileşenleri başarıyla kuruldu ve doğrulandı.")
            return

        self._retry_action_after_repair = None
        self.status_label.setText("Bileşen kurulumu tamamlanamadı")
        self.progress_item.setText("Bazı bileşenler kurulamadı")
        self.progress_detail.setText(", ".join(result.failed))
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Kurulum tamamlanamadı")
        box.setText("Gerekli bileşenlerden bazıları otomatik olarak kurulamadı.")
        if result.details:
            box.setInformativeText(redact_technical_detail(result.details)[:800])
            box.setDetailedText(redact_technical_detail(result.details))
        box.exec()

    def _repair_failed(self, exc) -> None:
        self._retry_action_after_repair = None
        self.analyze_button.setEnabled(True)
        self.download_button.setEnabled(bool(self.analysis))
        self.cancel_button.setEnabled(False)
        self._refresh_dependencies()
        self.status_label.setText("Bileşen kurulumu başarısız")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("Kurulum hatası")
        box.setText("Sistem bileşenleri kurulurken beklenmeyen bir hata oluştu.")
        box.setDetailedText(redact_technical_detail(exc))
        box.exec()

    def _sync_option_visibility(self) -> None:
        is_audio = self.media_type.currentData() == MediaType.AUDIO
        self.quality_combo.setEnabled(bool(self.analysis) and not is_audio)
        self.quality_label.setVisible(not is_audio)
        self.quality_combo.setVisible(not is_audio)
        self.profile_label.setVisible(not is_audio)
        self.profile_combo.setVisible(not is_audio)
        self.audio_label.setVisible(is_audio)
        self.audio_combo.setVisible(is_audio)
        quality = self.quality_combo.currentData()
        self.quality_fallback.setVisible(
            not is_audio and isinstance(quality, QualityOption) and quality.intent is QualityIntent.EXACT
        )
        if hasattr(self, "advanced_options"):
            self.advanced_options.set_context(MediaType(self.media_type.currentData()), AudioFormat(self.audio_combo.currentData()))
            self._update_size_estimate()

    def _update_size_estimate(self) -> None:
        panel = self.advanced_options
        unknown = "Seçilen akış boyutu bilinmiyor."
        if not self.analysis:
            panel.estimate.setText(unknown)
            return
        request = self._request_for_url(self.analysis.source_url, self._analysis_config)
        entries = self.analysis.entries
        if self.analysis.is_playlist:
            entries = [entry for row, entry in enumerate(entries) if self.playlist_table.item(row, 0)
                       and self.playlist_table.item(row, 0).checkState() == Qt.CheckState.Checked]
        estimates = []
        for entry in entries:
            estimate = estimate_transfer(request, entry.format_hints, entry.duration)
            if estimate is None:
                panel.estimate.setText(unknown)
                return
            estimates.append(estimate)
        if not estimates:
            panel.estimate.setText(unknown)
            return
        amount = byte_label(sum(item.size for item in estimates))
        qualifier = "Kaynak boyutu" if all(item.exact for item in estimates) else "Tahmini kaynak boyutu"
        headroom = max(item.headroom for item in estimates)
        panel.estimate.setText(f"{qualifier} · {amount}" + (f" · Ek işlem alanı ≈ {byte_label(headroom)}" if headroom else ""))

    def _quality_changed(self) -> None:
        self.quality_fallback.setChecked(False)
        self._sync_option_visibility()

    def _filter_playlist(self) -> None:
        if not self.analysis or not self.analysis.is_playlist:
            return
        needle = self.playlist_search.text().strip().casefold()
        mode = self.playlist_availability.currentData()
        positions = self.playlist_range.text().strip()
        bounds = positions.split("-", 1)
        try:
            start, end = int(bounds[0]), int(bounds[-1])
            valid = start > 0 and end >= start
        except ValueError:
            start, end, valid = 0, 0, False
        self.playlist_range.setToolTip("Örnek: 2-8" if valid or not self.playlist_range.text().strip() else "Geçerli aralık girin, örneğin 2-8.")
        for row, entry in enumerate(self.analysis.entries):
            if row >= self.playlist_table.rowCount():
                break
            available = {"available": entry.availability is EntryAvailability.AVAILABLE,
                         "unknown": entry.availability is EntryAvailability.UNKNOWN,
                         "blocked": not entry.can_attempt}.get(mode, True)
            matches = needle in f"{entry.title} {entry.uploader}".casefold()
            in_range = not positions or (valid and start <= entry.position <= end)
            self.playlist_table.setRowHidden(row, not (available and matches and in_range))

    def _set_playlist_checks(self, checked: bool, scope: str = "all") -> None:
        blocked = self.playlist_table.blockSignals(True)
        for row in range(self.playlist_table.rowCount()):
            item = self.playlist_table.item(row, 0)
            if item:
                selected = checked and (scope == "all" or (scope == "visible" and not self.playlist_table.isRowHidden(row))
                                        or (scope == "available" and self.analysis.entries[row].availability is EntryAvailability.AVAILABLE))
                item.setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
        self.playlist_table.blockSignals(blocked)
        self._update_size_estimate()

    def choose_folder(self) -> None:
        if not self._can_start_operation():
            return
        selected = QFileDialog.getExistingDirectory(self, "Kayıt klasörü", str(self.save_path))
        if selected:
            self.save_path = Path(selected)
            self.path_display.setText(str(self.save_path))
            self.path_display.setToolTip(str(self.save_path))

    def _analysis_auth_matches(self) -> bool:
        return (self.analysis is not None and self.cookies_combo.currentData() == self._analysis_config.browser_cookies
                and self.standalone_option.isChecked() == self._analysis_config.prefer_standalone)

    def _authentication_changed(self) -> None:
        self._sync_operation_controls()
        if self.analysis is not None and self._can_start_operation():
            if not self._analysis_auth_matches():
                self.status_label.setText("Motor veya oturum seçimi değişti")
                self.progress_detail.setText("İndirmeden önce bağlantıyı yeni ayarlarla analiz edin.")
            elif self.status_label.text() == "Motor veya oturum seçimi değişti":
                self.status_label.setText("İndirmeye hazır")
                self.progress_detail.clear()

    def analyze_url(self) -> None:
        if not self._can_start_operation():
            return
        url = self.url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "Bağlantı gerekli", "Önce bir YouTube bağlantısı gir.")
            return

        try:
            url = normalize_youtube_url(url).url
            config = EngineConfig(browser_cookies=self.cookies_combo.currentData(),
                                  prefer_standalone=self.standalone_option.isChecked())
        except ValueError as exc:
            QMessageBox.warning(self, "Geçersiz bağlantı", redact_technical_detail(exc))
            return

        self.analysis = None
        self._analysis_config = config
        self.advanced_options.set_tracks(())
        self.advanced_options.set_thumbnail_available(True)
        self._download_batch = None
        self.analyze_button.setEnabled(False)
        self.download_button.setEnabled(False)
        self.status_label.setText("Video analiz ediliyor…")
        self.progress_item.setText("Formatlar ve video bilgileri kontrol ediliyor")
        self.progress_detail.clear()
        self.progress_percent.setText("…")
        self.progress.setRange(0, 0)

        self._start_operation(
            OperationKind.ANALYSIS,
            lambda operation_id, token: AnalysisWorker(self.analyzer, url, operation_id, token, config=config),
        )

    def _analysis_finished(self, result, thumbnail_bytes) -> None:
        self.analysis = result
        self.analyze_button.setEnabled(True)
        self.download_button.setEnabled(self._analysis_auth_matches())
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress_percent.setText("0%")
        self.status_label.setText("İndirmeye hazır")
        self.progress_item.setText(result.title)
        self.progress_detail.clear()

        self.media_title.setText(result.title)
        meta = []
        if result.uploader:
            meta.append(result.uploader)
        if result.is_playlist:
            meta.append(f"{len(result.entries)} video")
            if result.sample_count:
                meta.append(f"{result.sample_count} örnek isteği · her öğenin kalitesi indirmede belirlenir")
        elif result.duration:
            minutes, seconds = divmod(int(result.duration), 60)
            hours, minutes = divmod(minutes, 60)
            meta.append(f"{hours:d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:d}:{seconds:02d}")
        if result.warnings:
            meta.append(result.warnings[0])
        self.media_meta.setText("  ·  ".join(meta))
        self.thumbnail.set_image_bytes(thumbnail_bytes)
        tracks = {track for entry in result.entries for track in entry.subtitles}
        self.advanced_options.set_tracks(tuple(sorted(tracks, key=lambda track: (track.source.value != "manual", track.language))))
        self.advanced_options.set_thumbnail_available(result.is_playlist or bool(result.thumbnail) or not result.entries)

        self.quality_combo.clear()
        best = QualityOption(None, intent=QualityIntent.BEST)
        self.quality_combo.addItem(best.label, best)
        heights = sorted({option.height for option in result.qualities if option.height is not None}, reverse=True)
        for height in heights:
            maximum = QualityOption(height, intent=QualityIntent.MAXIMUM)
            self.quality_combo.addItem(maximum.label, maximum)
        for option in result.qualities:
            if option.intent is QualityIntent.EXACT and option.height is not None:
                self.quality_combo.addItem(option.label, option)
        self._sync_option_visibility()

        if result.is_playlist:
            self.playlist_card.show()
            blocked = sum(not entry.can_attempt for entry in result.entries)
            self.playlist_title.setText(f"Playlist · {len(result.entries)} öğe · {blocked} indirme dışı")
            blocked_signals = self.playlist_table.blockSignals(True)
            self.playlist_table.setRowCount(len(result.entries))
            for row, entry in enumerate(result.entries):
                check_item = QTableWidgetItem(str(entry.position))
                check_item.setFlags(check_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                check_item.setCheckState(Qt.CheckState.Checked if entry.can_attempt else Qt.CheckState.Unchecked)
                self.playlist_table.setItem(row, 0, check_item)
                availability = {
                    EntryAvailability.PRIVATE: "Özel video",
                    EntryAvailability.DELETED: "Silinmiş video",
                    EntryAvailability.UNAVAILABLE: "Erişilemiyor",
                    EntryAvailability.RESTRICTED: "Kısıtlı",
                    EntryAvailability.UNKNOWN: "Erişim bilinmiyor",
                }.get(entry.availability)
                title = QTableWidgetItem(f"{entry.title} · {availability}" if availability else entry.title)
                title.setToolTip({
                    CapabilityEvidence.VERIFIED: "Bu öğenin formatları doğrulandı",
                    CapabilityEvidence.OBSERVED: "Format bilgisi örnekten gözlemlendi",
                    CapabilityEvidence.UNKNOWN: "Bu öğenin kesin formatları indirme sırasında belirlenir",
                }[entry.capability_status])
                self.playlist_table.setItem(row, 1, title)
                self.playlist_table.setItem(row, 2, QTableWidgetItem(entry.uploader or "—"))
            self.playlist_table.blockSignals(blocked_signals)
            self._filter_playlist()
        else:
            self.playlist_card.hide()
        self._update_size_estimate()

    def _analysis_failed(self, exc) -> None:
        self.analyze_button.setEnabled(True)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress_percent.setText("0%")
        classified = classify_error(exc)
        self.status_label.setText("Analiz başarısız")
        self.progress_item.setText(classified.user_message)
        self.progress_detail.clear()

        if classified.code is ErrorCode.JS_RUNTIME and os.name == "nt":
            self._ask_dependency_repair(
                {"Deno"},
                title="Deno gerekli",
                message=(
                    "YouTube bu video için JavaScript çözümlemesi gerektiriyor. "
                    "Deno otomatik olarak kurulup video yeniden analiz edilebilir."
                ),
                retry_action="analyze",
                technical_detail=classified.technical_message,
            )
            return

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("Video analiz edilemedi")
        box.setText(classified.user_message)
        box.setDetailedText(classified.technical_message[:5000])
        box.exec()

    def start_download(self) -> None:
        if not self._can_start_operation() or not self.analysis:
            return
        if not self._analysis_auth_matches():
            self._authentication_changed()
            return

        requests = [
            (replace(self._request_for_url(item.url, self._analysis_config), unavailable_reason=(
                f"{item.position}. playlist öğesine erişilemiyor." if item.unavailable else None
            ), playlist_position=item.position if self.analysis.is_playlist else None), item.position)
            for item in self._selected_entries() if item.url or item.unavailable
        ]
        if not requests:
            QMessageBox.warning(self, "İndirilecek video yok", "Playlist içinde seçili bir video bulunamadı.")
            return

        self._download_batch = DownloadBatch.begin(requests)
        self._launch_download_attempt(self._download_batch.plan(AttemptKind.INITIAL), title=self.analysis.title)

    def _request_for_url(self, url: str, config: EngineConfig) -> DownloadRequest:
        media_type = MediaType(self.media_type.currentData())
        quality = None if media_type is MediaType.AUDIO else self.quality_combo.currentData()
        return DownloadRequest(
            url, self.save_path, media_type, video_profile=VideoProfile(self.profile_combo.currentData()),
            audio_format=AudioFormat(self.audio_combo.currentData()), browser_cookies=config.browser_cookies, quality=quality,
            allow_quality_fallback=bool(quality and quality.intent is QualityIntent.EXACT
                                        and self.quality_fallback.isChecked()),
            prefer_standalone=config.prefer_standalone,
            options=self.advanced_options.selection(),
        )

    def _selected_entries(self) -> tuple[QueueEntry, ...]:
        if not self.analysis.is_playlist:
            return (QueueEntry(1, self.analysis.source_url, self.analysis.title),)
        return tuple(QueueEntry(entry.position, entry.url, entry.title, not entry.can_attempt)
                     for row, entry in enumerate(self.analysis.entries)
                     if self.playlist_table.item(row, 0)
                     and self.playlist_table.item(row, 0).checkState() == Qt.CheckState.Checked)

    def _queue_action(self, action: str, task_id: str | None = None) -> None:
        store, panel = self.queue_store, self.queue_panel
        if store is None or panel is None:
            return
        active = self._active_operation
        if action == "cancel" and active and isinstance(active.worker, QueueWorker) and active.worker.run_tasks:
            self.cancel_download()
            return
        if not self._can_start_operation():
            return
        browser = self.cookies_combo.currentData()
        run_tasks = action in {"start", "start_all"}
        if action == "add":
            config = EngineConfig(browser, self.standalone_option.isChecked())
            additions = tuple(QueueAddition(self._request_for_url(url, config))
                              for url in panel.input.toPlainText().splitlines() if url.strip())
            command = lambda _token, _report: store.add(additions)
        elif action == "selection" and self._analysis_auth_matches():
            entries = self._selected_entries()
            if not entries:
                panel.message.setText("Oynatma listesinden en az bir öğe seçin.")
                return
            request = self._request_for_url(self.analysis.source_url, self._analysis_config)
            addition = QueueAddition(request, self.analysis.title, entries if self.analysis.is_playlist else ())
            command = lambda _token, _report: store.add((addition,))
        elif run_tasks and (task_id is not None or action == "start_all"):
            manager = QueueManager(store, self.analyzer, self.backend)
            command = lambda token, report: manager.run(task_id if action == "start" else None, browser, token, report)
        elif action == "recover":
            command = lambda token, _report: store.recover(token)
        elif action == "clear":
            command = lambda _token, _report: store.remove()
        elif task_id is not None and action in {"up", "down", "retry", "cancel", "remove"}:
            handlers = {"up": lambda: store.move(task_id, -1), "down": lambda: store.move(task_id, 1),
                        "retry": lambda: store.retry(task_id), "cancel": lambda: store.cancel_pending(task_id),
                        "remove": lambda: store.remove(task_id)}
            command = lambda _token, _report: handlers[action]()
        else:
            return
        panel.message.clear()
        self._start_operation(OperationKind.DOWNLOAD, lambda operation_id, token: QueueWorker(
            store, command, operation_id, token, clear_input=action == "add", run_tasks=run_tasks,
        ))

    def _toggle_history(self) -> None:
        panel = self.history_panel
        if panel is None or not self._can_start_operation():
            return
        panel.setVisible(not panel.isVisible())
        if panel.isVisible():
            self._history_action("refresh")
            QTimer.singleShot(0, lambda: self.main_scroll.ensureWidgetVisible(panel))

    def _refresh_visible_history(self) -> None:
        if self.history_panel is not None and self.history_panel.isVisible():
            QTimer.singleShot(0, lambda: self._history_action("refresh"))

    def _history_action(self, action: str, record_id: int | None = None, offset: int = 0) -> None:
        panel, service = self.history_panel, self.history
        if panel is None or service is None or not self._can_start_operation():
            return
        query, status, media = panel.search.text(), panel.status.currentData(), panel.media.currentData()

        def command(token):
            if action in {"open", "folder"} and record_id is not None:
                return HistoryOutcome(target=service.open_target(record_id, folder=action == "folder"))
            if action == "remove" and record_id is not None:
                service.remove(record_id)
            elif action == "clear":
                service.remove()
            return HistoryOutcome(page=service.page(query, status, media, offset, token=token))

        self._start_operation(OperationKind.DOWNLOAD, lambda operation_id, token: HistoryWorker(command, operation_id, token))

    def _retry_auth_matches(self, attempt: DownloadAttempt) -> bool:
        browser = self.cookies_combo.currentData()
        return all(item.request.browser_cookies == browser for item in attempt.items)

    def _retry_download(self, kind: AttemptKind) -> None:
        if self._download_batch is not None:
            self._launch_download_attempt(self._download_batch.plan(kind))

    def _launch_download_attempt(self, attempt: DownloadAttempt | None, *, title: str = "") -> None:
        batch = self._download_batch
        if (attempt is None or batch is None or batch.plan(attempt.kind) != attempt
                or not self._can_start_operation()):
            return
        if not self._retry_auth_matches(attempt):
            self.progress_detail.setText("Yeniden denemek için özgün oturum seçimini geri yükleyin.")
            return

        try:
            missing_media = self._missing_runtime_components().intersection({"FFmpeg", "FFprobe"})
        except Exception as exc:
            self._analysis_failed(exc)
            self._sync_operation_controls()
            return
        if missing_media and any(not item.request.unavailable_reason for item in attempt.items):
            self._ask_dependency_repair(
                {"FFmpeg", "FFprobe"},
                title="Medya bileşenleri gerekli",
                message="Video ve ses işlemleri için FFmpeg ve FFprobe gerekiyor.",
                retry_action=attempt,
            )
            return

        requests = [item.request for item in attempt.items]
        self.download_button.setEnabled(False)
        self.analyze_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress_percent.setText("0%")
        self.status_label.setText("İndirme başlatılıyor…" if attempt.kind is AttemptKind.INITIAL else "Yeniden deneniyor…")
        if len(requests) > 1:
            self.progress_item.setText(f"{len(requests)} video indirme sırasına alındı")
        else:
            self.progress_item.setText(title or f"{attempt.items[0].position}. öğe")
        self.progress_detail.clear()

        source_url = self.analysis.source_url if self.analysis else ""
        playlist_title = self.analysis.title if self.analysis and self.analysis.is_playlist else ""
        self._start_operation(
            OperationKind.DOWNLOAD,
            lambda operation_id, token: DownloadWorker(self.backend, requests, operation_id, token, attempt=attempt,
                                                       history=self.history, source_url=source_url,
                                                       playlist_title=playlist_title),
        )

    def _download_progress(self, progress) -> None:
        self.status_label.setText(progress.status)
        percent = progress.percent
        if percent is None or not isfinite(percent):
            self.progress.setRange(0, 0)
            self.progress_percent.setText("…")
        else:
            percent = max(0, min(int(percent), 100))
            self.progress.setRange(0, 100)
            self.progress.setValue(percent)
            if progress.stage is ProgressStage.DOWNLOADING:
                estimate = "~" if progress.total_is_estimate else ""
                self.progress_percent.setText(f"Aktarım {estimate}%{percent}")
            elif progress.stage is ProgressStage.CONVERTING:
                self.progress_percent.setText(f"İşleme %{percent}")
            elif progress.stage is ProgressStage.COMPLETED:
                self.progress_percent.setText("Öğe kaydedildi")
            else:
                self.progress_percent.setText(f"{percent}%")

        parts = []
        if progress.item_index and progress.item_count and progress.item_count > 1:
            parts.append(f"Öğe {progress.item_index}/{progress.item_count}")
        if progress.stream_index and progress.stream_count:
            qualifier = f" · {progress.stream_kind}" if progress.stream_kind else ""
            parts.append(f"Akış {progress.stream_index}/{progress.stream_count}{qualifier}")
        if progress.downloaded_bytes is not None:
            amount = byte_label(progress.downloaded_bytes)
            if progress.total_bytes is not None:
                estimate = "~" if progress.total_is_estimate else ""
                amount += f" / {estimate}{byte_label(progress.total_bytes)}"
            parts.append(amount)
        if progress.speed:
            parts.append(progress.speed)
        if progress.eta:
            parts.append(f"{progress.eta} kaldı")
        self.progress_detail.setText("  ·  ".join(parts))

    @staticmethod
    def _quality_result_lines(successes) -> str:
        lines = []
        for item in successes[:8]:
            report = item.quality_report
            transfer = {"resumed": "Aktarım sürdürüldü", "restarted": "Aktarım baştan başladı"}.get(item.transfer_mode)
            if report is None:
                details = [value for value in (transfer, *item.advanced_summary) if value]
                if details:
                    lines.append(f"{item.title} — " + " · ".join(details))
                continue
            selection = report.selection
            details = [f"İstek: {selection.requested.label}"]
            details.append(f"Kaynak: {selection.source.label}" if selection.source else "Kaynak: ses")
            if report.actual:
                details.append(f"Çıktı: {report.actual.label}")
            if report.output_audio_codec:
                details.append(f"Çıktı sesi: {report.output_audio_codec.upper()}")
            if report.processing:
                processing = {
                    "copy": "Kaynak korundu", "direct": "Kaynak korundu", "none": "Kaynak korundu",
                    "remux": "Kapsayıcı değişti", "merge": "Akışlar birleştirildi",
                    "transcode": "Dönüştürüldü", "transcoded": "Dönüştürüldü", "audio_extract": "Ses çıkarıldı",
                }.get(report.processing, report.processing)
                details.append(processing)
            if selection.fallback_reason:
                details.append(f"Alternatif: {selection.fallback_reason}")
            if transfer:
                details.append(transfer)
            details.extend(item.advanced_summary)
            lines.append(f"{item.title} — " + " · ".join(details))
        if len(successes) > 8 and lines:
            lines.append(f"… ve {len(successes) - 8} tamamlanan öğe")
        return redact_technical_detail("\n".join(lines))

    def _download_finished(self, results, *, missing_committed: tuple[Path, ...] = ()) -> None:
        self.download_button.setEnabled(True)
        self.analyze_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.progress.setRange(0, 100)

        summary = summarize_results(results)
        successes = list(summary.successes)
        failures = list(summary.failures)
        cancelled = list(summary.cancelled)
        quality_details = self._quality_result_lines(successes)
        if missing_committed:
            names = ", ".join(path.name for path in missing_committed[:5])
            warning = f"Önceden kaydedilen {len(missing_committed)} dosya artık bulunamıyor veya doğrulanamıyor: {names}"
            quality_details = "\n".join(filter(None, (warning, quality_details)))

        if not results:
            self.status_label.setText("İndirme başlatılamadı")
            self.progress.setValue(0)
            self.progress_percent.setText("0%")
            self.progress_item.setText("İndirilecek görev bulunamadı")
            self.progress_detail.clear()
            return

        if summary.state is BatchState.CANCELLED:
            self.status_label.setText("İndirme iptal edildi")
            self.progress_percent.setText("İptal")
            if successes:
                self.progress_item.setText(f"İptal edilmeden önce {len(successes)} dosya tamamlandı")
                self.progress_detail.setText(str(self.save_path))
            else:
                self.progress_item.setText("İşlem kullanıcı tarafından durduruldu")
                self.progress_detail.setText("Tamamlanmamış indirme daha sonra yeniden başlatılabilir.")
            return

        if summary.state is BatchState.COMPLETED:
            self.status_label.setText(f"Tamamlandı · {len(successes)} dosya")
            self.progress.setValue(100)
            self.progress_percent.setText("100%")
            if len(successes) == 1 and successes[0].output_path:
                self.progress_item.setText(successes[0].output_path.name)
                self.progress_item.setToolTip(str(successes[0].output_path))
                self.progress_detail.setText(quality_details or str(successes[0].output_path.parent))
                message = f"Dosya kaydedildi:\n{successes[0].output_path}"
            else:
                self.progress_item.setText(f"{len(successes)} video başarıyla indirildi")
                self.progress_detail.setText(quality_details or str(self.save_path))
                message = f"{len(successes)} video başarıyla indirildi."
            if quality_details:
                message += f"\n\n{quality_details}"
            QMessageBox.information(self, "İndirme tamamlandı", message)
            return

        if summary.state is BatchState.PARTIAL:
            counts = [f"{len(successes)} başarılı"]
            if failures:
                counts.append(f"{len(failures)} hata")
            if cancelled:
                counts.append(f"{len(cancelled)} iptal")
            self.status_label.setText("Kısmen tamamlandı · " + ", ".join(counts))
            self.progress_percent.setText("Kısmi")
            self.progress_item.setText("Tamamlanan dosyalar korundu")
            if not failures:
                self.progress_detail.setText("\n".join(filter(None, (f"{len(cancelled)} öğe iptal edildi", quality_details))))
                return
        else:
            self.status_label.setText("İndirme başarısız")
            self.progress.setValue(0)
            self.progress_percent.setText("0%")
            self.progress_item.setText(failures[0].error_message or "İndirme tamamlanamadı")

        self.progress_detail.setText(quality_details)
        repairable = next(
            (
                item for item in failures
                if item.error_code in {
                    ErrorCode.MEDIA_COMPONENT_MISSING.value,
                    ErrorCode.FFMPEG.value,
                }
            ),
            None,
        )
        if repairable:
            self._show_media_component_failure(repairable)
            return

        js_failure = next((item for item in failures if item.error_code == ErrorCode.JS_RUNTIME.value), None)
        if js_failure and os.name == "nt":
            self._ask_dependency_repair(
                {"Deno"},
                title="Deno gerekli",
                message=js_failure.error_message or "Deno gerekli.",
                retry_action=self._download_batch.plan(AttemptKind.FAILED) if self._download_batch else None,
                technical_detail=js_failure.error_detail or "",
            )
            return

        error_lines = [f"• {item.title}: {item.error_message or item.error_code}" for item in failures[:8]]
        if len(failures) > 8:
            error_lines.append(f"• … ve {len(failures) - 8} hata daha")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("İndirme sonucu")
        box.setText("\n".join(error_lines))
        details = "\n\n".join(item.error_detail or "" for item in failures if item.error_detail)
        if details:
            box.setDetailedText(redact_technical_detail(details))
        box.exec()

    def _show_media_component_failure(self, result) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Video dönüştürülemedi")
        box.setText(result.error_message or "FFmpeg/FFprobe işlemi tamamlanamadı.")
        box.setInformativeText(
            "Bileşenleri otomatik olarak onarabilir veya aynı indirmeyi tekrar deneyebilirsiniz."
        )
        if result.error_detail:
            box.setDetailedText(redact_technical_detail(result.error_detail))
        repair_button = box.addButton("Bileşenleri Onar", QMessageBox.ButtonRole.AcceptRole)
        retry_button = box.addButton("Tekrar Dene", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Kapat", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() == repair_button:
            attempt = self._download_batch.plan(AttemptKind.FAILED) if self._download_batch else None
            self._start_dependency_repair({"FFmpeg", "FFprobe"}, retry_action=attempt)
        elif box.clickedButton() == retry_button:
            attempt = self._download_batch.plan(AttemptKind.FAILED) if self._download_batch else None
            if attempt is not None:
                self._schedule_retry(attempt)

    def _schedule_retry(self, action: str | DownloadAttempt, delay: int = 100) -> None:
        completed = self._last_operation_outcome

        def retry_if_current():
            if self._last_operation_outcome is not completed or not self._can_start_operation():
                return
            if isinstance(action, DownloadAttempt):
                self._launch_download_attempt(action)
            elif action == "analyze":
                self.analyze_url()

        QTimer.singleShot(delay, self, retry_if_current)

    def cancel_download(self) -> None:
        active = self._active_operation
        if active is None or active.terminal is not None:
            return
        active.token.cancel()
        self._sync_operation_controls()
        self.status_label.setText("İptal ediliyor…")
        self.progress_detail.setText("Etkin işlem durduruluyor; gömülü motorun yanıtı beklenebilir")

    def _confirm_close_active_operation(self) -> bool:
        answer = QMessageBox.question(
            self, "Etkin işlem var",
            "Etkin işlemi iptal edip uygulamayı kapatmak istiyor musunuz?\n"
            "İşlem güvenli şekilde durana kadar pencere açık kalacak.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if self._active_operation is None and not self._close_prompt_open:
            self._closing = True
            self._sync_operation_controls()
            event.accept()
            return
        event.ignore()
        if self._close_prompt_open:
            return
        if not self._closing:
            self._close_prompt_open = True
            self._sync_operation_controls()
            try:
                confirmed = self._confirm_close_active_operation()
            except Exception as exc:
                self.progress_detail.setText(redact_technical_detail(exc))
                return
            finally:
                self._close_prompt_open = False
                self._sync_operation_controls()
            if not confirmed:
                pending, self._pending_presentation = self._pending_presentation, None
                if pending is not None and self._last_operation_outcome is pending:
                    self._present_operation_outcome(pending)
                return
            self._closing = True
            self._pending_presentation = None
        active = self._active_operation  # the modal confirmation may have processed completion
        if active is None:
            self._sync_operation_controls()
            event.accept()
            return
        active.token.cancel()
        self._sync_operation_controls()
        self.status_label.setText("Kapatılıyor…")
        self.progress_detail.setText("Etkin işlemin ve sahip olunan kaynakların durması bekleniyor")

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt API name
        if (watched is QApplication.instance() and event.type() == QEvent.Type.Quit
                and (self._active_operation is not None or self._close_prompt_open)):
            self.close()  # normal QApplication.quit must use the same deferred-close path
            return True
        return super().eventFilter(watched, event)


def run_app() -> int:
    app = QApplication.instance() or QApplication([])
    # Explicitly setting a valid point size avoids the QFont point-size -1 warning
    # observed on some Windows/Qt combinations when the system font is inherited.
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(APP_STYLE)
    window = MainWindow(QueueStore(DependencyService.user_data_dir() / "queue.sqlite3"))
    window._apply_initial_window_size()
    window.show()
    QTimer.singleShot(0, lambda: window._queue_action("recover"))
    QTimer.singleShot(350, window.maybe_offer_dependency_repair)
    return app.exec()
