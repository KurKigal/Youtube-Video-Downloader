"""Phase 00 characterization: passing tests describe existing defects, not fixes.

Only synthetic files and mocked workers/processes are used. Remove or invert each
defect assertion when its linked implementation phase corrects the behavior.
"""

from types import SimpleNamespace
import zipfile

import pytest

from youtube_downloader.services.dependency_repair import DependencyRepairService
import youtube_downloader.services.dependency_repair as repair_module
from youtube_downloader.ui.main_window import MainWindow
import youtube_downloader.ui.main_window as window_module
from youtube_downloader.ui.workers import DownloadWorker


@pytest.mark.parametrize("component", ["ffmpeg", "deno"])
def test_dep001_replacement_survives_failed_validation(monkeypatch, tmp_path, component):
    """DEP-001: old bytes are lost before the replacement is validated."""
    target = tmp_path / "components"
    target.mkdir()
    names = ["ffmpeg.exe", "ffprobe.exe"] if component == "ffmpeg" else ["deno.exe"]
    for name in names:
        (target / name).write_bytes(b"previous-working-component")
    dependencies = SimpleNamespace(user_bin_dir=lambda: target)
    service = DependencyRepairService(dependencies)
    original_tempdir = repair_module.tempfile.TemporaryDirectory
    monkeypatch.setattr(
        repair_module.tempfile, "TemporaryDirectory",
        lambda **kwargs: original_tempdir(dir=tmp_path, **kwargs),
    )

    def synthetic_download(url, checksum_url, destination, **kwargs):
        with zipfile.ZipFile(destination, "w") as archive:
            for name in names:
                archive.writestr(f"package/bin/{name}", b"invalid-new-component")

    def reject_replacement(path, args):
        assert path.read_bytes() == b"invalid-new-component"
        raise RuntimeError("synthetic validation failure")

    monkeypatch.setattr(service, "_download_verified", synthetic_download)
    monkeypatch.setattr(service, "_verify_executable", reject_replacement)
    monkeypatch.setattr(service, "_deno_architecture", lambda: "x86_64")
    install = service._install_ffmpeg if component == "ffmpeg" else service._install_deno
    with pytest.raises(RuntimeError, match="synthetic validation failure"):
        install(None)
    assert all((target / name).read_bytes() == b"invalid-new-component" for name in names)


def test_dep001_ffmpeg_pair_can_be_partially_replaced(monkeypatch, tmp_path):
    """DEP-001: a second-copy failure leaves mixed component generations."""
    target = tmp_path / "components"
    target.mkdir()
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        (target / name).write_bytes(b"old")
    service = DependencyRepairService(SimpleNamespace(user_bin_dir=lambda: target))
    original_tempdir = repair_module.tempfile.TemporaryDirectory
    monkeypatch.setattr(
        repair_module.tempfile, "TemporaryDirectory",
        lambda **kwargs: original_tempdir(dir=tmp_path, **kwargs),
    )

    def synthetic_download(url, checksum_url, destination, **kwargs):
        with zipfile.ZipFile(destination, "w") as archive:
            for name in ("ffmpeg.exe", "ffprobe.exe"):
                archive.writestr(name, b"new")

    atomic_copy = service._atomic_copy

    def fail_second_copy(source, destination):
        if destination.name == "ffprobe.exe":
            raise PermissionError("synthetic locked destination")
        atomic_copy(source, destination)

    monkeypatch.setattr(service, "_download_verified", synthetic_download)
    monkeypatch.setattr(service, "_atomic_copy", fail_second_copy)
    with pytest.raises(PermissionError, match="synthetic locked destination"):
        service._install_ffmpeg(None)
    assert (target / "ffmpeg.exe").read_bytes() == b"new"
    assert (target / "ffprobe.exe").read_bytes() == b"old"


def test_stab004_unexpected_backend_exception_emits_no_terminal_signal():
    """STAB-004: a setup exception escapes DownloadWorker.run()."""
    def fail(*args):
        raise PermissionError("synthetic inaccessible output directory")

    backend = SimpleNamespace(cancelled=False, download=fail)
    worker = DownloadWorker(backend, [object()])
    finished = []
    worker.finished.connect(finished.append)
    with pytest.raises(PermissionError, match="synthetic inaccessible output directory"):
        worker.run()
    assert finished == []


def test_stab001_analysis_slot_accepts_overlapping_requests(monkeypatch):
    """STAB-001: disabling a button does not guard the callable analysis slot.

    Fake Qt threads avoid starting or destroying real running QThreads. The URL
    field's Return signal is connected to this slot in main_window.py:326.
    """
    class Signal:
        def connect(self, callback):
            pass

    started = []

    class Thread:
        def __init__(self, parent):
            self.started = Signal()
            self.finished = Signal()

        def start(self):
            started.append(self)

        def quit(self):
            pass

        def deleteLater(self):
            pass

    class Worker:
        def __init__(self, analyzer, url):
            self.finished = Signal()
            self.failed = Signal()

        def moveToThread(self, thread):
            pass

        def run(self):
            pass

        def deleteLater(self):
            pass

    control = SimpleNamespace(
        setEnabled=lambda value: None,
        setText=lambda value: None,
        setRange=lambda *args: None,
        clear=lambda: None,
    )
    window = SimpleNamespace(
        url_input=SimpleNamespace(text=lambda: "https://www.youtube.com/watch?v=synthetic"),
        analyze_button=control, download_button=control, status_label=control,
        progress_item=control, progress_detail=control, progress_percent=control,
        progress=control, analyzer=object(),
        _analysis_finished=lambda *args: None, _analysis_failed=lambda *args: None,
        _clear_analysis_worker=lambda: None,
    )
    monkeypatch.setattr(window_module, "QThread", Thread)
    monkeypatch.setattr(window_module, "AnalysisWorker", Worker)
    MainWindow.analyze_url(window)
    first_thread = window.analysis_thread
    MainWindow.analyze_url(window)
    assert len(started) == 2
    assert first_thread is not window.analysis_thread
