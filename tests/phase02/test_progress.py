from __future__ import annotations

import subprocess
import sys

import pytest

from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.core.progress import FFmpegProgress, ProgressReporter, ProgressStage
from youtube_downloader.services.artifacts import AttemptArtifacts
from youtube_downloader.services.compatibility import CompatibilityService
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.services import processes


def test_eng006_transfer_exact_estimated_and_multiple_streams_are_stage_local():
    emitted = []
    reporter = ProgressReporter(emitted.append)
    reporter.set_streams(("video-1", "audio-1"))
    reporter.transfer({"status": "downloading", "total_bytes": 300, "downloaded_bytes": 100, "speed": 2048, "eta": 6,
                       "info_dict": {"format_id": "video-1", "acodec": "none"}})
    reporter.transfer({"status": "downloading", "total_bytes_estimate": 900, "downloaded_bytes": 600,
                       "info_dict": {"format_id": "audio-1", "vcodec": "none"}})
    first, second = emitted
    assert first.stage is ProgressStage.DOWNLOADING
    assert first.percent == pytest.approx(100 / 3) and (first.downloaded_bytes, first.total_bytes) == (100, 300)
    assert first.speed == "2.00 KiB/s" and first.eta == "00:06"
    assert not first.total_is_estimate and second.total_is_estimate
    assert (first.stream_index, first.stream_count, first.stream_kind) == (1, 2, "Video")
    assert (second.stream_index, second.stream_count, second.stream_kind) == (2, 2, "Ses")
    assert second.percent == pytest.approx(200 / 3)


@pytest.mark.parametrize("values", [
    {"total_bytes": 0, "downloaded_bytes": 12},
    {"total_bytes": "not available", "downloaded_bytes": float("nan"), "eta": float("inf")},
    {"total_bytes_estimate": 10, "downloaded_bytes": 11, "speed": -1},
    {"total_bytes": True, "downloaded_bytes": -1},
    {},
])
def test_eng006_unknown_or_malformed_transfer_is_indeterminate(values):
    emitted = []
    ProgressReporter(emitted.append).transfer({"status": "downloading", **values})
    assert emitted[0].percent is None and emitted[0].eta == ""


def test_eng006_transfer_finished_and_internal_merging_never_complete_the_operation():
    emitted = []
    reporter = ProgressReporter(emitted.append)
    reporter.transfer({"status": "finished", "filename": "synthetic.tmp"})
    reporter.postprocessing({"status": "started", "postprocessor": "Merger"})
    reporter.postprocessing({"status": "started", "postprocessor": "FFmpegExtractAudio"})
    reporter.stage(ProgressStage.VALIDATING)
    reporter.stage(ProgressStage.FINALIZING)
    assert [event.stage for event in emitted] == [ProgressStage.PREPARING, ProgressStage.MERGING,
        ProgressStage.CONVERTING, ProgressStage.VALIDATING, ProgressStage.FINALIZING]
    assert all(event.percent is None for event in emitted)


def test_eng006_progress_coalesces_rapid_updates_without_losing_stage_transition():
    elapsed, emitted = [0.0], []
    reporter = ProgressReporter(emitted.append, clock=lambda: elapsed[0])
    for downloaded in (1, 2, 3, 4):
        reporter.transfer({"status": "downloading", "downloaded_bytes": downloaded, "total_bytes": 10})
    elapsed[0] = 0.2
    reporter.transfer({"status": "downloading", "downloaded_bytes": 8, "total_bytes": 10})
    reporter.transfer({"status": "finished"})
    assert [event.downloaded_bytes for event in emitted] == [1, 8, None]
    assert emitted[-1].stage is ProgressStage.PREPARING


def test_eng006_ffmpeg_progress_blocks_use_real_timestamps_and_indeterminate_duration():
    parser = FFmpegProgress()
    assert parser.feed(b"frame=1\r\nout_time_us=5") == ()
    assert parser.feed(b"00000\r\nprogress=continue\r\n") == (0.5,)
    assert parser.feed(b"out_time_ms=750000\nprogress=continue\nout_time=00:00:01.500\nprogress=end\n") == (0.75, 1.5)
    assert parser.feed(b"out_time_us=N/A\nout_time=invalid\nprogress=end\n") == (None,)
    emitted = []
    reporter = ProgressReporter(emitted.append, interval=0)
    reporter.conversion(0.5, None)
    reporter.conversion(0.5, 2.0)
    assert [event.percent for event in emitted] == [None, 25.0]


def test_eng006_streamed_process_stdout_observer_cancellation_reaps_owned_child(monkeypatch):
    token = CancellationToken()
    started = []
    original = subprocess.Popen

    def capture(*args, **kwargs):
        process = original(*args, **kwargs)
        started.append(process)
        return process

    def stop(chunk):
        assert b"progress=continue" in chunk
        token.cancel()
        token.check()

    monkeypatch.setattr(processes.subprocess, "Popen", capture)
    # Use the interpreter itself to exercise direct-child cleanup on Windows.
    interpreter = getattr(sys, "_base_executable", sys.executable)
    command = [interpreter, "-c", "import time; print('progress=continue', flush=True); time.sleep(20)"]
    with pytest.raises(OperationCancelled):
        processes.run_owned(command, token, timeout=4, on_stdout=stop)
    assert len(started) == 1 and started[0].poll() is not None


def test_eng006_real_owned_ffmpeg_emits_machine_progress(tmp_path):
    dependencies = DependencyService()
    ffmpeg, ffprobe = dependencies.ffmpeg_path(), dependencies.ffprobe_path()
    if not ffmpeg or not ffprobe:
        pytest.skip("Local FFmpeg and FFprobe not available")
    artifacts = AttemptArtifacts(tmp_path)
    source = artifacts.directory / "source.mkv"
    subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=c=black:s=32x32:r=10:d=0.3", "-c:v", "mpeg4", str(source)], check=True, timeout=15)
    seen, plans = [], []
    output, probe, converted = CompatibilityService(ffmpeg, ffprobe).prepare_universal_mp4(
        source, artifacts, on_progress=lambda seconds, duration: seen.append((seconds, duration)),
        before_processing=lambda plan, media: plans.append((plan, media)),
    )
    assert converted and output.stat().st_size > 0 and probe.is_universal_mp4
    assert len(plans) == 1 and plans[0][0].video_codec == "libx264"
    assert seen[0][0] is None and any(seconds and seconds > 0 and duration > 0 for seconds, duration in seen)
    assert source.exists() and not (tmp_path / output.name).exists()
