"""Exercise the installed yt-dlp's postprocessor with tiny loopback-only media."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
import subprocess
import sys
from threading import Thread
from urllib.parse import urlsplit

import pytest
import yt_dlp

from youtube_downloader.core.errors import ErrorCode
from youtube_downloader.core.models import AudioFormat, DownloadRequest, MediaType, VideoProfile
from youtube_downloader.core.operation import CancellationToken
from youtube_downloader.core.urls import MediaURL, URLIntent
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.services.downloader import YtDlpBackend
from youtube_downloader.services.analyzer import MediaAnalyzer
from youtube_downloader.services.engine_adapter import StandaloneEngine
from youtube_downloader.services.engine_config import EngineConfig


class MediaHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def local_fixture_policy(url):
    parts = urlsplit(url)
    assert parts.scheme == "http" and parts.hostname == "127.0.0.1" and parts.port
    return MediaURL(url=url, intent=URLIntent.VIDEO)


@pytest.fixture
def local_clip(tmp_path, monkeypatch):
    dependencies = DependencyService()
    ffmpeg, ffprobe = dependencies.ffmpeg_path(), dependencies.ffprobe_path()
    if not ffmpeg or not ffprobe:
        pytest.skip("Local FFmpeg and FFprobe needed for the embedded-engine fixture")

    source = tmp_path / "http"
    source.mkdir()
    clip = source / "clip.mp4"
    subprocess.run([
        ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=64x64:r=10:d=0.3",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=0.3",
        "-c:v", "libx264", "-c:a", "aac", "-t", "0.3", str(clip),
    ], check=True, timeout=30)

    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    handler = partial(MediaHandler, directory=str(source))
    try:
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    except OSError as exc:
        pytest.skip(f"Loopback HTTP listener unavailable: {type(exc).__name__}")
    with server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/clip.mp4", clip
        finally:
            server.shutdown()
            worker.join(timeout=5)


@pytest.fixture
def cli_dependencies(monkeypatch):
    official = os.environ.get("PHASE03_TEST_STANDALONE")
    dependencies = DependencyService()
    engine = StandaloneEngine.__init__

    def init(self, executable, config, runtime):
        engine(self, executable, config, runtime)
        if not official:
            self.command = (sys.executable, "-m", "yt_dlp")

    monkeypatch.setattr(StandaloneEngine, "__init__", init)
    monkeypatch.setattr(dependencies, "standalone_path", lambda: official or sys.executable)
    return dependencies


def test_phase03_standalone_metadata_and_direct_transfer_match_embedded(local_clip, tmp_path, cli_dependencies, monkeypatch):
    url, input_file = local_clip
    analyzer = MediaAnalyzer(cli_dependencies, url_policy=local_fixture_policy)
    embedded = analyzer.analyze(url)
    standalone = analyzer.analyze(url, config=EngineConfig(prefer_standalone=True))
    assert (standalone.title, standalone.is_playlist, standalone.qualities) == (
        embedded.title, embedded.is_playlist, embedded.qualities)

    def unexpected_fallback(*args, **kwargs):
        pytest.fail("Direct standalone transfer unexpectedly entered embedded engine")

    monkeypatch.setattr("youtube_downloader.services.engine_adapter.EmbeddedEngine.transfer", unexpected_fallback)
    out = tmp_path / "Türkçe %(title)s"
    events = []
    result = YtDlpBackend(cli_dependencies, url_policy=local_fixture_policy).download(
        DownloadRequest(url, out, MediaType.VIDEO, video_profile=VideoProfile.BEST_QUALITY,
                        prefer_standalone=True), events.append)
    assert result.success and result.output_validated, result.error_detail
    assert result.output_path.read_bytes() == input_file.read_bytes()
    assert [event.stage.value for event in events][-1] == "completed"
    assert any(event.downloaded_bytes for event in events)


def test_phase03_pretransfer_fallback_preserves_audio_processing(local_clip, tmp_path, cli_dependencies, monkeypatch):
    url, _ = local_clip
    monkeypatch.setattr(StandaloneEngine, "transfer", lambda *args, **kwargs: pytest.fail("Opaque CLI processing"))
    out = tmp_path / "audio"
    result = YtDlpBackend(cli_dependencies, url_policy=local_fixture_policy).download(
        DownloadRequest(url, out, MediaType.AUDIO, audio_format=AudioFormat.MP3, prefer_standalone=True))
    assert result.success and result.output_validated, result.error_detail
    assert result.output_path.suffix == ".mp3"
    assert "before transfer" in result.error_detail


def test_phase03_no_fallback_after_standalone_transfer_begins(local_clip, tmp_path, cli_dependencies, monkeypatch):
    url, _ = local_clip
    out = tmp_path / "cancelled"
    token = CancellationToken()

    def transfer(*_):
        token.cancel()
        token.check()

    monkeypatch.setattr(StandaloneEngine, "transfer", transfer)
    monkeypatch.setattr("youtube_downloader.services.engine_adapter.EmbeddedEngine.transfer",
                        lambda *_: pytest.fail("Transfer fell back after beginning"))
    result = YtDlpBackend(cli_dependencies, url_policy=local_fixture_policy).download(
        DownloadRequest(url, out, MediaType.VIDEO, prefer_standalone=True), token=token)
    assert result.error_code == "cancelled"
    assert not any(path.is_file() for path in out.iterdir())


@pytest.mark.parametrize("media_type,extension", [(MediaType.VIDEO, ".mp4"), (MediaType.AUDIO, ".mp3")])
def test_real_embedded_engine_publishes_only_the_after_move_media(local_clip, tmp_path, media_type, extension):
    url, original = local_clip
    before = original.read_bytes()
    output_dir = tmp_path / "Çıktı %(title)s alanı"
    backend = YtDlpBackend(url_policy=local_fixture_policy)
    request = DownloadRequest(
        url, output_dir, media_type, video_profile=VideoProfile.BEST_QUALITY, audio_format=AudioFormat.MP3,
    )
    result = backend.download(request)
    assert result.success, result.error_detail
    assert result.output_validated
    assert result.output_path.parent == output_dir.resolve()
    assert result.output_path.suffix == extension and result.output_path.stat().st_size > 0
    assert result.quality_report.output_audio_codec == ("aac" if media_type is MediaType.VIDEO else "mp3")
    if media_type is MediaType.VIDEO:
        assert result.quality_report.actual.height == 64
        assert result.quality_report.actual.codec == "h264"
    assert list(output_dir.iterdir()) == [result.output_path]
    assert original.read_bytes() == before


def test_real_embedded_engine_progress_cancel_prevents_publication(local_clip, tmp_path):
    url, original = local_clip
    before = original.read_bytes()
    output_dir = tmp_path / "cancelled download"
    token = CancellationToken()
    request = DownloadRequest(url, output_dir, MediaType.VIDEO)

    def cancel_on_transfer(progress):
        if progress.status == "İndiriliyor":
            token.cancel()

    result = YtDlpBackend(url_policy=local_fixture_policy).download(request, cancel_on_transfer, token=token)
    assert token.cancelled
    assert not result.success and not result.output_validated and result.output_path is None
    assert result.error_code == ErrorCode.CANCELLED.value, result.error_detail
    assert not any(path.is_file() for path in output_dir.iterdir())
    assert original.read_bytes() == before


def test_real_embedded_engine_merges_streams_and_excludes_intermediates(local_clip, tmp_path, monkeypatch):
    url, original = local_clip
    input_dir = original.parent
    ffmpeg = DependencyService().ffmpeg_path()
    for stream, filename in [("0:v:0", "video.mp4"), ("0:a:0", "audio.m4a")]:
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-i", str(original), "-map", stream,
                        "-c", "copy", str(input_dir / filename)], check=True, timeout=30)

    class LocalExtractor(yt_dlp.YoutubeDL):
        def extract_info(self, url, download=True, **kwargs):
            base = url.rsplit("/", 1)[0]
            return self.process_ie_result({
                "id": "local-merge", "title": "Merged test clip", "webpage_url": url,
                "formats": [
                    {"format_id": "v", "url": f"{base}/video.mp4", "ext": "mp4",
                     "vcodec": "avc1", "acodec": "none", "height": 64, "width": 64},
                    {"format_id": "a", "url": f"{base}/audio.m4a", "ext": "m4a",
                     "vcodec": "none", "acodec": "aac"},
                ],
            }, download=download)

    monkeypatch.setattr(yt_dlp, "YoutubeDL", LocalExtractor)
    output_dir = tmp_path / "merged download"
    result = YtDlpBackend(url_policy=local_fixture_policy).download(DownloadRequest(url, output_dir, MediaType.VIDEO))
    assert result.success and result.output_validated, result.error_detail
    assert result.output_path.suffix == ".mp4"
    assert result.quality_report.selection.format_ids == ("v", "a")
    assert result.quality_report.processing == "merged"
    assert list(output_dir.iterdir()) == [result.output_path]


def test_real_embedded_engine_accepts_in_place_ffmpeg_fixup(local_clip, tmp_path, monkeypatch):
    url, original = local_clip
    before = original.read_bytes()

    class LocalFixupExtractor(yt_dlp.YoutubeDL):
        def extract_info(self, url, download=True, **kwargs):
            return self.process_ie_result({
                "id": "local-fixup", "title": "Stretched test clip", "webpage_url": url,
                "url": url, "ext": "mp4", "vcodec": "avc1", "acodec": "aac",
                "height": 64, "width": 64, "stretched_ratio": 1.5,
            }, download=download)

    monkeypatch.setattr(yt_dlp, "YoutubeDL", LocalFixupExtractor)
    output_dir = tmp_path / "fixed download"
    result = YtDlpBackend(url_policy=local_fixture_policy).download(DownloadRequest(url, output_dir, MediaType.VIDEO))
    assert result.success and result.output_validated, result.error_detail
    assert list(output_dir.iterdir()) == [result.output_path]
    assert result.output_path.read_bytes() != before
    assert original.read_bytes() == before


def test_real_embedded_engine_converts_m4a_after_in_place_fixup(local_clip, tmp_path, monkeypatch):
    url, clip = local_clip
    audio = clip.with_name("audio.m4a")
    subprocess.run([
        DependencyService().ffmpeg_path(), "-nostdin", "-v", "error", "-i", str(clip),
        "-vn", "-c:a", "copy", "-movflags", "frag_keyframe+empty_moov", str(audio),
    ], check=True, timeout=30)
    original = audio.read_bytes()

    class LocalDashAudioExtractor(yt_dlp.YoutubeDL):
        def extract_info(self, url, download=True, **kwargs):
            return self.process_ie_result({
                "id": "local-dash-audio", "title": "DASH audio fixture", "webpage_url": url,
                "url": url, "ext": "m4a", "container": "m4a_dash", "vcodec": "none", "acodec": "aac",
            }, download=download)

    monkeypatch.setattr(yt_dlp, "YoutubeDL", LocalDashAudioExtractor)
    request = DownloadRequest(url.rsplit("/", 1)[0] + "/audio.m4a", tmp_path / "converted",
                              MediaType.AUDIO, audio_format=AudioFormat.MP3)
    result = YtDlpBackend(url_policy=local_fixture_policy).download(request)
    assert result.success and result.output_validated, result.error_detail
    assert result.output_path.suffix == ".mp3"
    assert list(request.output_dir.iterdir()) == [result.output_path]
    assert audio.read_bytes() == original


def test_engine_declines_output_paths_that_upstream_would_expand(tmp_path, monkeypatch):
    monkeypatch.setenv("PHASE01_OUTPUT_TEST", "unintended")
    output_dir = tmp_path / "$PHASE01_OUTPUT_TEST"
    request = DownloadRequest("https://www.youtube.com/watch?v=abC123Def45", output_dir, MediaType.VIDEO)
    monkeypatch.setattr(yt_dlp, "YoutubeDL", lambda *a, **kw: pytest.fail("engine would write outside attempt"))
    result = YtDlpBackend().download(request)
    assert not result.success and result.error_code == ErrorCode.INVALID_OUTPUT.value
    assert not (tmp_path / "unintended").exists()


def test_phase04_native_embedded_backend_commits_queue_output(local_clip, tmp_path):
    from youtube_downloader.core.download_queue import QueueAddition, TaskState
    from youtube_downloader.services.queue_manager import QueueManager
    from youtube_downloader.services.queue_store import QueueStore

    fixture_url, original = local_clip
    request = DownloadRequest("https://www.youtube.com/watch?v=abC123Def45", tmp_path / "queued output",
                              MediaType.VIDEO, video_profile=VideoProfile.BEST_QUALITY)
    store = QueueStore(tmp_path / "queue.sqlite3")
    store.add((QueueAddition(request),))

    def policy(url):
        assert url == request.url
        return local_fixture_policy(fixture_url)

    QueueManager(store, None, YtDlpBackend(url_policy=policy)).run(None, None, CancellationToken(), lambda _: None)
    task, = store.snapshot()
    assert task.state is TaskState.COMPLETED, task.error
    assert task.items[0].output.read_bytes() == original.read_bytes()
    assert tuple(request.output_dir.iterdir()) == (task.items[0].output,)
    from youtube_downloader.services.history import HistoryService

    history, = HistoryService(store).page().rows
    assert history["size"] == len(original.read_bytes()) and "64p" in history["actual"]


@pytest.mark.parametrize("mode", ["separate", "embedded", "audio", "missing"])
def test_phase06_native_advanced_outputs(local_clip, tmp_path, monkeypatch, mode):
    import base64

    from youtube_downloader.core.models import FilenameTemplate, MediaOptions, SubtitleMode, SubtitleSource, SubtitleTrack
    from youtube_downloader.services.engine_adapter import StandaloneEngine
    from youtube_downloader.services.media_probe import MediaProbeService

    url, original = local_clip
    image = original.with_name("cover.png")
    image.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aC1kAAAAASUVORK5CYII="))
    caption = "WEBVTT\n\n00:00.000 --> 00:00.200\n"

    class EngineFixture(yt_dlp.YoutubeDL):
        def extract_info(self, address, download=True, **_kwargs):
            return self.process_ie_result({
                "id": "fixture-06", "title": "Türkçe ders", "uploader": "Kanal / test", "webpage_url": address,
                "url": url, "ext": "mp4", "vcodec": "avc1", "acodec": "aac", "height": 64, "width": 64,
                "duration": 0.3, "filesize": original.stat().st_size,
                "subtitles": {"tr": [{"ext": "vtt", "data": caption + "Manuel satır\n"}]},
                "automatic_captions": {"tr": [{"ext": "vtt", "data": caption + "Otomatik satır\n"}],
                                       "en": [{"ext": "vtt", "data": caption + "Automatic only\n"}]},
                "thumbnails": [{"url": url.replace("clip.mp4", "cover.png"), "ext": "png"}],
            }, download=download)

    monkeypatch.setattr(yt_dlp, "YoutubeDL", EngineFixture)
    monkeypatch.setattr(DependencyService, "standalone_path", lambda _self: "unused-standalone.exe")
    monkeypatch.setattr(StandaloneEngine, "metadata", lambda *_: pytest.fail("Standalone advanced transfer was attempted"))
    selected = None if mode == "audio" else SubtitleTrack("en" if mode == "missing" else "tr",
                SubtitleSource.AUTOMATIC if mode == "embedded" else SubtitleSource.MANUAL)
    options = MediaOptions(bitrate_kbps=96 if mode == "audio" else None, subtitle=selected,
                           subtitle_mode=SubtitleMode.EMBED if mode == "embedded" else SubtitleMode.SRT,
                           metadata=mode != "missing", thumbnail=mode == "separate", filename=FilenameTemplate.TITLE)
    out = tmp_path / "advanced output"
    out.mkdir()
    sentinel = out / "Türkçe ders.tr.srt"
    if mode == "separate":
        sentinel.write_bytes(b"owner caption")
    events = []
    command = DownloadRequest(url, out, MediaType.AUDIO if mode == "audio" else MediaType.VIDEO,
                              video_profile=VideoProfile.BEST_QUALITY, audio_format=AudioFormat.M4A,
                              prefer_standalone=True, options=options)
    backend = YtDlpBackend(url_policy=local_fixture_policy)
    receipts = []
    result = backend.download(command, events.append, before_publish=receipts.append)
    if mode == "missing":
        assert not result.success and "altyazısı bulunamadı" in result.error_detail
        assert result.error_code == "subtitle_unavailable"
        assert not any(event.stage and event.stage.value == "downloading" for event in events)
        assert not any(path.is_file() for path in out.iterdir())
        assert not receipts
        return
    assert result.success and result.output_validated, result.error_detail
    assert receipts[-1].sidecar_paths == result.sidecar_paths
    probe = MediaProbeService(DependencyService().ffprobe_path()).probe(result.output_path)
    assert probe.title_tag == "Türkçe ders" and probe.artist_tag == "Kanal / test"
    if mode == "audio":
        assert result.output_path.name == "Türkçe ders.m4a" and probe.audio_codec == "aac"
        assert result.quality_report.processing == "transcoded"
        assert any("96 kb/sn" in detail for detail in result.advanced_summary)
        assert "istenen ses bit hızı" not in receipts[-1].actual_quality
    elif mode == "embedded":
        assert probe.subtitle_tracks == (("mov_text", "tur"),)
        assert not result.sidecar_paths
        assert any("otomatik" in detail for detail in result.advanced_summary)
    else:
        assert result.output_path.name == "Türkçe ders (1).mp4"
        subtitle = next(path for path in result.sidecar_paths if path.suffix == ".srt")
        assert "Manuel satır" in subtitle.read_text(encoding="utf-8")
        assert next(path for path in result.sidecar_paths if path.suffix == ".png").read_bytes() == image.read_bytes()
        assert sentinel.read_bytes() == b"owner caption"
