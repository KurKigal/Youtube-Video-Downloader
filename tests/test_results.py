import pytest

from youtube_downloader.core.errors import ErrorCode
from youtube_downloader.core.models import DownloadResult
from youtube_downloader.core.results import BatchState, summarize_results


def test_cancelled_result_is_not_failure():
    result = DownloadResult(False, "Video", error_code=ErrorCode.CANCELLED.value)
    summary = summarize_results([result])
    assert summary.state is BatchState.CANCELLED
    assert not summary.failures
    assert len(summary.cancelled) == 1


def test_success_before_cancel_keeps_completed_result(tmp_path):
    path = tmp_path / "committed.mp4"
    path.write_bytes(b"test double for a previously validated artifact")
    summary = summarize_results([
        DownloadResult(True, "A", output_path=path, output_validated=True),
        DownloadResult(False, "B", error_code=ErrorCode.CANCELLED.value),
    ])
    assert summary.state is BatchState.PARTIAL
    assert len(summary.successes) == 1
    assert len(summary.cancelled) == 1


def test_real_failure_is_still_failure():
    summary = summarize_results([
        DownloadResult(False, "Video", error_code=ErrorCode.NETWORK.value),
    ])
    assert summary.state is BatchState.FAILED
    assert len(summary.failures) == 1

@pytest.mark.parametrize("has_output,is_validated", [(False, False), (False, True), (True, False)])
def test_eng001_success_requires_committed_validated_output(tmp_path, has_output, is_validated):
    result = DownloadResult(True, "Video", tmp_path / "output.mp4" if has_output else None,
                            output_validated=is_validated)
    summary = summarize_results([result])
    assert summary.state is BatchState.FAILED
    assert not summary.successes
    assert summary.failures[0].error_code == ErrorCode.INVALID_OUTPUT.value
    assert not summary.failures[0].success


@pytest.mark.parametrize("outcomes,state", [
    ("SS", BatchState.COMPLETED),
    ("FF", BatchState.FAILED),
    ("CC", BatchState.CANCELLED),
    ("SF", BatchState.PARTIAL),
    ("SC", BatchState.PARTIAL),
    ("FC", BatchState.FAILED),
    ("SFC", BatchState.PARTIAL),
])
def test_eng001_batch_state_and_counts_match_child_outcomes(tmp_path, outcomes, state):
    committed = tmp_path / "committed.mp4"
    committed.write_bytes(b"already committed media")
    values = {
        "S": DownloadResult(True, "Done", committed, output_validated=True),
        "F": DownloadResult(False, "Failed", error_code=ErrorCode.NETWORK.value),
        "C": DownloadResult(False, "Cancelled", error_code=ErrorCode.CANCELLED.value),
    }
    summary = summarize_results([values[outcome] for outcome in outcomes])
    assert summary.state is state
    assert len(summary.successes) == outcomes.count("S")
    assert len(summary.failures) == outcomes.count("F")
    assert len(summary.cancelled) == outcomes.count("C")
