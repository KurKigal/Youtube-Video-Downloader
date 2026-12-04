from concurrent.futures import ThreadPoolExecutor
import os
import sqlite3
import subprocess
import sys
from time import monotonic, sleep

import pytest

from youtube_downloader.core.download_queue import QueueAddition, QueueEntry, QueueError, TaskState, require_transition
from youtube_downloader.core.models import DownloadRequest, MediaType, QualityOption
from youtube_downloader.core.operation import CancellationToken
from youtube_downloader.services import queue_store
from youtube_downloader.services.queue_store import QueueStore


VIDEO = "https://www.youtube.com/watch?v=abcdefghijk"
SECOND = "https://youtu.be/0123456789A"
PLAYLIST = "https://www.youtube.com/playlist?list=PLtest123"


@pytest.fixture
def store(tmp_path):
    return QueueStore(tmp_path / "queue.sqlite3")


def test_schema_initialization_and_transactional_failed_migration(store, monkeypatch):
    original = queue_store._SCHEMA
    monkeypatch.setattr(queue_store, "_SCHEMA", (*original, "CREATE TABLE tasks (duplicate INTEGER)"))
    with pytest.raises(QueueError, match="veritabanı"):
        store.snapshot()
    with sqlite3.connect(store.path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 0
        assert not db.execute("SELECT name FROM sqlite_master").fetchall()
    monkeypatch.setattr(queue_store, "_SCHEMA", original)
    assert store.snapshot() == ()
    with sqlite3.connect(store.path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 3
        db.execute("PRAGMA user_version = 4")
    before = store.path.read_bytes()
    with pytest.raises(QueueError, match="uyumlu değil"):
        store.snapshot()
    assert store.path.read_bytes() == before


def test_database_lock_and_corruption_preserve_user_data(store, tmp_path):
    store.add((QueueAddition(DownloadRequest(VIDEO, tmp_path, MediaType.VIDEO)),))
    with sqlite3.connect(store.path) as db:
        db.execute("BEGIN IMMEDIATE")
        with pytest.raises(QueueError, match="kilitli"):
            store.add((QueueAddition(DownloadRequest(SECOND, tmp_path, MediaType.VIDEO)),))
    assert len(store.snapshot()) == 1
    store.path.write_bytes(b"existing non-database sentinel")
    with pytest.raises(QueueError, match="veritabanı"):
        store.snapshot()
    assert store.path.read_bytes() == b"existing non-database sentinel"


def test_order_policy_auth_privacy_and_duplicate_child_identity(store, tmp_path):
    options = DownloadRequest(PLAYLIST, tmp_path / "Çıktılar", MediaType.VIDEO, browser_cookies="firefox",
                              quality=QualityOption(1080, 60, "HDR10", "av1", "mp4"),
                              allow_quality_fallback=True, prefer_standalone=True)
    store.add((QueueAddition(options, "Playlist", (QueueEntry(3, VIDEO + "&sig=private123", "One"),
                                                  QueueEntry(9, VIDEO, "Repeated"))),
               QueueAddition(DownloadRequest(SECOND, tmp_path, MediaType.AUDIO))))
    first, second = store.snapshot()
    assert first.request == options and first.intent.value == "playlist"
    assert first.items[0].id != first.items[1].id
    assert [item.entry.position for item in first.items] == [3, 9]
    assert first.items[0].entry.url == first.items[1].entry.url == VIDEO
    store.move(second.id, -1)
    reopened = QueueStore(store.path)
    assert [task.id for task in reopened.snapshot()] == [second.id, first.id]
    with pytest.raises(QueueError, match="tarayıcı"):
        reopened.claim(first.id, None)
    assert reopened.snapshot()[1].revision == 0
    claimed = reopened.claim(first.id, "firefox")
    reopened.finish(claimed, cancelled=True)
    reopened.retry(first.id)
    assert reopened.snapshot()[1].items[1].id == first.items[1].id
    assert b"private123" not in store.path.read_bytes()


def test_batch_add_is_atomic_and_rejects_arbitrary_timing_data(store, tmp_path):
    additions = (QueueAddition(DownloadRequest(VIDEO, tmp_path, MediaType.VIDEO)),
                 QueueAddition(DownloadRequest(VIDEO + "&t=private123", tmp_path, MediaType.VIDEO)))
    with pytest.raises(QueueError, match="zaman"):
        store.add(additions)
    assert store.snapshot() == ()
    assert b"private123" not in store.path.read_bytes()


def test_pending_cancel_and_claim_races_and_stale_revisions(store, tmp_path):
    store.add((QueueAddition(DownloadRequest(VIDEO, tmp_path, MediaType.VIDEO)),))
    task_id = store.snapshot()[0].id
    store.cancel_pending(task_id)
    assert store.snapshot()[0].state is TaskState.CANCELLED
    store.retry(task_id)

    def claim():
        try:
            return QueueStore(store.path).claim(task_id, None)
        except QueueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = list(pool.map(lambda _: claim(), range(2)))
    winner, = [item for item in attempts if item is not None]
    store.finish(winner, error="network")
    store.retry(task_id)
    later = store.claim(task_id, None)
    assert later.revision == 2 and later.attempt_id != winner.attempt_id
    with pytest.raises(QueueError, match="artık geçerli değil"):
        store.finish(winner, cancelled=True)
    assert store.snapshot()[0].state is TaskState.ANALYZING
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT outcome FROM attempts WHERE id=?", (winner.attempt_id,)).fetchone()[0] == "failed"


def test_invalid_completion_and_removal_transitions(store, tmp_path):
    for state in (TaskState.QUEUED, TaskState.ANALYZING, TaskState.DOWNLOADING, TaskState.CANCELLED):
        with pytest.raises(QueueError, match="geçişi"):
            require_transition(state, TaskState.COMPLETED)
    store.add((QueueAddition(DownloadRequest(VIDEO, tmp_path, MediaType.VIDEO)),))
    task = store.claim(None, None)
    with pytest.raises(QueueError, match="Etkin"):
        store.remove(task.id)
    with pytest.raises(QueueError, match="tamamlanmadan"):
        store.finish(task)
    store.recover(CancellationToken())
    assert store.snapshot()[0].state is TaskState.INTERRUPTED


def test_separate_process_lease_excludes_recovery_until_owner_exits(store, tmp_path):
    store.add((QueueAddition(DownloadRequest(VIDEO, tmp_path, MediaType.VIDEO)),))
    script = """
import sys, time
from pathlib import Path
from youtube_downloader.services.queue_store import QueueStore
store = QueueStore(Path(sys.argv[1]))
with store.runner():
    store.claim(None, None)
    Path(sys.argv[2]).touch()
    time.sleep(30)
"""
    ready = tmp_path / "claimed"
    # The Windows virtual-environment launcher does not own the byte-range lock.
    interpreter = getattr(sys, "_base_executable", sys.executable)
    environment = dict(os.environ, PYTHONPATH=os.pathsep.join(path for path in sys.path if path))
    child = subprocess.Popen([interpreter, "-c", script, str(store.path), str(ready)], env=environment)
    try:
        deadline = monotonic() + 5
        while not ready.exists() and child.poll() is None and monotonic() < deadline:
            sleep(0.025)
        assert ready.exists()
        with pytest.raises(QueueError, match="Başka bir"):
            store.recover(CancellationToken())
        assert store.snapshot()[0].state is TaskState.ANALYZING
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=5)
    store.recover(CancellationToken())
    assert store.snapshot()[0].state is TaskState.INTERRUPTED
