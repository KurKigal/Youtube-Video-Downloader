from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QMessageBox

from youtube_downloader.core.models import AnalysisResult, DownloadResult
from youtube_downloader.services.artifacts import AttemptArtifacts
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.services.queue_store import QueueStore
from youtube_downloader.ui import history_panel, main_window


VIDEO = "https://www.youtube.com/watch?v=abcdefghijk"


def _pump(app, predicate):
    deadline = monotonic() + 8
    while not predicate() and monotonic() < deadline:
        app.processEvents()
        sleep(0.005)
    assert predicate()


def test_immediate_download_and_history_controls(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(DependencyService, "check_all", lambda self: [])
    view = main_window.MainWindow(QueueStore(tmp_path / "queue.sqlite3"))
    view.save_path = tmp_path / "out"
    view.analysis = AnalysisResult(VIDEO, "Fixture", False, [], [])
    monkeypatch.setattr(view, "_download_finished", lambda *_args, **_kwargs: None)
    clipboard, opened = [], []
    monkeypatch.setattr(history_panel, "QApplication", SimpleNamespace(clipboard=lambda: SimpleNamespace(setText=clipboard.append)))
    monkeypatch.setattr(main_window, "QDesktopServices", SimpleNamespace(openUrl=lambda url: opened.append(Path(url.toLocalFile())) or True))

    class Backend:
        def download(self, request, report, *, token, before_publish):
            artifacts = AttemptArtifacts(request.output_dir)
            source = artifacts.directory / "fixture.mp4"
            source.write_bytes(b"validated UI output")
            final = artifacts.publish(source, before_publish=before_publish, token=token)
            artifacts.cleanup_success()
            return DownloadResult(True, "Fixture", final, output_validated=True)

    view.backend = Backend()
    view.show()
    try:
        view.start_download()
        _pump(app, lambda: view._active_operation is None)
        view.shell.navigation["history"].click()
        panel = view.history_panel
        _pump(app, lambda: panel.table.rowCount() == 1 and view._active_operation is None)
        panel.table.selectRow(0)
        panel.buttons["copy"].click()
        panel.buttons["open"].click()
        _pump(app, lambda: bool(opened) and view._active_operation is None)
        assert clipboard == [VIDEO] and opened[0].is_file()
        panel.search.setText("unknown")
        _pump(app, lambda: panel.table.rowCount() == 0 and view._active_operation is None)
        panel.search.clear()
        _pump(app, lambda: panel.table.rowCount() == 1 and view._active_operation is None)
        panel.media.setCurrentIndex(panel.media.findData("mp3"))
        _pump(app, lambda: panel.table.rowCount() == 0 and view._active_operation is None)
        panel.media.setCurrentIndex(panel.media.findData("mp4"))
        _pump(app, lambda: panel.table.rowCount() == 1 and view._active_operation is None)
        panel.status.setCurrentIndex(panel.status.findData("failed"))
        _pump(app, lambda: panel.table.rowCount() == 0 and view._active_operation is None)
        panel.status.setCurrentIndex(panel.status.findData("completed"))
        _pump(app, lambda: panel.table.rowCount() == 1 and view._active_operation is None)
        monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
        panel.table.selectRow(0)
        panel.buttons["remove"].click()
        panel.buttons["clear"].click()
        assert panel.table.rowCount() == 1
        monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
        panel.buttons["clear"].click()
        _pump(app, lambda: panel.table.rowCount() == 0 and view._active_operation is None)
        assert opened[0].read_bytes() == b"validated UI output"
    finally:
        if view._active_operation is not None:
            view._active_operation.token.cancel()
            _pump(app, lambda: view._active_operation is None)
        view.close()
        app.processEvents()
