"""DATA-002 / STAB-003 / STAB-002 deterministic embedded-backend contracts."""
from dataclasses import replace
from pathlib import Path

import pytest

from youtube_downloader.core.models import AudioFormat, DownloadRequest, MediaType, ProgressStage, QualityOption, VideoProfile
from youtube_downloader.core.operation import CancellationToken
from youtube_downloader.services.artifacts import AttemptArtifacts
from youtube_downloader.services.downloader import YtDlpBackend
from youtube_downloader.services.media_probe import ProbeResult


VIDEO = ProbeResult("mp4", "h264", "aac", 64, 64, 10, .2, 44100, 1)
AUDIO = ProbeResult("mp3", None, "mp3", duration=.2, audio_sample_rate=44100, audio_channels=1)
VIDEO_URL = "https://www.youtube.com/watch?v=abC123Def45"


class NoDependencies:
    def ffmpeg_path(self): return None
    def ffprobe_path(self): return None
    def deno_path(self): return None


@pytest.fixture
def backend(monkeypatch):
    monkeypatch.setattr("youtube_downloader.services.media_probe.MediaProbeService.probe", lambda *a, **kw: VIDEO)
    return YtDlpBackend(NoDependencies())


@pytest.fixture
def media_request(tmp_path):
    return DownloadRequest(VIDEO_URL, tmp_path, MediaType.VIDEO, video_profile=VideoProfile.BEST_QUALITY)


def install_engine(monkeypatch, extract):
    class Engine:
        def __init__(self, options): self.options, self.processors = options, []
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def add_post_processor(self, pp, when):
            if when == "after_move":
                self.processors.append(pp)
        def extract_info(self, url, download):
            def report(info):
                for pp in self.processors: pp.record(info)
            return extract(self.options, report)
    monkeypatch.setattr("youtube_downloader.services.downloader.yt_dlp.YoutubeDL", Engine)


def completed(options, report, *, name="final.mp4", acodec="aac"):
    output = Path(options["paths"]["home"]) / name
    output.write_bytes(b"synthetic completed media")
    info = {"filepath": str(output), "title": "Synthetic", "acodec": acodec}
    report(info)
    return info


def test_eng005_selected_audio_is_required_even_when_final_metadata_loses_it(backend, media_request, monkeypatch):
    monkeypatch.setattr("youtube_downloader.services.media_probe.MediaProbeService.probe",
                        lambda *a, **kw: replace(VIDEO, audio_codec=None))

    def extract(options, report):
        next(options["format"]({"formats": [{
            "format_id": "combined", "height": 64, "protocol": "https", "ext": "mp4",
            "vcodec": "avc1", "acodec": "aac", "url": "https://example.invalid/clip.mp4",
        }]}))
        return completed(options, report, acodec=None)

    install_engine(monkeypatch, extract)
    result = backend.download(media_request)
    assert result.error_code == "invalid_output"
    assert "audio stream required" in result.error_detail
    assert not (media_request.output_dir / "final.mp4").exists()


def test_eng005_opt_in_fallback_reports_a_proven_output_quality_difference(backend, media_request, monkeypatch):
    media_request = replace(media_request, quality=QualityOption(64, fps=20), allow_quality_fallback=True)

    def extract(options, report):
        next(options["format"]({"formats": [{
            "format_id": "combined", "height": 64, "fps": 20, "protocol": "https", "ext": "mp4",
            "vcodec": "avc1", "acodec": "aac", "url": "https://example.invalid/clip.mp4",
        }]}))
        return completed(options, report)

    install_engine(monkeypatch, extract)
    result = backend.download(media_request)
    assert result.success and result.output_validated
    assert result.quality_report.selection.fallback_reason
    assert result.quality_report.selection.source.fps == 20
    assert result.quality_report.actual.fps == 10


@pytest.mark.parametrize("name", ["final.part", "final.ytdl", "final.part-Frag0", "final.json", "final.jpg", "final.vtt"])
def test_data002_incomplete_and_sidecar_outputs_are_rejected(backend, media_request, monkeypatch, name):
    install_engine(monkeypatch, lambda options, report: completed(options, report, name=name))
    result = backend.download(media_request)
    assert not result.success and result.error_code == "invalid_output"
    assert not (media_request.output_dir / name).exists()


@pytest.mark.parametrize("kind", ["missing", "empty", "no-record", "empty-extractor", "two-finals"])
def test_data002_missing_or_ambiguous_authoritative_final_is_failure(backend, media_request, monkeypatch, kind):
    def extract(options, report):
        path = Path(options["paths"]["home"]) / "final.mp4"
        if kind != "missing": path.write_bytes(b"" if kind == "empty" else b"synthetic")
        info = {"filepath": str(path)}
        if kind != "no-record": report(info)
        if kind == "two-finals":
            other = path.with_name("other.mp4")
            other.write_bytes(b"other")
            report({"filepath": str(other)})
        return None if kind == "empty-extractor" else info
    install_engine(monkeypatch, extract)
    result = backend.download(media_request)
    assert not result.success and not result.output_validated
    assert not (media_request.output_dir / "final.mp4").exists()


def test_data002_stale_matching_id_and_newer_unrelated_files_preserved(backend, media_request, monkeypatch):
    stale = media_request.output_dir / "final [id].mp4"
    newer = media_request.output_dir / "newer [id].mp4"
    stale.write_bytes(b"stale sentinel")
    newer.write_bytes(b"recent unrelated sentinel")
    install_engine(monkeypatch, lambda options, report: {"id": "id", "filepath": str(stale)})
    result = backend.download(media_request)
    assert not result.success and stale.read_bytes() == b"stale sentinel"
    assert newer.read_bytes() == b"recent unrelated sentinel"


def test_data002_reported_external_existing_artifact_is_not_reused(backend, media_request, monkeypatch):
    external = media_request.output_dir / "existing.mp4"
    external.write_bytes(b"owner media")
    def extract(options, report):
        info = {"filepath": str(external), "acodec": "aac"}
        report(info)
        return info
    install_engine(monkeypatch, extract)
    assert not backend.download(media_request).success
    assert external.read_bytes() == b"owner media"


def test_data002_renamed_audio_final_wins_over_separate_intermediates(backend, media_request, monkeypatch):
    media_request = replace(media_request, media_type=MediaType.AUDIO, audio_format=AudioFormat.MP3)
    monkeypatch.setattr("youtube_downloader.services.media_probe.MediaProbeService.probe", lambda *a, **kw: AUDIO)
    def extract(options, report):
        directory = Path(options["paths"]["home"])
        for name in ("stream.f137.mp4", "stream.f140.m4a"):
            path = directory / name
            path.write_bytes(b"intermediate")
            options["progress_hooks"][0]({"status": "finished", "filename": str(path)})
        info = completed(options, report, name="renamed.mp3")
        info["_filename"] = str(directory / "stream.f137.mp4")
        return info
    install_engine(monkeypatch, extract)
    result = backend.download(media_request)
    assert result.success and result.output_validated and result.output_path.name == "renamed.mp3"
    assert result.output_path.read_bytes() == b"synthetic completed media"
    assert not list(media_request.output_dir.glob(".youtube-downloader-*"))


def test_data002_each_playlist_item_has_independent_private_output(backend, media_request, monkeypatch):
    install_engine(monkeypatch, lambda options, report: completed(options, report))
    first = backend.download(media_request)
    second = backend.download(replace(media_request, url="https://www.youtube.com/watch?v=abC123Def46"))
    assert first.success and second.success and first.output_path != second.output_path
    assert first.output_path.read_bytes() == second.output_path.read_bytes()


@pytest.mark.parametrize("stage", ["discovery", "options", "extraction", "callback", "probe", "finalize"])
def test_stab003_operational_faults_always_return_failed_result(backend, media_request, monkeypatch, stage):
    def fail(*args, **kwargs): raise PermissionError(f"synthetic {stage} failure")
    install_engine(monkeypatch, lambda options, report: completed(options, report))
    progress = None
    if stage == "discovery": monkeypatch.setattr(backend, "refresh_runtime_dependencies", fail)
    if stage == "options": monkeypatch.setattr(backend, "_build_options", fail)
    if stage == "extraction": install_engine(monkeypatch, fail)
    if stage == "callback":
        def extract(options, report):
            options["progress_hooks"][0]({"status": "downloading"})
            return completed(options, report)
        install_engine(monkeypatch, extract)
        progress = lambda event: fail() if event.stage is ProgressStage.DOWNLOADING else None
    if stage == "probe": monkeypatch.setattr("youtube_downloader.services.media_probe.MediaProbeService.probe", fail)
    if stage == "finalize": monkeypatch.setattr(AttemptArtifacts, "publish", fail)
    result = backend.download(media_request, progress)
    assert not result.success and result.error_code and stage in result.error_detail
    assert not (media_request.output_dir / "final.mp4").exists()


def test_stab003_cleanup_failure_is_reported_without_losing_finalized_output(backend, media_request, monkeypatch):
    install_engine(monkeypatch, lambda options, report: completed(options, report))
    def fail_cleanup(self): raise PermissionError("synthetic cleanup failure")
    monkeypatch.setattr(AttemptArtifacts, "cleanup_success", fail_cleanup)
    result = backend.download(media_request)
    assert result.success and result.output_validated and result.output_path.is_file()
    assert "cleanup failure" in result.error_detail and "retained" in result.error_detail


@pytest.mark.parametrize("point", ["before-start", "last-hook", "before-finalize"])
def test_stab002_accepted_precommit_cancellation_never_succeeds(backend, media_request, monkeypatch, point):
    token = CancellationToken()
    def extract(options, report):
        result = completed(options, report)
        if point == "last-hook": token.cancel()
        return result
    install_engine(monkeypatch, extract)
    if point == "before-start": token.cancel()
    if point == "before-finalize":
        original_validate = ProbeResult.validate_request
        def cancel_at_validation(self, *args, **kwargs):
            original_validate(self, *args, **kwargs)
            token.cancel()
        monkeypatch.setattr(ProbeResult, "validate_request", cancel_at_validation)
    result = backend.download(media_request, token=token)
    assert not result.success and result.error_code == "cancelled"
    assert not (media_request.output_dir / "final.mp4").exists()


def test_stab002_late_cancellation_preserves_committed_success(backend, media_request, monkeypatch):
    token = CancellationToken()
    install_engine(monkeypatch, lambda options, report: completed(options, report))
    original_publish = AttemptArtifacts.publish
    def cancel_after_commit(self, *args, **kwargs):
        output = original_publish(self, *args, **kwargs)
        token.cancel()
        return output
    monkeypatch.setattr(AttemptArtifacts, "publish", cancel_after_commit)
    result = backend.download(media_request, token=token)
    assert token.cancelled and result.success and result.output_validated and result.output_path.is_file()


def test_stab003_completion_notification_failure_keeps_committed_result(backend, media_request, monkeypatch):
    install_engine(monkeypatch, lambda options, report: completed(options, report))
    def callback(progress):
        if progress.stage is ProgressStage.COMPLETED:
            raise RuntimeError("completion notification failed")
    result = backend.download(media_request, callback)
    assert result.success and result.output_validated and "notification failed" in result.error_detail
