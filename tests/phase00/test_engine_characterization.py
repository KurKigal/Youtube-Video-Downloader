"""Offline Phase 00 observations, NOT acceptance tests for safe V3 behavior.

These tests deliberately record current defects. A passing observation means the
defect was reproduced; Phase 01/02 must replace it with the desired safety test.
All filesystem mutations are confined to pytest temporary directories. No real
media, browser profile, authenticated session, or external service is accessed.
"""

from dataclasses import replace
from pathlib import Path

import pytest
from yt_dlp import YoutubeDL

from youtube_downloader.core.formats import build_format_selector, quality_options_from_formats
from youtube_downloader.core.models import DownloadRequest, MediaType, VideoProfile
from youtube_downloader.core.results import BatchState, summarize_results
from youtube_downloader.services.analyzer import MediaAnalyzer
from youtube_downloader.services.compatibility import CompatibilityService
from youtube_downloader.services.downloader import YtDlpBackend
from youtube_downloader.services.media_probe import ProbeResult


class NoRuntimeDependencies:
    """Avoid discovery or execution of any installed external component."""

    def ffmpeg_path(self):
        return None

    def ffprobe_path(self):
        return None

    def deno_path(self):
        return None


@pytest.fixture
def backend():
    return YtDlpBackend(NoRuntimeDependencies())


@pytest.fixture
def request_for(tmp_path):
    return DownloadRequest(
        "https://example.invalid/video", tmp_path, MediaType.VIDEO,
        video_profile=VideoProfile.BEST_QUALITY,
    )


def fake_extraction(monkeypatch, extract):
    class FakeYoutubeDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download):
            return extract(self.opts)

    monkeypatch.setattr("youtube_downloader.services.downloader.yt_dlp.YoutubeDL", FakeYoutubeDL)


@pytest.mark.parametrize("suffix", [".webm", ".mp4"])
def test_observed_data_001_conversion_removes_existing_sibling_or_backup(tmp_path, monkeypatch, suffix):
    source = tmp_path / f"synthetic{suffix}"
    source.write_bytes(b"synthetic input")
    other = source.with_suffix(".mp4") if suffix == ".webm" else source.with_suffix(".mp4.old")
    other.write_bytes(b"synthetic pre-existing owner data")
    service = CompatibilityService("mock-ffmpeg", "mock-ffprobe")
    probes = iter([ProbeResult("matroska,webm", "vp9", "opus"), ProbeResult("mp4", "h264", "aac")])
    monkeypatch.setattr(service.probe_service, "probe", lambda path: next(probes))

    class FakeProcess:
        returncode = 0

        def __init__(self, command, **kwargs):
            Path(command[-1]).write_bytes(b"synthetic converted output")

        def communicate(self):
            return "", ""

    monkeypatch.setattr("youtube_downloader.services.compatibility.subprocess.Popen", FakeProcess)
    output, _, converted = service.ensure_universal_mp4(source)
    assert converted and output.read_bytes() == b"synthetic converted output"
    # Characterizes loss of pre-existing data, not desired acceptance behavior.
    assert not other.exists() or other.read_bytes() != b"synthetic pre-existing owner data"


def test_observed_data_002_original_candidate_precedes_completed_audio(tmp_path):
    original = tmp_path / "synthetic [id].webm"
    final = original.with_suffix(".mp3")
    original.write_bytes(b"synthetic unprocessed stream")
    final.write_bytes(b"synthetic completed audio")
    request = DownloadRequest("https://example.invalid", tmp_path, MediaType.AUDIO)
    assert YtDlpBackend._resolve_final_path(request, original, {}) == original


def test_observed_data_002_temporary_candidate_can_be_reported_success(backend, request_for, monkeypatch):
    part = request_for.output_dir / "synthetic.part"
    part.write_bytes(b"synthetic incomplete stream")
    fake_extraction(monkeypatch, lambda opts: {"title": "Synthetic", "filepath": str(part)})
    result = backend.download(request_for)
    assert result.success and result.output_path == part


def test_observed_eng_001_empty_batch_is_completed():
    result = summarize_results([])
    assert result.state is BatchState.COMPLETED and not result.successes


def test_empty_extractor_response_without_output_is_rejected(backend, request_for, monkeypatch):
    fake_extraction(monkeypatch, lambda opts: None)
    assert not backend.download(request_for).success


@pytest.mark.parametrize("audio", [None, "aac"])
def test_observed_eng_002_no_video_stream_is_accepted(audio):
    assert ProbeResult("mov,mp4,m4a,3gp,3g2,mj2", None, audio).is_universal_mp4


def test_observed_stab_003_output_directory_error_escapes_result(backend, request_for, tmp_path):
    parent_file = tmp_path / "synthetic-file"
    parent_file.write_bytes(b"synthetic")
    with pytest.raises(OSError):
        backend.download(replace(request_for, output_dir=parent_file / "child"))


def test_observed_eng_003_analysis_does_not_share_explicit_cookie_option(backend, request_for):
    analysis_options = MediaAnalyzer(NoRuntimeDependencies())._base_options()
    download_options = backend._build_options(replace(request_for, browser_cookies="firefox"), lambda x: None, lambda x: None)
    assert "cookiesfrombrowser" not in analysis_options
    assert download_options["cookiesfrombrowser"] == ("firefox", None, None, None)


def test_observed_eng_004_unavailable_first_playlist_item_aborts_analysis(monkeypatch):
    analyzer = MediaAnalyzer(NoRuntimeDependencies())
    visited = []

    def fail_first(url):
        visited.append(url)
        raise RuntimeError("synthetic first item unavailable")

    monkeypatch.setattr(analyzer, "analyze_single", fail_first)
    fake_extraction(monkeypatch, lambda opts: {"entries": [
        {"id": "first", "url": "https://example.invalid/first"},
        {"id": "second", "url": "https://example.invalid/second"},
    ]})
    with pytest.raises(RuntimeError, match="synthetic first item unavailable"):
        analyzer.analyze("https://example.invalid/playlist")
    assert visited == ["https://example.invalid/first"]


def test_observed_eng_005_quality_label_combines_disjoint_capabilities():
    options = quality_options_from_formats([
        {"height": 1080, "fps": 60, "vcodec": "avc1", "dynamic_range": "SDR"},
        {"height": 1080, "fps": 30, "vcodec": "vp9", "dynamic_range": "HDR10"},
    ])
    assert options[1].fps == 60 and options[1].hdr == "HDR10"


def test_observed_eng_005_compatible_profile_prefers_1080_avc_over_2160_vp9(request_for):
    request = replace(request_for, video_profile=VideoProfile.COMPATIBLE_MP4, quality_height=2160)
    formats = [
        dict(format_id="audio", url="https://example.invalid/a", ext="m4a", vcodec="none", acodec="aac"),
        dict(format_id="v1080", url="https://example.invalid/v1", ext="mp4", vcodec="avc1", acodec="none", height=1080),
        dict(format_id="v2160", url="https://example.invalid/v2", ext="webm", vcodec="vp9", acodec="none", height=2160),
    ]
    # Exercise the installed yt-dlp selector without invoking an extractor or URL.
    with YoutubeDL({"quiet": True}) as ydl:
        selected = list(ydl.build_format_selector(build_format_selector(request))({
            "formats": formats, "has_merged_format": False, "incomplete_formats": False,
        }))
    assert selected[0]["height"] == 1080


def test_observed_eng_005_original_and_best_profiles_select_identically(request_for):
    original = replace(request_for, video_profile=VideoProfile.ORIGINAL)
    assert build_format_selector(original) == build_format_selector(request_for)


def test_observed_eng_006_processing_progress_is_already_100(backend, request_for, monkeypatch):
    output = request_for.output_dir / "synthetic.webm"
    output.write_bytes(b"synthetic complete output")
    progress = []

    def extract(opts):
        opts["progress_hooks"][0]({"status": "finished", "filename": str(output)})
        opts["postprocessor_hooks"][0]({"status": "started", "info_dict": {"filepath": str(output)}})
        return {"filepath": str(output)}

    fake_extraction(monkeypatch, extract)
    assert backend.download(request_for, progress.append).success
    assert all(item.percent == 100 for item in progress)
    assert progress[1].status == "Son işlem uygulanıyor"


def test_observed_stab_002_cancel_after_last_hook_can_still_report_success(backend, request_for, monkeypatch):
    output = request_for.output_dir / "synthetic.webm"
    output.write_bytes(b"synthetic complete output")

    def extract(opts):
        backend.cancel()
        return {"filepath": str(output)}

    fake_extraction(monkeypatch, extract)
    result = backend.download(request_for)
    assert backend.cancelled and result.success
