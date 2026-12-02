from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum

from youtube_downloader.core.errors import ErrorCode
from youtube_downloader.core.models import DownloadResult


class BatchState(str, Enum):
    COMPLETED = "completed"
    PARTIAL = "partial"
    CANCELLED = "cancelled"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class BatchSummary:
    state: BatchState
    successes: tuple[DownloadResult, ...]
    failures: tuple[DownloadResult, ...]
    cancelled: tuple[DownloadResult, ...]



def summarize_results(results: list[DownloadResult] | tuple[DownloadResult, ...]) -> BatchSummary:
    successes: list[DownloadResult] = []
    failures: list[DownloadResult] = []
    cancelled: list[DownloadResult] = []
    for item in results:
        if item.success:
            if item.output_validated and item.output_path is not None:
                successes.append(item)
            else:
                failures.append(replace(
                    item, success=False, output_path=None, output_validated=False,
                    error_code=ErrorCode.INVALID_OUTPUT.value,
                    error_message="Tamamlanan medya dosyası doğrulanamadı.",
                    error_detail="A committed, validated output path is required for completion.",
                ))
        elif item.error_code == ErrorCode.CANCELLED.value:
            cancelled.append(item)
        else:
            failures.append(item)

    if successes and (failures or cancelled):
        state = BatchState.PARTIAL
    elif successes:
        state = BatchState.COMPLETED
    elif cancelled and not failures:
        state = BatchState.CANCELLED
    else:
        state = BatchState.FAILED

    return BatchSummary(state, tuple(successes), tuple(failures), tuple(cancelled))
