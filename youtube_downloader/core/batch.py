from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from uuid import uuid4

from .errors import ErrorCode
from .models import DownloadRequest, DownloadResult


class AttemptKind(str, Enum):
    INITIAL = "initial"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class DownloadItem:
    request: DownloadRequest
    position: int
    result: DownloadResult | None = None

    @property
    def committed(self) -> bool:
        result = self.result
        return bool(result and result.success and result.output_validated and result.output_path is not None)


@dataclass(frozen=True, slots=True)
class DownloadAttempt:
    batch_id: str
    revision: int
    kind: AttemptKind
    items: tuple[DownloadItem, ...]
    committed_paths: tuple[Path, ...]


@dataclass(frozen=True, slots=True)
class DownloadAttemptResult:
    attempt: DownloadAttempt
    results: tuple[DownloadResult, ...]
    missing_committed: tuple[Path, ...] = ()
    history_warning: str = ""


@dataclass(frozen=True, slots=True)
class DownloadBatch:
    batch_id: str
    revision: int
    items: tuple[DownloadItem, ...]

    @classmethod
    def begin(cls, requests: list[tuple[DownloadRequest, int]]) -> DownloadBatch:
        batch_id = uuid4().hex
        items = tuple(DownloadItem(replace(request, recovery_key=f"{batch_id}:{index}"), position)
                      for index, (request, position) in enumerate(requests, start=1))
        return cls(batch_id, 0, items)

    def plan(self, kind: AttemptKind) -> DownloadAttempt | None:
        def eligible(item: DownloadItem) -> bool:
            if kind is AttemptKind.INITIAL:
                return self.revision == 0 and item.result is None
            if item.result is None or item.committed:
                return False
            cancelled = item.result.error_code == ErrorCode.CANCELLED.value
            return cancelled == (kind is AttemptKind.CANCELLED)

        selected = tuple(item for item in self.items if eligible(item))
        if not selected:
            return None
        committed = tuple(item.result.output_path for item in self.items if item.committed)
        return DownloadAttempt(self.batch_id, self.revision, kind, selected, committed)

    def apply(self, outcome: DownloadAttemptResult) -> DownloadBatch | None:
        attempt = outcome.attempt
        if self.plan(attempt.kind) != attempt or len(attempt.items) != len(outcome.results):
            return None
        outcomes = {item.request.recovery_key: result for item, result in zip(attempt.items, outcome.results, strict=True)}
        items = tuple(replace(item, result=outcomes[item.request.recovery_key])
                      if item.request.recovery_key in outcomes else item for item in self.items)
        return replace(self, revision=self.revision + 1, items=items)

    @property
    def results(self) -> tuple[DownloadResult, ...]:
        return tuple(item.result for item in self.items if item.result is not None)
