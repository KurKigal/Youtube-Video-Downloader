from contextlib import closing
from dataclasses import replace
import json
import os
import sqlite3

import pytest

from youtube_downloader.core.download_queue import QueueAddition, QueueEntry, QueueError, TaskState
from youtube_downloader.core.models import DownloadRequest, DownloadResult, MediaType
from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.services.artifacts import ArtifactError, AttemptArtifacts
from youtube_downloader.services.history import HISTORY_SCHEMA, HistoryItem, HistoryService
from youtube_downloader.services.queue_store import QueueStore, _SCHEMA


VIDEO = "https://www.youtube.com/watch?v=abcdefghijk"


def bundle(tmp_path):
    store = QueueStore(tmp_path / "queue.sqlite3")
    output = tmp_path / "downloads"
    store.add((QueueAddition(DownloadRequest(VIDEO, output, MediaType.VIDEO)),))
    task = store.claim(None, None)
    item, = store.expand(task, "Fixture", (QueueEntry(1, VIDEO, "Fixture"),))
    store.begin_item(task, item.id)
    artifacts = AttemptArtifacts(output)
    source = artifacts.directory / "primary.mp4"
    caption = artifacts.directory / "subtitle.srt"
    thumb = artifacts.directory / "picture.png"
    for path, contents in ((source, b"fixture media"), (caption, b"fixture caption"), (thumb, b"fixture thumbnail")):
        path.write_bytes(contents)
    return store, task, item, artifacts, source, ((".tr.srt", caption), (".png", thumb))


def test_complete_receipt_requires_every_output_before_recovery(tmp_path):
    store, task, item, artifacts, source, sidecars = bundle(tmp_path)
    token = CancellationToken()
    primary, auxiliary = artifacts.publish_bundle(source, "Set.mp4", sidecars, token=token,
        before_publish=lambda proof: store.prepare_publication(task, item.id, replace(proof, actual_quality="Fixture · SRT")))
    artifacts.cleanup_success()
    temporary_name = auxiliary[0].with_name("moved for recovery.srt")
    auxiliary[0].rename(temporary_name)
    store.recover(token)
    assert store.snapshot()[0].state is TaskState.INTERRUPTED and store.snapshot()[0].uncertain
    assert not HistoryService(store).page().rows
    auxiliary[0].write_bytes(b"owner replacement")
    store.recover(token)
    assert auxiliary[0].read_bytes() == b"owner replacement" and not HistoryService(store).page().rows
    auxiliary[0].unlink()
    temporary_name.rename(auxiliary[0])
    store.recover(token)
    restored, = store.snapshot()
    row, = HistoryService(store).page().rows
    assert restored.state is TaskState.COMPLETED and row["output"] == str(primary)
    assert [value["path"] for value in json.loads(row["companions"])] == [str(path) for path in auxiliary]
    assert row["actual"] == "Fixture · SRT"
    store.remove()
    HistoryService(store).remove()
    assert all(path.is_file() for path in (primary, *auxiliary))


def test_partial_bundle_publication_preserves_racing_file_and_blocks_retry(tmp_path, monkeypatch):
    store, task, item, artifacts, source, sidecars = bundle(tmp_path)
    token = CancellationToken()
    original = os.link

    def race(path, destination, **kwargs):
        if destination.name == "Set.mp4":
            destination.write_bytes(b"owner file")
        return original(path, destination, **kwargs)

    monkeypatch.setattr(os, "link", race)
    with pytest.raises(ArtifactError, match="kısmen"):
        artifacts.publish_bundle(source, "Set.mp4", sidecars, token=token,
            before_publish=lambda proof: store.prepare_publication(task, item.id, proof))
    assert store.finish_item(task, item.id, DownloadResult(False, "Set", error_code="invalid_output")) is TaskState.INTERRUPTED
    store.finish(task)
    store.recover(token)
    with pytest.raises(QueueError):
        store.retry(task.id)
    assert (artifacts.output_dir / "Set.mp4").read_bytes() == b"owner file"
    assert (artifacts.output_dir / "Set.tr.srt").read_bytes() == b"fixture caption"
    assert not HistoryService(store).page().rows


def test_bundle_cancellation_gate_and_validation(tmp_path):
    store, task, item, artifacts, source, sidecars = bundle(tmp_path)
    token = CancellationToken()
    token.cancel()
    with pytest.raises(OperationCancelled):
        artifacts.publish_bundle(source, "Set.mp4", sidecars, before_publish=None, token=token)
    assert not any(path.is_file() for path in artifacts.output_dir.iterdir())
    token = CancellationToken()

    def late_cancel(proof):
        store.prepare_publication(task, item.id, proof)
        token.cancel()

    primary, companions = artifacts.publish_bundle(source, "Set.mp4", sidecars, before_publish=late_cancel, token=token)
    assert token.cancelled and all(path.is_file() for path in (primary, *companions))
    state = store.finish_item(task, item.id, DownloadResult(True, "Set", primary, output_validated=True,
                                                           sidecar_paths=companions))
    assert state is TaskState.COMPLETED


def test_v2_history_row_survives_nullable_companion_migration(tmp_path):
    path = tmp_path / "queue.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        for command in (*_SCHEMA, *HISTORY_SCHEMA):
            db.execute(command)
        db.execute("PRAGMA user_version = 2")
        db.execute("INSERT INTO history_events VALUES ('queue','task','item','attempt')")
        db.execute("""INSERT INTO history(origin,task_id,item_id,attempt_id,title,url,media_type,format,requested,ended_at,status)
                      VALUES ('queue','task','item','attempt','Old title',?,'video','mp4','Best','2026-12-03T12:00:00+00:00','failed')""",
                   (VIDEO,))
    record, = HistoryService(QueueStore(path)).page().rows
    assert record["title"] == "Old title" and record["actual"] is None and record["companions"] is None
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 3


def test_unsettled_immediate_bundle_blocks_new_attempt_before_transfer(tmp_path):
    store, task, _, artifacts, source, sidecars = bundle(tmp_path)
    history = HistoryService(store)
    item = HistoryItem.from_request("immediate", "batch", "item", "attempt", "Title", task.request)
    primary, paths = artifacts.publish_bundle(source, "Set.mp4", sidecars, token=CancellationToken(),
                                              before_publish=lambda proof: history.prepare_immediate(item, proof))
    next_attempt = replace(item, attempt_id="next")
    with pytest.raises(QueueError, match="Önceki yayımlama"):
        history.check_immediate(next_attempt)
    assert not history.page().rows
    history.finish_immediate(item, DownloadResult(True, "Title", primary, output_validated=True, sidecar_paths=paths))
    history.check_immediate(next_attempt)
