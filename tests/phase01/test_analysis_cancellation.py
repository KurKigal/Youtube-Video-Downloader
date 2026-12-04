"""STAB-002: cooperative boundaries around embedded extraction and thumbnails."""

from types import SimpleNamespace

import pytest

from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.services.analyzer import MediaAnalyzer
from youtube_downloader.services.thumbnail import fetch_thumbnail
import youtube_downloader.services.thumbnail as thumbnail_module


VIDEO = "https://www.youtube.com/watch?v=abcdefghijkl"[:-1]


def dependencies(deno_path=lambda: None):
    return SimpleNamespace(deno_path=deno_path, ffmpeg_path=lambda: None, ffprobe_path=lambda: None)


def test_cancel_before_analysis_does_not_discover_or_extract():
    def forbidden():
        raise AssertionError("pre-cancelled analysis performed discovery")
    token = CancellationToken()
    token.cancel()
    analyzer = MediaAnalyzer(dependencies(forbidden))
    with pytest.raises(OperationCancelled):
        analyzer.analyze(VIDEO, token=token)


def test_analyzer_captures_redacted_diagnostics_without_console(capsys):
    analyzer = MediaAnalyzer(dependencies())
    logger = analyzer._base_options()["logger"]
    logger.error("https://example.invalid/media?token=secret Authorization: bearer private")
    assert "secret" not in str(logger.messages)
    assert "private" not in str(logger.messages)
    assert capsys.readouterr().out == capsys.readouterr().err == ""


@pytest.mark.parametrize("extract_raises", [False, True])
def test_cancel_during_uninterruptible_extraction_rejects_metadata(monkeypatch, extract_raises):
    token = CancellationToken()

    class Extractor:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def extract_info(self, url, download):
            token.cancel()
            if extract_raises:
                raise RuntimeError("synthetic extractor failure while cancellation pending")
            return {"id": "synthetic", "title": "Synthetic", "formats": []}

    monkeypatch.setattr("yt_dlp.YoutubeDL", Extractor)
    analyzer = MediaAnalyzer(dependencies())
    with pytest.raises(OperationCancelled):
        analyzer.analyze(VIDEO, token=token)


def test_cancel_before_thumbnail_does_not_start_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("pre-cancelled thumbnail opened a request")
    monkeypatch.setattr(thumbnail_module.requests, "get", forbidden)
    token = CancellationToken()
    token.cancel()
    with pytest.raises(OperationCancelled):
        fetch_thumbnail("https://example.invalid/image", token=token)


def test_cancel_after_thumbnail_request_closes_response_and_rejects_payload(monkeypatch):
    token = CancellationToken()
    closed = []
    response = SimpleNamespace(content=b"synthetic thumbnail", raise_for_status=lambda: None,
                               close=lambda: closed.append(True))

    def get(*args, **kwargs):
        token.cancel()
        return response

    monkeypatch.setattr(thumbnail_module.requests, "get", get)
    with pytest.raises(OperationCancelled):
        fetch_thumbnail("https://example.invalid/image", token=token)
    assert closed == [True]


def test_thumbnail_reads_only_the_bounded_stream(monkeypatch):
    monkeypatch.setattr(thumbnail_module, "_MAX_THUMBNAIL_BYTES", 4)
    closed = []

    def chunks(*, chunk_size):
        assert chunk_size == 64 * 1024
        yield b"abcd"
        yield b"e"
        pytest.fail("Thumbnail reader pulled more data after reaching the cap")

    def get(_url, *, stream, timeout):
        assert stream and timeout == (5, 10)
        return SimpleNamespace(iter_content=chunks, raise_for_status=lambda: None,
                               close=lambda: closed.append(True))

    monkeypatch.setattr(thumbnail_module.requests, "get", get)
    assert fetch_thumbnail("https://example.invalid/image") is None
    assert closed == [True]
