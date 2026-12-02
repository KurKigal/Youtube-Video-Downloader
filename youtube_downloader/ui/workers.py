from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from threading import Lock
from uuid import uuid4

from PySide6.QtCore import QObject, Signal, Slot

from youtube_downloader.core.errors import ErrorCode, classify_error
from youtube_downloader.core.models import DownloadProgress, DownloadRequest, DownloadResult
from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.core.results import BatchState, summarize_results
from youtube_downloader.services.analyzer import MediaAnalyzer
from youtube_downloader.services.dependency_repair import DependencyRepairService
from youtube_downloader.services.downloader import YtDlpBackend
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
        self._terminal_lock = Lock()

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
                 token: CancellationToken | None = None):
        super().__init__(OperationKind.ANALYSIS, operation_id, token)
        self.analyzer = analyzer
        self.url = url

    @Slot()
    def run(self) -> None:
        if not self._begin_run():
            return
        try:
            self.token.check()
            result = self.analyzer.analyze(self.url, token=self.token)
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
                 operation_id: str | None = None, token: CancellationToken | None = None):
        super().__init__(OperationKind.DOWNLOAD, operation_id, token)
        self.backend = backend
        self.requests = tuple(requests)

    @staticmethod
    def _failed_result(exc: Exception) -> DownloadResult:
        error = classify_error(exc)
        return DownloadResult(False, "Video", error_code=error.code.value,
                              error_message=error.user_message, error_detail=error.technical_message)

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
                    if total > 1:
                        progress = replace(progress, status=f"{i}/{total} · {progress.status}")
                    self.progress.emit(self.operation_id, progress)

                try:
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

            summary = summarize_results(results)
            if summary.state is BatchState.COMPLETED:
                state = OperationState.COMPLETED
            elif summary.cancelled and not summary.failures:
                state = OperationState.CANCELLED
            else:
                state = OperationState.FAILED
            self._settle(state, tuple(results))
        except OperationCancelled as exc:
            self._settle(OperationState.CANCELLED, tuple(results), exc)
        except Exception as exc:
            self._settle(OperationState.FAILED, tuple(results), exc)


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
