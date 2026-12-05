from __future__ import annotations

import os
from dataclasses import asdict, dataclass, replace
from math import isfinite
from pathlib import Path
from platform import python_version, system
from uuid import uuid4

from PySide6.QtCore import QEvent, QRect, Qt, QThread, QTimer, QUrl, Signal, Slot, qVersion
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMessageBox, QStyle, QTableWidgetItem
from youtube_downloader.ui.localization import (
    bind, choice, joined, legacy, m, measure, rate_text, refresh_text, render, set_locale, source_text, table_item, table_text, tr,
)

from youtube_downloader import __version__
from youtube_downloader.core.batch import AttemptKind, DownloadAttempt, DownloadAttemptResult, DownloadBatch
from youtube_downloader.core.download_queue import QueueAddition, QueueEntry, TaskState
from youtube_downloader.core.errors import ErrorCode, classify_error, redact_technical_detail
from youtube_downloader.core.operation import CancellationToken
from youtube_downloader.core.results import BatchState, summarize_results
from youtube_downloader.core.models import (
    AudioFormat, CapabilityEvidence, DownloadRequest, DownloadResult, EntryAvailability, MediaType, ProgressStage,
    QualityIntent, QualityOption, VideoProfile,
)
from youtube_downloader.core.urls import normalize_youtube_url
from youtube_downloader.services.analyzer import MediaAnalyzer
from youtube_downloader.services.app_updates import ApplicationUpdates, RELEASE_PAGE
from youtube_downloader.services.capacity import estimate_transfer
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.services.diagnostics import Diagnostics, public_version
from youtube_downloader.services.component_manager import ManagedComponentService
from youtube_downloader.services.downloader import YtDlpBackend
from youtube_downloader.services.engine_config import EngineConfig
from youtube_downloader.services.history import HistoryService
from youtube_downloader.services.queue_manager import QueueManager, QueueProgress
from youtube_downloader.services.queue_store import QueueStore
from youtube_downloader.services.settings import (
    EnginePreference, Preferences, SettingsError, SettingsStore, ThemeMode, default_output_directory, validated,
)
from youtube_downloader.ui.options import quality_text
from youtube_downloader.ui.desktop import DesktopIntegration, dropped_links, supported_links
from youtube_downloader.ui.queue_panel import QueuePanel
from youtube_downloader.ui.history_panel import HistoryPanel
from youtube_downloader.ui.pages.download_page import DownloadPage
from youtube_downloader.ui.pages.engine_page import EnginePage
from youtube_downloader.ui.pages.settings_page import SettingsPage
from youtube_downloader.ui.shell import ActivityPanel, DesktopShell
from youtube_downloader.ui.themes import ThemeController, configure_application
from youtube_downloader.ui.workers import (
    AnalysisWorker, ApplicationUpdateOutcome, ApplicationUpdateWorker, ComponentRepairOutcome, ComponentSnapshot,
    ComponentStatusOutcome, ComponentStatusWorker,
    DependencyRepairWorker, DownloadWorker,
    HistoryOutcome, HistoryWorker, OperationKind, OperationOutcome, OperationState, QueueOutcome, QueueWorker,
)


_DOWNLOAD_DEFAULTS = ("output_path", "media_type", "audio_format", "video_profile", "video_height", "audio_bitrate",
                      "filename", "rate_kib", "metadata", "thumbnail", "engine")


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

    def __init__(self, queue_store: QueueStore | None = None, settings_store: SettingsStore | None = None):
        super().__init__()
        self.setWindowTitle(f"YouTube Downloader v{__version__}")
        self.setMinimumSize(720, 560)
        self._history_pending = False

        self.dependencies = DependencyService()
        self.application_updates = ApplicationUpdates()
        self.analyzer = MediaAnalyzer(self.dependencies)
        self.backend = YtDlpBackend(self.dependencies)
        self.repair_service = ManagedComponentService(self.dependencies)
        self.queue_store = queue_store
        self.queue_panel: QueuePanel | None = None
        self.history = HistoryService(queue_store) if queue_store is not None else None
        self.history_panel: HistoryPanel | None = None
        self.analysis = None
        self._analyzed_input: str | None = None
        self._analysis_config = EngineConfig()
        self._download_batch: DownloadBatch | None = None
        self._active_operation: ActiveOperation | None = None
        self._last_operation_outcome: OperationOutcome | None = None
        self._closing = False
        self._exit_requested = False
        self._close_prompt_open = False
        self._pending_presentation: OperationOutcome | None = None
        self._startup_repair_prompt_shown = False
        self._retry_action_after_repair: str | DownloadAttempt | None = None
        self._dependency_statuses = {}
        self._can_rollback = False
        self.settings_store = settings_store
        self.diagnostics = Diagnostics(settings_store.path.parent / "logs") if settings_store else None
        self.preferences = (settings_store.load() if settings_store else
                            Preferences(default_output_directory(), theme=ThemeMode.DARK))
        self.save_path = self.preferences.output_path
        self._pending_defaults = set()
        self._engine_preference_pending = True
        set_locale(self.preferences.language.value)
        self._geometry_timer = QTimer(self)
        self._geometry_timer.setSingleShot(True)
        self._geometry_timer.setInterval(400)
        self._geometry_timer.timeout.connect(self._save_geometry)
        self._operation_cleanup_timer = QTimer(self)
        self._operation_cleanup_timer.setInterval(100)
        self._operation_cleanup_timer.timeout.connect(self._check_operation_cleanup)

        self._build_ui()
        self.desktop = DesktopIntegration(self)
        self.desktop.set_preferences(self.preferences)
        self._sync_operation_controls()
        QApplication.instance().installEventFilter(self)

    def _build_ui(self) -> None:
        self.download_page = DownloadPage(self.save_path, queue_available=self.queue_store is not None)
        self.engine_page = EnginePage()
        self.settings_page = SettingsPage()
        self.activity = ActivityPanel(
            self.cancel_download,
            lambda: self._retry_download(AttemptKind.FAILED),
            lambda: self._retry_download(AttemptKind.CANCELLED),
        )
        download = self.download_page
        download.analyze_requested.connect(self.analyze_url)
        download.download_requested.connect(self.start_download)
        download.enqueue_requested.connect(lambda: self._queue_action("selection"))
        download.folder_requested.connect(self.choose_folder)
        download.url_input.textChanged.connect(self._link_edited)
        download.options_changed.connect(self._sync_option_visibility)
        download.quality_changed.connect(self._quality_changed)
        download.estimate_changed.connect(self._update_size_estimate)
        download.authentication_changed.connect(self._authentication_changed)
        download.filter_changed.connect(self._filter_playlist)
        download.select_playlist.connect(self._set_playlist_checks)
        self.engine_page.standalone_option.toggled.connect(self._authentication_changed)
        self.engine_page.action_requested.connect(self._component_action)

        pages = {"download": download, "engine": self.engine_page, "settings": self.settings_page}
        if self.queue_store is not None:
            self.queue_panel = QueuePanel(self._queue_action)
            self.history_panel = HistoryPanel(self._history_action)
            pages.update(queue=self.queue_panel, history=self.history_panel)
        self.shell = DesktopShell(pages, self.activity)
        self.shell.page_changed.connect(self._page_changed)
        self.setCentralWidget(self.shell)
        self.theme_controller = ThemeController(self, lambda name: self.shell.set_theme(self, name))
        self.settings_page.load_preferences(self.preferences)
        self.settings_page.preference_changed.connect(self._save_preference)
        self.settings_page.folder_requested.connect(self._choose_default_directory)
        self.settings_page.reset_requested.connect(self._reset_preferences)
        self.settings_page.open_logs_requested.connect(self._open_logs)
        self.settings_page.copy_diagnostics_requested.connect(self._copy_diagnostics)
        self.settings_page.clear_logs_requested.connect(self._clear_logs)
        self.settings_page.check_update_requested.connect(self._check_application_update)
        self.settings_page.open_release_requested.connect(lambda: QDesktopServices.openUrl(QUrl(RELEASE_PAGE)))
        for action in self.settings_page.log_actions:
            action.setEnabled(self.diagnostics is not None)
        self.engine_page.standalone_option.clicked.connect(lambda checked: self._save_preference(
            "engine", EnginePreference.STANDALONE if checked else EnginePreference.EMBEDDED,
        ))
        self.theme_controller.set_mode(self.preferences.theme)
        self._apply_download_defaults(set(_DOWNLOAD_DEFAULTS))

    def _save_preference(self, key, value) -> None:
        try:
            if self.settings_store:
                preferences = self.settings_store.update(**{key: value})
            else:
                preferences = validated({**asdict(self.preferences), key: value}, self.preferences)
        except (SettingsError, ValueError):
            self.settings_page.load_preferences(self.preferences)
            self.settings_page.feedback(m("Ayar kaydedilemedi. Ayar dosyasını denetleyin."))
            return
        self._apply_preferences(preferences)

    def _apply_preferences(self, preferences: Preferences, *, reset=False) -> None:
        previous, self.preferences = self.preferences, preferences
        self.settings_page.load_preferences(preferences)
        if preferences.language is not previous.language:
            set_locale(preferences.language.value)
            refresh_text(self)
            self.shell.refresh_readiness()
        if preferences.theme is not previous.theme:
            self.theme_controller.set_mode(preferences.theme)
        self.desktop.set_preferences(preferences)
        self._pending_defaults.update(key for key in _DOWNLOAD_DEFAULTS if reset or getattr(previous, key) != getattr(preferences, key))
        self._sync_operation_controls()
        self.settings_page.feedback(m("Varsayılan ayarlar geri yüklendi.") if reset else "")

    def _apply_download_defaults(self, changed) -> None:
        page, preferences = self.download_page, self.preferences
        for key, combo in (("media_type", page.media_type), ("audio_format", page.audio_combo),
                           ("video_profile", page.profile_combo)):
            if key in changed:
                combo.setCurrentIndex(combo.findData(getattr(preferences, key)))
        if "output_path" in changed:
            self.save_path = preferences.output_path
            page.path_display.setText(str(self.save_path))
            page.path_display.setToolTip(str(self.save_path))
        self._sync_option_visibility()
        if "video_height" in changed:
            self._select_default_quality()
        advanced = page.advanced_options
        if changed & {"audio_bitrate", "audio_format"}:
            advanced.bitrate.setCurrentIndex(max(0, advanced.bitrate.findData(preferences.audio_bitrate)))
        if "filename" in changed:
            advanced.filename.setCurrentIndex(advanced.filename.findData(preferences.filename.value))
        if "rate_kib" in changed:
            advanced.rate.setValue(preferences.rate_kib or 0)
        if "metadata" in changed:
            advanced.metadata.setChecked(preferences.metadata)
        if "thumbnail" in changed:
            advanced.thumbnail.setChecked(preferences.thumbnail and advanced.thumbnail.isEnabled())
        if "engine" in changed:
            self._engine_preference_pending = True
            self._apply_engine_preference()

    def _apply_engine_preference(self) -> None:
        if not self._engine_preference_pending:
            return
        standalone = self._dependency_statuses.get("Bağımsız yt-dlp")
        preferred = self.preferences.engine is EnginePreference.STANDALONE
        self.engine_page.standalone_option.setChecked(preferred and bool(standalone and standalone.available))
        self._engine_preference_pending = preferred and not bool(standalone and standalone.available)

    def _default_quality(self) -> QualityOption:
        height = self.preferences.video_height
        return QualityOption(height, intent=QualityIntent.MAXIMUM if height else QualityIntent.BEST)

    def _select_default_quality(self) -> None:
        combo = self.download_page.quality_combo
        if combo.count():
            quality = self._default_quality()
            index = next((i for i in range(combo.count()) if combo.itemData(i) == quality), -1)
            if index == -1:
                choice(combo, quality_text(quality), quality)
                index = combo.count() - 1
            combo.setCurrentIndex(index)

    def _choose_default_directory(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, tr("Varsayılan kayıt konumu"), str(self.preferences.output_path))
        if directory and Path(directory).is_dir():
            self._save_preference("output_path", Path(directory))
        elif directory:
            self.settings_page.feedback(m("Kayıt konumu kullanılamıyor."))

    def _reset_preferences(self) -> None:
        reply = QMessageBox.question(
            self, tr("Ayarları sıfırla"), tr("Varsayılan ayarlar geri yüklensin mi? İndirmeler, geçmiş ve dosyalar korunur."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            preferences = self.settings_store.reset() if self.settings_store else Preferences(default_output_directory(), theme=ThemeMode.DARK)
        except SettingsError:
            self.settings_page.feedback(m("Ayar kaydedilemedi. Ayar dosyasını denetleyin."))
            return
        self._apply_preferences(preferences, reset=True)
        self.showNormal()
        self._apply_initial_window_size()

    def _page_changed(self, page: str) -> None:
        self._history_pending = page == "history"
        if self._history_pending and not self._can_start_operation():
            bind(self.history_panel.message, m("Geçmiş etkin işlem tamamlandığında yenilenecek."))
        self._refresh_visible_history()

    def accept_desktop_links(self, links: tuple[str, ...]) -> bool:
        if not self._can_start_operation():
            return False
        if not links:
            self.activity.set_item(m("Panoda desteklenen bir YouTube bağlantısı yok."))
            return False
        if len(links) > 1:
            panel = self.queue_panel
            if panel is None:
                self.activity.set_item(m("Bu pencerede indirme kuyruğu kullanılamıyor."))
                return False
            panel.input.setPlainText("\n".join(filter(None, (panel.input.toPlainText().rstrip(), *links))))
            self.shell.navigate("queue")
            bind(panel.message, m("Bağlantılar hazır. Kuyruğa eklemek için Bağlantıları ekle’ye basın."))
            panel.input.setFocus()
            return True

        field = self.download_page.url_input
        previous = field.text().strip()
        if previous and supported_links(previous) != links:
            choice = QMessageBox.question(
                self, tr("Bağlantıyı değiştir"), tr("Düzenlenen bağlantı yeni bağlantıyla değiştirilsin mi?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes or not self._can_start_operation():
                return False
        if self.analysis and self._analyzed_input is None and (analyzed := supported_links(self.analysis.source_url)):
            self._analyzed_input = analyzed[0]
        self.shell.navigate("download")
        field.setText(links[0])
        field.setFocus()
        return True

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._can_start_operation() and dropped_links(event.mimeData()):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        links = dropped_links(event.mimeData()) if self._can_start_operation() else ()
        if links and self.accept_desktop_links(links):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def _open_logs(self) -> None:
        if self.diagnostics is None:
            return
        try:
            path = self.diagnostics.prepare_directory()
            if QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                return
        except (OSError, ValueError):
            pass
        self.settings_page.feedback(m("Günlük klasörü açılamadı."))

    def _copy_diagnostics(self) -> None:
        if self.diagnostics is None:
            return
        labels = ("yt-dlp", "yt-dlp-ejs", "FFmpeg", "FFprobe", "Deno", "Bağımsız yt-dlp", "Bağımsız EJS")
        platform_name = system()
        engine = m("Bağımsız yt-dlp") if self.engine_page.standalone_option.isChecked() else m("Gömülü yt-dlp")
        lines = [f"YouTube Downloader {__version__}", m("Platform: {0}", platform_name if platform_name in {"Windows", "Linux", "Darwin"} else "—"),
                 f"Python {python_version()} · Qt {qVersion()}", m("Motor: {0}", engine)]
        for name in labels:
            if (status := self._dependency_statuses.get(name)) is not None:
                lines.append(m("{0} · {1} · {2}", legacy(name), public_version(status.version),
                               m("Hazır") if status.available else m("Kullanılamıyor")))
        if errors := self.diagnostics.recent_errors:
            lines.append(m("Son hata kodları: {0}", ", ".join(errors)))
        self.desktop.copy_text(render(joined("\n", lines)))
        self.settings_page.feedback(m("Temizlenmiş tanılama özeti kopyalandı."))

    def _clear_logs(self) -> None:
        if self.diagnostics is None:
            return
        choice = QMessageBox.question(
            self, tr("Uygulama günlüklerini temizle"), tr("Yalnızca bu uygulamanın günlükleri silinsin mi?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        try:
            self.diagnostics.clear()
        except (OSError, ValueError):
            self.settings_page.feedback(m("Günlükler temizlenemedi."))
        else:
            self.settings_page.feedback(m("Uygulama günlükleri temizlendi."))

    def _apply_initial_window_size(self) -> None:
        screens = QApplication.screens()
        screen = QApplication.primaryScreen()
        if not screen:
            self.resize(1180, 790)
            return
        saved = QRect(*self.preferences.geometry) if self.preferences.geometry else None
        if saved is not None:
            def overlap(candidate):
                shared = saved.intersected(candidate.availableGeometry())
                return shared.width() * shared.height() if not shared.isEmpty() else 0
            closest = max(screens, key=overlap, default=screen)
            if overlap(closest):
                screen = closest
        available = screen.availableGeometry()
        title_height = self.style().pixelMetric(QStyle.PixelMetric.PM_TitleBarHeight)
        usable_width = max(1, available.width() - 16)
        usable_height = max(1, available.height() - title_height - 8)
        self.setMinimumSize(min(720, usable_width), min(560, usable_height))
        if saved is not None:
            width = min(usable_width, max(self.minimumWidth(), saved.width()))
            height = min(usable_height, max(self.minimumHeight(), saved.height()))
            x = min(max(available.x(), saved.x()), available.right() - width - 7)
            y = min(max(available.y(), saved.y()), available.bottom() - height - title_height - 3)
            self.resize(width, height)
            self.move(x, y)
            if self.preferences.maximized:
                self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)
            return
        width = min(1180, usable_width, max(self.minimumWidth(), int(available.width() * 0.90)))
        height = min(790, usable_height, max(self.minimumHeight(), int(available.height() * 0.88)))
        self.resize(width, height)
        self.move(
            available.x() + max(0, (available.width() - width) // 2),
            available.y() + max(0, (available.height() - height) // 2),
        )

    def _save_geometry(self) -> None:
        self._geometry_timer.stop()
        if self.settings_store and self.preferences.remember_window:
            rect = self.normalGeometry() if self.isMaximized() or self.isMinimized() else self.geometry()
            if not self.isMaximized() and not self.isMinimized():
                rect.moveTopLeft(self.pos())
            try:
                self.settings_store.update(geometry=rect.getRect(), maximized=self.isMaximized())
            except SettingsError:
                pass

    def _geometry_changed(self) -> None:
        if (getattr(self, "settings_store", None) and self.preferences.remember_window
                and self.isVisible() and not self._closing):
            self._geometry_timer.start()

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        self._geometry_changed()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._geometry_changed()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._geometry_changed()

    def _apply_component_snapshot(self, snapshot: ComponentSnapshot) -> None:
        statuses = snapshot.statuses
        self._dependency_statuses = {item.name: item for item in statuses}
        self._can_rollback = snapshot.rollback
        self.engine_page.update_components(statuses)
        standalone = self._dependency_statuses.get("Bağımsız yt-dlp")
        if not (standalone and standalone.available):
            self.engine_page.standalone_option.setChecked(False)
            self._engine_preference_pending = self.preferences.engine is EnginePreference.STANDALONE
        self._apply_engine_preference()
        missing = [item.name for item in statuses if item.required and not item.available]
        if missing:
            caption = m("Eksik: {0}", legacy(missing[0])) if len(missing) == 1 else m('Eksik bileşenler ({0})', len(missing))
            self.shell.set_readiness(caption, "warning", detail=m("Eksik bileşenler: {0}", joined(", ", map(legacy, missing))))
        elif statuses:
            self.shell.set_readiness(m("Motor hazır"), "ready")
        else:
            self.shell.set_readiness(m("Motor durumu bilinmiyor"))

    def _check_application_update(self) -> None:
        if not self._can_start_operation():
            return
        checking = m("Uygulama güncellemesi denetleniyor…")
        self.settings_page.update_feedback(checking)
        self.activity.begin(checking)
        self._start_operation(OperationKind.REPAIR, lambda operation_id, token: ApplicationUpdateWorker(
            self.application_updates, operation_id, token,
        ))

    def _refresh_components(self, *, startup=False) -> None:
        if not self._can_start_operation():
            return
        self.shell.set_readiness(m("Motor kontrol ediliyor…"))
        bind(self.engine_page.message, m("Bileşen durumu kontrol ediliyor…"))
        self.activity.begin(m("Bileşenler denetleniyor"))
        self._start_operation(OperationKind.REPAIR, lambda operation_id, token: ComponentStatusWorker(
            self.dependencies, operation_id, token, startup=startup,
        ))

    def _finish_startup(self) -> None:
        if self._closing:
            return
        self._queue_action("recover")
        QTimer.singleShot(350, self.maybe_offer_dependency_repair)

    def _can_start_operation(self) -> bool:
        return self._active_operation is None and not self._closing and not self._close_prompt_open

    def _sync_operation_controls(self) -> None:
        idle = self._can_start_operation()
        if idle and self._pending_defaults:
            changed, self._pending_defaults = self._pending_defaults, set()
            self._apply_download_defaults(changed)
        self.download_page.url_input.setEnabled(idle)
        self.download_page.paste_button.setEnabled(idle)
        self.settings_page.check_update.setEnabled(idle)
        self.download_page.analyze_button.setEnabled(idle)
        self.download_page.options_card.setEnabled(idle)
        self.download_page.playlist_card.setEnabled(idle)
        ready = idle and self._analysis_auth_matches()
        self.download_page.download_button.setEnabled(ready)
        self.download_page.enqueue_button.setEnabled(ready and self.queue_panel is not None)
        standalone = self._dependency_statuses.get("Bağımsız yt-dlp")
        self.engine_page.set_admission(idle, standalone=bool(standalone and standalone.available),
                                       repair=ManagedComponentService._supports_repair(),
                                       rollback=self._can_rollback)
        active = self._active_operation
        shows_progress = bool(active and (active.kind is not OperationKind.DOWNLOAD or
                              isinstance(active.worker, DownloadWorker) or
                              isinstance(active.worker, QueueWorker) and active.worker.run_tasks))
        self.activity.progress.setVisible(shows_progress)
        self.activity.progress_percent.setVisible(shows_progress)
        if not shows_progress:
            bind(self.activity.metrics, "")
        self.download_page.footer.setEnabled(idle)
        self.activity.cancel_button.setVisible(active is not None)
        self.activity.cancel_button.setEnabled(bool(active and active.terminal is None
                                           and not active.token.cancelled and not self._closing))
        if self.queue_panel is not None:
            self.queue_panel.set_admission(idle, cancel=bool(
                active and isinstance(active.worker, QueueWorker) and active.worker.run_tasks
                and active.terminal is None and not active.token.cancelled and not self._closing
            ), selection=self._analysis_auth_matches())
        if self.history_panel is not None:
            self.history_panel.set_admission(idle)
        for kind, button in ((AttemptKind.FAILED, self.activity.retry_failed_button),
                             (AttemptKind.CANCELLED, self.activity.retry_cancelled_button)):
            attempt = self._download_batch.plan(kind) if self._download_batch else None
            allowed = attempt is not None and self._retry_auth_matches(attempt)
            button.setVisible(attempt is not None)
            button.setEnabled(idle and allowed)
            bind(button, "" if allowed or attempt is None else m("Özgün oturum seçimini geri yükleyin."), 'setToolTip')

    def _start_operation(self, kind: OperationKind, factory) -> bool:
        if not self._can_start_operation():
            return False
        active = ActiveOperation(uuid4().hex, kind, CancellationToken())
        self._active_operation = active
        if self.diagnostics:
            self.diagnostics.record(kind.value, "started")
        self._sync_operation_controls()
        try:
            thread = QThread(self)
            active.thread = thread
            worker = factory(active.operation_id, active.token)
            active.worker = worker
            if self.queue_store is not None and not isinstance(
                worker, (QueueWorker, HistoryWorker, ComponentStatusWorker, ApplicationUpdateWorker)
            ):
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
            self._operation_cleanup_timer.start()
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
            else:
                self.activity.clear_transfer()
                self.activity.set_detail()
                if progress.state is TaskState.ANALYZING:
                    self.activity.set_status(m("Kuyruk öğesi analiz ediliyor…"), "active")
                elif progress.state is TaskState.DOWNLOADING:
                    self.activity.set_status(m("Kuyruk öğesi hazırlanıyor…"), "active")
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

    def _check_operation_cleanup(self) -> None:
        active = self._active_operation
        # Keep the registry recoverable if the queued finished signal is lost.
        if active is not None and active.thread is not None and active.thread.isFinished():
            self._finish_stopped_operation(active.operation_id)

    def _finish_stopped_operation(self, operation_id: str) -> None:
        active = self._active_operation
        if active is None or active.operation_id != operation_id:
            return
        if active.thread is not None and not active.thread.wait(0):
            # finished may precede native thread-local cleanup. Poll without blocking Qt.
            QTimer.singleShot(10, lambda: self._finish_stopped_operation(operation_id))
            return
        self._operation_cleanup_timer.stop()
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
        if self.diagnostics:
            self.diagnostics.record(outcome.kind.value, outcome.state.value, self._diagnostic_error(outcome))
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

    @staticmethod
    def _diagnostic_error(outcome: OperationOutcome) -> ErrorCode | None:
        if outcome.error is not None:
            return classify_error(outcome.error).code
        if outcome.state is not OperationState.FAILED:
            return None
        results = outcome.payload.results if isinstance(outcome.payload, DownloadAttemptResult) else outcome.payload
        if isinstance(results, tuple):
            for item in results:
                if isinstance(item, DownloadResult) and not item.success and item.error_code != ErrorCode.CANCELLED.value:
                    try:
                        return ErrorCode(item.error_code)
                    except ValueError:
                        continue
        return ErrorCode.UNKNOWN

    def _present_operation_outcome(self, outcome: OperationOutcome) -> None:
        try:
            if isinstance(outcome.payload, ApplicationUpdateOutcome):
                latest = outcome.payload.available
                if outcome.state is OperationState.FAILED:
                    message = m("Uygulama güncellemesi denetlenemedi. Bağlantınızı kontrol edin ve daha sonra tekrar deneyin.")
                elif outcome.state is OperationState.CANCELLED:
                    message = m("İşlem iptal edildi")
                else:
                    message = m("Yeni uygulama sürümü var · {0}", latest) if latest else m("Uygulama güncel.")
                self.settings_page.update_feedback(message, available=bool(latest))
                self.activity.set_status(m("Etkin işlem yok"))
                self.activity.set_item()
            elif isinstance(outcome.payload, ComponentStatusOutcome):
                payload = outcome.payload
                self.activity.progress.setRange(0, 100)
                self.activity.progress.reset()
                if payload.snapshot is not None:
                    self._apply_component_snapshot(payload.snapshot)
                    self.activity.set_status(m("Etkin işlem yok"))
                else:
                    self.shell.set_readiness(m("Motor durumu bilinmiyor"), "warning")
                    bind(self.engine_page.message, legacy(payload.message))
                    if outcome.state is OperationState.CANCELLED:
                        self.activity.set_status(m("Bileşen denetimi iptal edildi"), "warning")
                    else:
                        self.activity.set_status(m("Bileşen denetimi tamamlanmadı"), "error")
                    self.activity.set_detail(legacy(payload.message))
                if payload.startup:
                    QTimer.singleShot(0, self._finish_startup)
            elif isinstance(outcome.payload, ComponentRepairOutcome):
                payload = outcome.payload
                if payload.snapshot is not None:
                    self._apply_component_snapshot(payload.snapshot)
                else:
                    self.shell.set_readiness(m("Motor durumunu yenileyin"), "warning")
                    bind(self.engine_page.message, legacy(payload.status_error) or m("Durum yenilenemedi."))
                self._repair_finished(payload.result)
            elif isinstance(outcome.payload, HistoryOutcome) and self.history_panel is not None:
                payload = outcome.payload
                self.activity.set_status(m("Etkin işlem yok"))
                if payload.page is not None:
                    self.history_panel.update_page(payload.page)
                if payload.message:
                    bind(self.history_panel.message, legacy(payload.message))
                if outcome.state is OperationState.CANCELLED:
                    bind(self.history_panel.message, m("Geçmiş işlemi iptal edildi."))
                    self.activity.set_status(m("Geçmiş işlemi iptal edildi"), "warning")
                elif outcome.state is OperationState.FAILED:
                    self.activity.set_status(m("Geçmiş işlemi tamamlanamadı"), "error")
                elif payload.target:
                    opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(payload.target)))
                    bind(self.history_panel.message, m("Açma isteği gönderildi.") if opened else m("Dosya veya klasör açılamadı."))
                    if not opened:
                        self.activity.set_status(m("Dosya veya klasör açılamadı"), "warning")
            elif isinstance(outcome.payload, QueueOutcome) and self.queue_panel is not None:
                payload = outcome.payload
                if payload.tasks is not None:
                    self.queue_panel.update_tasks(payload.tasks)
                if payload.clear_input:
                    self.queue_panel.input.clear()
                bind(self.queue_panel.message, legacy(payload.message))
                if outcome.state is OperationState.CANCELLED:
                    self.activity.set_status(m("Kuyruk işlemi iptal edildi"), "warning")
                elif outcome.state is OperationState.FAILED:
                    self.activity.set_status(m("Kuyruk işlemi tamamlanamadı"), "error")
                else:
                    self.activity.set_status(m("Kuyruk çalışması sona erdi") if payload.ran_tasks else m("Etkin işlem yok"))
                if payload.message and not payload.ran_tasks and self.shell.current_page != "queue":
                    self.activity.set_item(legacy(payload.message))
                if payload.target and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(payload.target))):
                    bind(self.queue_panel.message, m("Dosya veya klasör açılamadı."))
                    self.activity.set_status(m("Dosya veya klasör açılamadı"), "warning")
                if payload.ran_tasks:
                    self.desktop.notify_outcome(outcome)
                    self.activity.progress.setRange(0, 100)
                    self.activity.progress.setValue(0)
                    bind(self.activity.progress_percent, "")
                    self.activity.set_item(m("Öğe sonuçları indirme kuyruğunda gösteriliyor"))
                    self.activity.set_detail(legacy(payload.message))
                    self._refresh_visible_history(changed=True)
            elif outcome.kind is OperationKind.DOWNLOAD:
                if isinstance(outcome.payload, DownloadAttemptResult):
                    completed = outcome.payload
                    batch = self._download_batch
                    if (batch is not None and batch.batch_id == completed.attempt.batch_id
                            and batch.revision == completed.attempt.revision + 1):
                        self.desktop.notify_outcome(outcome)
                        self._download_finished(list(batch.results), missing_committed=completed.missing_committed)
                        if completed.history_warning:
                            detail = source_text(self.activity.progress_detail) or self.activity.progress_detail.text()
                            self.activity.set_detail(joined("\n", (detail, legacy(completed.history_warning))))
                        self._refresh_visible_history(changed=True)
                elif outcome.error is not None:
                    self.desktop.notify_outcome(outcome)
                    error = classify_error(outcome.error)
                    self.activity.set_status(m("İndirme başarısız"), "error")
                    self.activity.progress.setRange(0, 100)
                    self.activity.progress.setValue(0)
                    bind(self.activity.progress_percent, "0%")
                    self.activity.set_item(legacy(error.user_message))
                    self.activity.set_detail(error.technical_message)
                else:
                    self.desktop.notify_outcome(outcome)
                    self._download_finished(list(outcome.payload or ()))
            elif outcome.state is OperationState.CANCELLED:
                self._retry_action_after_repair = None
                if outcome.kind is OperationKind.REPAIR:
                    self.shell.set_readiness(m("Motor durumunu yenileyin"), "warning")
                self.activity.progress.setRange(0, 100)
                bind(self.activity.progress_percent, m("İptal"))
                self.activity.set_status(m("İşlem iptal edildi"), "warning")
                self.activity.set_item(m("İşlem durduruldu; kullanıcı dosyaları korundu"))
                self.activity.set_detail()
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
            self.activity.set_status(m("Sonuç gösterilemedi"), "error")
            self.activity.set_item(legacy(error.user_message))
            self.activity.set_detail(error.technical_message)
        finally:
            self._sync_operation_controls()
            self._refresh_visible_history()

    def _missing_runtime_components(self) -> set[str]:
        return {
            name for name in ("FFmpeg", "FFprobe", "Deno")
            if name in self._dependency_statuses and not self._dependency_statuses[name].available
        }

    def _component_action(self, action: str) -> None:
        if not self._can_start_operation():
            return
        if action == "refresh":
            self._refresh_components()
        elif action in self.engine_page.buttons and self.engine_page.buttons[action].isEnabled():
            self._start_dependency_repair({action})

    def maybe_offer_dependency_repair(self) -> None:
        if not self._can_start_operation() or self._startup_repair_prompt_shown or os.name != "nt" or self.desktop.hidden:
            return
        self._startup_repair_prompt_shown = True
        missing = self._missing_runtime_components()
        if not missing:
            return
        self._ask_dependency_repair(
            missing,
            title=m("Gerekli bileşenler eksik"),
            message=(
                m('Uygulamanın tüm video ve ses özelliklerini kullanabilmesi için {0} gerekiyor.\n\nBileşenler kullanıcı hesabınıza otomatik kurulabilir; yönetici izni gerekmez.', joined(", ", map(legacy, sorted(missing))))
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
            QMessageBox.warning(self, render(title), render(message))
            return False

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        bind(box, title, 'setWindowTitle')
        bind(box, message)
        bind(box, m("Otomatik kurulum dosyaları doğrulandıktan sonra "
            "%LOCALAPPDATA%\\YouTube-Downloader-V2\\components klasörüne yerleştirir."), 'setInformativeText')
        if technical_detail:
            bind(box, redact_technical_detail(technical_detail), 'setDetailedText')
        install_button = box.addButton(tr("Otomatik Kur / Onar"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(render(m("Şimdi Değil")), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() == install_button:
            self._start_dependency_repair(components, retry_action=retry_action)
            return True
        return False

    def _start_dependency_repair(self, components: set[str], retry_action: str | DownloadAttempt | None = None) -> None:
        if not self._can_start_operation():
            return

        self._retry_action_after_repair = retry_action
        self.download_page.analyze_button.setEnabled(False)
        self.download_page.download_button.setEnabled(False)
        self.activity.cancel_button.setEnabled(False)
        self.shell.set_readiness(m("Bileşen işlemi sürüyor…"), "warning")
        self.activity.set_status(m("Sistem bileşenleri hazırlanıyor"), "active")
        self.activity.set_item(m("Güvenli indirme ve doğrulama başlatılıyor…"))
        self.activity.set_detail(m("Bu işlem internet hızına göre birkaç dakika sürebilir."))
        self.activity.progress.setRange(0, 100)
        self.activity.progress.setValue(0)
        bind(self.activity.progress_percent, "0%")

        self._start_operation(
            OperationKind.REPAIR,
            lambda operation_id, token: DependencyRepairWorker(
                self.repair_service, set(components), operation_id, token, refresh=self._inspect_components_after_repair,
            ),
        )

    def _inspect_components_after_repair(self) -> ComponentSnapshot:
        self.backend.refresh_runtime_dependencies()
        return ComponentSnapshot.read(self.dependencies)

    def _repair_progress(self, progress) -> None:
        self.activity.set_status(m('{0} hazırlanıyor', progress.component), "active")
        self.activity.set_item(legacy(progress.message))
        self.activity.progress.setValue(int(progress.percent))
        bind(self.activity.progress_percent, f"{int(progress.percent)}%")

    def _repair_finished(self, result) -> None:
        missing = any(item.required and not item.available for item in self._dependency_statuses.values())
        self.download_page.analyze_button.setEnabled(True)
        self.download_page.download_button.setEnabled(bool(self.analysis))
        self.activity.cancel_button.setEnabled(False)

        if result.success:
            if not result.installed and result.details:
                self.activity.set_status(m("Bileşen işlemi tamamlandı"), "success")
                self.activity.set_item(legacy(redact_technical_detail(result.details)))
                self.activity.set_detail()
                self.activity.progress.setValue(100)
                bind(self.activity.progress_percent, "100%")
                return
            self.activity.set_status(m("Sistem bileşenleri hazır"), "success")
            self.activity.set_item(m("Kurulum ve doğrulama tamamlandı"))
            self.activity.progress.setValue(100)
            bind(self.activity.progress_percent, "100%")
            installed = ", ".join(result.installed) or m("Bileşenler")
            detail = redact_technical_detail(result.details) if result.details else ""
            self.activity.set_detail(joined(" · ", (m("Hazır: {0}", installed), legacy(detail[:240]))))
            retry = self._retry_action_after_repair
            self._retry_action_after_repair = None
            if retry is not None:
                self._schedule_retry(retry, 150)
            elif not missing and not self.desktop.hidden:
                QMessageBox.information(self, render(m("Bileşenler hazır")), render(m("Gerekli sistem bileşenleri başarıyla kuruldu ve doğrulandı.")))
            return

        self._retry_action_after_repair = None
        self.activity.set_status(m("Bileşen kurulumu tamamlanamadı"), "error")
        self.activity.set_item(m("Bazı bileşenler kurulamadı"))
        self.activity.set_detail(", ".join(result.failed))
        if self.desktop.hidden:
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        bind(box, m("Kurulum tamamlanamadı"), 'setWindowTitle')
        bind(box, m("Gerekli bileşenlerden bazıları otomatik olarak kurulamadı."))
        if result.details:
            bind(box, legacy(redact_technical_detail(result.details)[:800]), 'setInformativeText')
            bind(box, redact_technical_detail(result.details), 'setDetailedText')
        box.exec()

    def _repair_failed(self, exc) -> None:
        self._retry_action_after_repair = None
        self.download_page.analyze_button.setEnabled(True)
        self.download_page.download_button.setEnabled(bool(self.analysis))
        self.activity.cancel_button.setEnabled(False)
        self.shell.set_readiness(m("Motor durumunu yenileyin"), "warning")
        self.activity.set_status(m("Bileşen kurulumu başarısız"), "error")
        if self.desktop.hidden:
            self.activity.set_detail(redact_technical_detail(exc))
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        bind(box, m("Kurulum hatası"), 'setWindowTitle')
        bind(box, m("Sistem bileşenleri kurulurken beklenmeyen bir hata oluştu."))
        bind(box, redact_technical_detail(exc), 'setDetailedText')
        box.exec()

    def _sync_option_visibility(self) -> None:
        page = self.download_page
        media_type = MediaType(page.media_type.currentData())
        is_audio = media_type is MediaType.AUDIO
        page.quality_combo.setEnabled(bool(self.analysis) and not is_audio)
        page.quality_label.setVisible(not is_audio)
        page.quality_combo.setVisible(not is_audio)
        page.profile_label.setVisible(not is_audio)
        page.profile_combo.setVisible(not is_audio)
        page.audio_label.setVisible(is_audio)
        page.audio_combo.setVisible(is_audio)
        quality = page.quality_combo.currentData()
        page.quality_fallback.setVisible(
            not is_audio and isinstance(quality, QualityOption) and quality.intent is QualityIntent.EXACT
        )
        page.advanced_options.set_context(media_type, AudioFormat(page.audio_combo.currentData()))
        self._update_size_estimate()

    def _update_size_estimate(self) -> None:
        estimate_label = self.download_page.estimate
        unknown = m("Seçilen akış boyutu bilinmiyor.")
        if not self.analysis:
            bind(estimate_label, unknown)
            return
        request = self._request_for_url(self.analysis.source_url, self._analysis_config)
        entries = self.analysis.entries
        if self.analysis.is_playlist:
            entries = [entry for row, entry in enumerate(entries) if self.download_page.playlist_table.item(row, 0)
                       and self.download_page.playlist_table.item(row, 0).checkState() == Qt.CheckState.Checked]
        estimates = []
        for entry in entries:
            estimate = estimate_transfer(request, entry.format_hints, entry.duration)
            if estimate is None:
                bind(estimate_label, unknown)
                return
            estimates.append(estimate)
        if not estimates:
            bind(estimate_label, unknown)
            return
        amount = measure(sum(item.size for item in estimates), "size")
        qualifier = m("Kaynak boyutu") if all(item.exact for item in estimates) else m("Tahmini kaynak boyutu")
        headroom = max(item.headroom for item in estimates)
        bind(estimate_label, joined(" · ", (qualifier, amount, m("Ek işlem alanı ≈ {0}", measure(headroom, "size")) if headroom else "")))

    def _quality_changed(self) -> None:
        self.download_page.quality_fallback.setChecked(False)
        self._sync_option_visibility()

    def _filter_playlist(self) -> None:
        if not self.analysis or not self.analysis.is_playlist:
            return
        needle = self.download_page.playlist_search.text().strip().casefold()
        mode = self.download_page.playlist_availability.currentData()
        positions = self.download_page.playlist_range.text().strip()
        bounds = positions.split("-", 1)
        try:
            start, end = int(bounds[0]), int(bounds[-1])
            valid = start > 0 and end >= start
        except ValueError:
            start, end, valid = 0, 0, False
        bind(self.download_page.playlist_range, m("Örnek: 2-8") if valid or not self.download_page.playlist_range.text().strip() else m("Geçerli aralık girin, örneğin 2-8."), 'setToolTip')
        for row, entry in enumerate(self.analysis.entries):
            if row >= self.download_page.playlist_table.rowCount():
                break
            available = {"available": entry.availability is EntryAvailability.AVAILABLE,
                         "unknown": entry.availability is EntryAvailability.UNKNOWN,
                         "blocked": not entry.can_attempt}.get(mode, True)
            matches = needle in f"{entry.title} {entry.uploader}".casefold()
            in_range = not positions or (valid and start <= entry.position <= end)
            self.download_page.playlist_table.setRowHidden(row, not (available and matches and in_range))

    def _set_playlist_checks(self, checked: bool, scope: str = "all") -> None:
        blocked = self.download_page.playlist_table.blockSignals(True)
        for row in range(self.download_page.playlist_table.rowCount()):
            item = self.download_page.playlist_table.item(row, 0)
            if item:
                selected = checked and (scope == "all" or (scope == "visible" and not self.download_page.playlist_table.isRowHidden(row))
                                        or (scope == "available" and self.analysis.entries[row].availability is EntryAvailability.AVAILABLE))
                item.setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
        self.download_page.playlist_table.blockSignals(blocked)
        self._update_size_estimate()

    def choose_folder(self) -> None:
        if not self._can_start_operation():
            return
        selected = QFileDialog.getExistingDirectory(self, render(m("Kayıt klasörü")), str(self.save_path))
        if selected:
            self.save_path = Path(selected)
            bind(self.download_page.path_display, str(self.save_path))
            bind(self.download_page.path_display, str(self.save_path), 'setToolTip')

    def _analysis_auth_matches(self) -> bool:
        return (self.analysis is not None and self._analysis_link_matches()
                and self.download_page.cookies_combo.currentData() == self._analysis_config.browser_cookies
                and self.engine_page.standalone_option.isChecked() == self._analysis_config.prefer_standalone)

    def _analysis_link_matches(self) -> bool:
        return (self._analyzed_input is None or
                supported_links(self.download_page.url_input.text()) == (self._analyzed_input,))

    def _link_edited(self) -> None:
        if self.analysis is not None and self._can_start_operation():
            self._authentication_changed()

    def _authentication_changed(self) -> None:
        self._sync_operation_controls()
        if self.analysis is not None and self._can_start_operation():
            if not self._analysis_link_matches():
                self.activity.set_status(m("Bağlantı değişti"), "warning", topic="analysis_link")
                self.activity.set_detail(m("İndirmeden önce yeni bağlantıyı analiz edin."))
            elif not self._analysis_auth_matches():
                self.activity.set_status(m("Motor veya oturum seçimi değişti"), "warning", topic="analysis_auth")
                self.activity.set_detail(m("İndirmeden önce bağlantıyı yeni ayarlarla analiz edin."))
            elif self.activity.status_label.property("topic") in {"analysis_link", "analysis_auth"}:
                self.activity.set_status(m("Analiz tamamlandı"), "success")
                self.activity.set_detail()

    def analyze_url(self) -> None:
        if not self._can_start_operation():
            return
        url = self.download_page.url_input.text().strip()
        if not url:
            QMessageBox.warning(self, render(m("Bağlantı gerekli")), render(m("Önce bir YouTube bağlantısı gir.")))
            return

        try:
            url = normalize_youtube_url(url).url
            config = EngineConfig(browser_cookies=self.download_page.cookies_combo.currentData(),
                                  prefer_standalone=self.engine_page.standalone_option.isChecked())
        except ValueError as exc:
            QMessageBox.warning(self, render(m("Geçersiz bağlantı")), render(legacy(redact_technical_detail(exc))))
            return

        self.analysis = None
        self._analyzed_input = url
        self._analysis_config = config
        self.download_page.advanced_options.set_tracks(())
        self.download_page.advanced_options.set_thumbnail_available(True)
        if self.preferences.thumbnail:
            self.download_page.advanced_options.thumbnail.setChecked(True)
        self._download_batch = None
        self.download_page.analyze_button.setEnabled(False)
        self.download_page.download_button.setEnabled(False)
        self.activity.set_status(m("Video analiz ediliyor…"), "active")
        self.activity.set_item(m("Formatlar ve video bilgileri kontrol ediliyor"))
        self.activity.set_detail()
        bind(self.activity.progress_percent, "…")
        self.activity.progress.setRange(0, 0)

        self._start_operation(
            OperationKind.ANALYSIS,
            lambda operation_id, token: AnalysisWorker(self.analyzer, url, operation_id, token, config=config),
        )

    def _analysis_finished(self, result, thumbnail_bytes) -> None:
        self.analysis = result
        self.download_page.analyze_button.setEnabled(True)
        self.download_page.download_button.setEnabled(self._analysis_auth_matches())
        self.activity.progress.setRange(0, 100)
        self.activity.progress.setValue(0)
        bind(self.activity.progress_percent, "0%")
        self.activity.set_status(m("Analiz tamamlandı"), "success")
        self.activity.set_item(result.title)
        self.activity.set_detail()

        bind(self.download_page.media_title, result.title)
        meta = []
        if result.uploader:
            meta.append(result.uploader)
        if result.is_playlist:
            meta.append(m('{0} video', len(result.entries)))
            if result.sample_count:
                meta.append(m('{0} örnek isteği · her öğenin kalitesi indirmede belirlenir', result.sample_count))
        elif result.duration:
            minutes, seconds = divmod(int(result.duration), 60)
            hours, minutes = divmod(minutes, 60)
            meta.append(f"{hours:d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:d}:{seconds:02d}")
        if result.warnings:
            meta.append(legacy(result.warnings[0]))
        bind(self.download_page.media_meta, joined("  ·  ", meta))
        self.download_page.thumbnail.set_image_bytes(thumbnail_bytes)
        tracks = {track for entry in result.entries for track in entry.subtitles}
        self.download_page.advanced_options.set_tracks(tuple(sorted(tracks, key=lambda track: (track.source.value != "manual", track.language))))
        self.download_page.advanced_options.set_thumbnail_available(result.is_playlist or bool(result.thumbnail) or not result.entries)

        self.download_page.quality_combo.clear()
        best = QualityOption(None, intent=QualityIntent.BEST)
        choice(self.download_page.quality_combo, quality_text(best), best)
        heights = sorted({option.height for option in result.qualities if option.height is not None}, reverse=True)
        for height in heights:
            maximum = QualityOption(height, intent=QualityIntent.MAXIMUM)
            choice(self.download_page.quality_combo, quality_text(maximum), maximum)
        for option in result.qualities:
            if option.intent is QualityIntent.EXACT and option.height is not None:
                choice(self.download_page.quality_combo, quality_text(option), option)
        self._select_default_quality()
        self._sync_option_visibility()

        if result.is_playlist:
            self.download_page.playlist_card.show()
            blocked = sum(not entry.can_attempt for entry in result.entries)
            bind(self.download_page.playlist_title, m('Playlist · {0} öğe · {1} indirme dışı', len(result.entries), blocked))
            blocked_signals = self.download_page.playlist_table.blockSignals(True)
            self.download_page.playlist_table.setRowCount(len(result.entries))
            for row, entry in enumerate(result.entries):
                check_item = table_item(str(entry.position))
                check_item.setFlags(check_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                check_item.setCheckState(Qt.CheckState.Checked if entry.can_attempt else Qt.CheckState.Unchecked)
                self.download_page.playlist_table.setItem(row, 0, check_item)
                availability = {
                    EntryAvailability.PRIVATE: m("Özel video"),
                    EntryAvailability.DELETED: m("Silinmiş video"),
                    EntryAvailability.UNAVAILABLE: m("Erişilemiyor"),
                    EntryAvailability.RESTRICTED: m("Kısıtlı"),
                    EntryAvailability.UNKNOWN: m("Erişim bilinmiyor"),
                }.get(entry.availability)
                title = table_item(joined(" · ", (entry.title, availability)) if availability else entry.title)
                table_text(title, {
                    CapabilityEvidence.VERIFIED: m("Bu öğenin formatları doğrulandı"),
                    CapabilityEvidence.OBSERVED: m("Format bilgisi örnekten gözlemlendi"),
                    CapabilityEvidence.UNKNOWN: m("Bu öğenin kesin formatları indirme sırasında belirlenir"),
                }[entry.capability_status], tooltip=True)
                self.download_page.playlist_table.setItem(row, 1, title)
                self.download_page.playlist_table.setItem(row, 2, table_item(entry.uploader or "—"))
            self.download_page.playlist_table.blockSignals(blocked_signals)
            self._filter_playlist()
        else:
            self.download_page.playlist_card.hide()
        self._update_size_estimate()

    def _analysis_failed(self, exc) -> None:
        self.download_page.analyze_button.setEnabled(True)
        self.activity.progress.setRange(0, 100)
        self.activity.progress.setValue(0)
        bind(self.activity.progress_percent, "0%")
        classified = classify_error(exc)
        self.activity.set_status(m("Analiz başarısız"), "error")
        self.activity.set_item(legacy(classified.user_message))
        self.activity.set_detail()
        if self.desktop.hidden:
            self.activity.set_detail(classified.technical_message[:5000])
            return

        if classified.code is ErrorCode.JS_RUNTIME and os.name == "nt":
            self._ask_dependency_repair(
                {"Deno"},
                title=m("Deno gerekli"),
                message=(
                    m("YouTube bu video için JavaScript çözümlemesi gerektiriyor. "
                    "Deno otomatik olarak kurulup video yeniden analiz edilebilir.")
                ),
                retry_action="analyze",
                technical_detail=classified.technical_message,
            )
            return

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        bind(box, m("Video analiz edilemedi"), 'setWindowTitle')
        bind(box, legacy(classified.user_message))
        bind(box, classified.technical_message[:5000], 'setDetailedText')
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
            QMessageBox.warning(self, render(m("İndirilecek video yok")), render(m("Playlist içinde seçili bir video bulunamadı.")))
            return

        self._download_batch = DownloadBatch.begin(requests)
        self._launch_download_attempt(self._download_batch.plan(AttemptKind.INITIAL), title=self.analysis.title)

    def _request_for_url(self, url: str, config: EngineConfig) -> DownloadRequest:
        media_type = MediaType(self.download_page.media_type.currentData())
        quality = None if media_type is MediaType.AUDIO else (self.download_page.quality_combo.currentData() or self._default_quality())
        return DownloadRequest(
            url, self.save_path, media_type, video_profile=VideoProfile(self.download_page.profile_combo.currentData()),
            audio_format=AudioFormat(self.download_page.audio_combo.currentData()), browser_cookies=config.browser_cookies, quality=quality,
            allow_quality_fallback=bool(quality and quality.intent is QualityIntent.EXACT
                                        and self.download_page.quality_fallback.isChecked()),
            prefer_standalone=config.prefer_standalone,
            options=self.download_page.advanced_options.selection(),
        )

    def _selected_entries(self) -> tuple[QueueEntry, ...]:
        if not self.analysis.is_playlist:
            return (QueueEntry(1, self.analysis.source_url, self.analysis.title),)
        return tuple(QueueEntry(entry.position, entry.url, entry.title, not entry.can_attempt)
                     for row, entry in enumerate(self.analysis.entries)
                     if self.download_page.playlist_table.item(row, 0)
                     and self.download_page.playlist_table.item(row, 0).checkState() == Qt.CheckState.Checked)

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
        browser = self.download_page.cookies_combo.currentData()
        run_tasks = action in {"start", "start_all"}
        if action == "add":
            config = EngineConfig(browser, self.engine_page.standalone_option.isChecked())
            additions = tuple(QueueAddition(self._request_for_url(url, config))
                              for url in panel.input.toPlainText().splitlines() if url.strip())
            command = lambda _token, _report: store.add(additions)
        elif action == "selection" and self._analysis_auth_matches():
            entries = self._selected_entries()
            if not entries:
                self.activity.set_item(m("Oynatma listesinden en az bir öğe seçin."))
                return
            request = self._request_for_url(self.analysis.source_url, self._analysis_config)
            addition = QueueAddition(request, self.analysis.title, entries if self.analysis.is_playlist else ())
            command = lambda _token, _report: store.add((addition,))
        elif run_tasks and (task_id is not None or action == "start_all"):
            manager = QueueManager(store, self.analyzer, self.backend)
            command = lambda token, report: manager.run(task_id if action == "start" else None, browser, token, report)
            self.activity.begin(m("Kuyruk başlatılıyor…"))
        elif action == "recover":
            command = lambda token, _report: store.recover(token)
        elif action == "clear":
            command = lambda _token, _report: store.remove()
        elif action in {"open", "folder"}:
            output = panel.selected_output()
            if output is None:
                return
            path = output.parent if action == "folder" else output

            def command(token, _report):
                token.check()
                if not path.exists():
                    raise FileNotFoundError("Dosya veya klasör bulunamadı. Çıktı taşınmış olabilir.")
                return path
        elif task_id is not None and action in {"up", "down", "retry", "cancel", "remove"}:
            handlers = {"up": lambda: store.move(task_id, -1), "down": lambda: store.move(task_id, 1),
                        "retry": lambda: store.retry(task_id), "cancel": lambda: store.cancel_pending(task_id),
                        "remove": lambda: store.remove(task_id)}
            command = lambda _token, _report: handlers[action]()
        else:
            return
        if not run_tasks:
            self.activity.begin({"recover": m("Kuyruk denetleniyor…"), "open": m("Dosya denetleniyor…"),
                                 "folder": m("Klasör denetleniyor…")}.get(action, m("Kuyruk güncelleniyor…")))
        bind(panel.message, "")
        self._start_operation(OperationKind.DOWNLOAD, lambda operation_id, token: QueueWorker(
            store, command, operation_id, token, clear_input=action == "add", run_tasks=run_tasks,
            success_message="Seçim indirme kuyruğuna eklendi." if action == "selection" else "",
        ))

    def _refresh_visible_history(self, *, changed=False) -> None:
        if self.shell.current_page != "history":
            return
        self._history_pending |= changed
        if self._history_pending and self._can_start_operation():
            QTimer.singleShot(0, self._load_visible_history)

    def _load_visible_history(self) -> None:
        if self._history_pending and self.shell.current_page == "history" and self._can_start_operation():
            self._history_pending = False
            self._history_action("refresh")

    def _history_action(self, action: str, record_id: int | None = None, offset: int = 0) -> None:
        panel, service = self.history_panel, self.history
        if panel is None or service is None or not self._can_start_operation():
            return
        query, status, media = panel.search.text(), panel.status.currentData(), panel.media.currentData()
        status_text = m("Dosya denetleniyor…") if action in {"open", "folder"} else m("Geçmiş yükleniyor…")
        bind(panel.message, status_text)
        self.activity.begin(status_text)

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
        browser = self.download_page.cookies_combo.currentData()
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
            self.activity.set_detail(m("Yeniden denemek için özgün oturum seçimini geri yükleyin."))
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
                title=m("Medya bileşenleri gerekli"),
                message=m("Video ve ses işlemleri için FFmpeg ve FFprobe gerekiyor."),
                retry_action=attempt,
            )
            return

        requests = [item.request for item in attempt.items]
        self.download_page.download_button.setEnabled(False)
        self.download_page.analyze_button.setEnabled(False)
        self.activity.cancel_button.setEnabled(True)
        self.activity.progress.setRange(0, 100)
        self.activity.progress.setValue(0)
        bind(self.activity.progress_percent, "0%")
        self.activity.set_status(m("İndirme başlatılıyor…") if attempt.kind is AttemptKind.INITIAL else m("Yeniden deneniyor…"), "active")
        if len(requests) > 1:
            self.activity.set_item(m('{0} video indirme sırasına alındı', len(requests)))
        else:
            self.activity.set_item(title or m('{0}. öğe', attempt.items[0].position))
        self.activity.set_detail()

        source_url = self.analysis.source_url if self.analysis else ""
        playlist_title = self.analysis.title if self.analysis and self.analysis.is_playlist else ""
        self._start_operation(
            OperationKind.DOWNLOAD,
            lambda operation_id, token: DownloadWorker(self.backend, requests, operation_id, token, attempt=attempt,
                                                       history=self.history, source_url=source_url,
                                                       playlist_title=playlist_title),
        )

    def _download_progress(self, progress) -> None:
        self.activity.set_status(legacy(progress.status), "active")
        percent = progress.percent
        if percent is None or not isfinite(percent):
            self.activity.progress.setRange(0, 0)
            bind(self.activity.progress_percent, "…")
        else:
            percent = max(0, min(int(percent), 100))
            self.activity.progress.setRange(0, 100)
            self.activity.progress.setValue(percent)
            if progress.stage is ProgressStage.DOWNLOADING:
                estimate = "~" if progress.total_is_estimate else ""
                bind(self.activity.progress_percent, m('Aktarım {0}%{1}', estimate, percent))
            elif progress.stage is ProgressStage.CONVERTING:
                bind(self.activity.progress_percent, m('İşleme %{0}', percent))
            elif progress.stage is ProgressStage.COMPLETED:
                bind(self.activity.progress_percent, m("Öğe kaydedildi"))
            else:
                bind(self.activity.progress_percent, f"{percent}%")

        parts = []
        if progress.item_index and progress.item_count and progress.item_count > 1:
            parts.append(m('Öğe {0}/{1}', progress.item_index, progress.item_count))
        if progress.stream_index and progress.stream_count:
            parts.append(joined(" · ", (m("Akış {0}/{1}", progress.stream_index, progress.stream_count), legacy(progress.stream_kind))))
        if progress.downloaded_bytes is not None:
            amount = measure(progress.downloaded_bytes, "size")
            if progress.total_bytes is not None:
                estimate = "~" if progress.total_is_estimate else ""
                amount = m("{0} / {1}{2}", amount, estimate, measure(progress.total_bytes, "size"))
            parts.append(amount)
        speed = rate_text(progress.speed)
        if speed:
            parts.append(speed)
        if progress.eta:
            parts.append(m("{0} kaldı", legacy(progress.eta)))
        bind(self.activity.metrics, joined(" · ", (speed, m("{0} kaldı", legacy(progress.eta)) if progress.eta else "")))
        self.activity.set_detail(joined("  ·  ", parts) if parts else "")

    @staticmethod
    def _quality_result_lines(successes):
        lines = []
        for item in successes[:8]:
            report = item.quality_report
            transfer = {"resumed": m("Aktarım sürdürüldü"), "restarted": m("Aktarım baştan başladı")}.get(item.transfer_mode)
            if report is None:
                details = [value for value in (transfer, *map(legacy, item.advanced_summary)) if value]
                if details:
                    lines.append(joined(" — ", (redact_technical_detail(item.title), joined(" · ", details))))
                continue
            selection = report.selection
            details = [m("İstek: {0}", quality_text(selection.requested))]
            details.append(m("Kaynak: {0}", quality_text(selection.source)) if selection.source else m("Kaynak: ses"))
            if report.actual:
                details.append(m("Çıktı: {0}", quality_text(report.actual)))
            if report.output_audio_codec:
                details.append(m('Çıktı sesi: {0}', report.output_audio_codec.upper()))
            if report.processing:
                processing = {
                    **dict.fromkeys(("copy", "direct", "none"), m("Kaynak korundu")),
                    "remux": m("Kapsayıcı değişti"), "merge": m("Akışlar birleştirildi"),
                    "transcode": m("Dönüştürüldü"), "transcoded": m("Dönüştürüldü"), "audio_extract": m("Ses çıkarıldı"),
                }.get(report.processing, report.processing)
                details.append(processing)
            if selection.fallback_reason:
                details.append(m("Alternatif: {0}", legacy(selection.fallback_reason)))
            if transfer:
                details.append(transfer)
            details.extend(map(legacy, item.advanced_summary))
            lines.append(joined(" — ", (redact_technical_detail(item.title), joined(" · ", details))))
        if len(successes) > 8 and lines:
            lines.append(m('… ve {0} tamamlanan öğe', len(successes) - 8))
        return joined("\n", lines) if lines else ""

    def _download_finished(self, results, *, missing_committed: tuple[Path, ...] = ()) -> None:
        self.download_page.download_button.setEnabled(True)
        self.download_page.analyze_button.setEnabled(True)
        self.activity.cancel_button.setEnabled(False)
        self.activity.progress.setRange(0, 100)

        summary = summarize_results(results)
        successes = list(summary.successes)
        failures = list(summary.failures)
        cancelled = list(summary.cancelled)
        quality_details = self._quality_result_lines(successes)
        if missing_committed:
            names = ", ".join(path.name for path in missing_committed[:5])
            warning = m('Önceden kaydedilen {0} dosya artık bulunamıyor veya doğrulanamıyor: {1}', len(missing_committed), names)
            quality_details = joined("\n", (warning, quality_details))

        if not results:
            self.activity.set_status(m("İndirme başlatılamadı"), "error")
            self.activity.progress.setValue(0)
            bind(self.activity.progress_percent, "0%")
            self.activity.set_item(m("İndirilecek görev bulunamadı"))
            self.activity.set_detail()
            return

        if summary.state is BatchState.CANCELLED:
            self.activity.set_status(m("İndirme iptal edildi"), "warning")
            bind(self.activity.progress_percent, m("İptal"))
            if successes:
                self.activity.set_item(m('İptal edilmeden önce {0} dosya tamamlandı', len(successes)))
                self.activity.set_detail(str(self.save_path))
            else:
                self.activity.set_item(m("İşlem kullanıcı tarafından durduruldu"))
                self.activity.set_detail(m("Tamamlanmamış indirme daha sonra yeniden başlatılabilir."))
            return

        if summary.state is BatchState.COMPLETED:
            self.activity.set_status(m('Tamamlandı · {0} dosya', len(successes)), "success")
            self.activity.progress.setValue(100)
            bind(self.activity.progress_percent, "100%")
            if len(successes) == 1 and successes[0].output_path:
                self.activity.set_item(successes[0].output_path.name, tooltip=str(successes[0].output_path))
                self.activity.set_detail(quality_details or str(successes[0].output_path.parent))
                message = m("Dosya kaydedildi:\n{0}", successes[0].output_path)
            else:
                self.activity.set_item(m('{0} video başarıyla indirildi', len(successes)))
                self.activity.set_detail(quality_details or str(self.save_path))
                message = m('{0} video başarıyla indirildi.', len(successes))
            if quality_details:
                message = joined("\n\n", (message, quality_details))
            if not self.desktop.hidden:
                QMessageBox.information(self, render(m("İndirme tamamlandı")), render(message))
            return

        if summary.state is BatchState.PARTIAL:
            counts = [m('{0} başarılı', len(successes))]
            if failures:
                counts.append(m('{0} hata', len(failures)))
            if cancelled:
                counts.append(m('{0} iptal', len(cancelled)))
            self.activity.set_status(m("Kısmen tamamlandı · {0}", joined(", ", counts)), "warning")
            bind(self.activity.progress_percent, m("Kısmi"))
            self.activity.set_item(m("Tamamlanan dosyalar korundu"))
            if not failures:
                self.activity.set_detail(joined("\n", (m("{0} öğe iptal edildi", len(cancelled)), quality_details)))
                return
        else:
            self.activity.set_status(m("İndirme başarısız"), "error")
            self.activity.progress.setValue(0)
            bind(self.activity.progress_percent, "0%")
            self.activity.set_item(legacy(failures[0].error_message) or m("İndirme tamamlanamadı"))

        self.activity.set_detail(quality_details)
        if self.desktop.hidden:
            self.activity.set_detail(joined("\n", (quality_details, *(legacy(item.error_message) for item in failures[:8]))))
            return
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
                title=m("Deno gerekli"),
                message=legacy(js_failure.error_message) or m("Deno gerekli."),
                retry_action=self._download_batch.plan(AttemptKind.FAILED) if self._download_batch else None,
                technical_detail=js_failure.error_detail or "",
            )
            return

        error_lines = [m("• {0}: {1}", item.title, legacy(item.error_message) or item.error_code) for item in failures[:8]]
        if len(failures) > 8:
            error_lines.append(m("• … ve {0} hata daha", len(failures) - 8))
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        bind(box, m("İndirme sonucu"), 'setWindowTitle')
        bind(box, joined("\n", error_lines))
        details = "\n\n".join(item.error_detail or "" for item in failures if item.error_detail)
        if details:
            bind(box, redact_technical_detail(details), 'setDetailedText')
        box.exec()

    def _show_media_component_failure(self, result) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        bind(box, m("Video dönüştürülemedi"), 'setWindowTitle')
        bind(box, legacy(result.error_message) or m("FFmpeg/FFprobe işlemi tamamlanamadı."))
        bind(box, m("Bileşenleri otomatik olarak onarabilir veya aynı indirmeyi tekrar deneyebilirsiniz."), 'setInformativeText')
        if result.error_detail:
            bind(box, redact_technical_detail(result.error_detail), 'setDetailedText')
        repair_button = box.addButton(render(m("Bileşenleri Onar")), QMessageBox.ButtonRole.AcceptRole)
        retry_button = box.addButton(tr("Tekrar Dene"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(render(m("Kapat")), QMessageBox.ButtonRole.RejectRole)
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
        if active is None or active.terminal is not None or active.token.cancelled or self._closing:
            return
        active.token.cancel()
        if self.diagnostics:
            self.diagnostics.record(active.kind.value, "cancel_requested")
        self._sync_operation_controls()
        self.activity.set_status(m("İptal ediliyor…"), "warning")
        self.activity.clear_transfer()
        self.activity.set_detail(m("Etkin işlem durduruluyor; gömülü motorun yanıtı beklenebilir"))

    def _confirm_close_active_operation(self) -> bool:
        answer = QMessageBox.question(
            self, render(m("Etkin işlem var")),
            render(m("Etkin işlemi iptal edip uygulamayı kapatmak istiyor musunuz?\n"
            "İşlem güvenli şekilde durana kadar pencere açık kalacak.")),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def request_exit(self) -> None:
        if self._closing or self._close_prompt_open:
            return
        self._exit_requested = True
        if self.desktop.hidden:
            self.desktop.restore()
        if not self.close() and not self._closing:
            self._exit_requested = False

    def _accept_close(self, event) -> None:
        self._closing = True
        self._sync_operation_controls()
        self._save_geometry()
        self.desktop.shutdown()
        event.accept()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if not (self._exit_requested or self._closing or self._close_prompt_open) and self.desktop.can_hide():
            self._save_geometry()
            self.desktop.hide_window()
            event.ignore()
            return
        if self._active_operation is None and not self._close_prompt_open:
            self._accept_close(event)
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
                self.activity.set_detail(redact_technical_detail(exc))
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
            self._accept_close(event)
            return
        self.desktop.set_clipboard_enabled(False)
        if not active.token.cancelled:
            active.token.cancel()
            if self.diagnostics:
                self.diagnostics.record(active.kind.value, "cancel_requested")
        self._sync_operation_controls()
        self.activity.set_status(m("Kapatılıyor…"), "warning")
        self.activity.clear_transfer()
        self.activity.set_detail(m("Etkin işlemin ve sahip olunan kaynakların durması bekleniyor"))

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt API name
        if (watched is QApplication.instance() and event.type() == QEvent.Type.Quit
                and (self._active_operation is not None or self._close_prompt_open
                     or not self._closing and (self.isVisible() or self.desktop.hidden))):
            self.request_exit()  # Qt Quit uses the same explicit exit path as the menu and shortcut.
            return True
        return super().eventFilter(watched, event)


def run_app() -> int:
    if os.name == "nt":
        # Deno can create a hard link to itself when Node.js is absent. The
        # managed component store requires an independently owned executable.
        os.environ["DENO_DISABLE_NODE_SHIM"] = "1"
    app = QApplication.instance() or QApplication([])
    configure_application(app)
    directory = DependencyService.user_data_dir()
    window = MainWindow(QueueStore(directory / "queue.sqlite3"), SettingsStore(directory / "settings.ini"))
    window._apply_initial_window_size()
    window.show()
    QTimer.singleShot(0, lambda: window._refresh_components(startup=True))
    return app.exec()
