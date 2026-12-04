"""STAB-001/002/004: real Qt event delivery, bounded test workers, no network.

Migrates the two Phase-00 lifecycle reproductions to the intended safe contract.
Component transaction reproductions are migrated separately by DEP-001 tests.
"""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QThread, Qt, Slot, qInstallMessageHandler
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from youtube_downloader.core.models import (
    AnalysisResult, DownloadProgress, DownloadRequest, DownloadResult, MediaType,
)
from youtube_downloader.core.operation import CancellationToken
from youtube_downloader.core.results import BatchState, summarize_results
from youtube_downloader.services.dependencies import DependencyService
import youtube_downloader.ui.main_window as window_module
from youtube_downloader.ui.main_window import MainWindow
from youtube_downloader.ui.workers import (
    AnalysisWorker, DependencyRepairWorker, DownloadWorker,
    OperationKind, OperationOutcome, OperationState,
)


def analysis_result():
    return AnalysisResult("https://www.youtube.com/watch?v=abcdefghijk", "Synthetic media", False, [], [])


def request_for(tmp_path):
    return DownloadRequest("https://example.invalid/media", tmp_path, MediaType.VIDEO)


def completed_result(tmp_path, name="complete.mp4"):
    path = tmp_path / name
    path.write_bytes(b"synthetic validated fixture")
    return DownloadResult(True, "Synthetic", output_path=path, output_validated=True)


def pump_until(app, predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        app.processEvents()
        QTest.qWait(2)
    app.processEvents()
    assert predicate(), "bounded Qt condition did not settle"


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    previous = instance.quitOnLastWindowClosed()
    instance.setQuitOnLastWindowClosed(False)
    yield instance
    instance.setQuitOnLastWindowClosed(previous)


@pytest.fixture
def window(app, monkeypatch, tmp_path):
    monkeypatch.setattr(DependencyService, "check_all", lambda self: [])
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **kw: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    messages = []
    previous_handler = qInstallMessageHandler(lambda kind, context, message: messages.append(message))
    view = MainWindow()
    view.save_path = tmp_path
    view.download_page.path_display.setText(str(tmp_path))
    view._confirm_close_active_operation = lambda: True
    view.download_page.url_input.setText("https://www.youtube.com/watch?v=abcdefghijk")
    view.show()
    app.processEvents()
    yield view
    for service in (view.analyzer, view.backend, view.repair_service):
        release = getattr(service, "release", None)
        if release is not None:
            release.set()
    if view._active_operation is not None:
        view._active_operation.token.cancel()
        pump_until(app, lambda: view._active_operation is None)
    view.close()
    app.processEvents()
    qInstallMessageHandler(previous_handler)
    assert not any("Destroyed while thread" in message for message in messages)


@pytest.mark.parametrize("kind", list(OperationKind))
def test_stab004_unexpected_service_exception_emits_one_terminal(kind, tmp_path):
    """Old test expected no signal; the same injected error must now settle once."""
    def fail(*args, **kwargs):
        raise PermissionError("synthetic inaccessible output directory")

    token = CancellationToken()
    if kind is OperationKind.ANALYSIS:
        worker = AnalysisWorker(SimpleNamespace(analyze=fail), "synthetic", "operation", token)
    elif kind is OperationKind.DOWNLOAD:
        worker = DownloadWorker(SimpleNamespace(download=fail), [request_for(tmp_path)], "operation", token)
    else:
        worker = DependencyRepairWorker(SimpleNamespace(repair=fail), {"Deno"}, "operation", token)
    spy = QSignalSpy(worker.terminal)
    worker.run()
    worker.run()  # accidental repeat dispatch cannot duplicate terminal/work
    assert spy.count() == 1
    assert spy.at(0)[0].state is OperationState.FAILED
    assert worker.outcome.operation_id == "operation"


@pytest.mark.parametrize("kind", list(OperationKind))
def test_stab004_real_thread_exception_has_one_terminal_and_stops(kind, app, tmp_path):
    def fail(*args, **kwargs):
        raise PermissionError("synthetic service setup failure")

    token = CancellationToken()
    if kind is OperationKind.ANALYSIS:
        worker = AnalysisWorker(SimpleNamespace(analyze=fail), "synthetic", "thread-operation", token)
    elif kind is OperationKind.DOWNLOAD:
        worker = DownloadWorker(SimpleNamespace(download=fail), [request_for(tmp_path)], "thread-operation", token)
    else:
        worker = DependencyRepairWorker(SimpleNamespace(repair=fail), {"Deno"}, "thread-operation", token)
    thread = QThread()
    worker.moveToThread(thread)
    spy = QSignalSpy(worker.terminal)
    thread.started.connect(worker.run, Qt.ConnectionType.DirectConnection)
    worker.terminal.connect(thread.quit, Qt.ConnectionType.DirectConnection)
    thread.finished.connect(worker.deleteLater)
    thread.start()
    pump_until(app, lambda: thread.wait(0))
    assert spy.count() == 1
    assert worker.outcome.state is OperationState.FAILED
    thread.deleteLater()


@pytest.mark.parametrize("kind", list(OperationKind))
def test_stab002_cancel_before_worker_start_has_one_cancelled_terminal(kind, tmp_path):
    def forbidden(*args, **kwargs):
        raise AssertionError("cancelled operation started expensive service work")

    token = CancellationToken()
    token.cancel()
    if kind is OperationKind.ANALYSIS:
        worker = AnalysisWorker(SimpleNamespace(analyze=forbidden), "synthetic", "operation", token)
    elif kind is OperationKind.DOWNLOAD:
        worker = DownloadWorker(SimpleNamespace(download=forbidden), [request_for(tmp_path)], "operation", token)
    else:
        worker = DependencyRepairWorker(SimpleNamespace(repair=forbidden), {"Deno"}, "operation", token)
    spy = QSignalSpy(worker.terminal)
    worker.run()
    assert spy.count() == 1
    assert worker.outcome.state is OperationState.CANCELLED


def test_stab002_late_cancel_preserves_committed_child_and_cancels_unstarted(tmp_path):
    token = CancellationToken()
    result = completed_result(tmp_path)
    calls = []

    def download(request, report, *, token):
        calls.append(request)
        token.cancel()  # completion already committed by this test backend
        return result

    requests = [request_for(tmp_path), request_for(tmp_path)]
    worker = DownloadWorker(SimpleNamespace(download=download), requests, "operation", token)
    worker.run()
    assert len(calls) == 1
    assert worker.outcome.state is OperationState.CANCELLED
    assert worker.outcome.payload[0] is result
    assert worker.outcome.payload[1].error_code == "cancelled"
    summary = summarize_results(list(worker.outcome.payload))
    assert summary.state is BatchState.PARTIAL
    assert len(summary.successes) == len(summary.cancelled) == 1


def test_stab002_cancel_after_last_committed_item_does_not_reclassify_success(tmp_path):
    token = CancellationToken()
    result = completed_result(tmp_path)

    def download(request, report, *, token):
        token.cancel()
        return result

    worker = DownloadWorker(SimpleNamespace(download=download), [request_for(tmp_path)], "operation", token)
    worker.run()
    assert worker.outcome.state is OperationState.COMPLETED
    assert worker.outcome.payload == (result,)


def test_eng001_empty_worker_is_failed_not_completed():
    worker = DownloadWorker(SimpleNamespace(), [], "operation", CancellationToken())
    spy = QSignalSpy(worker.terminal)
    worker.run()
    assert spy.count() == 1
    assert worker.outcome.state is OperationState.FAILED


class BlockingService:
    """Simulates embedded third-party work with controlled release, no real IO."""
    def __init__(self, kind, tmp_path, cooperative=True):
        self.kind = kind
        self.tmp_path = tmp_path
        self.cooperative = cooperative
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls = 0
        self.execution_thread = None

    def _work(self, token):
        self.calls += 1
        self.execution_thread = QThread.currentThread()
        self.started.set()
        while not self.release.wait(0.005):
            if self.cooperative:
                token.check()
        token.check()

    def analyze(self, url, *, config, token):
        self._work(token)
        return analysis_result()

    def download(self, request, report, *, token):
        self._work(token)
        return completed_result(self.tmp_path)

    def repair(self, components, report, *, token):
        self._work(token)
        return SimpleNamespace(success=True, installed=("Deno",), failed=(), details="")


def start_blocked(window, kind, tmp_path, cooperative=True):
    service = BlockingService(kind, tmp_path, cooperative)
    if kind is OperationKind.ANALYSIS:
        window.analyzer = service
        window.analyze_url()
    elif kind is OperationKind.DOWNLOAD:
        window.backend = service
        window.analysis = analysis_result()
        window.start_download()
    else:
        window.repair_service = service
        window._start_dependency_repair({"Deno"})
    return service


@pytest.mark.parametrize("kind", list(OperationKind))
def test_stab001_conflicting_entry_points_reject_while_thread_owned(window, app, tmp_path, kind):
    service = start_blocked(window, kind, tmp_path)
    pump_until(app, service.started.is_set)
    active = window._active_operation
    for _ in range(3):
        window.analyze_url()
        window.start_download()
        window._start_dependency_repair({"Deno"}, retry_action="download")
        window.download_page.url_input.returnPressed.emit()
    app.processEvents()
    assert window._active_operation is active
    assert service.calls == 1
    assert service.execution_thread is not app.thread()
    assert not window.download_page.analyze_button.isEnabled()
    assert not window.download_page.download_button.isEnabled()
    window.cancel_download()
    window.cancel_download()
    pump_until(app, lambda: window._active_operation is None)


def test_stab001_repeated_enter_does_not_start_second_analysis(window, app, tmp_path):
    service = BlockingService(OperationKind.ANALYSIS, tmp_path)
    window.analyzer = service
    window.download_page.url_input.setFocus()
    QTest.keyClick(window.download_page.url_input, Qt.Key.Key_Return)
    pump_until(app, service.started.is_set)
    for _ in range(5):
        window.download_page.url_input.returnPressed.emit()
        window.analyze_url()
    assert service.calls == 1
    window.cancel_download()
    pump_until(app, lambda: window._active_operation is None)


def test_stab004_real_qthread_exception_settles_and_releases_registry(window, app):
    def fail(*args, **kwargs):
        raise FileNotFoundError("synthetic dependency discovery failure")
    window.analyzer = SimpleNamespace(analyze=fail)
    window.analyze_url()
    pump_until(app, lambda: window._active_operation is None)
    assert window._last_operation_outcome.state is OperationState.FAILED
    assert not any(thread.isRunning() for thread in window.findChildren(QThread))
    assert window.download_page.analyze_button.isEnabled()


def test_finished_thread_releases_registry_without_queued_delivery(window, app, tmp_path):
    service = start_blocked(window, OperationKind.ANALYSIS, tmp_path)
    pump_until(app, service.started.is_set)
    active = window._active_operation
    active.thread.finished.disconnect(window._operation_thread_finished)
    active.worker.terminal.disconnect(window._operation_terminal)
    settled = QSignalSpy(window.operation_settled)

    window.cancel_download()
    pump_until(app, lambda: window._active_operation is None)
    assert settled.count() == 1
    assert settled.at(0)[0].operation_id == active.operation_id
    assert settled.at(0)[0].state is OperationState.CANCELLED
    assert not window._operation_cleanup_timer.isActive()


def test_stab003_worker_initialization_failure_restores_idle(window, monkeypatch):
    def fail(*args, **kwargs):
        raise PermissionError("synthetic worker initialization failure")
    monkeypatch.setattr(window_module, "AnalysisWorker", fail)
    window.analyze_url()
    assert window._active_operation is None
    assert window._last_operation_outcome.state is OperationState.FAILED
    assert window.download_page.analyze_button.isEnabled()


def test_stab001_stale_terminal_progress_and_cleanup_cannot_touch_current(window, app, tmp_path):
    service = start_blocked(window, OperationKind.ANALYSIS, tmp_path)
    pump_until(app, service.started.is_set)
    current = window._active_operation
    text = window.activity.status_label.text()
    stale = OperationOutcome("obsolete", OperationKind.ANALYSIS, OperationState.COMPLETED,
                             (analysis_result(), None))
    window._operation_terminal(stale)
    window._operation_progress("obsolete", DownloadProgress("obsolete status", 100))
    old_thread = QThread()
    old_thread.finished.connect(window._operation_thread_finished, Qt.ConnectionType.QueuedConnection)
    old_thread.finished.emit()
    app.processEvents()
    assert window._active_operation is current
    assert window.activity.status_label.text() == text
    window.cancel_download()
    pump_until(app, lambda: window._active_operation is None)


def test_stab001_settled_subscriber_starting_new_work_suppresses_old_presentation(window, app, tmp_path):
    second = BlockingService(OperationKind.ANALYSIS, tmp_path)
    window.analyzer = SimpleNamespace(analyze=lambda *a, **kw: analysis_result())

    def start_next(outcome):
        if outcome.state is OperationState.COMPLETED:
            window.analyzer = second
            window.analyze_url()

    window.operation_settled.connect(start_next)
    window.analyze_url()
    pump_until(app, second.started.is_set)
    assert window._active_operation is not None
    assert window.analysis is None  # the older completion must not render over newer work
    assert window.activity.status_label.text() == "Video analiz ediliyor…"
    window.cancel_download()
    pump_until(app, lambda: window._active_operation is None)


def test_stab001_startup_repair_offer_does_not_probe_during_active_work(window, app, tmp_path, monkeypatch):
    service = start_blocked(window, OperationKind.ANALYSIS, tmp_path)
    pump_until(app, service.started.is_set)

    def forbidden():
        raise AssertionError("startup offer probed while a worker owned the operation")

    monkeypatch.setattr(window, "_missing_runtime_components", forbidden)
    window.maybe_offer_dependency_repair()
    assert not window._startup_repair_prompt_shown
    window.cancel_download()
    pump_until(app, lambda: window._active_operation is None)


def test_stab001_delayed_retry_is_obsolete_after_newer_operation_finishes(window, app, monkeypatch):
    callbacks = []
    old = OperationOutcome("old", OperationKind.ANALYSIS, OperationState.FAILED)
    window._last_operation_outcome = old
    with monkeypatch.context() as patch:
        patch.setattr(window_module.QTimer, "singleShot", lambda *args: callbacks.append(args[-1]))
        window._schedule_retry("analyze")
    calls = []

    def analyze(*args, **kwargs):
        calls.append(True)
        return analysis_result()

    window.analyzer = SimpleNamespace(analyze=analyze)
    window.analyze_url()
    pump_until(app, lambda: window._active_operation is None)
    assert window._last_operation_outcome is not old
    callbacks[0]()
    app.processEvents()
    assert calls == [True]
    assert window._active_operation is None


def test_repair_success_notification_details_are_bounded_and_redacted(window):
    result = SimpleNamespace(success=True, installed=("Deno",), failed=(),
                             details="Warning https://example.invalid/file?token=private " + "x" * 5000)
    window._repair_finished(result)
    assert "private" not in window.activity.progress_detail.text()
    assert len(window.activity.progress_detail.text()) < 300


def test_phase03_component_actions_route_only_selected_component(window, monkeypatch):
    from youtube_downloader.ui.main_window import ManagedComponentService
    from youtube_downloader.ui.workers import ComponentSnapshot

    calls = []
    monkeypatch.setattr(ManagedComponentService, "_supports_repair", staticmethod(lambda: True))
    monkeypatch.setattr(window, "_start_dependency_repair", calls.append)
    window._apply_component_snapshot(ComponentSnapshot(rollback=True))
    window._sync_operation_controls()
    window.shell.navigate("engine")
    actions = ("check-engine", "yt-dlp", "FFmpeg", "Deno", "rollback")
    for action in actions:
        window.engine_page.buttons[action].click()
    assert calls == [{action} for action in actions]
    window._closing = True
    window._sync_operation_controls()
    window.engine_page.buttons["FFmpeg"].click()
    assert calls == [{action} for action in actions]


def test_stab004_terminal_signal_does_not_release_still_running_thread(window, app, monkeypatch):
    release = threading.Event()

    class SlowReturnWorker(AnalysisWorker):
        @Slot()
        def run(self):
            self._settle(OperationState.COMPLETED, (analysis_result(), None))
            release.wait(2)

    monkeypatch.setattr(window_module, "AnalysisWorker", SlowReturnWorker)
    window.analyze_url()
    try:
        pump_until(app, lambda: window._active_operation.terminal is not None)
        active = window._active_operation
        assert active.thread.isRunning()
        window.analyze_url()
        assert window._active_operation is active
        assert not window.download_page.analyze_button.isEnabled()
    finally:
        release.set()
    pump_until(app, lambda: window._active_operation is None)


@pytest.mark.parametrize("kind", list(OperationKind))
def test_stab002_close_defers_for_uninterruptible_work_and_rejects_new_work(window, app, tmp_path, kind):
    service = start_blocked(window, kind, tmp_path, cooperative=False)
    pump_until(app, service.started.is_set)
    prompts = []
    window._confirm_close_active_operation = lambda: prompts.append(True) or True
    assert window.close() is False
    assert window._closing
    active = window._active_operation
    assert active.token.cancelled
    window.close()
    window.analyze_url()
    window.start_download()
    window._start_dependency_repair({"Deno"})
    assert window._active_operation is active
    assert window.isVisible()
    assert len(prompts) == 1
    service.release.set()
    pump_until(app, lambda: window._active_operation is None and not window.isVisible())


def test_stab002_close_decline_keeps_operation_active(window, app, tmp_path):
    service = start_blocked(window, OperationKind.ANALYSIS, tmp_path)
    pump_until(app, service.started.is_set)
    window._confirm_close_active_operation = lambda: False
    assert window.close() is False
    assert not window._closing
    assert not window._active_operation.token.cancelled
    window.cancel_download()
    pump_until(app, lambda: window._active_operation is None)


@pytest.mark.parametrize("confirmed", [False, True])
def test_stab002_completion_inside_close_confirmation_is_rechecked(window, app, tmp_path, confirmed):
    service = start_blocked(window, OperationKind.ANALYSIS, tmp_path, cooperative=False)
    pump_until(app, service.started.is_set)

    def confirm_while_work_finishes():
        service.release.set()
        pump_until(app, lambda: window._active_operation is None)
        window.analyze_url()  # modal confirmation still owns the admission guard
        assert window._active_operation is None
        return confirmed

    window._confirm_close_active_operation = confirm_while_work_finishes
    window.close()
    app.processEvents()
    assert window._active_operation is None
    assert window._closing is confirmed
    assert window.isVisible() is not confirmed


def test_eng001_partial_cancel_and_empty_results_have_truthful_ui(window, tmp_path):
    completed = completed_result(tmp_path)
    cancelled = DownloadResult(False, "Video", error_code="cancelled")
    window._download_finished([completed, cancelled])
    assert "1 başarılı" in window.activity.status_label.text()
    assert "1 iptal" in window.activity.status_label.text()
    assert window.activity.progress_percent.text() != "100%"
    window._download_finished([])
    assert window.activity.status_label.text() == "İndirme başlatılamadı"
    assert window.activity.progress_percent.text() == "0%"


def test_stab002_qt_close_during_native_ffmpeg_reaps_only_owned_child(window, app, tmp_path, monkeypatch):
    """Compose real Qt close + the owned runner with a local synthetic FFmpeg input."""
    from youtube_downloader.services import processes
    ffmpeg = DependencyService().ffmpeg_path()
    if ffmpeg is None:
        pytest.skip("a working local FFmpeg is required for native Qt/process composition")
    original_popen = subprocess.Popen
    unrelated = original_popen([sys.executable, "-c", "import time; time.sleep(10)"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    owned = []
    launched = threading.Event()

    def record_owned(*args, **kwargs):
        process = original_popen(*args, **kwargs)
        owned.append(process)
        launched.set()
        return process

    def native_processing(request, report, *, token):
        processes.run_owned([
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-re", "-f", "lavfi",
            "-i", "color=c=black:s=16x16:r=1", "-t", "30", "-f", "null", "-",
        ], token, timeout=35, stdout=subprocess.DEVNULL)
        raise AssertionError("native fixture unexpectedly completed before cancellation")

    monkeypatch.setattr(processes.subprocess, "Popen", record_owned)
    window.backend = SimpleNamespace(download=native_processing)
    window.analysis = analysis_result()
    try:
        window.start_download()
        pump_until(app, launched.is_set)
        assert window.close() is False
        pump_until(app, lambda: window._active_operation is None and not window.isVisible(), timeout=6)
        assert len(owned) == 1 and owned[0].poll() is not None
        assert unrelated.poll() is None
        assert window._last_operation_outcome.state is OperationState.CANCELLED
    finally:
        if unrelated.poll() is None:
            unrelated.terminate()
        unrelated.wait(timeout=3)


def test_stab002_application_quit_routes_through_deferred_close_in_child():
    """Exercise actual QApplication.exec/quit without ending pytest's Qt loop."""
    code = r'''
import json, threading
from types import SimpleNamespace
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from youtube_downloader.core.models import AnalysisResult
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.ui.main_window import MainWindow
DependencyService.check_all = lambda self: []
app = QApplication([])
window = MainWindow()
window._confirm_close_active_operation = lambda: True
release = threading.Event()
def analyze(url, *, config, token):
    release.wait(3)
    token.check()
    return AnalysisResult(url, 'Synthetic', False, [], [])
window.analyzer = SimpleNamespace(analyze=analyze)
window.download_page.url_input.setText('https://www.youtube.com/watch?v=abcdefghijk')
window.show()
window.analyze_url()
QTimer.singleShot(30, app.quit)
QTimer.singleShot(100, release.set)
QTimer.singleShot(4000, lambda: app.exit(9))
app.aboutToQuit.connect(lambda: print(json.dumps({
    'active': window._active_operation is not None,
    'closing': window._closing,
    'outcome': window._last_operation_outcome.state.value if window._last_operation_outcome else None,
})))
raise SystemExit(app.exec())
'''
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            timeout=12, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout.strip().splitlines()[-1])
    assert output == {"active": False, "closing": True, "outcome": "cancelled"}
    assert "Destroyed while thread" not in result.stderr
