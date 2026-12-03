from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from threading import Lock
from uuid import uuid4

from PySide6.QtCore import QObject, Signal, Slot

from youtube_downloader.core.batch import DownloadAttempt, DownloadAttemptResult
from youtube_downloader.core.download_queue import QueueTask
from youtube_downloader.core.errors import ErrorCode, classify_error, redact_technical_detail
from youtube_downloader.core.models import DownloadProgress, DownloadRequest, DownloadResult
from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.core.results import BatchState, summarize_results
from youtube_downloader.services.analyzer import MediaAnalyzer
from youtube_downloader.services.dependency_repair import DependencyRepairService
from youtube_downloader.services.downloader import YtDlpBackend
from youtube_downloader.services.engine_config import EngineConfig
from youtube_downloader.services.thumbnail import fetch_thumbnail


class OperationKind(str, Enum):
    ANALYSIS = "analysis"
    DOWNLOAD = "download"
    REPAIR = "repair"


class OperationState(str, Enum):
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class OperationOutcome:
    operation_id: str
    kind: OperationKind
    state: OperationState
    payload: object = None
    error: Exception | None = None


class _OperationWorker(QObject):
    """One semantic terminal event; native thread completion is a separate event."""

    terminal = Signal(object)
    progress = Signal(str, object)

    def __init__(self, kind: OperationKind, operation_id: str | None,
                 token: CancellationToken | None):
        super().__init__()
        self.kind = kind
        self.operation_id = operation_id or uuid4().hex
        self.token = token or CancellationToken()
        self.outcome: OperationOutcome | None = None
        self._ran = False
        self.runner = None
        self._terminal_lock = Lock()

    @Slot()
    def execute(self) -> None:
        if self.runner is None:
            self.run()
            return
        try:
            with self.runner():
                self.run()
        except Exception as exc:
            self._settle(OperationState.FAILED, error=exc)

    def _begin_run(self) -> bool:
        with self._terminal_lock:
            if self._ran:
                return False
            self._ran = True
            return True

    def _settle(self, state: OperationState, payload=None, error: Exception | None = None) -> None:
        with self._terminal_lock:
            if self.outcome is not None:
                return
            self.outcome = OperationOutcome(self.operation_id, self.kind, state, payload, error)
        self.terminal.emit(self.outcome)


class AnalysisWorker(_OperationWorker):
    def __init__(self, analyzer: MediaAnalyzer, url: str, operation_id: str | None = None,
                 token: CancellationToken | None = None, *, config: EngineConfig | None = None):
        super().__init__(OperationKind.ANALYSIS, operation_id, token)
        self.analyzer = analyzer
        self.url = url
        self.config = config

    @Slot()
    def run(self) -> None:
        if not self._begin_run():
            return
        try:
            self.token.check()
            result = self.analyzer.analyze(self.url, config=self.config, token=self.token)
            self.token.check()
            thumbnail = fetch_thumbnail(result.thumbnail, token=self.token)
            with self.token.finalize():
                self._settle(OperationState.COMPLETED, (result, thumbnail))
        except OperationCancelled as exc:
            self._settle(OperationState.CANCELLED, error=exc)
        except Exception as exc:
            self._settle(OperationState.FAILED, error=exc)


class DownloadWorker(_OperationWorker):
    def __init__(self, backend: YtDlpBackend, requests: list[DownloadRequest],
                 operation_id: str | None = None, token: CancellationToken | None = None,
                 *, attempt: DownloadAttempt | None = None):
        super().__init__(OperationKind.DOWNLOAD, operation_id, token)
        self.backend = backend
        self.requests = tuple(requests)
        self.attempt = attempt

    @staticmethod
    def _failed_result(exc: Exception) -> DownloadResult:
        error = classify_error(exc)
        return DownloadResult(False, "Video", error_code=error.code.value,
                              error_message=error.user_message, error_detail=error.technical_message)

    def _settle_download(self, results: list[DownloadResult], error: Exception | None = None) -> None:
        if self.attempt is None and error is not None:
            state = OperationState.CANCELLED if isinstance(error, OperationCancelled) else OperationState.FAILED
            self._settle(state, tuple(results), error)
            return
        if error is not None:
            results.extend(self._failed_result(error) for _ in self.requests[len(results):])

        summary = summarize_results(results)
        if summary.state is BatchState.COMPLETED:
            state = OperationState.COMPLETED
        elif summary.cancelled and not summary.failures:
            state = OperationState.CANCELLED
        else:
            state = OperationState.FAILED

        payload = tuple(results)
        if self.attempt is not None:
            missing = []
            for path in self.attempt.committed_paths:
                if self.token.cancelled:
                    break
                try:
                    if path.is_file() and not path.is_symlink():
                        continue
                except OSError:
                    pass
                missing.append(path)
            payload = DownloadAttemptResult(self.attempt, payload, tuple(missing))
        self._settle(state, payload)

    @Slot()
    def run(self) -> None:
        if not self._begin_run():
            return
        results: list[DownloadResult] = []
        try:
            if not self.requests:
                raise ValueError("No download tasks were supplied")
            total = len(self.requests)
            for index, request in enumerate(self.requests):
                if self.token.cancelled:
                    results.extend(self._failed_result(OperationCancelled()) for _ in self.requests[index:])
                    break

                def report(progress: DownloadProgress, i=index + 1):
                    self.token.check()
                    self.progress.emit(self.operation_id, replace(progress, item_index=i, item_count=total))

                try:
                    if request.unavailable_reason:
                        result = DownloadResult(False, "Playlist öğesi", error_code=ErrorCode.VIDEO_UNAVAILABLE.value,
                                                error_message=request.unavailable_reason)
                    else:
                        result = self.backend.download(request, report, token=self.token)
                    if not isinstance(result, DownloadResult):
                        raise TypeError("Download backend returned an invalid result")
                except OperationCancelled as exc:
                    result = self._failed_result(exc)
                except Exception as exc:
                    result = self._failed_result(exc)
                results.append(result)
                if result.error_code == ErrorCode.CANCELLED.value:
                    results.extend(self._failed_result(OperationCancelled()) for _ in self.requests[index + 1:])
                    break

            self._settle_download(results)
        except Exception as exc:
            self._settle_download(results, exc)


class DependencyRepairWorker(_OperationWorker):
    def __init__(self, service: DependencyRepairService, components: set[str],
                 operation_id: str | None = None, token: CancellationToken | None = None):
        super().__init__(OperationKind.REPAIR, operation_id, token)
        self.service = service
        self.components = set(components)

    @Slot()
    def run(self) -> None:
        if not self._begin_run():
            return
        try:
            self.token.check()

            def report(progress):
                self.token.check()
                self.progress.emit(self.operation_id, progress)

            result = self.service.repair(self.components, report, token=self.token)
            # Repair owns its activation boundary; late cancellation cannot undo it.
            self._settle(OperationState.COMPLETED if result.success else OperationState.FAILED, result)
        except OperationCancelled as exc:
            self._settle(OperationState.CANCELLED, error=exc)
        except Exception as exc:
            self._settle(OperationState.FAILED, error=exc)


@dataclass(frozen=True, slots=True)
class QueueOutcome:
    tasks: tuple[QueueTask, ...] | None
    message: str = ""
    clear_input: bool = False
    ran_tasks: bool = False


class QueueWorker(_OperationWorker):
    def __init__(self, store, command, operation_id, token, *, clear_input=False, run_tasks=False):
        super().__init__(OperationKind.DOWNLOAD, operation_id, token)
        self.store, self.command = store, command
        self.clear_input = clear_input
        self.run_tasks = run_tasks

    @Slot()
    def run(self) -> None:
        if not self._begin_run():
            return
        error = ""
        try:
            self.token.check()
            self.command(self.token, lambda event: self.progress.emit(self.operation_id, event))
        except OperationCancelled:
            pass
        except Exception as exc:
            error = redact_technical_detail(exc)
        try:
            tasks = self.store.snapshot()
        except Exception as exc:
            tasks = None
            error = error or redact_technical_detail(exc)
        state = (OperationState.FAILED if error else OperationState.CANCELLED if self.token.cancelled
                 else OperationState.COMPLETED)
        self._settle(state, QueueOutcome(tasks, error, self.clear_input and not error and not self.token.cancelled,
                                        self.run_tasks))
