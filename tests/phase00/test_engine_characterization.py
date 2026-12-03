"""Offline audit reproductions migrated into safety and engine regressions.

The original observations are preserved in their Phase 00/01 commits.
All filesystem mutations are confined to pytest temporary directories. No real
media, browser profile, authenticated session, or external service is accessed.
"""

from dataclasses import replace
from pathlib import Path
import subprocess

import pytest

from youtube_downloader.core.formats import build_format_selector, quality_options_from_formats
from youtube_downloader.core.models import DownloadRequest, EntryAvailability, MediaType, ProgressStage, VideoProfile
from youtube_downloader.core.results import BatchState, summarize_results
from youtube_downloader.services.analyzer import MediaAnalyzer
from youtube_downloader.services.compatibility import CompatibilityService
from youtube_downloader.services.downloader import YtDlpBackend
from youtube_downloader.services.engine_config import EngineConfig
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
        "https://www.youtube.com/watch?v=abC123Def45", tmp_path, MediaType.VIDEO,
        video_profile=VideoProfile.BEST_QUALITY,
    )


def fake_extraction(monkeypatch, extract):
    class FakeYoutubeDL:
        def __init__(self, opts):
            self.opts = opts
            self.postprocessors = []

        def add_post_processor(self, processor, when):
            if when == "after_move":
                self.postprocessors.append(processor)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download):
            info = extract(self.opts)
            if info and info.get("filepath"):
                for processor in self.postprocessors:
                    processor.record(info)
            return info

    monkeypatch.setattr("youtube_downloader.services.downloader.yt_dlp.YoutubeDL", FakeYoutubeDL)


@pytest.mark.parametrize("suffix", [".webm", ".mp4"])
def test_data_001_conversion_preserves_existing_sibling_and_backup(tmp_path, monkeypatch, suffix):
    source = tmp_path / f"synthetic{suffix}"
    source.write_bytes(b"synthetic input")
    other = source.with_suffix(".mp4") if suffix == ".webm" else source.with_suffix(".mp4.old")
    other.write_bytes(b"synthetic pre-existing owner data")
    service = CompatibilityService("mock-ffmpeg", "mock-ffprobe")
    probes = iter([ProbeResult("matroska,webm", "vp9", "opus", 64, 64, 10, .2, 44100, 1),
                   ProbeResult("mp4", "h264", "aac", 64, 64, 10, .2, 44100, 1)])
    monkeypatch.setattr(service.probe_service, "probe", lambda path, **kwargs: next(probes))
    def convert(command, token=None, **kwargs):
        Path(command[-1]).write_bytes(b"synthetic converted output")
        return subprocess.CompletedProcess(command, 0, "", "")
    monkeypatch.setattr("youtube_downloader.services.compatibility.run_owned", convert)
    output, _, converted = service.ensure_universal_mp4(source)
    assert converted and output.read_bytes() == b"synthetic converted output"
    assert source.read_bytes() == b"synthetic input"
    assert other.read_bytes() == b"synthetic pre-existing owner data"


def test_data_002_stale_original_and_completed_audio_are_not_adopted(tmp_path, backend, monkeypatch):
    original = tmp_path / "synthetic [id].webm"
    final = original.with_suffix(".mp3")
    original.write_bytes(b"synthetic unprocessed stream")
    final.write_bytes(b"synthetic completed audio")
    request = DownloadRequest("https://www.youtube.com/watch?v=abC123Def45", tmp_path, MediaType.AUDIO)
    fake_extraction(monkeypatch, lambda opts: {"filepath": str(original)})
    result = backend.download(request)
    assert not result.success and not result.output_validated
    assert original.read_bytes() == b"synthetic unprocessed stream"
    assert final.read_bytes() == b"synthetic completed audio"


def test_data_002_temporary_candidate_is_not_success(backend, request_for, monkeypatch):
    part = request_for.output_dir / "synthetic.part"
    part.write_bytes(b"synthetic incomplete stream")
    fake_extraction(monkeypatch, lambda opts: {"title": "Synthetic", "filepath": str(part)})
    result = backend.download(request_for)
    assert not result.success and not result.output_validated
    assert part.read_bytes() == b"synthetic incomplete stream"


def test_eng_001_empty_batch_is_failed():
    result = summarize_results([])
    assert result.state is BatchState.FAILED
    assert not result.successes and not result.failures and not result.cancelled


def test_empty_extractor_response_without_output_is_rejected(backend, request_for, monkeypatch):
    fake_extraction(monkeypatch, lambda opts: None)
    assert not backend.download(request_for).success


@pytest.mark.parametrize("audio", [None, "aac"])
def test_eng_002_no_video_stream_is_rejected(audio):
    assert not ProbeResult("mov,mp4,m4a,3gp,3g2,mj2", None, audio).is_universal_mp4


def test_stab_003_output_directory_error_returns_failure(backend, request_for, tmp_path):
    parent_file = tmp_path / "synthetic-file"
    parent_file.write_bytes(b"synthetic")
    result = backend.download(replace(request_for, output_dir=parent_file / "child"))
    assert not result.success and result.error_code


def test_eng_003_analysis_and_download_share_explicit_cookie_option(backend, request_for):
    analysis_options = MediaAnalyzer(NoRuntimeDependencies())._base_options(EngineConfig("firefox"))
    download_options = backend._build_options(replace(request_for, browser_cookies="firefox"), lambda x: None, lambda x: None)
    assert analysis_options["cookiesfrombrowser"] == download_options["cookiesfrombrowser"] == ("firefox", None, None, None)


def test_eng_004_unavailable_first_playlist_item_does_not_abort_analysis(monkeypatch):
    analyzer = MediaAnalyzer(NoRuntimeDependencies())
    visited = []
    first, second = "abcdefghijk", "12345678901"
    urls = [f"https://www.youtube.com/watch?v={key}" for key in (first, second)]

    class FakePlaylistEngine:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def extract_info(self, url, download):
            visited.append(url)
            if "/playlist?" in url:
                return {"id": "PL_fixture", "entries": [
                    {"id": first, "url": urls[0], "availability": "private"},
                    {"id": second, "url": urls[1]},
                ]}
            assert url == urls[1], "unavailable first item must not stop discovery"
            return {"id": second, "webpage_url": url, "formats": [
                {"height": 720, "fps": 30, "ext": "mp4", "vcodec": "avc1", "acodec": "aac"},
            ]}

    monkeypatch.setattr("yt_dlp.YoutubeDL", FakePlaylistEngine)
    url = "https://www.youtube.com/playlist?list=PL_fixture"
    result = analyzer.analyze(url)
    assert visited == [url, urls[1]]
    assert [entry.id for entry in result.entries] == [first, second]
    assert result.entries[0].availability is EntryAvailability.PRIVATE
    assert any(option.height == 720 and option.sampled for option in result.qualities)


def test_eng_005_quality_options_keep_only_genuine_fps_hdr_pairs():
    options = quality_options_from_formats([
        {"height": 1080, "fps": 60, "vcodec": "avc1", "dynamic_range": "SDR"},
        {"height": 1080, "fps": 30, "vcodec": "vp9", "dynamic_range": "HDR10"},
    ])
    assert {(item.fps, item.hdr) for item in options if item.height} == {(60, "SDR"), (30, "HDR10")}


def test_eng_005_compatible_ceiling_preserves_higher_convertible_source(request_for):
    request = replace(request_for, video_profile=VideoProfile.COMPATIBLE_MP4, quality_height=2160)
    formats = [
        dict(format_id="audio", url="https://example.invalid/a", ext="m4a", vcodec="none", acodec="aac"),
        dict(format_id="v1080", url="https://example.invalid/v1", ext="mp4", vcodec="avc1", acodec="none", height=1080),
        dict(format_id="v2160", url="https://example.invalid/v2", ext="webm", vcodec="vp9", acodec="none", height=2160),
    ]
    selected = list(build_format_selector(request)({"formats": formats}))
    assert selected[0]["height"] == 2160
    assert selected[0]["requested_formats"][0]["vcodec"] == "vp9"


def test_eng_005_original_can_preserve_a_mux_while_best_selects_more_video_detail(request_for):
    original = replace(request_for, video_profile=VideoProfile.ORIGINAL)
    context = {"formats": [
        dict(format_id="muxed", protocol="https", vcodec="avc1", acodec="aac", height=1080, fps=30, vbr=500, ext="mp4"),
        dict(format_id="video", protocol="https", vcodec="vp9", acodec="none", height=1080, fps=30, vbr=900, ext="webm"),
        dict(format_id="audio", protocol="https", vcodec="none", acodec="opus", ext="webm"),
    ]}
    assert next(build_format_selector(original)(context))["format_id"] == "muxed"
    assert next(build_format_selector(request_for)(context))["format_id"] == "video+audio"


def test_eng_006_processing_and_validation_are_indeterminate_before_confirmed_publication(backend, request_for, monkeypatch):
    progress = []

    def extract(opts):
        output = Path(opts["paths"]["home"]) / "synthetic.webm"
        output.write_bytes(b"synthetic complete output")
        opts["progress_hooks"][0]({"status": "downloading", "downloaded_bytes": 64, "total_bytes": 64})
        opts["progress_hooks"][0]({"status": "finished", "filename": str(output)})
        opts["postprocessor_hooks"][0]({"status": "started", "postprocessor": "Merger",
                                       "info_dict": {"filepath": str(output)}})
        return {"filepath": str(output)}

    fake_extraction(monkeypatch, extract)
    monkeypatch.setattr("youtube_downloader.services.media_probe.MediaProbeService.probe",
                        lambda *args, **kwargs: ProbeResult("webm", "vp9", None, 64, 64, 10, .2))
    def report(item):
        if item.stage is ProgressStage.COMPLETED:
            assert Path(item.filename).is_file()
            assert Path(item.filename).parent == request_for.output_dir
        progress.append(item)

    assert backend.download(request_for, report).success
    assert any(item.stage is ProgressStage.DOWNLOADING and item.percent == 100 for item in progress)
    assert progress[-1].stage is ProgressStage.COMPLETED
    for stage in (ProgressStage.MERGING, ProgressStage.VALIDATING, ProgressStage.FINALIZING):
        assert any(item.stage is stage and item.percent is None for item in progress[:-1])


def test_stab_002_cancel_after_last_hook_prevents_success(backend, request_for, monkeypatch):

    def extract(opts):
        output = Path(opts["paths"]["home"]) / "synthetic.webm"
        output.write_bytes(b"synthetic complete output")
        backend.cancel()
        return {"filepath": str(output)}

    fake_extraction(monkeypatch, extract)
    result = backend.download(request_for)
    assert backend.cancelled and not result.success and result.error_code == "cancelled"
