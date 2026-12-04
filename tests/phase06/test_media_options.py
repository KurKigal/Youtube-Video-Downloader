from dataclasses import replace
import json
from pathlib import PureWindowsPath
from subprocess import CompletedProcess

import pytest

from youtube_downloader.core.download_queue import QueueAddition, QueueEntry, decode_policy, encode_policy
from youtube_downloader.core.errors import InvalidEngineConfiguration, InvalidOutputError
from youtube_downloader.core.formats import build_postprocessors
from youtube_downloader.core.media_options import discovered_subtitles, final_filename, validate_options
from youtube_downloader.core.models import (
    AudioFormat, DownloadRequest, FilenameTemplate, MediaOptions, MediaType, SubtitleMode, SubtitleSource, SubtitleTrack,
    VideoProfile,
)
from youtube_downloader.core.operation import CancellationToken
from youtube_downloader.services.advanced_media import check_source_assets, engine_assets
from youtube_downloader.services.capacity import estimate_transfer
from youtube_downloader.services.engine_adapter import StandaloneEngine
from youtube_downloader.services.engine_config import EngineConfig, EngineRuntime
from youtube_downloader.services.queue_store import QueueStore


VIDEO = "https://www.youtube.com/watch?v=abcdefghijk"
PLAYLIST = "https://www.youtube.com/playlist?list=PLtest123"


def test_roundtrip_legacy_and_frozen_playlist_retry(tmp_path):
    options = MediaOptions(128, SubtitleTrack("en-US", SubtitleSource.MANUAL), SubtitleMode.VTT,
                           True, True, FilenameTemplate.POSITION_TITLE, 256)
    request = DownloadRequest(PLAYLIST, tmp_path, MediaType.AUDIO, audio_format=AudioFormat.MP3, options=options)
    encoded = encode_policy(request)
    assert decode_policy(PLAYLIST, encoded) == request
    legacy = json.loads(encoded)
    legacy.pop("options")
    legacy.pop("playlist_position")
    assert decode_policy(PLAYLIST, json.dumps(legacy)).options == MediaOptions()
    store = QueueStore(tmp_path / "queue.sqlite3")
    store.add((QueueAddition(request, "List", (QueueEntry(3, VIDEO, "One"), QueueEntry(9, VIDEO, "Duplicate"))),))
    task = store.claim(None, None)
    store.finish(task, cancelled=True)
    store.retry(task.id)
    claimed = QueueStore(store.path).claim(None, None)
    assert [item.id for item in claimed.items] == [item.id for item in task.items]
    assert [item.request(claimed.request).playlist_position for item in claimed.items] == [3, 9]
    assert all(item.request(claimed.request).options == options for item in claimed.items)


@pytest.mark.parametrize("audio_format,quality,allowed", [
    (AudioFormat.MP3, 256, True), (AudioFormat.M4A, 160, True), (AudioFormat.OPUS, 320, False),
    (AudioFormat.FLAC, 128, False), (AudioFormat.WAV, 192, False), (AudioFormat.BEST, 128, False),
])
def test_bitrate_policy_and_default_processing(tmp_path, audio_format, quality, allowed):
    request = DownloadRequest(VIDEO, tmp_path, MediaType.AUDIO, audio_format=audio_format)
    native = build_postprocessors(request)
    if audio_format is not AudioFormat.BEST:
        assert native[0]["preferredquality"] == ("192" if audio_format is AudioFormat.MP3 else "0")
    custom = replace(request, options=MediaOptions(bitrate_kbps=quality))
    if allowed:
        validate_options(custom)
        assert not build_postprocessors(custom)  # A single owned conversion applies the bitrate.
    else:
        with pytest.raises(InvalidEngineConfiguration, match="bit hızı"):
            validate_options(custom)


@pytest.mark.parametrize("options", [MediaOptions(filename="../unsafe"), MediaOptions(rate_kib=-1),
                                     MediaOptions(subtitle=SubtitleTrack("../en", SubtitleSource.MANUAL))])
def test_unsafe_options_rejected(tmp_path, options):
    with pytest.raises(InvalidEngineConfiguration):
        validate_options(DownloadRequest(VIDEO, tmp_path, MediaType.VIDEO, options=options))


def test_unsupported_metadata_and_audio_embedding_are_explicit(tmp_path):
    audio = DownloadRequest(VIDEO, tmp_path, MediaType.AUDIO, audio_format=AudioFormat.WAV)
    with pytest.raises(InvalidEngineConfiguration, match="meta verisi"):
        validate_options(replace(audio, options=MediaOptions(metadata=True)))
    with pytest.raises(InvalidEngineConfiguration, match="Altyazı gömme"):
        validate_options(replace(audio, options=MediaOptions(subtitle=SubtitleTrack("en", SubtitleSource.MANUAL),
                                                             subtitle_mode=SubtitleMode.EMBED)))


def test_filename_templates_sanitize_windows_paths_without_losing_unicode(tmp_path):
    request = DownloadRequest(VIDEO, tmp_path, MediaType.VIDEO, playlist_position=7)
    for template, expected in ((FilenameTemplate.TITLE, "Türkçe_ Konu.mp4"),
                               (FilenameTemplate.TITLE_ID, "Original [id].mp4"),
                               (FilenameTemplate.CHANNEL_TITLE, "Kanal_ - Türkçe_ Konu.mp4"),
                               (FilenameTemplate.POSITION_TITLE, "007 - Türkçe_ Konu.mp4")):
        named = replace(request, options=MediaOptions(filename=template))
        assert final_filename(named, "Original [id].mp4", {"channel": "Kanal/"}, "Türkçe/ Konu") == expected
    named = replace(request, options=MediaOptions(filename=FilenameTemplate.TITLE))
    assert not PureWindowsPath(final_filename(named, "x.mp4", {}, "CON")).is_reserved()
    assert "/" not in final_filename(named, "x.mp4", {}, r"C:\..\outside")


def test_caption_inventory_and_exact_source_options(tmp_path):
    info = {"subtitles": {"en": [{"ext": "vtt"}], "xx": [{"ext": "ttml"}]},
            "automatic_captions": {"en": [{"ext": "vtt"}], "tr": [{"ext": "srt"}]}}
    manual, automatic, turkish = discovered_subtitles(info)
    assert manual == SubtitleTrack("en", SubtitleSource.MANUAL)
    assert automatic == SubtitleTrack("en", SubtitleSource.AUTOMATIC) and turkish.language == "tr"
    opts = engine_assets(DownloadRequest(VIDEO, tmp_path, MediaType.VIDEO, options=MediaOptions(subtitle=manual)))
    assert opts["writesubtitles"] and not opts["writeautomaticsub"]
    for bad in ({}, {"en-GB": {"ext": "vtt"}}, {"en": {"ext": "../xml"}}):
        with pytest.raises(InvalidOutputError):
            check_source_assets({"requested_subtitles": bad}, opts)


def test_combined_size_estimates_and_unknown_partial_stream(tmp_path):
    request = DownloadRequest(VIDEO, tmp_path, MediaType.VIDEO, video_profile=VideoProfile.BEST_QUALITY)
    video = dict(format_id="v", ext="mp4", protocol="https", vcodec="avc1", acodec="none", height=720, filesize=400)
    audio = dict(format_id="a", ext="m4a", protocol="https", vcodec="none", acodec="mp4a", filesize=100)
    estimate = estimate_transfer(request, (video, audio))
    assert estimate.exact and estimate.size == 500 and estimate.headroom > 500
    estimate = estimate_transfer(request, (video, {**audio, "filesize": None, "filesize_approx": 120}))
    assert not estimate.exact and estimate.size == 520
    assert estimate_transfer(request, (video, {**audio, "filesize": None})) is None


def test_rate_limit_is_literal_and_applies_to_both_engines(tmp_path, monkeypatch):
    request = DownloadRequest(VIDEO, tmp_path, MediaType.VIDEO, options=MediaOptions(rate_kib=128))
    assert engine_assets(request) == {"ratelimit": 131072}
    from youtube_downloader.services.downloader import YtDlpBackend

    options = YtDlpBackend()._build_options(request, None, None, runtime=EngineRuntime())
    assert options["ratelimit"] == 131072 and options["concurrent_fragment_downloads"] == 1
    commands = []

    def run(args, token, **kwargs):
        commands.append(args)
        kwargs["on_stdout"](b'FINAL "output.mp4"\n')
        return CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("youtube_downloader.services.engine_adapter.run_owned", run)
    engine = StandaloneEngine("fixture.exe", EngineConfig(), EngineRuntime())
    engine.transfer(VIDEO, options, {"format_id": "22", "protocol": "https"}, None, lambda _: None, CancellationToken())
    assert commands[0][commands[0].index("--limit-rate") + 1] == "131072"
    assert not engine_assets(replace(request, options=MediaOptions()))
