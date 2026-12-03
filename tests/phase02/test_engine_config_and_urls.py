from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from youtube_downloader.core.errors import ErrorCode, InvalidEngineConfiguration, InvalidMediaURL, classify_error
from youtube_downloader.core.models import DownloadRequest, MediaType
from youtube_downloader.core.urls import URLIntent, normalize_youtube_url
from youtube_downloader.services.analyzer import MediaAnalyzer
from youtube_downloader.services.downloader import YtDlpBackend
from youtube_downloader.services.engine_config import EngineConfig, EngineRuntime, discover_runtime, shared_options


VIDEO = "abcdefghijk"
PLAYLIST = "PL_example_123"


@pytest.mark.parametrize("value,path,intent,video_id,playlist_id", [
    (f" https://WWW.YouTube.com/watch?v={VIDEO} ", f"/watch?v={VIDEO}", URLIntent.VIDEO, VIDEO, None),
    (f"http://youtu.be:80/{VIDEO}?t=12", f"/watch?v={VIDEO}&t=12", URLIntent.VIDEO, VIDEO, None),
    (f"https://m.youtube.com/shorts/{VIDEO}/", f"/shorts/{VIDEO}", URLIntent.VIDEO, VIDEO, None),
    (f"https://youtube.com/live/{VIDEO}", f"/live/{VIDEO}", URLIntent.VIDEO, VIDEO, None),
    ("https://www.youtube.com/@channel/live", "/@channel/live", URLIntent.VIDEO, None, None),
    (f"https://youtube.com/playlist?list={PLAYLIST}", f"/playlist?list={PLAYLIST}", URLIntent.PLAYLIST, None, PLAYLIST),
    (f"https://youtube.com/watch?v={VIDEO}&list={PLAYLIST}&index=4#t=3s",
     f"/watch?v={VIDEO}&list={PLAYLIST}&index=4#t=3s", URLIntent.VIDEO, VIDEO, PLAYLIST),
])
def test_eng008_normalization_preserves_explicit_intent(value, path, intent, video_id, playlist_id):
    media = normalize_youtube_url(value)
    assert media.url == f"https://www.youtube.com{path}"
    assert (media.intent, media.video_id, media.playlist_id) == (intent, video_id, playlist_id)


@pytest.mark.parametrize("value", [
    "", None, "not a URL", f"youtube.com/watch?v={VIDEO}", f"https://youtube.com.example.invalid/watch?v={VIDEO}",
    f"https://notyoutube.com/watch?v={VIDEO}", f"https://you​tube.com/watch?v={VIDEO}",
    f"https://example.invalid@youtube.com/watch?v={VIDEO}", f"https://u:p@youtube.com/watch?v={VIDEO}",
    f"https://127.0.0.1/watch?v={VIDEO}", f"https://[::1]/watch?v={VIDEO}",
    f"https://192.168.1.2/watch?v={VIDEO}", f"https://localhost/watch?v={VIDEO}",
    "file:///some/clip.mp4", "data:video/mp4;base64,AA", r"C:\media\clip.mp4",
    f"ftp://youtube.com/watch?v={VIDEO}", f"https://youtube.com:bogus/watch?v={VIDEO}",
    f"https://youtube.com:444/watch?v={VIDEO}", f"https://youtube.com:/watch?v={VIDEO}",
    f"https://youtube.com:65536/watch?v={VIDEO}", f"https://youtube.com\\.example.invalid/watch?v={VIDEO}",
    f"https://you\ttube.com/watch?v={VIDEO}", "https://youtube.com/watch?v=too-short",
    f"https://youtube.com/watch?v={VIDEO}&v=12345678901", f"https://youtu.be/{VIDEO}?v=12345678901",
    "https://youtube.com/playlist?list=", "https://youtube.com/playlist?list=PL%ZZ",
    f"https://youtube.com/watch?v={VIDEO}&list=PL%FF", "https://youtube.com/@channel/videos",
])
def test_eng008_public_policy_rejects_invalid_or_unsupported_inputs(value):
    with pytest.raises(InvalidMediaURL) as exc:
        normalize_youtube_url(value)
    assert classify_error(exc.value).code is ErrorCode.INVALID_URL


def test_eng008_diagnostics_never_include_rejected_raw_url():
    private = "synthetic_private_value"
    with pytest.raises(InvalidMediaURL) as exc:
        normalize_youtube_url(f"https://user:{private}@youtube.com/watch?v={VIDEO}&token={private}")
    assert private not in classify_error(exc.value).technical_message
    accepted = normalize_youtube_url(f"https://youtube.com/watch?v={VIDEO}&token={private}")
    assert private not in accepted.url and accepted.url not in repr(accepted)


class Paths:
    def ffmpeg_path(self):
        return str(Path("trusted") / "bin" / "ffmpeg")

    def ffprobe_path(self):
        return str(Path("trusted") / "bin" / "ffprobe")

    def deno_path(self):
        return str(Path("trusted") / "bin" / "deno")


def test_eng003_shared_config_defaults_and_runtime_snapshot():
    paths = discover_runtime(Paths())
    assert isinstance(paths, EngineRuntime)
    assert Path(paths.ffprobe).name == "ffprobe"
    opts = shared_options(EngineConfig(), paths)
    assert "cookiesfrombrowser" not in opts
    assert opts["ffmpeg_location"] == str(Path("trusted") / "bin")
    assert opts["js_runtimes"] == {"deno": {"path": paths.deno}}
    assert (opts["socket_timeout"], opts["extractor_retries"], opts["retries"]) == (20, 3, 5)


def test_eng003_explicit_browser_options_are_immutable_and_isolated():
    config = EngineConfig("firefox")
    paths = discover_runtime(Paths())
    analysis, download = shared_options(config, paths), shared_options(config, paths)
    with pytest.raises(FrozenInstanceError):
        config.browser_cookies = "chrome"
    assert analysis["cookiesfrombrowser"] == download["cookiesfrombrowser"] == ("firefox", None, None, None)
    analysis["js_runtimes"]["deno"]["path"] = "mutated test value"
    analysis["logger"].warning("Authorization: Bearer synthetic_secret")
    assert download["js_runtimes"]["deno"]["path"] == paths.deno
    assert not download["logger"].messages
    assert "synthetic_secret" not in analysis["logger"].messages[0]


@pytest.mark.parametrize("value", ["all", "", "unknown-browser", {"cookie": "synthetic"}])
def test_eng003_unsupported_auth_selection_fails_without_loading_cookies(value):
    with pytest.raises(InvalidEngineConfiguration) as exc:
        EngineConfig(value)
    assert classify_error(exc.value).code is ErrorCode.INVALID_CONFIGURATION


@pytest.mark.parametrize("browser", [None, "firefox"])
def test_eng003_analyzer_and_backend_pass_matching_config_to_embedded_engine(tmp_path, monkeypatch, browser):
    calls = []

    class FakeYoutubeDL:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def add_post_processor(self, processor, when):
            pass

        def extract_info(self, url, download):
            calls.append((url, download, self.options))
            return {"id": VIDEO, "title": "Synthetic", "webpage_url": url}

    monkeypatch.setattr("yt_dlp.YoutubeDL", FakeYoutubeDL)
    url = f" https://youtu.be/{VIDEO}?list={PLAYLIST} "
    expected_url = f"https://www.youtube.com/watch?v={VIDEO}&list={PLAYLIST}"
    analyzer = MediaAnalyzer(Paths())
    result = analyzer.analyze(url, config=EngineConfig(browser))
    assert result.source_url == expected_url
    failure = YtDlpBackend(Paths()).download(DownloadRequest(url, tmp_path, MediaType.VIDEO, browser_cookies=browser))
    assert not failure.success and failure.error_code == ErrorCode.INVALID_OUTPUT.value
    assert [(actual, download) for actual, download, _ in calls] == [(expected_url, False), (expected_url, True)]
    analysis, download = [options for _, _, options in calls]
    for key in ("socket_timeout", "extractor_retries", "retries", "js_runtimes", "ffmpeg_location", "noplaylist"):
        assert analysis[key] == download[key]
    assert analysis["skip_download"] and "skip_download" not in download
    assert "progress_hooks" not in analysis and download["progress_hooks"]
    assert analysis.get("cookiesfrombrowser") == download.get("cookiesfrombrowser") == (
        (browser, None, None, None) if browser else None
    )


@pytest.mark.parametrize("url,browser,code", [
    ("http://localhost/clip.mp4", None, ErrorCode.INVALID_URL),
    (f"https://www.youtube.com/playlist?list={PLAYLIST}", None, ErrorCode.INVALID_URL),
    (f"https://www.youtube.com/watch?v={VIDEO}", "unsupported", ErrorCode.INVALID_CONFIGURATION),
])
def test_eng003_and_eng008_backend_rejects_invalid_requests_before_engine(tmp_path, monkeypatch, url, browser, code):
    monkeypatch.setattr("yt_dlp.YoutubeDL", lambda *args, **kwargs: pytest.fail("Engine called on invalid request"))
    result = YtDlpBackend(Paths()).download(DownloadRequest(url, tmp_path, MediaType.VIDEO, browser_cookies=browser))
    assert not result.success and result.error_code == code.value and result.output_path is None
    assert not list(tmp_path.iterdir())
