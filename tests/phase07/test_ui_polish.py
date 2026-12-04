from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel

from youtube_downloader.core.download_queue import QueueTask, TaskState
from youtube_downloader.core.models import AudioFormat, DownloadProgress, DownloadRequest, MediaType, ProgressStage
from youtube_downloader.core.urls import URLIntent
from youtube_downloader.services.dependencies import DependencyStatus
from youtube_downloader.services.history import Availability, HISTORY_PAGE_SIZE, HistoryPage
from youtube_downloader.services.queue_manager import QueueProgress
from youtube_downloader.services.queue_store import QueueStore
from youtube_downloader.ui.advanced_options import AdvancedOptionsPanel
from youtube_downloader.ui.components import STATUS_TONE, TRANSFER_PERCENT
from youtube_downloader.ui.history_panel import HistoryPanel
from youtube_downloader.ui.localization import set_locale
from youtube_downloader.ui.main_window import MainWindow
from youtube_downloader.ui.pages.engine_page import EnginePage
from youtube_downloader.ui.queue_panel import QueuePanel
from youtube_downloader.ui.themes import apply_theme, configure_application
from youtube_downloader.ui.workers import ComponentSnapshot, HistoryOutcome, OperationKind, OperationOutcome, OperationState


@pytest.fixture
def app():
    app = QApplication.instance() or QApplication([])
    configure_application(app)
    set_locale("tr")
    return app


def test_component_table_keeps_banner_but_shows_short_version(app):
    page = EnginePage()
    banner = "ffmpeg version 9.0.1-essentials_build-www.gyan.dev Copyright (c) FFmpeg"
    component = DependencyStatus("FFmpeg", True, banner, "C:/Media/ffmpeg.exe", source="Harici")
    page.update_components((component, DependencyStatus("Deno", False, hint="Kurulum gerekli"),
                            DependencyStatus("Deno", True, "deno 2.4.1 (stable, release)", source="Yönetilen")))
    assert page.table.item(0, 1).text() == "9.0.1"
    assert banner in page.table.item(0, 1).toolTip()
    assert component.path in page.table.item(0, 3).toolTip()
    assert page.table.item(1, 3).text() == "Kullanılamıyor"
    assert page.table.item(1, 3).data(STATUS_TONE) == "warning"
    assert page.table.item(2, 1).text() == "2.4.1"
    actions = []
    page.action_requested.connect(actions.append)
    page.set_admission(True, repair=True, rollback=True)
    for key in ("refresh", "check-engine", "yt-dlp", "FFmpeg", "Deno", "rollback"):
        page.buttons[key].click()
    page.set_admission(False, repair=True, rollback=True)
    page.buttons["rollback"].click()
    assert actions == ["refresh", "check-engine", "yt-dlp", "FFmpeg", "Deno", "rollback"]


def test_queue_indicators_keep_live_metrics_and_drop_stale_transfer(app, tmp_path):
    requests = []
    panel = QueuePanel(lambda action, task_id: requests.append((action, task_id)))
    request = DownloadRequest("https://youtu.be/abcdefghijk", tmp_path, MediaType.VIDEO)
    panel.update_tasks((QueueTask("a", "Fixture", URLIntent.VIDEO, request, TaskState.QUEUED, 1, None, (), False, None),))
    row = panel.rows["a"]
    panel.tree.setCurrentItem(row)
    panel.buttons["start"].click()
    assert requests == [("start", "a")]
    panel.set_admission(False, cancel=True, selection=False)
    assert panel.buttons["cancel"].isEnabled() and not panel.buttons["remove"].isEnabled()

    transfer = DownloadProgress("Aktarım", 37, "3 MiB/sn", "12 sn", stage=ProgressStage.DOWNLOADING)
    panel.update_progress(QueueProgress("a", 2, TaskState.DOWNLOADING, transfer))
    assert row.data(2, STATUS_TONE) == "accent"
    assert row.data(3, TRANSFER_PERCENT) == 37
    assert row.text(3) == "%37 · 3 MiB/sn · 12 sn"
    panel.resize(850, 500)
    panel.show()
    for variant in ("light", "dark"):
        apply_theme(panel, variant)
        app.processEvents()
        assert not panel.grab().isNull()
    panel.update_progress(QueueProgress("a", 3, TaskState.PROCESSING,
                                        DownloadProgress("Doğrulanıyor", stage=ProgressStage.VALIDATING)))
    panel.update_progress(QueueProgress("a", 2, TaskState.DOWNLOADING, transfer))
    assert row.data(3, TRANSFER_PERCENT) is None and row.text(3) == "Doğrulanıyor"
    panel.update_progress(QueueProgress("a", 4, TaskState.COMPLETED))
    assert row.text(2) == "Tamamlandı" and row.data(2, STATUS_TONE) == "success" and row.text(3) == ""
    panel.close()


def test_history_sizes_and_pagination_action_groups(app):
    dispatched = []
    page = HistoryPanel(lambda *action: dispatched.append(action))
    page.resize(630, 450)
    page.show()
    record = {"id": 1, "ended_at": "2026-12-04T12:30:00+03:00", "status": "completed", "partial": False,
              "position": None, "title": "İstanbul · 長いタイトル", "format": "mp4", "actual": "720p",
              "size": 1023 * 1024 * 1024, "availability": Availability.AVAILABLE, "playlist_title": "",
              "url": "https://youtu.be/abcdefghijk", "requested": "720p", "error": None,
              "output": str(Path("C:/Media/video.mp4")), "companions": None}
    page.update_page(HistoryPage((record,), HISTORY_PAGE_SIZE, True))
    page.table.selectRow(0)
    app.processEvents()
    size = page.table.item(0, 5)
    assert page.table.columnWidth(5) >= page.table.fontMetrics().horizontalAdvance(size.text()) + 12
    assert size.toolTip() == size.text() and page.table.item(0, 2).data(STATUS_TONE) == "success"
    page.buttons["next"].click()
    page.buttons["open"].click()
    assert dispatched == [("next", 1, HISTORY_PAGE_SIZE * 2), ("open", 1, HISTORY_PAGE_SIZE)]
    page.close()


def test_advanced_groups_keep_contextual_visibility(app):
    panel = AdvancedOptionsPanel()
    panel.show()
    assert not panel.fields.isVisible()
    panel.toggle.click()
    assert panel.fields.isVisible()
    assert {label.text() for label in panel.fields.findChildren(QLabel) if label.objectName() == "GroupLabel"} == {
        "Altyazılar", "Dosya adlandırma", "Aktarım ayarları", "Ek çıktılar",
    }
    assert not panel.bitrate.isVisible() and not panel.subtitle_mode.isVisible()
    panel.set_context(MediaType.AUDIO, AudioFormat.MP3)
    assert panel.bitrate.isVisible()
    panel.set_context(MediaType.AUDIO, AudioFormat.WAV)
    assert not panel.bitrate.isVisible() and not panel.metadata.isVisible()
    panel.close()


def test_activity_and_compact_warning_describe_current_work(app, tmp_path, monkeypatch):
    window = MainWindow(QueueStore(tmp_path / "queue.sqlite3"))
    window.resize(720, 560)
    window.show()
    app.processEvents()
    window._apply_component_snapshot(ComponentSnapshot((DependencyStatus("Deno", False), DependencyStatus("FFprobe", False))))
    assert window.shell.readiness.text() == "!"
    assert "Deno, FFprobe" in window.shell.readiness.toolTip() == window.shell.readiness.accessibleName()
    assert window.shell.readiness.focusPolicy() == Qt.FocusPolicy.TabFocus

    window.activity.set_item("Eski çıktı.mp4")
    window.activity.set_detail("Önceki aktarım")
    window.activity.metrics.setText("5 MiB/sn")
    monkeypatch.setattr(window, "_start_operation", lambda *_: True)
    window._history_action("refresh")
    assert window.activity.status_label.property("state") == "active"
    assert window.activity.status_label.text() == "Geçmiş yükleniyor…"
    assert not window.activity.progress_item.text() and not window.activity.progress_detail.text()
    assert not window.activity.metrics.text() and not window.activity.progress_item.toolTip()
    window._present_operation_outcome(OperationOutcome("fixture", OperationKind.DOWNLOAD, OperationState.CANCELLED,
                                                       HistoryOutcome()))
    assert window.activity.status_label.property("state") == "warning"
    assert "iptal" in window.activity.status_label.text()
    window.close()
