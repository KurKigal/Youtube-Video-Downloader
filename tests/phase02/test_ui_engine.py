from __future__ import annotations

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace
from threading import Event
from time import monotonic

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from youtube_downloader.core.batch import AttemptKind
from youtube_downloader.core.errors import ErrorCode
from youtube_downloader.core.models import (
    AnalysisResult, CapabilityEvidence, DownloadProgress, DownloadResult, EntryAvailability, FormatDecision,
    MediaEntry, ProgressStage, QualityIntent, QualityOption, QualityReport,
)
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.ui.main_window import MainWindow
from youtube_downloader.ui.workers import AnalysisWorker, OperationKind


def settled(app, view):
    deadline = monotonic() + 4
    while view._active_operation is not None and monotonic() < deadline:
        app.processEvents()
        QTest.qWait(2)
    assert view._active_operation is None


@pytest.fixture
def view(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(DependencyService, "check_all", lambda self: [])
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    window = MainWindow()
    window.save_path = tmp_path
    window.download_page.url_input.setText("https://www.youtube.com/watch?v=abcdefghijk")
    yield app, window
    if window._active_operation is not None:
        window._active_operation.token.cancel()
        settled(app, window)
    window.close()
    app.processEvents()


def test_eng003_selected_browser_is_shared_and_reanalysis_required_on_change(view, tmp_path):
    app, window = view
    analyzed = []
    requests = []

    def analyze(url, *, config, token):
        analyzed.append(config.browser_cookies)
        return AnalysisResult(url, "Synthetic", False, [], [])

    def download(request, report, *, token):
        requests.append(request)
        output = tmp_path / "committed.mp4"
        output.write_bytes(b"synthetic validated output")
        return DownloadResult(True, "Synthetic", output_path=output, output_validated=True)

    window.analyzer = SimpleNamespace(analyze=analyze)
    window.backend = SimpleNamespace(download=download)
    window.analyze_url()
    settled(app, window)
    assert analyzed == [None]

    window.download_page.cookies_combo.setCurrentIndex(window.download_page.cookies_combo.findData("firefox"))
    assert not window.download_page.download_button.isEnabled()
    window.start_download()
    assert requests == [] and window._active_operation is None

    window.analyze_url()
    settled(app, window)
    window.start_download()
    settled(app, window)
    assert analyzed == [None, "firefox"]
    assert len(requests) == 1 and requests[0].browser_cookies == "firefox"


def test_eng008_invalid_user_url_never_starts_worker(view, monkeypatch):
    _, window = view
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    window.download_page.url_input.setText("https://www.youtube.com.example.invalid/watch?v=abcdefghijk&token=synthetic-secret")
    window.analyze_url()
    assert window._active_operation is None
    assert len(warnings) == 1 and "synthetic-secret" not in warnings[0]


def test_eng004_sampled_playlist_rows_report_unavailable_item_without_engine_call(view, tmp_path):
    app, window = view
    url = "https://www.youtube.com/watch?v=abcdefghijk"
    sample = QualityOption(1080, 30, "SDR", "h264", "mp4", sampled=True)
    items = [
        MediaEntry("", "", "Unavailable", position=1, availability=EntryAvailability.DELETED),
        MediaEntry("abcdefghijk", url, "Sample", position=2, availability=EntryAvailability.AVAILABLE,
                   capability_status=CapabilityEvidence.VERIFIED),
        MediaEntry("abcdefghijk", url, "Duplicate", position=3, availability=EntryAvailability.UNKNOWN),
    ]
    window._analysis_finished(AnalysisResult("https://www.youtube.com/playlist?list=PL_test", "Synthetic playlist",
                                            True, items, [sample], sample_count=1), None)
    assert "1 indirme dışı" in window.download_page.playlist_title.text()
    assert "1 örnek isteği" in window.download_page.media_meta.text()
    assert window.download_page.playlist_table.item(0, 0).checkState() is Qt.CheckState.Unchecked
    assert window.download_page.playlist_table.item(2, 0).text() == "3"
    assert "Silinmiş" in window.download_page.playlist_table.item(0, 1).text()
    assert "kesin formatları" in window.download_page.playlist_table.item(2, 1).toolTip()
    window.download_page.playlist_table.item(0, 0).setCheckState(Qt.CheckState.Checked)

    calls = []

    def download(request, report, *, token):
        calls.append(request)
        output = tmp_path / f"committed{len(calls)}.mp4"
        output.write_bytes(b"synthetic validated output")
        return DownloadResult(True, "Synthetic", output_path=output, output_validated=True)

    window.backend = SimpleNamespace(download=download)
    window.start_download()
    settled(app, window)
    assert [item.url for item in calls] == [url, url]
    assert "2 başarılı" in window.activity.status_label.text() and "1 hata" in window.activity.status_label.text()


def test_eng005_exact_quality_fallback_requires_explicit_choice_and_reports_actual(view, tmp_path, monkeypatch):
    app, window = view
    url = "https://www.youtube.com/watch?v=abcdefghijk"
    exact = QualityOption(1080, 60, "HDR10", "vp9", "webm")
    source = QualityOption(720, 30, "SDR", "h264", "mp4")
    window._analysis_finished(AnalysisResult(url, "Synthetic", False, [], [exact]), None)
    assert window.download_page.quality_combo.itemData(0).intent is QualityIntent.BEST
    assert window.download_page.quality_combo.itemData(1).intent is QualityIntent.MAXIMUM
    window.download_page.quality_combo.setCurrentIndex(2)
    assert window.download_page.quality_combo.currentData() == exact
    assert not window.download_page.quality_fallback.isChecked()
    window.download_page.quality_fallback.setChecked(True)

    calls, notices = [], []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: notices.append(args[-1]))

    def download(request, report, *, token):
        calls.append(request)
        output = tmp_path / "committed.mp4"
        output.write_bytes(b"synthetic validated output")
        decision = FormatDecision(exact, source, "avc1", "mp4a", "Requested source unavailable", ("1",), False)
        return DownloadResult(True, "Synthetic", output_path=output, output_validated=True,
                              quality_report=QualityReport(decision, source, "aac", "remux"))

    window.backend = SimpleNamespace(download=download)
    window.start_download()
    settled(app, window)
    assert calls[0].quality == exact and calls[0].allow_quality_fallback
    assert "İstek: 1080p" in notices[0] and "Kaynak: 720p" in notices[0] and "Çıktı: 720p" in notices[0]
    assert "Alternatif" in notices[0] and "Kapsayıcı değişti" in notices[0]
    window.download_page.quality_combo.setCurrentIndex(1)
    window.download_page.quality_combo.setCurrentIndex(2)
    assert not window.download_page.quality_fallback.isChecked()


def test_eng006_ui_separates_transfer_measurements_from_processing_and_item_progress(view):
    _, window = view
    window._download_progress(DownloadProgress("İndiriliyor", 100, stage=ProgressStage.DOWNLOADING,
        downloaded_bytes=1024, total_bytes=1024, stream_index=1, stream_count=2, stream_kind="Video",
        item_index=2, item_count=3, total_is_estimate=True, speed="1 KiB/s", eta="00:03"))
    assert window.activity.progress_percent.text() == "Aktarım ~%100"
    assert "Öğe 2/3" in window.activity.progress_detail.text()
    assert "Akış 1/2" in window.activity.progress_detail.text() and "~1,0 KiB" in window.activity.progress_detail.text()

    window._download_progress(DownloadProgress("Akışlar birleştiriliyor", stage=ProgressStage.MERGING,
                                               item_index=2, item_count=3))
    assert window.activity.progress.minimum() == window.activity.progress.maximum() == 0
    assert window.activity.progress_percent.text() == "…" and "00:03" not in window.activity.progress_detail.text()
    window._download_progress(DownloadProgress("Çıktı doğrulanıyor", stage=ProgressStage.VALIDATING))
    assert window.activity.status_label.text() == "Çıktı doğrulanıyor" and window.activity.progress_percent.text() == "…"

    window._download_progress(DownloadProgress("Tamamlandı", 100, stage=ProgressStage.COMPLETED))
    assert window.activity.progress_percent.text() == "Öğe kaydedildi"


def test_eng007_retries_failed_and_cancelled_items_independently_and_preserves_snapshot(view, tmp_path):
    app, window = view
    duplicate_url = "https://www.youtube.com/watch?v=abcdefghijk"
    items = [MediaEntry("abcdefghijk", duplicate_url, f"Item {i}", position=i) for i in (2, 5, 8, 11)]
    playlist_url = "https://www.youtube.com/playlist?list=PL_test"
    analysis = AnalysisResult(playlist_url, "Playlist", True, items, [QualityOption(1080, 30)])
    browser_index = window.download_page.cookies_combo.findData("firefox")
    window.download_page.cookies_combo.setCurrentIndex(browser_index)
    window.download_page.url_input.setText(playlist_url)
    window.analyzer = SimpleNamespace(analyze=lambda url, *, config, token: analysis)
    window.analyze_url()
    settled(app, window)
    window.download_page.quality_combo.setCurrentIndex(1)
    calls, outcomes = [], ["commit", "fail", "fail", "cancel", "fail", "commit", "commit", "commit"]

    def download(request, report, *, token):
        calls.append(request)
        action = outcomes.pop(0)
        if action != "commit":
            code = ErrorCode.NETWORK if action == "fail" else ErrorCode.CANCELLED
            return DownloadResult(False, "Synthetic", error_code=code.value, error_message=action)
        output = tmp_path / f"committed-{len(calls)}.mp4"
        output.write_bytes(b"synthetic validated media")
        return DownloadResult(True, "Synthetic", output_path=output, output_validated=True)

    window.backend = SimpleNamespace(download=download)
    window.start_download()
    settled(app, window)
    original = window._download_batch
    assert len({request.recovery_key for request in calls}) == 4
    assert [item.position for item in original.items] == [2, 5, 8, 11]
    assert all(count in window.activity.status_label.text() for count in ("1 başarılı", "2 hata", "1 iptal"))
    assert window.activity.retry_failed_button.isEnabled() and window.activity.retry_cancelled_button.isEnabled()
    stale = original.plan(AttemptKind.FAILED)
    original_output = original.items[0].result.output_path
    window.save_path = tmp_path / "other target"
    window.download_page.quality_combo.setCurrentIndex(0)
    window.download_page.cookies_combo.setCurrentIndex(0)
    assert not window.activity.retry_failed_button.isEnabled() and not window.activity.retry_cancelled_button.isEnabled()
    window._launch_download_attempt(stale)
    assert window._active_operation is None and len(calls) == 4
    window.download_page.cookies_combo.setCurrentIndex(browser_index)
    window.activity.retry_failed_button.click()
    settled(app, window)
    assert calls[4:6] == calls[1:3] and calls[4].browser_cookies == "firefox"
    assert original_output.read_bytes() == b"synthetic validated media"
    window._launch_download_attempt(stale)
    assert window._active_operation is None and len(calls) == 6
    original_output.unlink()  # Simulates the fixture owner moving the committed result elsewhere.
    window.activity.retry_failed_button.click()
    settled(app, window)
    assert calls[6] == calls[1]
    assert "artık bulunamıyor" in window.activity.progress_detail.text()
    assert not window.activity.retry_failed_button.isEnabled() and window.activity.retry_cancelled_button.isEnabled()
    window.activity.retry_cancelled_button.click()
    settled(app, window)
    assert calls[7] == calls[3] and not outcomes
    assert window._download_batch.batch_id == original.batch_id
    assert window._download_batch.items[0].committed
    assert window._download_batch.items[0].result is original.items[0].result
    assert not original_output.exists()
    assert "artık bulunamıyor" in window.activity.progress_detail.text()
    assert not window.activity.retry_failed_button.isEnabled() and not window.activity.retry_cancelled_button.isEnabled()


def test_eng007_retry_is_rejected_while_another_operation_owns_window(view, tmp_path):
    app, window = view
    url = "https://www.youtube.com/watch?v=abcdefghijk"
    title = "Synthetic"
    result = AnalysisResult(url, title, False, [], [])
    window._analysis_finished(result, None)
    calls = []

    def download(request, report, *, token):
        calls.append(request)
        return DownloadResult(False, title, error_code=ErrorCode.NETWORK.value)

    window.backend = SimpleNamespace(download=download)
    window.start_download()
    settled(app, window)
    release = Event()

    def analyze(*args, **kwargs):
        release.wait(4)
        return result

    service = SimpleNamespace(analyze=analyze)
    try:
        assert window._start_operation(OperationKind.ANALYSIS,
            lambda operation_id, token: AnalysisWorker(service, url, operation_id, token))
        assert not window.activity.retry_failed_button.isEnabled()
        window._retry_download(AttemptKind.FAILED)
        assert len(calls) == 1 and window._active_operation.kind is OperationKind.ANALYSIS
    finally:
        release.set()
        settled(app, window)
