from __future__ import annotations

from collections.abc import Callable, Mapping
from math import isfinite
from threading import Lock
from time import monotonic

from .humanize import format_eta, format_speed
from .models import DownloadProgress, ProgressStage


_LABELS = {
    ProgressStage.ANALYZING: "Analiz ediliyor",
    ProgressStage.PREPARING: "Hazırlanıyor",
    ProgressStage.DOWNLOADING: "İndiriliyor",
    ProgressStage.MERGING: "Akışlar birleştiriliyor",
    ProgressStage.CONVERTING: "Medya işleniyor",
    ProgressStage.VALIDATING: "Çıktı doğrulanıyor",
    ProgressStage.FINALIZING: "Dosya kaydediliyor",
    ProgressStage.COMPLETED: "Tamamlandı",
    ProgressStage.FAILED: "Başarısız",
    ProgressStage.CANCELLED: "İptal edildi",
}


def _number(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if isfinite(number) and number >= 0 else None


def _byte_count(value: object) -> int | None:
    number = _number(value)
    return int(number) if number is not None else None


def byte_label(value: int) -> str:
    unit_value = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if unit_value < 1024 or unit == "TiB":
            return f"{unit_value:.0f} {unit}" if unit == "B" else f"{unit_value:.1f} {unit}"
        unit_value /= 1024
    raise AssertionError("Missing final byte unit")


class ProgressReporter:
    """Turn engine events into stage-local measurements and coalesce rapid updates."""

    def __init__(self, emit: Callable[[DownloadProgress], None], *, clock=monotonic, interval: float = 0.15):
        self._emit = emit
        self._clock = clock
        self._interval = interval
        self._lock = Lock()
        self._last_key: tuple[ProgressStage | None, object] | None = None
        self._last_time = float("-inf")
        self._streams: tuple[str, ...] = ()

    def set_streams(self, format_ids: tuple[str, ...]) -> None:
        with self._lock:
            self._streams = tuple(dict.fromkeys(format_ids))

    def _report(self, progress: DownloadProgress, *, stream=None, throttle=False) -> None:
        key = (progress.stage, stream)
        with self._lock:
            now = self._clock()
            if throttle and key == self._last_key and now - self._last_time < self._interval:
                return
            self._last_key = key
            self._last_time = now
            self._emit(progress)

    def stage(self, stage: ProgressStage, *, filename: str = "", percent: float | None = None) -> None:
        self._report(DownloadProgress(_LABELS[stage], percent, filename=filename, stage=stage))

    def transfer(self, data) -> None:
        if not isinstance(data, Mapping):
            return
        filename = data.get("filename")
        filename = filename if isinstance(filename, str) else ""
        if data.get("status") == "finished":
            self.stage(ProgressStage.PREPARING, filename=filename)
            return
        if data.get("status") != "downloading":
            return

        downloaded = _byte_count(data.get("downloaded_bytes"))
        exact = _byte_count(data.get("total_bytes"))
        estimate = _byte_count(data.get("total_bytes_estimate")) if not exact else None
        total = exact or estimate or None
        percent = (downloaded / total * 100.0
                   if total is not None and downloaded is not None and downloaded <= total else None)
        info = data.get("info_dict")
        info = info if isinstance(info, Mapping) else {}
        format_id = info.get("format_id")
        formats = self._streams
        index = formats.index(format_id) + 1 if len(formats) > 1 and format_id in formats else None
        stream_kind = None
        if index is not None:
            if info.get("vcodec") == "none":
                stream_kind = "Ses"
            elif info.get("acodec") == "none":
                stream_kind = "Video"
        self._report(DownloadProgress(
            _LABELS[ProgressStage.DOWNLOADING], percent,
            speed=format_speed(_number(data.get("speed"))),
            eta=format_eta(_number(data.get("eta"))) if percent is not None else "",
            filename=filename, stage=ProgressStage.DOWNLOADING, downloaded_bytes=downloaded,
            total_bytes=total, total_is_estimate=bool(estimate), stream_index=index,
            stream_count=len(formats) if index is not None else None, stream_kind=stream_kind,
        ), stream=index or filename, throttle=True)

    def postprocessing(self, data) -> None:
        if not isinstance(data, Mapping) or data.get("status") != "started":
            return
        processor = data.get("postprocessor")
        processor = processor.lower() if isinstance(processor, str) else ""
        if "merg" in processor:
            stage = ProgressStage.MERGING
        elif any(name in processor for name in ("ffmpeg", "extractaudio", "convert", "fixup", "remux")):
            stage = ProgressStage.CONVERTING
        else:
            stage = ProgressStage.PREPARING
        self.stage(stage)

    def conversion(self, seconds: float | None, duration: float | None) -> None:
        seconds, duration = _number(seconds), _number(duration)
        percent = min(100.0, seconds / duration * 100) if duration and seconds is not None else None
        self._report(DownloadProgress(_LABELS[ProgressStage.CONVERTING], percent,
                                       stage=ProgressStage.CONVERTING), throttle=seconds is not None)


class FFmpegProgress:
    """Read FFmpeg -progress blocks as processed media timestamps."""

    def __init__(self) -> None:
        self._pending = ""
        self._timestamps: dict[str, str] = {}

    def feed(self, chunk: bytes) -> tuple[float | None, ...]:
        complete, _, remaining = (self._pending + chunk.decode("ascii", "replace")).rpartition("\n")
        self._pending = remaining[-4096:]
        updates = []
        for line in complete.splitlines():
            key, _, value = line.partition("=")
            if key in {"out_time_us", "out_time_ms", "out_time"}:
                self._timestamps[key] = value
            elif key == "progress" and value in {"continue", "end"}:
                updates.append(self._elapsed())
                self._timestamps.clear()
        return tuple(updates)

    def _elapsed(self) -> float | None:
        # FFmpeg's legacy out_time_ms uses microseconds too.
        for field in ("out_time_us", "out_time_ms"):
            value = _number(self._timestamps.get(field))
            if value is not None:
                return value / 1_000_000
        fields = self._timestamps.get("out_time", "").split(":")
        if len(fields) == 3 and not fields[0].startswith("-"):
            hours, minutes, seconds = map(_number, fields)
            if hours is not None and minutes is not None and seconds is not None and minutes < 60 and seconds < 60:
                return hours * 3600 + minutes * 60 + seconds
        return None
