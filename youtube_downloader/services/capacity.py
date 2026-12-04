from __future__ import annotations

from dataclasses import dataclass
import errno
import math
from pathlib import Path
import shutil
import stat

from youtube_downloader.core.errors import InvalidOutputError
from youtube_downloader.core.formats import build_format_selector, codec_family
from youtube_downloader.core.models import AudioFormat, DownloadRequest, MediaType, VideoProfile

from .artifacts import AttemptArtifacts


_MIB = 1024 * 1024


def _positive(value) -> float:
    if isinstance(value, bool):
        return 0
    try:
        value = float(value)
    except (OverflowError, TypeError, ValueError):
        return 0
    return value if math.isfinite(value) and 0 < value < 2 ** 63 else 0


def _formats(info: dict) -> list[dict]:
    formats = info.get("requested_formats")
    return [item for item in formats if isinstance(item, dict)] if isinstance(formats, (list, tuple)) else [info]


def _size(info: dict) -> int:
    return math.ceil(_positive(info.get("filesize")) or _positive(info.get("filesize_approx")))


def _margin(size: int) -> int:
    return max(_MIB, (size + 19) // 20) if size else 0


def _audio_estimate(request: DownloadRequest, info: dict, source_bytes: int) -> int:
    duration = _positive(info.get("duration"))
    if request.options.bitrate_kbps is not None:
        return max(source_bytes, math.ceil(duration * request.options.bitrate_kbps * 125))
    if request.audio_format in {AudioFormat.WAV, AudioFormat.FLAC}:
        rate = _positive(info.get("asr")) or 48000
        channels = _positive(info.get("audio_channels")) or 2
        return max(source_bytes, math.ceil(duration * rate * channels * 2))
    return source_bytes


def _processing_headroom(request: DownloadRequest, info: dict, total: int) -> int:
    processing = total if len(_formats(info)) > 1 else 0
    if request.media_type is MediaType.AUDIO and request.audio_format is not AudioFormat.BEST:
        if request.audio_format.value != info.get("ext") or request.options.bitrate_kbps is not None:
            processing = max(processing, _audio_estimate(request, info, total))
    if request.media_type is MediaType.VIDEO and request.video_profile is VideoProfile.COMPATIBLE_MP4:
        ready_mp4 = (info.get("ext") == "mp4" and codec_family(info.get("vcodec")) == "h264"
                     and (codec_family(info.get("acodec")) == "aac" or info.get("acodec") == "none"))
        if not ready_mp4:
            processing = max(processing, total * 2)
    if request.options.metadata or (request.options.subtitle and request.options.subtitle_mode.value == "embed"):
        processing = max(processing, total)
    return processing + _margin(processing)


@dataclass(frozen=True, slots=True)
class TransferEstimate:
    size: int
    exact: bool
    headroom: int


def estimate_transfer(request: DownloadRequest, formats: tuple[dict, ...], duration=None) -> TransferEstimate | None:
    chosen = next(build_format_selector(request)({"formats": formats}), None)
    if not chosen:
        return None
    streams = _formats(chosen)
    sizes = [_size(item) for item in streams]
    if not sizes or not all(sizes):
        return None
    size = sum(sizes)
    exact = all(_positive(item.get("filesize")) for item in streams)
    return TransferEstimate(size, exact, _processing_headroom(request, {**chosen, "duration": duration}, size))


class CapacityGuard:
    """Estimates for the current owned attempt, checked again at write boundaries."""

    def __init__(self, artifacts: AttemptArtifacts, request: DownloadRequest, *, disk_usage=None, volume_of=None):
        self.artifacts = artifacts
        self.request = request
        self._disk_usage = disk_usage if disk_usage is not None else shutil.disk_usage
        self._volume_of = volume_of if volume_of is not None else lambda path: path.stat().st_dev

    def _require(self, stage: str, estimated_bytes: int) -> None:
        self.artifacts.check_directory()
        staging, final = self.artifacts.directory, self.artifacts.output_dir
        if self._volume_of(staging) != self._volume_of(final):
            raise InvalidOutputError("Safe publication requires staging and destination on the same volume")
        available = self._disk_usage(staging).free
        if available <= 0 or available < estimated_bytes:
            raise OSError(errno.ENOSPC, f"{stage} estimated {estimated_bytes} additional bytes, {available} bytes free")

    def before_transfer(self, info: dict, *, reusable_bytes: int = 0) -> None:
        formats = _formats(info)
        total = sum(map(_size, formats))
        if not total:
            total = _size(info)
        # The caller can credit only bytes already present in this attempt's verified prefix.
        remaining = total - min(total, max(0, reusable_bytes))
        self._require("Transfer and processing", remaining + _processing_headroom(self.request, info, total))

    def _local_size(self, path: Path) -> int:
        path = Path(path)
        if (path.parent != self.artifacts.directory or path.is_symlink()
                or (hasattr(path, "is_junction") and path.is_junction())):
            return 0
        try:
            info = path.stat(follow_symlinks=False)
        except FileNotFoundError:
            return 0
        return info.st_size if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 else 0

    def before_processing(self, info: dict, *, source_paths=()) -> None:
        current_bytes = sum(self._local_size(path) for path in set(source_paths))
        estimate = max(current_bytes, sum(map(_size, _formats(info))), _size(info))
        if self.request.media_type is MediaType.AUDIO:
            estimate = _audio_estimate(self.request, info, estimate)
        self._require("Processing", estimate + _margin(estimate))

    def before_conversion(self, source: Path) -> None:
        size = self._local_size(source)
        if not size:
            raise InvalidOutputError("Conversion headroom requires a nonempty owned source")
        estimate = size * 2
        self._require("Compatibility conversion", estimate + _margin(estimate))

    def before_publication(self) -> None:
        # No media copy occurs during same-volume no-clobber publication.
        self._require("Publication", 1)
