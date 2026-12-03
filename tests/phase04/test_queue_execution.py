import errno
import os
import subprocess
import sys

import pytest

from youtube_downloader.core.download_queue import QueueAddition, QueueEntry, QueueError, TaskState
from youtube_downloader.core.models import (
    AnalysisResult, DownloadProgress, DownloadRequest, DownloadResult, EntryAvailability, MediaEntry, MediaType, ProgressStage,
)
from youtube_downloader.core.operation import CancellationToken
from youtube_downloader.services.artifacts import AttemptArtifacts
from youtube_downloader.services.queue_manager import QueueManager
from youtube_downloader.services.queue_store import QueueStore


VIDEO = "https://www.youtube.com/watch?v=abcdefghijk"
PLAYLIST = "https://www.youtube.com/playlist?list=PLtest123"


class FixtureBackend:
    def __init__(self, *, fail=None, late_cancel=False):
        self.calls = []
        self.fail = fail
        self.late_cancel = late_cancel

    def download(self, request, report, *, token, before_publish):
        self.calls.append(request.recovery_key)
        report(DownloadProgress("Aktarım", 40, "20 KiB/s", "1 sn", stage=ProgressStage.DOWNLOADING))
        if self.fail == len(self.calls):
            return DownloadResult(False, "Test", error_code="network", error_detail="Cookie: raw-cookie-value")
        report(DownloadProgress("Doğrulama", stage=ProgressStage.VALIDATING))
        artifacts = AttemptArtifacts(request.output_dir)
        source = artifacts.directory / "same name.mp4"
        source.write_bytes(b"synthetic validated output")
        result = artifacts.publish(source, before_publish=before_publish, token=token)
        if self.late_cancel:
            token.cancel()
        artifacts.cleanup_success()
        return DownloadResult(True, "Test", result, output_validated=True)


def batch(tmp_path):
    store = QueueStore(tmp_path / "queue.sqlite3")
    output = tmp_path / "outputs"
    output.mkdir()
    request = DownloadRequest(PLAYLIST, output, MediaType.VIDEO)
    store.add((QueueAddition(request, "Playlist", (QueueEntry(2, VIDEO, "First"), QueueEntry(6, VIDEO, "Duplicate"))),))
    return store, output, store.snapshot()[0]


def test_selective_retry_respects_stable_duplicate_ids_and_preserves_files(tmp_path):
    store, output, task = batch(tmp_path)
    sentinel = output / "same name.mp4"
    sentinel.write_bytes(b"owner sentinel")
    backend = FixtureBackend(fail=2)
    manager = QueueManager(store, None, backend)
    events = []
    manager.run(task.id, None, CancellationToken(), events.append)
    after = store.snapshot()[0]
    assert after.state is TaskState.FAILED
    first_output = after.items[0].output
    assert first_output.name == "same name (1).mp4"
    assert [item.state for item in after.items] == [TaskState.COMPLETED, TaskState.FAILED]
    assert b"raw-cookie-value" not in store.path.read_bytes()
    reopened = QueueStore(store.path)
    reopened.retry(task.id)
    manager.run(task.id, None, CancellationToken(), events.append)
    finished = store.snapshot()[0]
    assert finished.state is TaskState.COMPLETED and finished.revision == 2
    assert finished.items[0].output == first_output
    assert backend.calls == [f"queue:{task.items[0].id}", *[f"queue:{task.items[1].id}"] * 2]
    assert any(event.state is TaskState.PROCESSING for event in events)
    assert sentinel.read_bytes() == b"owner sentinel"
    with pytest.raises(QueueError):
        store.retry(task.id)
    store.remove()
    assert store.snapshot() == ()
    assert len(list(output.iterdir())) == 3


def test_late_cancellation_preserves_committed_child_and_cancels_remaining_children(tmp_path):
    store, _, task = batch(tmp_path)
    backend = FixtureBackend(late_cancel=True)
    manager = QueueManager(store, None, backend)
    manager.run(task.id, None, CancellationToken(), lambda _: None)
    after = store.snapshot()[0]
    assert after.state is TaskState.CANCELLED
    assert [item.state for item in after.items] == [TaskState.COMPLETED, TaskState.CANCELLED]
    assert after.items[0].output.is_file()
    assert len(backend.calls) == 1


def test_unanalyzed_playlist_uses_frozen_config_and_does_not_rescan_on_retry(tmp_path):
    store = QueueStore(tmp_path / "queue.sqlite3")
    request = DownloadRequest(PLAYLIST, tmp_path / "out", MediaType.VIDEO,
                              browser_cookies="firefox", prefer_standalone=True)
    store.add((QueueAddition(request),))
    calls = []

    class Analyzer:
        def analyze(self, url, *, config, token):
            calls.append((url, config.browser_cookies, config.prefer_standalone))
            return AnalysisResult(url, "From analysis", True, [
                MediaEntry("", "", "Unavailable", availability=EntryAvailability.DELETED, position=1),
                MediaEntry("abcdefghijk", VIDEO, "Available", position=2),
            ], [])

    backend = FixtureBackend()
    manager = QueueManager(store, Analyzer(), backend)
    manager.run(None, "firefox", CancellationToken(), lambda _: None)
    first, = store.snapshot()
    assert first.title == "From analysis"
    assert [item.state for item in first.items] == [TaskState.FAILED, TaskState.COMPLETED]
    assert len(backend.calls) == 1
    store.retry(first.id)
    manager.run(first.id, "firefox", CancellationToken(), lambda _: None)
    assert calls == [(PLAYLIST, "firefox", True)] and len(backend.calls) == 1
    assert store.snapshot()[0].items[1].output == first.items[1].output


def test_failure_to_persist_intent_prevents_publication(tmp_path, monkeypatch):
    store, output, task = batch(tmp_path)

    def unavailable(*_):
        raise QueueError("synthetic database write failure")

    monkeypatch.setattr(store, "prepare_publication", unavailable)
    with pytest.raises(QueueError, match="write failure"):
        QueueManager(store, None, FixtureBackend()).run(task.id, None, CancellationToken(), lambda _: None)
    saved = store.snapshot()[0]
    assert saved.state is TaskState.INTERRUPTED and not saved.uncertain
    assert not any(path.is_file() for path in output.iterdir())
    assert list(output.glob(".youtube-downloader-*/same name.mp4"))
    store.retry(task.id)


@pytest.mark.parametrize("fault", ["racing-name", "windows-rename"])
def test_publication_intent_follows_exact_no_clobber_destination(tmp_path, monkeypatch, fault):
    if fault == "windows-rename" and os.name != "nt":
        pytest.skip("Windows no-replace rename path")
    store = QueueStore(tmp_path / "queue.sqlite3")
    output = tmp_path / "outputs"
    store.add((QueueAddition(DownloadRequest(VIDEO, output, MediaType.VIDEO)),))
    link = os.link

    def publish(source, destination, *, follow_symlinks):
        assert store.snapshot()[0].uncertain  # Intent has been committed before any filesystem attempt.
        if fault == "windows-rename":
            raise OSError(errno.EXDEV, "simulated unavailable hard-link operation")
        if destination.name == "same name.mp4":
            destination.write_bytes(b"racing owner file")
        return link(source, destination, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(os, "link", publish)
    QueueManager(store, None, FixtureBackend()).run(None, None, CancellationToken(), lambda _: None)
    task, = store.snapshot()
    assert task.state is TaskState.COMPLETED and not task.uncertain
    assert task.items[0].output.read_bytes() == b"synthetic validated output"
    if fault == "racing-name":
        assert task.items[0].output.name == "same name (1).mp4"
        assert (output / "same name.mp4").read_bytes() == b"racing owner file"


_CRASH = """
import os, sys
from pathlib import Path
from youtube_downloader.core.download_queue import QueueEntry
from youtube_downloader.core.models import DownloadResult
from youtube_downloader.core.operation import CancellationToken
from youtube_downloader.services.artifacts import AttemptArtifacts
from youtube_downloader.services.queue_store import QueueStore
store = QueueStore(Path(sys.argv[1]))
boundary = sys.argv[2]
with store.runner():
    task = store.claim(None, None)
    url = 'https://www.youtube.com/watch?v=abcdefghijk'
    entries = (QueueEntry(1, url, 'Crash fixture'),)
    if boundary == 'playlist-published':
        entries += (QueueEntry(2, url, 'Remaining duplicate'),)
    item, *_ = store.expand(task, 'Crash fixture', entries)
    store.begin_item(task, item.id)
    artifacts = AttemptArtifacts(task.request.output_dir)
    source = artifacts.directory / 'same name.mp4'
    source.write_bytes(b'synthetic validated output')
    if boundary == 'before-intent':
        os._exit(17)
    def prepare(proof):
        store.prepare_publication(task, item.id, proof)
        if boundary == 'intent-only':
            os._exit(17)
    path = artifacts.publish(source, before_publish=prepare, token=CancellationToken())
    artifacts.cleanup_success()
    if boundary == 'item-committed':
        store.finish_item(task, item.id, DownloadResult(True, 'Crash fixture', path, output_validated=True))
    os._exit(17)
"""


@pytest.mark.parametrize("boundary", ["before-intent", "intent-only", "published", "item-committed", "replaced", "tampered"])
def test_reconcile_controlled_process_exit_at_publication_boundaries(tmp_path, boundary):
    store = QueueStore(tmp_path / "queue.sqlite3")
    output = tmp_path / "outputs"
    store.add((QueueAddition(DownloadRequest(VIDEO, output, MediaType.VIDEO)),))
    killed = subprocess.run([sys.executable, "-c", _CRASH, str(store.path), boundary], timeout=10)
    assert killed.returncode == 17
    destination = output / "same name.mp4"
    if boundary == "replaced":
        destination.rename(output / "externally moved.mp4")
        destination.write_bytes(b"user replacement bytes")
    elif boundary == "tampered":
        before = destination.stat()
        destination.write_bytes(b"!" * before.st_size)
        os.utime(destination, ns=(before.st_atime_ns, before.st_mtime_ns))
    reopened = QueueStore(store.path)
    reopened.recover(CancellationToken())
    task, = reopened.snapshot()
    if boundary in {"published", "item-committed"}:
        assert task.state is TaskState.COMPLETED and task.items[0].output == destination
        assert destination.read_bytes() == b"synthetic validated output"
    else:
        assert task.state is TaskState.INTERRUPTED and task.items[0].output is None
        if boundary == "before-intent":
            assert not task.uncertain and not destination.exists()
            reopened.retry(task.id)
        else:
            assert task.uncertain
            with pytest.raises(QueueError, match="doğrulanamadı"):
                reopened.retry(task.id)
    if boundary == "replaced":
        assert destination.read_bytes() == b"user replacement bytes"
    if boundary == "tampered":
        assert destination.read_bytes().startswith(b"!")


def test_crash_before_playlist_child_database_commit_preserves_that_child_on_retry(tmp_path):
    store = QueueStore(tmp_path / "queue.sqlite3")
    output = tmp_path / "outputs"
    store.add((QueueAddition(DownloadRequest(PLAYLIST, output, MediaType.VIDEO)),))
    result = subprocess.run([sys.executable, "-c", _CRASH, str(store.path), "playlist-published"], timeout=10)
    assert result.returncode == 17
    store.recover(CancellationToken())
    recovered, = store.snapshot()
    assert recovered.state is TaskState.INTERRUPTED and not recovered.uncertain
    assert [item.state for item in recovered.items] == [TaskState.COMPLETED, TaskState.QUEUED]
    store.retry(recovered.id)
    backend = FixtureBackend()
    QueueManager(store, None, backend).run(recovered.id, None, CancellationToken(), lambda _: None)
    finished, = store.snapshot()
    assert finished.state is TaskState.COMPLETED
    assert finished.items[0].output == recovered.items[0].output
    assert backend.calls == [f"queue:{recovered.items[1].id}"]
