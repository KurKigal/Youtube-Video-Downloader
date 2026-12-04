from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import re

from youtube_downloader.core.formats import requested_quality
from youtube_downloader.core.models import AudioFormat, DownloadRequest, MediaType, QualityIntent, QualityOption, VideoProfile
from youtube_downloader.core.errors import InvalidOutputError
from youtube_downloader.core.operation import CancellationToken
from .processes import run_owned


@dataclass(frozen=True, slots=True)
class ProbeResult:
    container: str
    video_codec: str | None
    audio_codec: str | None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    duration: float | None = None
    audio_sample_rate: int | None = None
    audio_channels: int | None = None
    video_attached_pic: bool = False
    container_brand: str = ""
    dynamic_range: str | None = None
    pixel_format: str | None = None
    bit_depth: int | None = None
    audio_bitrate: int | None = None
    subtitle_tracks: tuple[tuple[str, str], ...] = ()
    title_tag: str = ""
    artist_tag: str = ""

    @property
    def containers(self) -> set[str]:
        return {item.strip().lower() for item in self.container.split(",") if item.strip()}

    @property
    def is_universal_mp4(self) -> bool:
        return ("mp4" in self.containers and self.video_codec == "h264"
                and not self.container_brand.strip().lower().startswith(("qt", "3g"))
                and not self.video_attached_pic and self.audio_codec in {None, "aac"})

    def require_video(self, *, require_audio: bool = False) -> None:
        if not self.containers or not _valid_codec(self.video_codec) or self.video_attached_pic:
            raise InvalidOutputError("FFprobe: genuine video stream required")
        if any(name.endswith("_pipe") or name in {"image2", "image2pipe", "gif", "ico"}
               for name in self.containers):
            raise InvalidOutputError("FFprobe: a still-image container is not a video download")
        if not self.width or not self.height or self.width <= 0 or self.height <= 0:
            raise InvalidOutputError("FFprobe: video dimensions are missing or invalid")
        if self.duration is not None and self.duration <= 0:
            raise InvalidOutputError("FFprobe: media duration is invalid")
        if require_audio:
            self.require_audio()

    def require_audio(self) -> None:
        if not self.containers or not _valid_codec(self.audio_codec):
            raise InvalidOutputError("FFprobe: audio stream required")
        if not self.audio_sample_rate or not self.audio_channels:
            raise InvalidOutputError("FFprobe: audio properties are missing or invalid")
        if self.audio_sample_rate <= 0 or self.audio_channels <= 0:
            raise InvalidOutputError("FFprobe: audio properties are invalid")
        if self.duration is not None and self.duration <= 0:
            raise InvalidOutputError("FFprobe: media duration is invalid")

    def exact_quality_mismatch(self, intent: QualityOption) -> str | None:
        if self.height != intent.height:
            return "output does not match the required exact resolution"
        if (intent.fps is not None and self.fps is not None and self.fps > 0
                and not math.isclose(intent.fps, self.fps, rel_tol=0.005, abs_tol=0.12)):
            return "output frame rate contradicts the exact request"
        if _contradictory_transfer(intent.hdr, self.dynamic_range):
            return "output dynamic range contradicts the exact request"
        return None

    def validate_request(self, request: DownloadRequest, *, require_audio: bool = False) -> None:
        if request.media_type is MediaType.VIDEO:
            self.require_video(require_audio=require_audio)
            intent = requested_quality(request)
            if intent.intent is not QualityIntent.BEST and self.height > intent.height:
                raise InvalidOutputError("FFprobe: output exceeds the requested resolution ceiling")
            if intent.intent is QualityIntent.EXACT and not request.allow_quality_fallback:
                mismatch = self.exact_quality_mismatch(intent)
                if mismatch:
                    raise InvalidOutputError(f"FFprobe: {mismatch}")
            if request.video_profile is VideoProfile.COMPATIBLE_MP4 and not self.is_universal_mp4:
                raise InvalidOutputError("FFprobe: compatible MP4 requires H.264 and optional AAC")
            return
        self.require_audio()
        expected = {
            AudioFormat.MP3: ({"mp3"}, {"mp3"}),
            AudioFormat.M4A: ({"mp4", "mov", "m4a"}, {"aac", "alac"}),
            AudioFormat.OPUS: ({"ogg", "opus"}, {"opus"}),
            AudioFormat.FLAC: ({"flac"}, {"flac"}),
            AudioFormat.WAV: ({"wav"}, None),
        }.get(request.audio_format)
        if expected and (not self.containers.intersection(expected[0])
                         or (expected[1] is not None and self.audio_codec not in expected[1])):
            raise InvalidOutputError("FFprobe: output does not match the requested audio format")
        if request.audio_format is AudioFormat.WAV and not self.audio_codec.startswith("pcm_"):
            raise InvalidOutputError("FFprobe: WAV output must contain PCM audio")


def parse_fraction(value: str | None) -> float | None:
    if not value or value in {"0/0", "N/A"}:
        return None
    try:
        if "/" in value:
            numerator, denominator = value.split("/", 1)
            denominator_f = float(denominator)
            result = float(numerator) / denominator_f if denominator_f else None
        else:
            result = float(value)
        return result if result is not None and math.isfinite(result) else None
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _positive_int(value) -> int | None:
    try:
        converted = int(value)
        return converted if converted > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _valid_codec(value) -> bool:
    return isinstance(value, str) and value.lower() not in {"", "none", "unknown", "n/a"}


def _attached_picture(stream: dict) -> bool:
    disposition = stream.get("disposition", {})
    if not isinstance(disposition, dict):
        raise InvalidOutputError("FFprobe returned invalid stream disposition")
    return bool(disposition.get("attached_pic"))


def _duration(value) -> float | None:
    try:
        converted = float(value)
        return converted if math.isfinite(converted) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _color_range(transfer) -> str | None:
    if not isinstance(transfer, str):
        return None
    if transfer == "smpte2084":
        return "PQ"
    if transfer == "arib-std-b67":
        return "HLG"
    if transfer in {"bt709", "gamma22", "gamma28", "smpte170m", "smpte240m", "iec61966-2-1", "bt2020-10", "bt2020-12"}:
        return "SDR"
    return None


def _contradictory_transfer(requested: str | None, actual: str | None) -> bool:
    # PQ proves a transfer family, not HDR10-specific or Dolby Vision metadata.
    expected = {
        "SDR": {"SDR"}, "HLG": {"HLG"}, "PQ": {"PQ"},
        "HDR10": {"PQ"}, "HDR10+": {"PQ"}, "HDR": {"PQ", "HLG"},
    }.get(requested)
    return expected is not None and actual in {"SDR", "PQ", "HLG"} and actual not in expected


def _bit_depth(video: dict) -> int | None:
    declared = _positive_int(video.get("bits_per_raw_sample"))
    if declared is not None:
        return declared
    pixel_format = video.get("pix_fmt")
    if isinstance(pixel_format, str):
        match = re.search(r"p(9|10|12|14|16)(?:le|be)$", pixel_format)
        if match:
            return int(match[1])
    return None


class MediaProbeService:
    def __init__(self, ffprobe_path: str | None):
        self.ffprobe_path = ffprobe_path

    def probe(self, path: Path, *, token: CancellationToken | None = None) -> ProbeResult:
        token = token or CancellationToken()
        token.check()
        path = Path(path)
        if not path.is_file() or path.stat().st_size <= 0:
            raise InvalidOutputError("FFprobe: media file is missing or empty")
        if not self.ffprobe_path:
            raise RuntimeError("FFprobe bulunamadı")
        completed = run_owned([
            self.ffprobe_path, "-v", "error", "-show_entries",
            "format=format_name,duration:format_tags=major_brand,title,TITLE,artist,ARTIST:"
            "stream=codec_type,codec_name,width,height,avg_frame_rate,sample_rate,channels,duration,"
            "color_transfer,pix_fmt,bits_per_raw_sample,bit_rate:stream_disposition=attached_pic:stream_tags=language",
            "-of", "json", str(path),
        ], token, timeout=30)
        if completed.returncode != 0:
            raise InvalidOutputError((completed.stderr or "").strip() or "FFprobe dosyayı okuyamadı")
        try:
            payload = json.loads(completed.stdout)
        except (ValueError, TypeError) as exc:
            raise InvalidOutputError("FFprobe returned malformed JSON") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("streams"), list):
            raise InvalidOutputError("FFprobe returned incomplete stream metadata")
        streams = [item for item in payload["streams"] if isinstance(item, dict)]
        video = next((s for s in streams if s.get("codec_type") == "video"
                      and not _attached_picture(s)), {})
        audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
        container = payload.get("format", {})
        if not isinstance(container, dict):
            raise InvalidOutputError("FFprobe returned invalid container metadata")
        tags = container.get("tags", {})
        if not isinstance(tags, dict):
            raise InvalidOutputError("FFprobe returned invalid container tags")
        token.check()
        tags = {key.lower(): value for key, value in tags.items()}
        return ProbeResult(
            container=str(container.get("format_name") or ""),
            video_codec=video.get("codec_name") or None,
            audio_codec=audio.get("codec_name") or None,
            width=_positive_int(video.get("width")), height=_positive_int(video.get("height")),
            fps=parse_fraction(video.get("avg_frame_rate")),
            duration=_duration(container.get("duration") or video.get("duration") or audio.get("duration")),
            audio_sample_rate=_positive_int(audio.get("sample_rate")),
            audio_channels=_positive_int(audio.get("channels")),
            container_brand=str(tags.get("major_brand") or ""),
            dynamic_range=_color_range(video.get("color_transfer")),
            pixel_format=video.get("pix_fmt") if isinstance(video.get("pix_fmt"), str) else None,
            bit_depth=_bit_depth(video),
            audio_bitrate=_positive_int(audio.get("bit_rate")),
            subtitle_tracks=tuple((str(item.get("codec_name") or ""), str((item.get("tags") or {}).get("language") or ""))
                                  for item in streams if item.get("codec_type") == "subtitle"),
            title_tag=str(tags.get("title") or ""), artist_tag=str(tags.get("artist") or ""),
        )
