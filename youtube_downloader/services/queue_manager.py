from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from youtube_downloader.core.download_queue import QueueEntry, QueueError, QueueTask, TaskState, queue_url
from youtube_downloader.core.errors import ErrorCode, InvalidMediaURL, InvalidOutputError, classify_error
from youtube_downloader.core.models import DownloadProgress, DownloadResult, ProgressStage
from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.core.urls import URLIntent
from .engine_config import EngineConfig
from .queue_store import QueueStore


_PROCESSING = {ProgressStage.MERGING, ProgressStage.CONVERTING, ProgressStage.VALIDATING, ProgressStage.FINALIZING}


@dataclass(frozen=True, slots=True)
class QueueProgress:
    task_id: str
    revision: int
    state: TaskState
    progress: DownloadProgress | None = None


def playlist_entries(entries) -> tuple[QueueEntry, ...]:
    result = []
    for item in entries:
        try:
            media = queue_url(item.url) if item.can_attempt else None
        except (InvalidMediaURL, QueueError):
            media = None
        usable = media is not None and media.intent is URLIntent.VIDEO
        result.append(QueueEntry(item.position, media.url if usable else "", item.title, not usable))
    return tuple(result)


class QueueManager:
    def __init__(self, store: QueueStore, analyzer, backend):
        self.store, self.analyzer, self.backend = store, analyzer, backend

    def run(self, task_id: str | None, browser: str | None, token: CancellationToken,
            report: Callable[[QueueProgress], None]) -> None:
        with self.store.runner():
            self.store.reconcile_owned(token)
            while not token.cancelled:
                task = self.store.claim(task_id, browser)
                if task is None:
                    return
                state = self._run_task(task, token, report)
                report(QueueProgress(task.id, task.revision, state))
                if task_id is not None or state is TaskState.INTERRUPTED:
                    return

    def _run_task(self, task, token, report) -> TaskState:
        items = task.items
        # Resolve a playlist once; its durable child selection remains stable on retry.
        try:
            report(QueueProgress(task.id, task.revision, TaskState.ANALYZING))
            token.check()
            if not items:
                if task.intent is URLIntent.PLAYLIST:
                    config = EngineConfig(task.request.browser_cookies, task.request.prefer_standalone)
                    analysis = self.analyzer.analyze(task.request.url, config=config, token=token)
                    entries, title = playlist_entries(analysis.entries), analysis.title
                else:
                    entries, title = (QueueEntry(1, task.request.url, task.title),), task.title
                if not entries:
                    raise InvalidOutputError("The playlist has no queueable entries")
                token.check()
                items = self.store.expand(task, title, entries)
        except OperationCancelled:
            return self.store.finish(task, cancelled=True)
        except QueueError:
            self.store.finish(task, interrupted=True)
            raise
        except Exception as exc:
            return self.store.finish(task, error=classify_error(exc).code.value)

        pending = tuple(item for item in items if item.state is TaskState.QUEUED)
        try:
            for index, item in enumerate(pending, 1):
                if token.cancelled:
                    break
                self.store.begin_item(task, item.id)
                current = TaskState.DOWNLOADING
                persistence_error = None
                report(QueueProgress(task.id, task.revision, current))

                def progress(value: DownloadProgress) -> None:
                    nonlocal current, persistence_error
                    if value.stage in {ProgressStage.COMPLETED, ProgressStage.FAILED, ProgressStage.CANCELLED}:
                        return  # The database result, not an engine callback, settles this item.
                    if value.stage in _PROCESSING and current is TaskState.DOWNLOADING:
                        try:
                            self.store.processing(task, item.id)
                        except QueueError as exc:
                            persistence_error = exc
                            raise
                        current = TaskState.PROCESSING
                    report(QueueProgress(task.id, task.revision, current,
                                         replace(value, item_index=index, item_count=len(pending))))

                def prepare(proof) -> None:
                    nonlocal persistence_error
                    try:
                        self.store.prepare_publication(task, item.id, proof)
                    except QueueError as exc:
                        persistence_error = exc
                        raise

                result = self._download(task, item, token, progress, prepare)
                if persistence_error is not None:
                    raise persistence_error
                state = self.store.finish_item(task, item.id, result)
                if state in {TaskState.INTERRUPTED, TaskState.CANCELLED}:
                    return self.store.finish(task, cancelled=state is TaskState.CANCELLED)
            return self.store.finish(task, cancelled=token.cancelled)
        except Exception:
            self.store.finish(task, interrupted=True)
            raise

    def _download(self, task, item, token, report, prepare) -> DownloadResult:
        if item.entry.unavailable:
            return DownloadResult(False, item.entry.title, error_code=ErrorCode.VIDEO_UNAVAILABLE.value)
        try:
            result = self.backend.download(item.request(task.request), report, token=token, before_publish=prepare)
            if not isinstance(result, DownloadResult):
                raise TypeError("Download backend returned an invalid result")
            return result
        except Exception as exc:
            return DownloadResult(False, item.entry.title, error_code=classify_error(exc).code.value)
