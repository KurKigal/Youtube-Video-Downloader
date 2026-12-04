from pathlib import Path
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QMessageBox

from youtube_downloader.core.download_queue import QueueAddition, TaskState
from youtube_downloader.core.models import DownloadProgress, DownloadRequest, DownloadResult, MediaType, ProgressStage
from youtube_downloader.services.artifacts import AttemptArtifacts
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.services.queue_store import QueueStore
from youtube_downloader.ui.main_window import MainWindow


def _pump(app, predicate):
    deadline = monotonic() + 8
    while not predicate() and monotonic() < deadline:
        app.processEvents()
        sleep(0.005)
    assert predicate()


def test_queue_window_add_order_start_cancel_and_clear(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(DependencyService, "check_all", lambda self: [])
    store = QueueStore(tmp_path / "queue.sqlite3")
    view = MainWindow(store)
    view.save_path = tmp_path / "out"
    panel = view.queue_panel
    started, release = Event(), Event()

    class Backend:
        def download(self, request, report, *, token, before_publish):
            started.set()
            report(DownloadProgress("Fixture speed", 37, "3 KiB/s", "2 sn", stage=ProgressStage.DOWNLOADING))
            while not release.wait(0.01):
                token.check()
            token.check()
            artifacts = AttemptArtifacts(request.output_dir)
            source = artifacts.directory / "fixture.mp4"
            source.write_bytes(b"verified fixture")
            final = artifacts.publish(source, before_publish=before_publish, token=token)
            artifacts.cleanup_success()
            return DownloadResult(True, "Fixture", final, output_validated=True)

    view.backend = Backend()
    from youtube_downloader.ui import main_window
    opened = []
    monkeypatch.setattr(main_window, "QDesktopServices", SimpleNamespace(openUrl=lambda url: opened.append(url.toLocalFile()) or True))
    view.show()
    try:
        panel.input.setPlainText("https://youtu.be/abcdefghijk\nhttps://youtu.be/0123456789A")
        panel.buttons["add"].click()
        _pump(app, lambda: len(panel.tasks) == 2 and view._active_operation is None)
        first, second = (task.id for task in panel.tasks)
        panel.tree.setCurrentItem(panel.rows[second])
        panel.buttons["up"].click()
        _pump(app, lambda: panel.tasks[0].id == second and view._active_operation is None)
        panel.buttons["start"].click()
        _pump(app, lambda: started.is_set() and "3 KiB/s" in panel.rows[second].text(3))
        assert panel.buttons["cancel"].isEnabled() and not view.engine_page.buttons["check-engine"].isEnabled()
        assert not panel.buttons["remove"].isEnabled()
        view._queue_action("remove", first)
        panel.buttons["cancel"].click()
        _pump(app, lambda: view._active_operation is None and panel.tasks[0].state is TaskState.CANCELLED)
        assert panel.tasks[1].state is TaskState.QUEUED
        panel.buttons["retry"].click()
        _pump(app, lambda: view._active_operation is None and panel.tasks[0].state is TaskState.QUEUED)
        release.set()
        panel.buttons["start_all"].click()
        _pump(app, lambda: view._active_operation is None)
        assert all(task.state is TaskState.COMPLETED for task in panel.tasks), panel.message.text()
        files = tuple(task.items[0].output for task in panel.tasks)
        panel.tree.setCurrentItem(panel.rows[second])
        panel.buttons["open"].click()
        _pump(app, lambda: view._active_operation is None and len(opened) == 1)
        panel.buttons["folder"].click()
        _pump(app, lambda: view._active_operation is None and len(opened) == 2)
        assert [Path(path) for path in opened] == [files[0], files[0].parent]
        monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
        panel.buttons["clear"].click()
        assert len(panel.tasks) == 2 and view._active_operation is None
        monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
        panel.buttons["clear"].click()
        _pump(app, lambda: not panel.tasks and view._active_operation is None)
        assert all(path.read_bytes() == b"verified fixture" for path in files)
    finally:
        release.set()
        if view._active_operation is not None:
            view._active_operation.token.cancel()
            _pump(app, lambda: view._active_operation is None)
        view.close()
        app.processEvents()


def test_queue_restores_without_running_and_component_worker_obeys_other_instance_lease(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(DependencyService, "check_all", lambda self: [])
    store = QueueStore(tmp_path / "queue.sqlite3")
    store.add((QueueAddition(DownloadRequest("https://youtu.be/abcdefghijk", tmp_path, MediaType.VIDEO)),))
    old = store.claim(None, None)
    view = MainWindow(store)
    errors = []
    repairs = []
    monkeypatch.setattr(view, "_repair_failed", errors.append)
    monkeypatch.setattr(view.repair_service, "repair", lambda *a, **kw: repairs.append(a))
    try:
        view._queue_action("recover")
        _pump(app, lambda: view._active_operation is None and bool(view.queue_panel.tasks))
        restored, = view.queue_panel.tasks
        assert restored.state is TaskState.INTERRUPTED and restored.attempt_id == old.attempt_id
        with QueueStore(store.path).runner():
            view._start_dependency_repair({"Deno"})
            _pump(app, lambda: view._active_operation is None)
        assert not repairs and "Başka bir" in str(errors[0])
    finally:
        view.close()
        app.processEvents()


def test_close_waits_for_active_queue_backend_cleanup(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(DependencyService, "check_all", lambda self: [])
    store = QueueStore(tmp_path / "queue.sqlite3")
    store.add((QueueAddition(DownloadRequest("https://youtu.be/abcdefghijk", tmp_path, MediaType.VIDEO)),))
    view = MainWindow(store)
    started, release = Event(), Event()

    class Backend:
        def download(self, request, report, *, token, before_publish):
            started.set()
            assert release.wait(10)
            token.check()

    view.backend = Backend()
    view._confirm_close_active_operation = lambda: True
    view.show()
    try:
        view._queue_action("start_all")
        _pump(app, started.is_set)
        owner = view._active_operation
        view.close()
        assert view.isVisible() and view._active_operation is owner and owner.token.cancelled
        release.set()
        _pump(app, lambda: view._active_operation is None and not view.isVisible())
        assert store.snapshot()[0].state is TaskState.CANCELLED
    finally:
        release.set()
        if view._active_operation is not None:
            view._active_operation.token.cancel()
            _pump(app, lambda: view._active_operation is None)
        view.close()
        app.processEvents()
