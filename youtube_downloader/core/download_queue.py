from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from enum import Enum
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import parse_qsl, urlsplit

from .models import AudioAvailability, AudioFormat, DownloadRequest, MediaType, QualityIntent, QualityOption, VideoProfile
from .urls import MediaURL, URLIntent, normalize_youtube_url


class QueueError(RuntimeError):
    pass


class TaskState(str, Enum):
    QUEUED = "queued"
    ANALYZING = "analyzing"
    DOWNLOADING = "downloading"
    PROCESSING = "processing"
    PAUSED = "paused"
    INTERRUPTED = "interrupted"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE = frozenset({TaskState.ANALYZING, TaskState.DOWNLOADING, TaskState.PROCESSING})
RETRYABLE = frozenset({TaskState.FAILED, TaskState.CANCELLED, TaskState.INTERRUPTED})
_TERMINAL = {TaskState.FAILED, TaskState.CANCELLED, TaskState.INTERRUPTED}
_TRANSITIONS = {
    TaskState.QUEUED: {TaskState.ANALYZING, TaskState.CANCELLED},
    TaskState.ANALYZING: {TaskState.DOWNLOADING, *_TERMINAL},
    TaskState.DOWNLOADING: {TaskState.PROCESSING, *_TERMINAL},
    TaskState.PROCESSING: {TaskState.DOWNLOADING, TaskState.COMPLETED, *_TERMINAL},
    TaskState.FAILED: {TaskState.QUEUED},
    TaskState.CANCELLED: {TaskState.QUEUED},
    TaskState.INTERRUPTED: {TaskState.QUEUED, TaskState.COMPLETED},
}


def require_transition(current: TaskState, following: TaskState) -> None:
    if following not in _TRANSITIONS.get(current, ()):
        raise QueueError(f"Geçersiz kuyruk geçişi ({current.value} → {following.value}).")


def queue_url(url: str) -> MediaURL:
    normalized = normalize_youtube_url(url)
    for key, value in parse_qsl(urlsplit(normalized.url).query, keep_blank_values=True):
        if key == "index" and not re.fullmatch(r"[0-9]{1,9}", value):
            raise QueueError("Oynatma listesi sırası geçersiz.")
        if key in {"t", "start", "end"} and not re.fullmatch(
            r"(?=[0-9])(?:[0-9]{1,9}(?:\.[0-9]{1,3})?s?|(?:[0-9]{1,4}h)?(?:[0-9]{1,4}m)?(?:[0-9]{1,4}s)?|[0-9]{1,4}(?::[0-9]{1,2}){1,2})",
            value,
        ):
            raise QueueError("Bağlantıdaki zaman değeri geçersiz.")
    parts = urlsplit(normalized.url)
    if parts.fragment and not re.fullmatch(r"t=[0-9]+(?:[hms][0-9]+)*[hms]?", parts.fragment):
        raise QueueError("Bağlantıdaki zaman değeri geçersiz.")
    return normalized


def encode_policy(request: DownloadRequest) -> str:
    payload = {
        "output_dir": os.path.abspath(request.output_dir), "media_type": MediaType(request.media_type).value,
        "quality_height": request.quality_height, "video_profile": VideoProfile(request.video_profile).value,
        "audio_format": AudioFormat(request.audio_format).value, "browser_cookies": request.browser_cookies,
        "quality": asdict(request.quality) if request.quality else None,
        "allow_quality_fallback": request.allow_quality_fallback, "prefer_standalone": request.prefer_standalone,
    }
    policy = json.dumps(payload, allow_nan=False)
    decode_policy(request.url, policy)
    return policy


def decode_policy(url: str, policy: str) -> DownloadRequest:
    value = json.loads(policy)
    browser = value["browser_cookies"]
    if browser not in (None, "chrome", "edge", "firefox", "brave"):
        raise QueueError("Tarayıcı seçimi geçersiz.")
    quality = value["quality"]
    if quality is not None:
        for key in ("hdr", "codec", "container"):
            label = quality[key]
            if label is not None and (not isinstance(label, str) or not re.fullmatch(r"[A-Za-z0-9 .+_-]{1,40}", label)):
                raise QueueError("Kalite bilgisi geçersiz.")
        height, fps = quality["height"], quality["fps"]
        if ((height is not None and (type(height) is not int or not 0 < height <= 100000))
                or (fps is not None and (type(fps) not in {int, float} or not 0 < fps <= 10000
                                         or not math.isfinite(fps)))
                or (quality["intent"] != QualityIntent.BEST and height is None)):
            raise QueueError("Kalite sınırı geçersiz.")
        quality = QualityOption(height, fps, quality["hdr"], quality["codec"], quality["container"],
                                AudioAvailability(quality["audio"]), QualityIntent(quality["intent"]),
                                quality["sampled"] is True)
    height = value["quality_height"]
    if height is not None and (type(height) is not int or not 0 < height <= 100000):
        raise QueueError("Çözünürlük geçersiz.")
    output_dir = Path(value["output_dir"])
    if not output_dir.is_absolute() or "\x00" in str(output_dir):
        raise QueueError("Kayıt dizini geçersiz.")
    return DownloadRequest(url, output_dir, MediaType(value["media_type"]), height,
                           VideoProfile(value["video_profile"]), AudioFormat(value["audio_format"]),
                           browser, quality, value["allow_quality_fallback"] is True,
                           prefer_standalone=value["prefer_standalone"] is True)


@dataclass(frozen=True, slots=True)
class QueueEntry:
    position: int
    url: str
    title: str
    unavailable: bool = False


@dataclass(frozen=True, slots=True)
class QueueAddition:
    request: DownloadRequest
    title: str = ""
    entries: tuple[QueueEntry, ...] = ()


@dataclass(frozen=True, slots=True)
class QueueItem:
    id: str
    entry: QueueEntry
    state: TaskState
    output: Path | None
    error: str | None

    def request(self, parent: DownloadRequest) -> DownloadRequest:
        return replace(parent, url=self.entry.url, recovery_key=f"queue:{self.id}")


@dataclass(frozen=True, slots=True)
class QueueTask:
    id: str
    title: str
    intent: URLIntent
    request: DownloadRequest
    state: TaskState
    revision: int
    attempt_id: str | None
    items: tuple[QueueItem, ...]
    uncertain: bool
    error: str | None
