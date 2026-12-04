from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from youtube_downloader.services.engine_config import EngineConfig


class MediaType(str, Enum):
    VIDEO = "video"
    AUDIO = "audio"


class VideoProfile(str, Enum):
    COMPATIBLE_MP4 = "compatible_mp4"
    BEST_QUALITY = "best_quality"
    ORIGINAL = "original"


class AudioFormat(str, Enum):
    BEST = "best"
    MP3 = "mp3"
    M4A = "m4a"
    OPUS = "opus"
    WAV = "wav"
    FLAC = "flac"


class FilenameTemplate(str, Enum):
    TITLE = "title"
    TITLE_ID = "title_id"
    CHANNEL_TITLE = "channel_title"
    POSITION_TITLE = "position_title"


class SubtitleSource(str, Enum):
    MANUAL = "manual"
    AUTOMATIC = "automatic"


class SubtitleMode(str, Enum):
    SRT = "srt"
    VTT = "vtt"
    EMBED = "embed"


@dataclass(frozen=True, slots=True)
class SubtitleTrack:
    language: str
    source: SubtitleSource


@dataclass(frozen=True, slots=True)
class MediaOptions:
    bitrate_kbps: int | None = None
    subtitle: SubtitleTrack | None = None
    subtitle_mode: SubtitleMode = SubtitleMode.SRT
    metadata: bool = False
    thumbnail: bool = False
    filename: FilenameTemplate = FilenameTemplate.TITLE_ID
    rate_kib: int | None = None

    @property
    def requires_embedded(self) -> bool:
        return bool(self.bitrate_kbps is not None or self.subtitle or self.metadata or self.thumbnail)


class QualityIntent(str, Enum):
    BEST = "best"
    MAXIMUM = "maximum"
    EXACT = "exact"


class AudioAvailability(str, Enum):
    EMBEDDED = "embedded"
    SEPARATE = "separate"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"


class EntryAvailability(str, Enum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    PRIVATE = "private"
    DELETED = "deleted"
    RESTRICTED = "restricted"
    UNKNOWN = "unknown"


class CapabilityEvidence(str, Enum):
    VERIFIED = "verified"
    OBSERVED = "observed"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class QualityOption:
    height: int | None
    fps: float | None = None
    hdr: str | None = None
    codec: str | None = None
    container: str | None = None
    audio: AudioAvailability = AudioAvailability.UNKNOWN
    intent: QualityIntent = QualityIntent.EXACT
    sampled: bool = False

    @property
    def label(self) -> str:
        if self.intent is QualityIntent.BEST:
            return "En iyi kalite"
        if self.height is None:
            return "Çözünürlük bilinmiyor"
        if self.intent is QualityIntent.MAXIMUM:
            return f"{self.height}p’ye kadar"
        parts = [f"{self.height}p"]
        if self.fps is not None:
            parts.append(f"{self.fps:g} FPS")
        if self.hdr:
            parts.append(self.hdr)
        if self.codec:
            parts.append(self.codec.upper())
        if self.container:
            parts.append(self.container.upper())
        if self.audio is AudioAvailability.UNAVAILABLE:
            parts.append("ses yok")
        elif self.audio is AudioAvailability.SEPARATE:
            parts.append("ayrı ses")
        elif self.audio is AudioAvailability.EMBEDDED:
            parts.append("ses dahil")
        if self.sampled:
            parts.append("örnekte görüldü")
        return " · ".join(parts)


@dataclass(frozen=True, slots=True)
class FormatDecision:
    requested: QualityOption
    source: QualityOption | None
    video_codec: str | None
    audio_codec: str | None
    fallback_reason: str | None
    format_ids: tuple[str, ...]
    merged: bool


@dataclass(frozen=True, slots=True)
class QualityReport:
    selection: FormatDecision
    actual: QualityOption | None
    output_audio_codec: str | None
    processing: str


@dataclass(slots=True)
class MediaEntry:
    id: str
    url: str = field(repr=False)
    title: str
    uploader: str = ""
    duration: float | None = None
    thumbnail: str | None = None
    is_live: bool = False
    availability: EntryAvailability = EntryAvailability.UNKNOWN
    raw: dict[str, Any] = field(default_factory=dict, repr=False)
    position: int = 1
    item_key: str = ""
    capability_status: CapabilityEvidence = CapabilityEvidence.UNKNOWN
    qualities: list[QualityOption] = field(default_factory=list)
    private_access_requested: bool = False
    subtitles: tuple[SubtitleTrack, ...] = ()
    format_hints: tuple[dict, ...] = field(default_factory=tuple, repr=False)

    @property
    def can_attempt(self) -> bool:
        if self.availability is EntryAvailability.PRIVATE:
            return bool(self.url) and self.private_access_requested
        return bool(self.url) and self.availability not in {EntryAvailability.DELETED, EntryAvailability.UNAVAILABLE}


@dataclass(slots=True)
class AnalysisResult:
    source_url: str = field(repr=False)
    title: str
    is_playlist: bool
    entries: list[MediaEntry]
    qualities: list[QualityOption]
    thumbnail: str | None = None
    uploader: str = ""
    duration: float | None = None
    warnings: list[str] = field(default_factory=list)
    config: EngineConfig | None = None
    sample_count: int = 0


@dataclass(frozen=True, slots=True)
class DownloadRequest:
    url: str = field(repr=False)
    output_dir: Path
    media_type: MediaType
    quality_height: int | None = None
    video_profile: VideoProfile = VideoProfile.COMPATIBLE_MP4
    audio_format: AudioFormat = AudioFormat.MP3
    browser_cookies: str | None = None
    quality: QualityOption | None = None
    allow_quality_fallback: bool = False
    recovery_key: str | None = None
    unavailable_reason: str | None = None
    prefer_standalone: bool = False
    options: MediaOptions = MediaOptions()
    playlist_position: int | None = None


class ProgressStage(str, Enum):
    ANALYZING = "analyzing"
    PREPARING = "preparing"
    DOWNLOADING = "downloading"
    MERGING = "merging"
    CONVERTING = "converting"
    VALIDATING = "validating"
    FINALIZING = "finalizing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(slots=True)
class DownloadProgress:
    status: str
    percent: float | None = None
    speed: str = ""
    eta: str = ""
    filename: str = ""
    stage: ProgressStage | None = None
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    total_is_estimate: bool = False
    stream_index: int | None = None
    stream_count: int | None = None
    stream_kind: str | None = None
    item_index: int | None = None
    item_count: int | None = None


@dataclass(slots=True)
class DownloadResult:
    success: bool
    title: str
    output_path: Path | None = None
    error_code: str | None = None
    error_message: str | None = None
    error_detail: str | None = None
    output_validated: bool = False
    quality_report: QualityReport | None = None
    transfer_mode: str | None = None
    sidecar_paths: tuple[Path, ...] = ()
    advanced_summary: tuple[str, ...] = ()
