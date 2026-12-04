from __future__ import annotations

from dataclasses import replace
import math
from typing import Callable, Iterable

from yt_dlp.utils import determine_protocol, get_compatible_ext

from .errors import InvalidEngineConfiguration
from .models import (
    AudioAvailability, AudioFormat, DownloadRequest, FormatDecision, MediaType, QualityIntent, QualityOption,
    VideoProfile,
)


_CODEC_ALIASES = {
    "avc1": "h264", "avc3": "h264", "hvc1": "hevc", "hev1": "hevc", "h265": "hevc",
    "av01": "av1", "vp09": "vp9", "vp08": "vp8", "mp4a": "aac",
}
_VIDEO_CONTAINERS = {"mp4", "m4v", "mov", "mkv", "webm", "flv", "avi", "ts", "3gp", "wmv", "ogv"}
_AUDIO_CONTAINERS = {"mp3", "m4a", "aac", "opus", "ogg", "oga", "wav", "flac", "alac", "wma", "mka"}
_DYNAMIC_RANGES = {"SDR", "HDR", "HDR10", "HDR10+", "HLG", "DV", "DOLBY VISION"}


def _text(value) -> str | None:
    if isinstance(value, str) and value.strip().lower() not in {"", "none", "unknown", "n/a"}:
        return value.strip().lower()
    return None


def codec_family(value) -> str | None:
    codec = _text(value)
    if codec is None:
        return None
    if codec.startswith(("mp4a.69", "mp4a.6b")):
        return "mp3"
    key = codec.split(".", 1)[0]
    return _CODEC_ALIASES.get(key, key)


def _number(value) -> float:
    if isinstance(value, bool):
        return 0.0
    try:
        value = float(value)
        return value if math.isfinite(value) and value > 0 else 0.0
    except (TypeError, ValueError, OverflowError):
        return 0.0


def _range(fmt: dict) -> str | None:
    value = _text(fmt.get("dynamic_range") or fmt.get("hdr"))
    return value.upper() if value and value.upper() in _DYNAMIC_RANGES else None


def _height(value) -> int | None:
    numeric = _number(value)
    return int(numeric) if numeric >= 1 and numeric.is_integer() else None


def _has_video(fmt: dict) -> bool:
    value = fmt.get("vcodec")
    return value != "none" and (codec_family(value) is not None or _text(fmt.get("ext")) in _VIDEO_CONTAINERS)


def _audio_only(fmt: dict) -> bool:
    return not _has_video(fmt) and fmt.get("acodec") != "none" and (
        codec_family(fmt.get("acodec")) is not None or _text(fmt.get("ext")) in _AUDIO_CONTAINERS
    )


def _audio_availability(video: dict, separate_audio: bool) -> AudioAvailability:
    if codec_family(video.get("acodec")):
        return AudioAvailability.EMBEDDED
    if video.get("acodec") == "none":
        return AudioAvailability.SEPARATE if separate_audio else AudioAvailability.UNAVAILABLE
    return AudioAvailability.UNKNOWN


def _quality(video: dict, separate_audio: bool) -> QualityOption:
    return QualityOption(
        height=_height(video.get("height")),
        fps=_number(video.get("fps")) or None,
        hdr=_range(video),
        codec=codec_family(video.get("vcodec")),
        container=_text(video.get("ext")),
        audio=_audio_availability(video, separate_audio),
    )


def _usable(format_list: Iterable[dict]) -> list[dict]:
    return [item for item in format_list if isinstance(item, dict) and not item.get("has_drm")]


def sorted_quality_options(qualities: Iterable[QualityOption]) -> list[QualityOption]:
    return [QualityOption(None, intent=QualityIntent.BEST), *sorted(set(qualities), key=lambda quality: (
        -(quality.height or 0), -(quality.fps or 0), quality.hdr or "", quality.codec or "",
        quality.container or "", quality.audio.value, quality.sampled,
    ))]


def quality_options_from_formats(formats: Iterable[dict], *, sampled: bool = False) -> list[QualityOption]:
    formats = _usable(formats)
    has_audio = any(_audio_only(item) for item in formats)
    return sorted_quality_options(
        replace(_quality(video, has_audio), sampled=sampled)
        for video in formats if _has_video(video) and _height(video.get("height")) is not None
    )


def requested_quality(request: DownloadRequest) -> QualityOption:
    if request.media_type is MediaType.AUDIO:
        return QualityOption(None, intent=QualityIntent.BEST)
    quality = request.quality
    if quality is None:
        intent = QualityIntent.BEST if request.quality_height is None else QualityIntent.MAXIMUM
        quality = QualityOption(request.quality_height, intent=intent)
    if not isinstance(quality, QualityOption) or not isinstance(quality.intent, QualityIntent):
        raise InvalidEngineConfiguration("Unknown video quality intent")
    if quality.intent is not QualityIntent.BEST and (
        type(quality.height) is not int or quality.height <= 0
    ):
        raise InvalidEngineConfiguration("A positive resolution is required for an exact or maximum quality")
    if quality.intent is QualityIntent.EXACT and quality.fps is not None and (
        not isinstance(quality.fps, (int, float)) or not _number(quality.fps)
    ):
        raise InvalidEngineConfiguration("Invalid exact frame rate")
    return quality


def _matches_exact(requested: QualityOption, available: QualityOption) -> bool:
    return (
        requested.height == available.height
        and (requested.fps is None or (available.fps is not None and math.isclose(requested.fps, available.fps,
                                                                                  abs_tol=0.02, rel_tol=0)))
        and (requested.hdr is None or requested.hdr == available.hdr)
        and (requested.codec is None or requested.codec == available.codec)
        and (requested.container is None or requested.container == available.container)
        and (requested.audio is AudioAvailability.UNKNOWN or requested.audio == available.audio)
    )


def _id(item: dict) -> str:
    return str(item.get("format_id") or "")


def _quality_rank(video: dict, quality: QualityOption, profile: VideoProfile) -> tuple:
    fidelity = (_number(video.get("vbr") or video.get("tbr")), _number(video.get("width")))
    dimensions = (quality.height or 0, quality.fps or 0)
    if profile is VideoProfile.COMPATIBLE_MP4:
        compatible = quality.codec == "h264" and codec_family(video.get("acodec")) in {"aac", None}
        return (*dimensions, quality.hdr == "SDR", compatible, quality.container == "mp4", *fidelity, _id(video))
    hdr = quality.hdr not in {None, "SDR"}
    if profile is VideoProfile.ORIGINAL:
        return (*dimensions, hdr, quality.audio is AudioAvailability.EMBEDDED, *fidelity, _id(video))
    return (*dimensions, hdr, *fidelity, quality.audio is AudioAvailability.EMBEDDED, _id(video))


def _best_audio(candidates: list[dict], *, compatible: bool = False) -> dict | None:
    return max(candidates, default=None, key=lambda audio: (
        compatible and codec_family(audio.get("acodec")) == "aac",
        _number(audio.get("abr") or audio.get("tbr")), _number(audio.get("asr")),
        _number(audio.get("audio_channels")), _id(audio),
    ))


def _merge(video: dict, audio: dict) -> dict:
    return {
        "requested_formats": [video, audio],
        "format_id": f"{_id(video)}+{_id(audio)}",
        "format": f"{video.get('format') or _id(video)}+{audio.get('format') or _id(audio)}",
        "ext": get_compatible_ext(vcodecs=[video.get("vcodec")], acodecs=[audio.get("acodec")],
                                  vexts=[video.get("ext")], aexts=[audio.get("ext")]),
        "protocol": "+".join(determine_protocol(item) for item in (video, audio)),
        "filesize_approx": sum(_number(item.get("filesize") or item.get("filesize_approx"))
                               for item in (video, audio)) or None,
        **{key: video.get(key) for key in ("width", "height", "fps", "dynamic_range", "vcodec", "vbr",
                                         "stretched_ratio", "aspect_ratio", "resolution")},
        **{key: audio.get(key) for key in ("acodec", "abr", "asr", "audio_channels", "language")},
    }


def build_format_selector(request: DownloadRequest, *, on_selected: Callable[[FormatDecision], None] | None = None):
    """Resolve against this item's own formats in yt-dlp's selection lifecycle."""
    intent = requested_quality(request)
    compatible = request.video_profile is VideoProfile.COMPATIBLE_MP4

    def select(context):
        formats = _usable(context["formats"])
        audio_only = [item for item in formats if _audio_only(item)]
        if request.media_type is MediaType.AUDIO:
            audio = _best_audio(audio_only or [item for item in formats
                                               if _has_video(item) and item.get("acodec") != "none"])
            if audio is not None:
                if on_selected:
                    on_selected(FormatDecision(intent, None, codec_family(audio.get("vcodec")),
                                               codec_family(audio.get("acodec")), None, (_id(audio),), False))
                yield audio
            return

        candidates = [(item, _quality(item, bool(audio_only))) for item in formats if _has_video(item)]
        if compatible:
            # An 8-bit compatibility transcode does not implement HDR tone mapping.
            candidates = [(item, quality) for item, quality in candidates
                          if quality.codec == "h264" or quality.hdr in {None, "SDR"}]
        if intent.intent is not QualityIntent.BEST:
            candidates = [(item, quality) for item, quality in candidates
                          if quality.height is not None and quality.height <= intent.height]
        reason = None
        if intent.intent is QualityIntent.EXACT:
            exact = [(item, quality) for item, quality in candidates if _matches_exact(intent, quality)]
            if not exact and not request.allow_quality_fallback:
                return
            if exact:
                candidates = exact
            elif candidates:
                reason = "Seçilen kalite bu öğede yok. Çözünürlük sınırını aşmayan bir kaynak seçildi."
        if not candidates:
            return

        with_audio = [(item, quality) for item, quality in candidates
                      if quality.audio in {AudioAvailability.EMBEDDED, AudioAvailability.SEPARATE}]
        if with_audio and intent.audio is not AudioAvailability.UNAVAILABLE:
            highest = max(quality.height or 0 for _, quality in candidates)
            highest_with_audio = max(quality.height or 0 for _, quality in with_audio)
            if highest_with_audio < highest:
                reason = "Ses içeren bir kaynak seçildi. Daha yüksek çözünürlüklü seçenekler sessiz."
            candidates = with_audio
        video, quality = max(candidates, key=lambda pair: _quality_rank(*pair, request.video_profile))
        if reason is None and intent.intent is QualityIntent.MAXIMUM and quality.height < intent.height:
            reason = "Üst sınıra uyan daha düşük bir kaynak çözünürlüğü seçildi."
        audio = _best_audio(audio_only, compatible=compatible) if quality.audio is AudioAvailability.SEPARATE else None
        if on_selected:
            on_selected(FormatDecision(
                requested=intent, source=quality, video_codec=quality.codec,
                audio_codec=codec_family((audio or video).get("acodec")), fallback_reason=reason,
                format_ids=(_id(video), _id(audio)) if audio else (_id(video),), merged=audio is not None,
            ))
        yield _merge(video, audio) if audio else video

    return select


def build_postprocessors(request: DownloadRequest) -> list[dict]:
    if (request.media_type is not MediaType.AUDIO or request.audio_format is AudioFormat.BEST
            or request.options.bitrate_kbps is not None):
        return []
    codec = request.audio_format.value
    return [{"key": "FFmpegExtractAudio", "preferredcodec": codec,
             "preferredquality": "192" if codec == "mp3" else "0"}]


def expected_extension(request: DownloadRequest) -> str | None:
    if request.media_type is MediaType.AUDIO:
        return None if request.audio_format is AudioFormat.BEST else request.audio_format.value
    if request.video_profile is VideoProfile.COMPATIBLE_MP4:
        return "mp4"
    return None
