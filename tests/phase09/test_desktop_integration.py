from pathlib import Path
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QMimeData, QObject, QPoint, QPointF, Qt, QUrl, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from youtube_downloader.core.batch import AttemptKind, DownloadAttemptResult, DownloadBatch
from youtube_downloader.core.errors import ErrorCode
from youtube_downloader.core.models import AnalysisResult, DownloadRequest, DownloadResult, MediaType
from youtube_downloader.services.dependencies import DependencyStatus
from youtube_downloader.services.queue_store import QueueStore
from youtube_downloader.services.settings import Language, Preferences, SettingsStore
from youtube_downloader.ui import main_window
from youtube_downloader.ui.desktop import DesktopIntegration, dropped_links, supported_links
from youtube_downloader.ui.themes import configure_application
from youtube_downloader.ui.workers import ComponentSnapshot, OperationKind, OperationOutcome, OperationState, QueueOutcome


URL = "https://www.youtube.com/watch?v=abcdefghijk"
OTHER = "https://www.youtube.com/watch?v=0123456789A"


class Clipboard(QObject):
    dataChanged = Signal()

    def __init__(self):
        super().__init__()
        self.value = ""
        self.reads = 0

    def setText(self, text):
        self.value = text
        self.dataChanged.emit()

    def text(self):
        self.reads += 1
        return self.value


class Tray(QObject):
    activated = Signal(object)

    def __init__(self):
        super().__init__()
        self.available = True
        self.visible = False
        self.messages = []

    def isSystemTrayAvailable(self):
        return self.available

    def supportsMessages(self):
        return True

    def setContextMenu(self, menu):
        self.menu = menu

    def setToolTip(self, _text):
        pass

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def isVisible(self):
        return self.visible

    def showMessage(self, *args):
        self.messages.append(args)


def pump(app, predicate):
    deadline = monotonic() + 5
    while not predicate() and monotonic() < deadline:
        app.processEvents()
        sleep(0.005)
    assert predicate()


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    configure_application(app)
    old_quit = app.quitOnLastWindowClosed()
    app.setQuitOnLastWindowClosed(False)
    clipboard, tray = Clipboard(), Tray()
    monkeypatch.setattr(main_window, "DesktopIntegration", lambda window: DesktopIntegration(window, clipboard=clipboard, tray=tray))
    store = SettingsStore(tmp_path / "settings.ini", defaults=Preferences(tmp_path, Language.TURKISH))
    window = main_window.MainWindow(QueueStore(tmp_path / "queue.sqlite3"), store)
    window.resize(720, 560)
    window.show()
    window.activateWindow()
    app.processEvents()
    yield app, window, clipboard, tray
    if window._active_operation is not None:
        window._active_operation.token.cancel()
        pump(app, lambda: window._active_operation is None)
    window.request_exit()
    app.processEvents()
    app.setQuitOnLastWindowClosed(old_quit)


def test_clipboard_is_opt_in_canonical_deduplicated_and_confirmed(desktop, monkeypatch, tmp_path):
    _app, window, clipboard, _tray = desktop
    page = window.download_page
    clipboard.setText(URL)
    assert clipboard.reads == 0 and not page.clipboard_offer.isVisible()
    window.settings_page.controls["clipboard_detection"].setChecked(True)
    assert clipboard.reads == 0
    clipboard.setText(URL + "&sig=fixture-private")
    assert page.clipboard_offer.isVisible() and page.url_input.text() == ""
    window.desktop.dismiss_offer()
    clipboard.setText(URL + "&sig=fixture-private-again")
    assert not page.clipboard_offer.isVisible()
    clipboard.setText("https://example.test/not-youtube")
    assert not page.clipboard_offer.isVisible()

    page.url_input.setText(URL)
    window._analysis_finished(AnalysisResult(URL, "Fixture", False, [], []), None)
    manual_analysis = window.analysis
    clipboard.setText(OTHER + "&sig=fixture-private")
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    window.desktop.accept_offer()
    assert page.url_input.text() == URL and page.clipboard_offer.isVisible()
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    window.desktop.accept_offer()
    assert page.url_input.text() == OTHER and not page.clipboard_offer.isVisible()
    assert window.analysis is manual_analysis and not page.download_button.isEnabled() and window._active_operation is None
    reads = clipboard.reads
    window.settings_page.controls["clipboard_detection"].setChecked(False)
    clipboard.setText(URL)
    assert clipboard.reads == reads and not page.clipboard_offer.isVisible()
    assert "fixture-private" not in (tmp_path / "settings.ini").read_text(encoding="utf-8")
    assert not (tmp_path / "logs").exists()


def test_url_drag_drop_validates_complete_gesture_and_stages_multiple_links(desktop):
    app, window, _clipboard, _tray = desktop
    mime = QMimeData()
    mime.setUrls([QUrl(URL), QUrl("file:///C:/private/other.txt")])
    mime.setText(URL)
    assert not dropped_links(mime)
    mime.setUrls([QUrl(URL), QUrl(OTHER)])
    mime.setText("Fixture: a video title")
    assert dropped_links(mime) == (URL, OTHER)
    assert not supported_links(URL + "\nhttps://www.youtube.com/watch?v=wrong!")
    for value, accepted in ((URL + "\nhttps://example.test", False), (URL + "\n" + OTHER, True)):
        mime = QMimeData()
        mime.setText(value)
        actions = Qt.DropAction.CopyAction
        buttons, modifiers = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        enter = QDragEnterEvent(QPoint(30, 30), actions, mime, buttons, modifiers)
        app.sendEvent(window, enter)
        assert enter.isAccepted() == accepted
        if accepted:
            drop = QDropEvent(QPointF(30, 30), actions, mime, buttons, modifiers)
            app.sendEvent(window, drop)
            assert drop.isAccepted()
    assert window.shell.current_page == "queue"
    assert window.queue_panel.input.toPlainText() == URL + "\n" + OTHER
    assert window.queue_store.snapshot() == () and window._active_operation is None
    window.queue_panel.buttons["add"].click()
    pump(app, lambda: window._active_operation is None and len(window.queue_panel.tasks) == 2)
    assert tuple(task.request.url for task in window.queue_panel.tasks) == (URL, OTHER)


def test_shortcuts_keep_worker_admission_and_tray_explicit_qt_quit_is_safe(desktop, monkeypatch):
    app, window, clipboard, tray = desktop
    window._save_preference("close_to_tray", True)
    started, release = Event(), Event()
    calls = []

    def analyze(url, *, config, token):
        calls.append(url)
        started.set()
        release.wait(4)
        token.check()
        return AnalysisResult(url, "Fixture", False, [], [], config=config)

    window.analyzer = SimpleNamespace(analyze=analyze)
    monkeypatch.setattr(window, "_confirm_close_active_operation", lambda: True)
    control = Qt.KeyboardModifier.ControlModifier
    try:
        for key, destination in ((Qt.Key.Key_2, "queue"), (Qt.Key.Key_3, "history"), (Qt.Key.Key_4, "engine"),
                                 (Qt.Key.Key_1, "download"), (Qt.Key.Key_5, "settings")):
            QTest.keyClick(window, key, control)
            assert window.shell.current_page == destination
        QTest.keyClick(window, Qt.Key.Key_N, control)
        assert window.shell.current_page == "download" and window.download_page.url_input.hasFocus()
        QTest.keyClick(window, Qt.Key.Key_5, control)
        QTest.keyClick(window, Qt.Key.Key_L, control)
        assert window.shell.current_page == "download" and window.download_page.url_input.hasFocus()
        clipboard.setText(URL)
        QTest.keyClick(window, Qt.Key.Key_V, control | Qt.KeyboardModifier.ShiftModifier)
        assert window.download_page.url_input.text() == URL and window._active_operation is None
        QTest.keyClick(window.download_page.url_input, Qt.Key.Key_A, control)
        assert window.download_page.url_input.selectedText() == URL
        QTest.keyClick(window.download_page.url_input, Qt.Key.Key_Return)
        pump(app, started.is_set)
        active = window._active_operation
        QTest.keyClick(window.download_page.url_input, Qt.Key.Key_Return)
        QTest.keyClick(window, Qt.Key.Key_2, control)
        assert window.shell.current_page == "queue" and calls == [URL]
        assert not window.close() and window.desktop.hidden and tray.visible
        assert window._active_operation is active and not active.token.cancelled
        window.desktop.refresh_menu()
        assert "analiz" in window.desktop.status.text().lower()
        assert window.desktop._actions["cancel"][0].isEnabled()
        window.desktop._actions["show"][0].trigger()
        assert window.isVisible() and window._active_operation is active
        assert not window.close() and window.desktop.hidden
        app.sendEvent(app, QEvent(QEvent.Type.Quit))
        assert active.token.cancelled and window._closing and window._active_operation is active
        release.set()
        pump(app, lambda: window._active_operation is None and not window.isVisible())
        assert not tray.visible
    finally:
        release.set()


def test_tray_fallback_closes_normally_and_restores_if_tray_is_lost(desktop):
    _app, window, _clipboard, tray = desktop
    window._save_preference("close_to_tray", True)
    assert not window.close() and window.desktop.hidden
    tray.available = False
    window.desktop._verify_tray()
    assert window.isVisible() and not window.desktop.hidden
    assert window.close() and window._closing


def test_notifications_are_localized_deduplicated_and_require_valid_publication(desktop, tmp_path):
    _app, window, _clipboard, tray = desktop
    window._save_preference("language", "en")
    request = DownloadRequest(URL, tmp_path, MediaType.VIDEO)
    batch = DownloadBatch.begin([(request, 1)])
    attempt = batch.plan(AttemptKind.INITIAL)
    private = tmp_path / "private title.mp4"
    success = DownloadResult(True, "private title", output_path=private, output_validated=True)
    invalid = DownloadResult(True, "raw media", output_path=private)
    failure = DownloadResult(False, "private title", error_message="Cookie: raw-token-example")

    def result(key, state, *items):
        return OperationOutcome(key, OperationKind.DOWNLOAD, state, DownloadAttemptResult(attempt, items))

    valid = result("valid", OperationState.COMPLETED, success)
    window.desktop.notify_outcome(valid)
    window.desktop.notify_outcome(valid)
    window.desktop.notify_outcome(result("invalid", OperationState.COMPLETED, invalid))
    window.desktop.notify_outcome(result("partial", OperationState.FAILED, success, failure))
    window.desktop.notify_outcome(OperationOutcome("queue", OperationKind.DOWNLOAD, OperationState.COMPLETED,
                                                  QueueOutcome((), ran_tasks=True)))
    window.desktop.notify_outcome(OperationOutcome("maintenance", OperationKind.DOWNLOAD, OperationState.COMPLETED,
                                                  QueueOutcome(())))
    assert [item[0] for item in tray.messages] == ["Download complete", "Download failed", "Download partly complete", "Queue run ended"]
    assert tray.messages[0][1] == "1 file verified and saved."
    message = repr(tray.messages)
    assert all(secret not in message for secret in (URL, "private title", "raw-token-example", str(private)))
    window._save_preference("desktop_notifications", False)
    window.desktop.notify_outcome(result("muted", OperationState.COMPLETED, success))
    assert len(tray.messages) == 4


def test_diagnostic_actions_exclude_private_fields_and_clear_only_owned_logs(desktop, monkeypatch, tmp_path):
    _app, window, clipboard, _tray = desktop
    window._apply_component_snapshot(ComponentSnapshot((DependencyStatus(
        "FFmpeg", True, "ffmpeg version 9.0.1-custom personal@example.test", str(tmp_path / "private.exe"),
        hint=f"Authorization: Bearer masked-value {URL}", source="untrusted source",
    ),)))
    window.diagnostics.record("download", "failed", ErrorCode.NETWORK)
    survivor = window.diagnostics.directory / "unrelated.log"
    survivor.write_bytes(b"leave me")
    opened = []
    monkeypatch.setattr(main_window, "QDesktopServices", SimpleNamespace(openUrl=lambda uri: opened.append(uri.toLocalFile()) or True))
    window.settings_page.log_actions[0].click()
    window.settings_page.log_actions[1].click()
    assert Path(opened[0]) == window.diagnostics.directory
    assert "FFmpeg · 9.0.1" in clipboard.value and "network" in clipboard.value
    assert all(secret not in clipboard.value for secret in (URL, "Authorization", "personal@example.test", "private.exe", "untrusted source"))
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    window.settings_page.log_actions[2].click()
    assert window.diagnostics.paths[0].is_file()
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    window.settings_page.log_actions[2].click()
    assert not any(path.exists() for path in window.diagnostics.paths) and survivor.read_bytes() == b"leave me"
