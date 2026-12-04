from contextlib import closing
from dataclasses import replace
import hashlib
from pathlib import Path
import sqlite3

import pytest

from youtube_downloader.core.download_queue import QueueAddition, QueueEntry, QueueError, TaskState, encode_policy
from youtube_downloader.core.models import AudioFormat, DownloadRequest, DownloadResult, MediaType
from youtube_downloader.core.operation import CancellationToken
from youtube_downloader.services import queue_store
from youtube_downloader.services.artifacts import AttemptArtifacts
from youtube_downloader.services.history import Availability, HistoryItem, HistoryService, file_availability
from youtube_downloader.services.queue_store import QueueStore


VIDEO = "https://www.youtube.com/watch?v=abcdefghijk"
PLAYLIST = "https://www.youtube.com/playlist?list=PLtest123"


def request(tmp_path, url=VIDEO, media=MediaType.VIDEO):
    return DownloadRequest(url, tmp_path / "out", media, audio_format=AudioFormat.MP3)


def publish(task_request, callback):
    artifacts = AttemptArtifacts(task_request.output_dir)
    source = artifacts.directory / "fixture.mp4"
    source.write_bytes(b"verified media bytes")
    destination = artifacts.publish(source, before_publish=callback, token=CancellationToken())
    artifacts.cleanup_success()
    return DownloadResult(True, "Örnek", destination, output_validated=True)


def _version_one(path, tmp_path):
    with closing(sqlite3.connect(path)) as db, db:
        for command in queue_store._SCHEMA:
            db.execute(command)
        db.execute("PRAGMA user_version=1")
        policy = encode_policy(request(tmp_path))
        for position, (key, state) in enumerate((("kept", "queued"), ("old", "completed")), 1):
            db.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                       (key, key, VIDEO, "video", policy, position, state, int(key == "old"),
                        "old-attempt" if key == "old" else None, "2026-12-01T12:00:00+00:00",
                        "2026-12-01T12:01:00+00:00", None))
        db.execute("INSERT INTO attempts VALUES (?,?,?,?,?,?)",
                   ("old-attempt", "old", 1, "2026-12-01T12:00:00+00:00", "2026-12-01T12:01:00+00:00", "completed"))
        db.execute("INSERT INTO items VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   ("old-item", "old", 1, 1, VIDEO, "Old video", 0, "completed", "old-attempt",
                    str(tmp_path / "existing.mp4"), None))


def test_populated_v1_migration_is_atomic_and_preserves_queue(tmp_path, monkeypatch):
    store = QueueStore(tmp_path / "queue.sqlite3")
    _version_one(store.path, tmp_path)
    schema = queue_store.HISTORY_SCHEMA
    monkeypatch.setattr(queue_store, "HISTORY_SCHEMA", (*schema, "CREATE TABLE history (bad TEXT)"))
    with pytest.raises(QueueError):
        store.snapshot()
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 2
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='history'").fetchone()
    monkeypatch.setattr(queue_store, "HISTORY_SCHEMA", schema)
    replacement = tmp_path / "existing.mp4"
    replacement.write_bytes(b"existing unproven media")
    reopened = QueueStore(store.path)
    assert [value.state for value in reopened.snapshot()] == [TaskState.QUEUED, TaskState.COMPLETED]
    row, = HistoryService(reopened).page().rows
    assert row["item_id"] == "old-item" and row["attempt_id"] == "old-attempt"
    assert row["status"] == "completed" and row["availability"] is Availability.UNVERIFIED
    assert row["size"] is None and row["actual"] is None
    reopened.remove()
    assert len(HistoryService(QueueStore(store.path)).page().rows) == 1
    assert replacement.read_bytes() == b"existing unproven media"


def test_queue_history_retention_partial_playlist_duplicates_and_retry(tmp_path):
    store = QueueStore(tmp_path / "queue.sqlite3")
    history = HistoryService(store)
    store.add((QueueAddition(request(tmp_path, PLAYLIST), "Liste", (
        QueueEntry(1, VIDEO, "Repeated"), QueueEntry(2, VIDEO, "Repeated"), QueueEntry(3, VIDEO, "Third"),
    )),))
    attempt = store.claim(None, None)
    first, second, third = attempt.items
    store.begin_item(attempt, first.id)
    result = publish(attempt.request, lambda proof: store.prepare_publication(attempt, first.id, proof))
    store.finish_item(attempt, first.id, result)
    with pytest.raises(QueueError):
        store.finish_item(attempt, first.id, result)
    store.begin_item(attempt, second.id)
    store.finish_item(attempt, second.id, DownloadResult(False, "Second", error_code="network",
                                                         error_detail="Cookie: synthetic-private-cookie"))
    store.finish(attempt, cancelled=True)
    partial = history.page(status="partial").rows
    assert {row["status"] for row in partial} == {"completed", "failed", "cancelled"}
    assert {row["position"] for row in partial} == {1, 2, 3}
    assert all(row["playlist_title"] == "Liste" for row in partial)
    assert len({row["item_id"] for row in history.page().rows}) == 3
    assert b"synthetic-private-cookie" not in store.path.read_bytes()
    store.retry(attempt.id)
    retry = store.claim(None, None)
    for item in (second, third):
        store.begin_item(retry, item.id)
        latest = publish(retry.request, lambda proof: store.prepare_publication(retry, item.id, proof))
        store.finish_item(retry, item.id, latest)
    store.finish(retry)
    paths = tuple(item.output for item in store.snapshot()[0].items)
    assert len(history.page().rows) == 5
    store.remove()
    assert not store.snapshot()
    assert len(HistoryService(QueueStore(store.path)).page().rows) == 5
    assert all(path.is_file() for path in paths)


def test_reconciliation_history_atomic_on_write_failure_and_clear_preserves_evidence(tmp_path):
    store = QueueStore(tmp_path / "queue.sqlite3")
    history = HistoryService(store)
    store.add((QueueAddition(request(tmp_path)),))
    attempt = store.claim(None, None)
    item, = store.expand(attempt, "Fixture", (QueueEntry(1, VIDEO, "Fixture"),))
    store.begin_item(attempt, item.id)
    result = publish(attempt.request, lambda proof: store.prepare_publication(
        attempt, item.id, replace(proof, actual_quality="1080p · 60 FPS")))
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("CREATE TRIGGER blocked_history BEFORE INSERT ON history BEGIN SELECT RAISE(ABORT,'fixture'); END")
    with pytest.raises(QueueError):
        store.finish_item(attempt, item.id, result)
    history.remove()
    assert store.snapshot()[0].uncertain and result.output_path.is_file()
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("DROP TRIGGER blocked_history")
    for _ in range(2):
        store.recover(CancellationToken())
    assert store.snapshot()[0].state is TaskState.COMPLETED
    row, = history.page().rows
    assert row["status"] == "completed" and row["size"] == len(b"verified media bytes")
    assert row["actual"] == "1080p · 60 FPS"
    history.remove(row["id"])
    assert not history.page().rows and store.snapshot()[0].items[0].output.is_file()


def test_immediate_reconciliation_and_terminal_replay_respect_deleted_records(tmp_path):
    store = QueueStore(tmp_path / "queue.sqlite3")
    history = HistoryService(store)
    item = HistoryItem.from_request("immediate", "batch", "child", "attempt", "Fixture", request(tmp_path))
    result = publish(request(tmp_path), lambda proof: history.prepare_immediate(item, proof))
    with pytest.raises(QueueError):
        history.finish_immediate(item, DownloadResult(True, "Fixture", result.output_path, output_validated=False))
    assert not history.page().rows
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("CREATE TRIGGER blocked_history BEFORE INSERT ON history BEGIN SELECT RAISE(ABORT,'fixture'); END")
    with pytest.raises(QueueError):
        history.finish_immediate(item, result)
    history.remove()
    with closing(sqlite3.connect(store.path)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM immediate_publications").fetchone()[0] == 1
        db.execute("DROP TRIGGER blocked_history")
    store.recover(CancellationToken())
    history.finish_immediate(item, result)
    row, = history.page().rows
    assert history.open_target(row["id"]) == result.output_path
    assert history.open_target(row["id"], folder=True) == result.output_path.parent
    history.remove()
    history.finish_immediate(item, result)
    store.recover(CancellationToken())
    assert not history.page().rows and result.output_path.is_file()


def test_file_availability_keeps_completed_status_and_checks_metadata_only(tmp_path, monkeypatch):
    history = HistoryService(QueueStore(tmp_path / "queue.sqlite3"))
    item = HistoryItem.from_request("immediate", "batch", "child", "attempt", "Fixture", request(tmp_path))
    result = publish(request(tmp_path), lambda proof: history.prepare_immediate(item, proof))
    history.finish_immediate(item, result)
    monkeypatch.setattr(hashlib, "sha256", lambda *_: pytest.fail("History view hashed the media"))
    row, = history.page().rows
    assert row["availability"] is Availability.AVAILABLE
    original_open = Path.open

    def denied(path, *args, **kwargs):
        if path == result.output_path:
            raise PermissionError("fixture")
        return original_open(path, *args, **kwargs)

    with monkeypatch.context() as mock:
        mock.setattr(Path, "open", denied)
        assert history.page().rows[0]["availability"] is Availability.INACCESSIBLE
    result.output_path.unlink()
    assert history.page().rows[0]["availability"] is Availability.MISSING
    result.output_path.write_bytes(b"external replacement")
    row, = history.page().rows
    assert row["status"] == "completed" and row["availability"] is Availability.CHANGED
    with pytest.raises(QueueError):
        history.open_target(row["id"])
    assert file_availability(None, None) is Availability.NONE


def test_history_search_filters_and_bounded_newest_first_pages(tmp_path):
    history = HistoryService(QueueStore(tmp_path / "queue.sqlite3"))
    for index in range(43):
        media = MediaType.AUDIO if index % 2 else MediaType.VIDEO
        item = HistoryItem.from_request("immediate", "batch", str(index), "attempt", "Örnek", request(tmp_path, media=media))
        code = "cancelled" if index % 2 else "network"
        history.finish_immediate(item, DownloadResult(False, f"Örnek {index}", error_code=code))
    page = history.page(query="örNEK")
    assert len(page.rows) == 40 and page.more
    assert page.rows[0]["item_id"] == "42" and not history.page(offset=40).more
    assert len(history.page(offset=40).rows) == 3
    filtered = history.page(query="abcdefghijk", status="cancelled", media="mp3")
    assert len(filtered.rows) == 21 and all(row["media_type"] == "audio" for row in filtered.rows)
