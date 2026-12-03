from dataclasses import replace
from pathlib import Path

import pytest

from youtube_downloader.core.errors import InvalidEngineConfiguration
from youtube_downloader.core.formats import build_format_selector, quality_options_from_formats
from youtube_downloader.core.models import AudioAvailability, DownloadRequest, MediaType, QualityIntent, QualityOption, VideoProfile


def video(name, height, *, fps=30, hdr="SDR", codec="avc1", container="mp4", audio="mp4a.40.2", bitrate=900):
    return {"format_id": name, "url": f"https://example.invalid/{name}", "protocol": "https", "vcodec": codec,
            "acodec": audio, "ext": container, "height": height, "fps": fps, "dynamic_range": hdr, "tbr": bitrate}


def request(profile=VideoProfile.BEST_QUALITY, **kwargs):
    return DownloadRequest("https://www.youtube.com/watch?v=abcdefghijk", Path("."), MediaType.VIDEO,
                           video_profile=profile, **kwargs)


def select(download_request, formats):
    decisions = []
    selected = list(build_format_selector(download_request, on_selected=decisions.append)({"formats": formats}))
    return selected, decisions


def test_eng005_quality_options_preserve_real_format_tuples():
    hdr = video("hdr", 2160, fps=30, hdr="HDR10", codec="vp9.2", container="webm", audio="opus")
    sdr = video("sdr", 2160, fps=60)
    choices = quality_options_from_formats([hdr, sdr, dict(hdr, format_id="duplicate")])
    assert choices[0].intent is QualityIntent.BEST
    assert {(item.height, item.fps, item.hdr, item.codec, item.container, item.audio) for item in choices[1:]} == {
        (2160, 30, "HDR10", "vp9", "webm", AudioAvailability.EMBEDDED),
        (2160, 60, "SDR", "h264", "mp4", AudioAvailability.EMBEDDED),
    }
    assert all("p’ye kadar" not in item.label for item in choices[1:])
    assert not any("60 FPS" in item.label and "HDR10" in item.label for item in choices)


def test_eng005_compatible_ceiling_preserves_supported_2160p_over_lower_avc():
    ultra = video("ultra", 2160, codec="vp09", container="webm", audio="opus")
    avc = video("avc", 1080)
    selected, decisions = select(request(VideoProfile.COMPATIBLE_MP4, quality_height=2160), [avc, ultra])
    assert selected == [ultra] and decisions[0].source.height == 2160
    assert decisions[0].video_codec == "vp9" and decisions[0].fallback_reason is None


def test_eng005_ceiling_behavior_never_falls_back_above_limit_or_guesses_unknown_height():
    below = video("below", 720)
    over = video("over", 2160)
    unknown = video("unknown", None)
    selected, decisions = select(request(quality_height=1080), [over, unknown, below])
    assert selected == [below]
    assert decisions[0].requested.intent is QualityIntent.MAXIMUM
    assert decisions[0].fallback_reason
    assert select(request(quality_height=480), [over, unknown]) == ([], [])


def test_eng005_exact_quality_includes_reported_fps_range_codec_container_and_audio():
    hdr = video("hdr", 1080, hdr="HDR10", codec="vp9", container="webm")
    sdr = video("sdr", 1080, fps=60)
    exact = QualityOption(1080, 30, "HDR10", "vp9", "webm", AudioAvailability.EMBEDDED)
    selected, decisions = select(request(quality=exact), [sdr, hdr])
    assert selected == [hdr]
    assert decisions[0].requested == exact and decisions[0].source == exact and decisions[0].fallback_reason is None


def test_eng005_exact_unavailable_requires_explicit_bounded_fallback():
    requested = QualityOption(1080, 60, "HDR10")
    variants = [video("over", 1440, fps=60, hdr="HDR10"), video("missing-fps", 1080, fps=None), video("720p", 720)]
    assert select(request(quality=requested), variants) == ([], [])
    selected, decisions = select(request(quality=requested, allow_quality_fallback=True), variants)
    assert selected[0]["height"] == 1080 and decisions[0].source.fps is None
    assert decisions[0].fallback_reason and decisions[0].requested == requested


def test_eng005_compatible_hdr_transcode_requires_an_eligible_source_and_explicit_exact_fallback():
    hdr = video("hdr", 2160, hdr="HDR10", codec="av01")
    sdr = video("sdr", 2160)
    exact_hdr = QualityOption(2160, hdr="HDR10")
    compatible = request(VideoProfile.COMPATIBLE_MP4, quality=exact_hdr)
    assert select(compatible, [hdr, sdr]) == ([], [])
    selected, decisions = select(replace(compatible, allow_quality_fallback=True), [hdr, sdr])
    assert selected == [sdr] and decisions[0].source.hdr == "SDR" and decisions[0].fallback_reason
    assert select(request(quality=exact_hdr), [hdr, sdr])[0] == [hdr]


def test_eng005_source_profile_prefers_existing_streams_and_best_prefers_fidelity():
    audio = dict(video("audio", None, codec="none", container="m4a"), abr=128)
    progressive = video("progressive", 1080)
    high_video = video("high", 1080, codec="vp9", container="webm", audio="none", bitrate=5000)
    formats = [audio, progressive, high_video]
    original, original_decisions = select(request(VideoProfile.ORIGINAL), formats)
    best, best_decisions = select(request(VideoProfile.BEST_QUALITY), formats)
    compatible, _ = select(request(VideoProfile.COMPATIBLE_MP4), formats)
    assert original == compatible == [progressive] and not original_decisions[0].merged
    assert best[0]["requested_formats"] == [high_video, audio] and best_decisions[0].merged
    assert best_decisions[0].source.audio is AudioAvailability.SEPARATE


def test_eng005_audio_source_preference_keeps_best_known_audio_only_track():
    muxed = video("muxed", 1080, bitrate=2000)
    audio = dict(video("audio", None, codec="none", container="m4a"), abr=128)
    selection, decisions = select(replace(request(), media_type=MediaType.AUDIO), [muxed, audio])
    assert selection == [audio] and decisions[0].audio_codec == "aac"


def test_eng005_silent_source_is_allowed_when_explicitly_selected_or_only_candidate():
    silent = video("silent", 2160, audio="none")
    muxed = video("muxed", 1080)
    selected, decisions = select(request(), [silent, muxed])
    assert selected == [muxed] and decisions[0].fallback_reason
    assert select(request(quality=QualityOption(2160, audio=AudioAvailability.UNAVAILABLE)), [silent, muxed])[0] == [silent]
    assert select(request(), [silent])[0] == [silent]


def test_eng005_missing_metadata_is_not_confirmed_capability():
    unknown = video("unknown", None, fps="invalid", hdr="invented", codec=None, audio=None)
    assert len(quality_options_from_formats([unknown])) == 1
    selected, decisions = select(request(), [unknown])
    assert selected == [unknown]
    capability = decisions[0].source
    assert capability.height is None and capability.hdr is None and capability.fps is None
    assert capability.audio is AudioAvailability.UNKNOWN


def test_eng005_resolution_is_deterministic_and_recomputed_for_each_item():
    first_item = [video("a", 720), video("b", 720)]
    second_item = [video("slow", 720, fps=30), video("fast", 720, fps=60)]
    ceiling = request(quality_height=720)
    assert select(ceiling, first_item) == select(ceiling, list(reversed(first_item)))
    assert select(ceiling, first_item)[1][0].source.fps == 30
    assert select(ceiling, second_item)[1][0].source.fps == 60


@pytest.mark.parametrize("quality", [QualityOption(None), QualityOption(0), QualityOption(720, fps=float("nan"))])
def test_eng005_invalid_intent_is_rejected_before_engine_selection(quality):
    with pytest.raises(InvalidEngineConfiguration):
        build_format_selector(request(quality=quality))
