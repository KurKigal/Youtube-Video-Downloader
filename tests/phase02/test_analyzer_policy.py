from types import SimpleNamespace

import pytest

from youtube_downloader.core.models import CapabilityEvidence, EntryAvailability, QualityIntent
from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.services.analyzer import MediaAnalyzer
from youtube_downloader.services.analyzer import PLAYLIST_SAMPLE_BUDGET
from youtube_downloader.services.engine_config import EngineConfig


VIDEO = "https://www.youtube.com/watch?v=abcdefghijk"
PLAYLIST_ID = "PLFixture123456789"
PLAYLIST = f"https://www.youtube.com/playlist?list={PLAYLIST_ID}"


def install_extractor(monkeypatch, response):
    calls = []

    class Extractor:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def extract_info(self, url, download):
            calls.append((url, download, self.options))
            return response(url)

    monkeypatch.setattr("youtube_downloader.services.analyzer.yt_dlp.YoutubeDL", Extractor)
    return calls


def runtime_dependencies(discoveries):
    def runtime(name, path):
        def discover():
            discoveries.append(name)
            return path

        return discover

    return SimpleNamespace(
        ffmpeg_path=runtime("ffmpeg", "/components/ffmpeg"),
        ffprobe_path=runtime("ffprobe", "/components/ffprobe"),
        deno_path=runtime("deno", "/components/deno"),
    )


def test_playlist_detail_reuses_frozen_auth_and_runtime_snapshot(monkeypatch):
    def response(url):
        if "/playlist" in url:
            return {"title": "Synthetic playlist", "entries": [{"id": "abcdefghijk", "url": VIDEO}]}
        return {"id": "abcdefghijk", "title": "Video", "webpage_url": VIDEO, "formats": []}

    discoveries = []
    calls = install_extractor(monkeypatch, response)
    analyzer = MediaAnalyzer(runtime_dependencies(discoveries))
    config = EngineConfig(browser_cookies="firefox")
    result = analyzer.analyze(PLAYLIST, config=config)

    assert result.config is config
    assert sorted(discoveries) == ["deno", "ffmpeg", "ffprobe"]
    assert [(url, download) for url, download, _ in calls] == [(PLAYLIST, False), (VIDEO, False)]
    flat, detail = [options for _, _, options in calls]
    assert flat is not detail and flat["logger"] is not detail["logger"]
    assert flat["noplaylist"] is False and detail["noplaylist"] is True
    assert flat["extract_flat"] == "in_playlist" and detail.get("extract_flat") != "in_playlist"
    for key in ("cookiesfrombrowser", "ffmpeg_location", "js_runtimes", "socket_timeout", "extractor_retries"):
        assert flat[key] == detail[key]
    assert flat["cookiesfrombrowser"] == ("firefox", None, None, None)


def test_video_with_playlist_context_keeps_single_video_intent(monkeypatch):
    calls = install_extractor(monkeypatch, lambda url: {"id": "abcdefghijk", "url": url})
    result = MediaAnalyzer(runtime_dependencies([])).analyze(f"{VIDEO}&list={PLAYLIST_ID}")

    assert not result.is_playlist
    assert calls[0][2]["noplaylist"] is True
    assert "cookiesfrombrowser" not in calls[0][2]


def test_invalid_analysis_url_is_rejected_before_component_discovery(monkeypatch):
    discoveries = []
    calls = install_extractor(monkeypatch, lambda _: pytest.fail("opened extractor on invalid user target"))
    with pytest.raises(ValueError):
        MediaAnalyzer(runtime_dependencies(discoveries)).analyze("http://127.0.0.1/private?token=fake")
    assert not discoveries and not calls


def _video_id(number):
    return f"vid{number:08d}"


def _entry(number, **kwargs):
    return {"id": _video_id(number), "title": f"Synthetic video {number}", **kwargs}


def _detail(url, height):
    return {"id": url.split("v=", 1)[-1], "title": "Observed video", "formats": [
        {"vcodec": "avc1", "acodec": "mp4a", "ext": "mp4", "height": height, "fps": 30},
    ]}


def test_eng004_failed_first_detail_allows_later_playlist_capabilities(monkeypatch):
    def response(url):
        if url == PLAYLIST:
            return {"entries": [_entry(1), _entry(2), _entry(3)]}
        if url.endswith(_video_id(1)):
            raise RuntimeError("Video unavailable")
        return _detail(url, 2160 if url.endswith(_video_id(3)) else 720)

    calls = install_extractor(monkeypatch, response)
    result = MediaAnalyzer(runtime_dependencies([])).analyze(PLAYLIST)
    assert len(calls) == 4 and result.sample_count == 3
    assert [entry.availability for entry in result.entries] == [
        EntryAvailability.UNAVAILABLE, EntryAvailability.AVAILABLE, EntryAvailability.AVAILABLE,
    ]
    assert {item.height for item in result.qualities[1:]} == {720, 2160}
    assert all(item.sampled for item in result.qualities[1:])


def test_eng004_mixed_availability_and_duplicates_preserve_positions_and_identity(monkeypatch):
    entries = [_entry(1, title="[Deleted video]"), _entry(2, availability="private"),
               None, _entry(4, availability=["invalid"]), _entry(4),
               _entry(5, availability="needs_auth"), {"title": "missing ID"}]

    def response(url):
        if url == PLAYLIST:
            return {"entries": entries}
        if url.endswith(_video_id(5)):
            raise RuntimeError("Login required")
        return _detail(url, 1080)

    calls = install_extractor(monkeypatch, response)
    result = MediaAnalyzer(runtime_dependencies([])).analyze(PLAYLIST)
    assert len(calls) == 3
    assert [entry.position for entry in result.entries] == list(range(1, 8))
    assert len({entry.item_key for entry in result.entries}) == 7
    assert result.entries[3].id == result.entries[4].id
    assert [entry.availability for entry in result.entries] == [
        EntryAvailability.DELETED, EntryAvailability.PRIVATE, EntryAvailability.UNKNOWN,
        EntryAvailability.AVAILABLE, EntryAvailability.UNKNOWN, EntryAvailability.RESTRICTED,
        EntryAvailability.UNKNOWN,
    ]
    assert result.entries[3].capability_status is CapabilityEvidence.VERIFIED
    assert result.entries[4].capability_status is CapabilityEvidence.UNKNOWN
    assert not result.entries[2].can_attempt and not result.entries[6].can_attempt


def test_eng004_all_unavailable_items_stay_visible_and_unsampled(monkeypatch):
    calls = install_extractor(monkeypatch, lambda url: {"entries": [
        _entry(1, availability="unavailable"), _entry(2, availability="private"),
        _entry(3, title="[Deleted video]"),
    ]})
    result = MediaAnalyzer(runtime_dependencies([])).analyze(PLAYLIST)
    assert result.is_playlist and len(result.entries) == 3
    assert all(not entry.can_attempt for entry in result.entries)
    assert len(calls) == 1 and result.sample_count == 0
    assert [quality.intent for quality in result.qualities] == [QualityIntent.BEST]
    assert any("bulunamadı" in warning for warning in result.warnings)


def test_eng004_large_playlist_uses_bounded_spread_and_does_not_generalize_sample(monkeypatch):
    count = 251
    entries = [_entry(index) for index in range(count)]
    entries[1]["formats"] = [{"vcodec": "vp9", "acodec": "none", "height": 480}]

    def response(url):
        return {"entries": entries} if url == PLAYLIST else _detail(url, 1080)

    calls = install_extractor(monkeypatch, response)
    result = MediaAnalyzer(runtime_dependencies([])).analyze(PLAYLIST)
    assert len(result.entries) == count
    assert result.sample_count == PLAYLIST_SAMPLE_BUDGET and len(calls) == PLAYLIST_SAMPLE_BUDGET + 1
    assert calls[1][0].endswith(_video_id(0)) and calls[-1][0].endswith(_video_id(count - 1))
    assert sum(entry.capability_status is CapabilityEvidence.VERIFIED for entry in result.entries) == PLAYLIST_SAMPLE_BUDGET
    assert result.entries[1].capability_status is CapabilityEvidence.OBSERVED
    assert result.entries[2].capability_status is CapabilityEvidence.UNKNOWN
    assert all(quality.sampled for quality in result.qualities[1:])


def test_eng004_auth_can_confirm_a_private_row_without_implicit_cookie_retry(monkeypatch):
    def response(url):
        return {"entries": [_entry(1, availability="private")]} if url == PLAYLIST else _detail(url, 720)

    calls = install_extractor(monkeypatch, response)
    analyzer = MediaAnalyzer(runtime_dependencies([]))
    assert analyzer.analyze(PLAYLIST).entries[0].availability is EntryAvailability.PRIVATE
    assert len(calls) == 1 and "cookiesfrombrowser" not in calls[0][2]
    authenticated = analyzer.analyze(PLAYLIST, config=EngineConfig("firefox"))
    assert authenticated.entries[0].availability is EntryAvailability.AVAILABLE
    assert len(calls) == 3 and all("cookiesfrombrowser" in call[2] for call in calls[1:])


def test_eng004_cancellation_before_next_sample_is_propagated(monkeypatch):
    token = CancellationToken()

    def response(url):
        if url == PLAYLIST:
            return {"entries": [_entry(1), _entry(2)]}
        token.cancel()
        return _detail(url, 720)

    calls = install_extractor(monkeypatch, response)
    with pytest.raises(OperationCancelled):
        MediaAnalyzer(runtime_dependencies([])).analyze(PLAYLIST, token=token)
    assert len(calls) == 2


def test_eng004_transient_sample_failure_keeps_availability_unknown(monkeypatch):
    def response(url):
        if url == PLAYLIST:
            return {"entries": [_entry(1), _entry(2)]}
        if url.endswith(_video_id(1)):
            raise RuntimeError("Network is unreachable")
        return _detail(url, 1080)

    install_extractor(monkeypatch, response)
    result = MediaAnalyzer(runtime_dependencies([])).analyze(PLAYLIST)
    assert result.entries[0].availability is EntryAvailability.UNKNOWN
    assert result.entries[0].can_attempt and result.entries[1].availability is EntryAvailability.AVAILABLE
