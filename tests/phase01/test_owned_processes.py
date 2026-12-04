import subprocess
import sys
import threading
import time

import pytest

from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.services import processes
from youtube_downloader.services.dependencies import DependencyService


def test_cancel_before_child_start_does_not_spawn(monkeypatch):
    token = CancellationToken()
    assert token.cancel()
    assert not token.cancel()
    monkeypatch.setattr(processes.subprocess, "Popen", lambda *a, **kw: pytest.fail("child started"))
    with pytest.raises(OperationCancelled):
        processes.run_owned([sys.executable, "-c", "pass"], token, timeout=1)


def test_late_cancellation_preserves_authorized_commit_and_stops_next_item():
    token = CancellationToken()
    committed = []
    with token.finalize():
        token.cancel()
        committed.append("first")
    with pytest.raises(OperationCancelled), token.finalize():
        committed.append("second")
    assert committed == ["first"]


@pytest.mark.parametrize("cancel", [True, False], ids=["cancel", "timeout"])
def test_owned_child_is_reaped_and_unrelated_child_remains_running(monkeypatch, cancel):
    interpreter = getattr(sys, "_base_executable", sys.executable)
    command = [interpreter, "-c", "import time; time.sleep(30)"]
    spawn = subprocess.Popen
    unrelated = spawn(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    started = threading.Event()
    token = CancellationToken()
    children = []

    def capture_process(*args, **kwargs):
        child = spawn(*args, **kwargs)
        children.append(child)
        started.set()
        return child

    def request_cancel():
        if started.wait(5):
            token.cancel()

    monkeypatch.setattr(processes.subprocess, "Popen", capture_process)
    cancel_thread = threading.Thread(target=request_cancel) if cancel else None
    if cancel_thread:
        cancel_thread.start()
    start = time.monotonic()
    try:
        error = OperationCancelled if cancel else subprocess.TimeoutExpired
        with pytest.raises(error):
            processes.run_owned(command, token, timeout=5 if cancel else 0.2)
        assert time.monotonic() - start < 5
        assert len(children) == 1 and children[0].returncode is not None
        assert unrelated.poll() is None
    finally:
        if cancel_thread:
            cancel_thread.join(timeout=5)
        for child in [unrelated, *children]:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)


def test_owned_child_returns_stdout_stderr_and_status():
    result = processes.run_owned(
        [sys.executable, "-c", "import sys; print('metadata'); print('detail', file=sys.stderr); sys.exit(3)"],
        timeout=5,
    )
    assert result.returncode == 3
    assert result.stdout.strip() == "metadata"
    assert result.stderr.strip() == "detail"


def test_native_ffmpeg_cancel_reaps_the_started_process(monkeypatch):
    ffmpeg = DependencyService().ffmpeg_path()
    if not ffmpeg:
        pytest.skip("Local FFmpeg needed for native cancellation")
    token = CancellationToken()
    started = threading.Event()
    spawn = subprocess.Popen
    children = []

    def capture_process(*args, **kwargs):
        child = spawn(*args, **kwargs)
        children.append(child)
        started.set()
        return child

    def cancel_after_start():
        if started.wait(5):
            time.sleep(0.15)
            token.cancel()

    monkeypatch.setattr(processes.subprocess, "Popen", capture_process)
    requester = threading.Thread(target=cancel_after_start)
    requester.start()
    try:
        with pytest.raises(OperationCancelled):
            processes.run_owned([
                ffmpeg, "-nostdin", "-v", "error", "-re", "-f", "lavfi", "-i",
                "color=c=black:s=64x64:r=10:d=10", "-f", "null", "-",
            ], token, timeout=5)
        assert len(children) == 1 and children[0].returncode is not None
    finally:
        requester.join(timeout=5)
