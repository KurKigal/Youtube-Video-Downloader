from __future__ import annotations

import os
from dataclasses import dataclass, replace
from math import isfinite
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QEvent, Qt, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMessageBox, QStyle, QTableWidgetItem

from youtube_downloader.core.batch import AttemptKind, DownloadAttempt, DownloadAttemptResult, DownloadBatch
from youtube_downloader.core.download_queue import QueueAddition, QueueEntry, TaskState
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
from youtube_downloader.ui.pages.download_page import DownloadPage
from youtube_downloader.ui.pages.engine_page import EnginePage
from youtube_downloader.ui.pages.settings_page import SettingsPage
from youtube_downloader.ui.shell import ActivityPanel, DesktopShell
from youtube_downloader.ui.themes import configure_application
from youtube_downloader.ui.workers import (
    AnalysisWorker, ComponentRepairOutcome, ComponentSnapshot, ComponentStatusOutcome, ComponentStatusWorker,
    DependencyRepairWorker, DownloadWorker,
    HistoryOutcome, HistoryWorker, OperationKind, OperationOutcome, OperationState, QueueOutcome, QueueWorker,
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
        self._history_pending = False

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
        self._can_rollback = False
        self.save_path = Path.home() / "Downloads"
        if not self.save_path.exists():
            self.save_path = Path.home()

        self._build_ui()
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
        self.settings_page.theme_changed.connect(lambda name: self.shell.set_theme(self, name))
        self.setCentralWidget(self.shell)
        self.shell.set_theme(self, "dark")
        self._sync_option_visibility()

    def _page_changed(self, page: str) -> None:
        self._history_pending = page == "history"
        if self._history_pending and not self._can_start_operation():
            self.history_panel.message.setText("Geçmiş etkin işlem tamamlandığında yenilenecek.")
        self._refresh_visible_history()

    def _apply_initial_window_size(self) -> None:
        screen = QApplication.primaryScreen()
        if not screen:
            self.resize(1180, 790)
            return
        available = screen.availableGeometry()
        title_height = self.style().pixelMetric(QStyle.PixelMetric.PM_TitleBarHeight)
        usable_width = max(1, available.width() - 16)
        usable_height = max(1, available.height() - title_height - 8)
        self.setMinimumSize(min(720, usable_width), min(560, usable_height))
        width = min(1180, usable_width, max(self.minimumWidth(), int(available.width() * 0.90)))
        height = min(790, usable_height, max(self.minimumHeight(), int(available.height() * 0.88)))
        self.resize(width, height)
        self.move(
            available.x() + max(0, (available.width() - width) // 2),
            available.y() + max(0, (available.height() - height) // 2),
        )

    def _apply_component_snapshot(self, snapshot: ComponentSnapshot) -> None:
        statuses = snapshot.statuses
        self._dependency_statuses = {item.name: item for item in statuses}
        self._can_rollback = snapshot.rollback
        self.engine_page.update_components(statuses)
        standalone = self._dependency_statuses.get("Bağımsız yt-dlp")
        if not (standalone and standalone.available):
            self.engine_page.standalone_option.setChecked(False)
        missing = [item.name for item in statuses if item.required and not item.available]
        if missing:
            caption = f"Eksik: {missing[0]}" if len(missing) == 1 else f"Eksik bileşenler ({len(missing)})"
            self.shell.set_readiness(caption, "warning", detail="Eksik bileşenler: " + ", ".join(missing))
        elif statuses:
            self.shell.set_readiness("Motor hazır", "ready")
        else:
            self.shell.set_readiness("Motor durumu bilinmiyor")

    def _refresh_components(self, *, startup=False) -> None:
        if not self._can_start_operation():
            return
        self.shell.set_readiness("Motor kontrol ediliyor…")
        self.engine_page.message.setText("Bileşen durumu kontrol ediliyor…")
        self.activity.begin("Bileşenler denetleniyor")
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
        self.download_page.url_input.setEnabled(idle)
        self.download_page.paste_button.setEnabled(idle)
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
            self.activity.metrics.clear()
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
            if self.queue_store is not None and not isinstance(worker, (QueueWorker, HistoryWorker, ComponentStatusWorker)):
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
            else:
                self.activity.clear_transfer()
                self.activity.set_detail()
                if progress.state is TaskState.ANALYZING:
                    self.activity.set_status("Kuyruk öğesi analiz ediliyor…", "active")
                elif progress.state is TaskState.DOWNLOADING:
                    self.activity.set_status("Kuyruk öğesi hazırlanıyor…", "active")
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
            if isinstance(outcome.payload, ComponentStatusOutcome):
                payload = outcome.payload
                self.activity.progress.setRange(0, 100)
                self.activity.progress.reset()
                if payload.snapshot is not None:
                    self._apply_component_snapshot(payload.snapshot)
                    self.activity.set_status("Etkin işlem yok")
                else:
                    self.shell.set_readiness("Motor durumu bilinmiyor", "warning")
                    self.engine_page.message.setText(payload.message)
                    if outcome.state is OperationState.CANCELLED:
                        self.activity.set_status("Bileşen denetimi iptal edildi", "warning")
                    else:
                        self.activity.set_status("Bileşen denetimi tamamlanmadı", "error")
                    self.activity.set_detail(payload.message)
                if payload.startup:
                    QTimer.singleShot(0, self._finish_startup)
            elif isinstance(outcome.payload, ComponentRepairOutcome):
                payload = outcome.payload
                if payload.snapshot is not None:
                    self._apply_component_snapshot(payload.snapshot)
                else:
                    self.shell.set_readiness("Motor durumunu yenileyin", "warning")
                    self.engine_page.message.setText(payload.status_error or "Durum yenilenemedi.")
                self._repair_finished(payload.result)
            elif isinstance(outcome.payload, HistoryOutcome) and self.history_panel is not None:
                payload = outcome.payload
                self.activity.set_status("Etkin işlem yok")
                if payload.page is not None:
                    self.history_panel.update_page(payload.page)
                if payload.message:
                    self.history_panel.message.setText(payload.message)
                if outcome.state is OperationState.CANCELLED:
                    self.history_panel.message.setText("Geçmiş işlemi iptal edildi.")
                    self.activity.set_status("Geçmiş işlemi iptal edildi", "warning")
                elif outcome.state is OperationState.FAILED:
                    self.activity.set_status("Geçmiş işlemi tamamlanamadı", "error")
                elif payload.target:
                    opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(payload.target)))
                    self.history_panel.message.setText("Açma isteği gönderildi." if opened else "Dosya veya klasör açılamadı.")
                    if not opened:
                        self.activity.set_status("Dosya veya klasör açılamadı", "warning")
            elif isinstance(outcome.payload, QueueOutcome) and self.queue_panel is not None:
                payload = outcome.payload
                if payload.tasks is not None:
                    self.queue_panel.update_tasks(payload.tasks)
                if payload.clear_input:
                    self.queue_panel.input.clear()
                self.queue_panel.message.setText(payload.message)
                if outcome.state is OperationState.CANCELLED:
                    self.activity.set_status("Kuyruk işlemi iptal edildi", "warning")
                elif outcome.state is OperationState.FAILED:
                    self.activity.set_status("Kuyruk işlemi tamamlanamadı", "error")
                else:
                    self.activity.set_status("Kuyruk çalışması sona erdi" if payload.ran_tasks else "Etkin işlem yok")
                if payload.message and not payload.ran_tasks and self.shell.current_page != "queue":
                    self.activity.set_item(payload.message)
                if payload.target and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(payload.target))):
                    self.queue_panel.message.setText("Dosya veya klasör açılamadı.")
                    self.activity.set_status("Dosya veya klasör açılamadı", "warning")
                if payload.ran_tasks:
                    self.activity.progress.setRange(0, 100)
                    self.activity.progress.setValue(0)
                    self.activity.progress_percent.clear()
                    self.activity.set_item("Öğe sonuçları indirme kuyruğunda gösteriliyor")
                    self.activity.set_detail(payload.message)
                    self._refresh_visible_history(changed=True)
            elif outcome.kind is OperationKind.DOWNLOAD:
                if isinstance(outcome.payload, DownloadAttemptResult):
                    completed = outcome.payload
                    batch = self._download_batch
                    if (batch is not None and batch.batch_id == completed.attempt.batch_id
                            and batch.revision == completed.attempt.revision + 1):
                        self._download_finished(list(batch.results), missing_committed=completed.missing_committed)
                        if completed.history_warning:
                            detail = self.activity.progress_detail.text()
                            self.activity.set_detail("\n".join(filter(None, (detail, completed.history_warning))))
                        self._refresh_visible_history(changed=True)
                elif outcome.error is not None:
                    error = classify_error(outcome.error)
                    self.activity.set_status("İndirme başarısız", "error")
                    self.activity.progress.setRange(0, 100)
                    self.activity.progress.setValue(0)
                    self.activity.progress_percent.setText("0%")
                    self.activity.set_item(error.user_message)
                    self.activity.set_detail(error.technical_message)
                else:
                    self._download_finished(list(outcome.payload or ()))
            elif outcome.state is OperationState.CANCELLED:
                self._retry_action_after_repair = None
                if outcome.kind is OperationKind.REPAIR:
                    self.shell.set_readiness("Motor durumunu yenileyin", "warning")
                self.activity.progress.setRange(0, 100)
                self.activity.progress_percent.setText("İptal")
                self.activity.set_status("İşlem iptal edildi", "warning")
                self.activity.set_item("İşlem durduruldu; kullanıcı dosyaları korundu")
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
            self.activity.set_status("Sonuç gösterilemedi", "error")
            self.activity.set_item(error.user_message)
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
        self.download_page.analyze_button.setEnabled(False)
        self.download_page.download_button.setEnabled(False)
        self.activity.cancel_button.setEnabled(False)
        self.shell.set_readiness("Bileşen işlemi sürüyor…", "warning")
        self.activity.set_status("Sistem bileşenleri hazırlanıyor", "active")
        self.activity.set_item("Güvenli indirme ve doğrulama başlatılıyor…")
        self.activity.set_detail("Bu işlem internet hızına göre birkaç dakika sürebilir.")
        self.activity.progress.setRange(0, 100)
        self.activity.progress.setValue(0)
        self.activity.progress_percent.setText("0%")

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
        self.activity.set_status(f"{progress.component} hazırlanıyor", "active")
        self.activity.set_item(progress.message)
        self.activity.progress.setValue(int(progress.percent))
        self.activity.progress_percent.setText(f"{int(progress.percent)}%")

    def _repair_finished(self, result) -> None:
        missing = any(item.required and not item.available for item in self._dependency_statuses.values())
        self.download_page.analyze_button.setEnabled(True)
        self.download_page.download_button.setEnabled(bool(self.analysis))
        self.activity.cancel_button.setEnabled(False)

        if result.success:
            if not result.installed and result.details:
                self.activity.set_status("Bileşen işlemi tamamlandı", "success")
                self.activity.set_item(redact_technical_detail(result.details))
                self.activity.set_detail()
                self.activity.progress.setValue(100)
                self.activity.progress_percent.setText("100%")
                return
            self.activity.set_status("Sistem bileşenleri hazır", "success")
            self.activity.set_item("Kurulum ve doğrulama tamamlandı")
            self.activity.progress.setValue(100)
            self.activity.progress_percent.setText("100%")
            installed = ", ".join(result.installed) or "Bileşenler"
            detail = redact_technical_detail(result.details) if result.details else ""
            self.activity.set_detail(f"Hazır: {installed}" + (f" · {detail[:240]}" if detail else ""))
            retry = self._retry_action_after_repair
            self._retry_action_after_repair = None
            if retry is not None:
                self._schedule_retry(retry, 150)
            elif not missing:
                QMessageBox.information(self, "Bileşenler hazır", "Gerekli sistem bileşenleri başarıyla kuruldu ve doğrulandı.")
            return

        self._retry_action_after_repair = None
        self.activity.set_status("Bileşen kurulumu tamamlanamadı", "error")
        self.activity.set_item("Bazı bileşenler kurulamadı")
        self.activity.set_detail(", ".join(result.failed))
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
        self.download_page.analyze_button.setEnabled(True)
        self.download_page.download_button.setEnabled(bool(self.analysis))
        self.activity.cancel_button.setEnabled(False)
        self.shell.set_readiness("Motor durumunu yenileyin", "warning")
        self.activity.set_status("Bileşen kurulumu başarısız", "error")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("Kurulum hatası")
        box.setText("Sistem bileşenleri kurulurken beklenmeyen bir hata oluştu.")
        box.setDetailedText(redact_technical_detail(exc))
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
        unknown = "Seçilen akış boyutu bilinmiyor."
        if not self.analysis:
            estimate_label.setText(unknown)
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
                estimate_label.setText(unknown)
                return
            estimates.append(estimate)
        if not estimates:
            estimate_label.setText(unknown)
            return
        amount = byte_label(sum(item.size for item in estimates))
        qualifier = "Kaynak boyutu" if all(item.exact for item in estimates) else "Tahmini kaynak boyutu"
        headroom = max(item.headroom for item in estimates)
        estimate_label.setText(f"{qualifier} · {amount}" + (f" · Ek işlem alanı ≈ {byte_label(headroom)}" if headroom else ""))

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
        self.download_page.playlist_range.setToolTip("Örnek: 2-8" if valid or not self.download_page.playlist_range.text().strip() else "Geçerli aralık girin, örneğin 2-8.")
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
        selected = QFileDialog.getExistingDirectory(self, "Kayıt klasörü", str(self.save_path))
        if selected:
            self.save_path = Path(selected)
            self.download_page.path_display.setText(str(self.save_path))
            self.download_page.path_display.setToolTip(str(self.save_path))

    def _analysis_auth_matches(self) -> bool:
        return (self.analysis is not None and self.download_page.cookies_combo.currentData() == self._analysis_config.browser_cookies
                and self.engine_page.standalone_option.isChecked() == self._analysis_config.prefer_standalone)

    def _authentication_changed(self) -> None:
        self._sync_operation_controls()
        if self.analysis is not None and self._can_start_operation():
            if not self._analysis_auth_matches():
                self.activity.set_status("Motor veya oturum seçimi değişti", "warning")
                self.activity.set_detail("İndirmeden önce bağlantıyı yeni ayarlarla analiz edin.")
            elif self.activity.status_label.text() == "Motor veya oturum seçimi değişti":
                self.activity.set_status("Analiz tamamlandı", "success")
                self.activity.set_detail()

    def analyze_url(self) -> None:
        if not self._can_start_operation():
            return
        url = self.download_page.url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "Bağlantı gerekli", "Önce bir YouTube bağlantısı gir.")
            return

        try:
            url = normalize_youtube_url(url).url
            config = EngineConfig(browser_cookies=self.download_page.cookies_combo.currentData(),
                                  prefer_standalone=self.engine_page.standalone_option.isChecked())
        except ValueError as exc:
            QMessageBox.warning(self, "Geçersiz bağlantı", redact_technical_detail(exc))
            return

        self.analysis = None
        self._analysis_config = config
        self.download_page.advanced_options.set_tracks(())
        self.download_page.advanced_options.set_thumbnail_available(True)
        self._download_batch = None
        self.download_page.analyze_button.setEnabled(False)
        self.download_page.download_button.setEnabled(False)
        self.activity.set_status("Video analiz ediliyor…", "active")
        self.activity.set_item("Formatlar ve video bilgileri kontrol ediliyor")
        self.activity.set_detail()
        self.activity.progress_percent.setText("…")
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
        self.activity.progress_percent.setText("0%")
        self.activity.set_status("Analiz tamamlandı", "success")
        self.activity.set_item(result.title)
        self.activity.set_detail()

        self.download_page.media_title.setText(result.title)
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
        self.download_page.media_meta.setText("  ·  ".join(meta))
        self.download_page.thumbnail.set_image_bytes(thumbnail_bytes)
        tracks = {track for entry in result.entries for track in entry.subtitles}
        self.download_page.advanced_options.set_tracks(tuple(sorted(tracks, key=lambda track: (track.source.value != "manual", track.language))))
        self.download_page.advanced_options.set_thumbnail_available(result.is_playlist or bool(result.thumbnail) or not result.entries)

        self.download_page.quality_combo.clear()
        best = QualityOption(None, intent=QualityIntent.BEST)
        self.download_page.quality_combo.addItem(best.label, best)
        heights = sorted({option.height for option in result.qualities if option.height is not None}, reverse=True)
        for height in heights:
            maximum = QualityOption(height, intent=QualityIntent.MAXIMUM)
            self.download_page.quality_combo.addItem(maximum.label, maximum)
        for option in result.qualities:
            if option.intent is QualityIntent.EXACT and option.height is not None:
                self.download_page.quality_combo.addItem(option.label, option)
        self._sync_option_visibility()

        if result.is_playlist:
            self.download_page.playlist_card.show()
            blocked = sum(not entry.can_attempt for entry in result.entries)
            self.download_page.playlist_title.setText(f"Playlist · {len(result.entries)} öğe · {blocked} indirme dışı")
            blocked_signals = self.download_page.playlist_table.blockSignals(True)
            self.download_page.playlist_table.setRowCount(len(result.entries))
            for row, entry in enumerate(result.entries):
                check_item = QTableWidgetItem(str(entry.position))
                check_item.setFlags(check_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                check_item.setCheckState(Qt.CheckState.Checked if entry.can_attempt else Qt.CheckState.Unchecked)
                self.download_page.playlist_table.setItem(row, 0, check_item)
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
                self.download_page.playlist_table.setItem(row, 1, title)
                self.download_page.playlist_table.setItem(row, 2, QTableWidgetItem(entry.uploader or "—"))
            self.download_page.playlist_table.blockSignals(blocked_signals)
            self._filter_playlist()
        else:
            self.download_page.playlist_card.hide()
        self._update_size_estimate()

    def _analysis_failed(self, exc) -> None:
        self.download_page.analyze_button.setEnabled(True)
        self.activity.progress.setRange(0, 100)
        self.activity.progress.setValue(0)
        self.activity.progress_percent.setText("0%")
        classified = classify_error(exc)
        self.activity.set_status("Analiz başarısız", "error")
        self.activity.set_item(classified.user_message)
        self.activity.set_detail()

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
        media_type = MediaType(self.download_page.media_type.currentData())
        quality = None if media_type is MediaType.AUDIO else self.download_page.quality_combo.currentData()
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
                self.activity.set_item("Oynatma listesinden en az bir öğe seçin.")
                return
            request = self._request_for_url(self.analysis.source_url, self._analysis_config)
            addition = QueueAddition(request, self.analysis.title, entries if self.analysis.is_playlist else ())
            command = lambda _token, _report: store.add((addition,))
        elif run_tasks and (task_id is not None or action == "start_all"):
            manager = QueueManager(store, self.analyzer, self.backend)
            command = lambda token, report: manager.run(task_id if action == "start" else None, browser, token, report)
            self.activity.begin("Kuyruk başlatılıyor…")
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
            self.activity.begin({"recover": "Kuyruk denetleniyor…", "open": "Dosya denetleniyor…",
                                 "folder": "Klasör denetleniyor…"}.get(action, "Kuyruk güncelleniyor…"))
        panel.message.clear()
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
        status_text = "Dosya denetleniyor…" if action in {"open", "folder"} else "Geçmiş yükleniyor…"
        panel.message.setText(status_text)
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
            self.activity.set_detail("Yeniden denemek için özgün oturum seçimini geri yükleyin.")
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
        self.download_page.download_button.setEnabled(False)
        self.download_page.analyze_button.setEnabled(False)
        self.activity.cancel_button.setEnabled(True)
        self.activity.progress.setRange(0, 100)
        self.activity.progress.setValue(0)
        self.activity.progress_percent.setText("0%")
        self.activity.set_status("İndirme başlatılıyor…" if attempt.kind is AttemptKind.INITIAL else "Yeniden deneniyor…", "active")
        if len(requests) > 1:
            self.activity.set_item(f"{len(requests)} video indirme sırasına alındı")
        else:
            self.activity.set_item(title or f"{attempt.items[0].position}. öğe")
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
        self.activity.set_status(progress.status, "active")
        percent = progress.percent
        if percent is None or not isfinite(percent):
            self.activity.progress.setRange(0, 0)
            self.activity.progress_percent.setText("…")
        else:
            percent = max(0, min(int(percent), 100))
            self.activity.progress.setRange(0, 100)
            self.activity.progress.setValue(percent)
            if progress.stage is ProgressStage.DOWNLOADING:
                estimate = "~" if progress.total_is_estimate else ""
                self.activity.progress_percent.setText(f"Aktarım {estimate}%{percent}")
            elif progress.stage is ProgressStage.CONVERTING:
                self.activity.progress_percent.setText(f"İşleme %{percent}")
            elif progress.stage is ProgressStage.COMPLETED:
                self.activity.progress_percent.setText("Öğe kaydedildi")
            else:
                self.activity.progress_percent.setText(f"{percent}%")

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
        self.activity.metrics.setText(" · ".join(filter(None, (progress.speed, f"{progress.eta} kaldı" if progress.eta else ""))))
        self.activity.set_detail("  ·  ".join(parts))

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
            warning = f"Önceden kaydedilen {len(missing_committed)} dosya artık bulunamıyor veya doğrulanamıyor: {names}"
            quality_details = "\n".join(filter(None, (warning, quality_details)))

        if not results:
            self.activity.set_status("İndirme başlatılamadı", "error")
            self.activity.progress.setValue(0)
            self.activity.progress_percent.setText("0%")
            self.activity.set_item("İndirilecek görev bulunamadı")
            self.activity.set_detail()
            return

        if summary.state is BatchState.CANCELLED:
            self.activity.set_status("İndirme iptal edildi", "warning")
            self.activity.progress_percent.setText("İptal")
            if successes:
                self.activity.set_item(f"İptal edilmeden önce {len(successes)} dosya tamamlandı")
                self.activity.set_detail(str(self.save_path))
            else:
                self.activity.set_item("İşlem kullanıcı tarafından durduruldu")
                self.activity.set_detail("Tamamlanmamış indirme daha sonra yeniden başlatılabilir.")
            return

        if summary.state is BatchState.COMPLETED:
            self.activity.set_status(f"Tamamlandı · {len(successes)} dosya", "success")
            self.activity.progress.setValue(100)
            self.activity.progress_percent.setText("100%")
            if len(successes) == 1 and successes[0].output_path:
                self.activity.set_item(successes[0].output_path.name, tooltip=str(successes[0].output_path))
                self.activity.set_detail(quality_details or str(successes[0].output_path.parent))
                message = f"Dosya kaydedildi:\n{successes[0].output_path}"
            else:
                self.activity.set_item(f"{len(successes)} video başarıyla indirildi")
                self.activity.set_detail(quality_details or str(self.save_path))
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
            self.activity.set_status("Kısmen tamamlandı · " + ", ".join(counts), "warning")
            self.activity.progress_percent.setText("Kısmi")
            self.activity.set_item("Tamamlanan dosyalar korundu")
            if not failures:
                self.activity.set_detail("\n".join(filter(None, (f"{len(cancelled)} öğe iptal edildi", quality_details))))
                return
        else:
            self.activity.set_status("İndirme başarısız", "error")
            self.activity.progress.setValue(0)
            self.activity.progress_percent.setText("0%")
            self.activity.set_item(failures[0].error_message or "İndirme tamamlanamadı")

        self.activity.set_detail(quality_details)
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
        self.activity.set_status("İptal ediliyor…", "warning")
        self.activity.clear_transfer()
        self.activity.set_detail("Etkin işlem durduruluyor; gömülü motorun yanıtı beklenebilir")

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
            self._sync_operation_controls()
            event.accept()
            return
        active.token.cancel()
        self._sync_operation_controls()
        self.activity.set_status("Kapatılıyor…", "warning")
        self.activity.clear_transfer()
        self.activity.set_detail("Etkin işlemin ve sahip olunan kaynakların durması bekleniyor")

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt API name
        if (watched is QApplication.instance() and event.type() == QEvent.Type.Quit
                and (self._active_operation is not None or self._close_prompt_open)):
            self.close()  # normal QApplication.quit must use the same deferred-close path
            return True
        return super().eventFilter(watched, event)


def run_app() -> int:
    app = QApplication.instance() or QApplication([])
    configure_application(app)
    window = MainWindow(QueueStore(DependencyService.user_data_dir() / "queue.sqlite3"))
    window._apply_initial_window_size()
    window.show()
    QTimer.singleShot(0, lambda: window._refresh_components(startup=True))
    return app.exec()
