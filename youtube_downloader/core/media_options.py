from __future__ import annotations

from pathlib import Path, PureWindowsPath
import re
import unicodedata

from .errors import InvalidEngineConfiguration, redact_technical_detail
from .models import (
    AudioFormat, DownloadRequest, FilenameTemplate, MediaOptions, MediaType, SubtitleMode, SubtitleSource, SubtitleTrack,
)


BITRATES = {
    AudioFormat.MP3: (64, 96, 128, 160, 192, 224, 256, 320),
    AudioFormat.M4A: (64, 96, 128, 160, 192, 256, 320),
    AudioFormat.OPUS: (48, 64, 96, 128, 160, 192, 256),
}
_LANGUAGE = re.compile(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,5}")


def validate_options(request: DownloadRequest) -> None:
    options = request.options
    if (not isinstance(options, MediaOptions) or not isinstance(options.filename, FilenameTemplate)
            or not isinstance(options.subtitle_mode, SubtitleMode)
            or type(options.metadata) is not bool or type(options.thumbnail) is not bool):
        raise InvalidEngineConfiguration("Geçersiz gelişmiş medya ayarı.")
    if options.bitrate_kbps is not None and (
        request.media_type is not MediaType.AUDIO or type(options.bitrate_kbps) is not int
        or options.bitrate_kbps not in BITRATES.get(request.audio_format, ())
    ):
        raise InvalidEngineConfiguration("Seçilen ses biçimi bu bit hızını desteklemiyor.")
    if options.subtitle is not None:
        track = options.subtitle
        if (not isinstance(track, SubtitleTrack) or not isinstance(track.language, str)
                or not _LANGUAGE.fullmatch(track.language) or not isinstance(track.source, SubtitleSource)):
            raise InvalidEngineConfiguration("Geçersiz altyazı dili veya kaynağı.")
        if options.subtitle_mode is SubtitleMode.EMBED and request.media_type is not MediaType.VIDEO:
            raise InvalidEngineConfiguration("Altyazı gömme yalnızca uyumlu video kapsayıcılarında kullanılabilir.")
    if options.metadata and request.media_type is MediaType.AUDIO and request.audio_format in {AudioFormat.WAV, AudioFormat.OPUS}:
        raise InvalidEngineConfiguration("Bu ses biçiminde başlık ve kanal meta verisi gömme desteklenmiyor.")
    if options.rate_kib is not None and (type(options.rate_kib) is not int or not 1 <= options.rate_kib <= 1_048_576):
        raise InvalidEngineConfiguration("Aktarım sınırı 1 ile 1.048.576 KiB/sn arasında olmalıdır.")
    if request.playlist_position is not None and (type(request.playlist_position) is not int or request.playlist_position < 1):
        raise InvalidEngineConfiguration("Geçersiz oynatma listesi sırası.")


def discovered_subtitles(info: dict) -> tuple[SubtitleTrack, ...]:
    tracks = []
    for key, source in (("subtitles", SubtitleSource.MANUAL), ("automatic_captions", SubtitleSource.AUTOMATIC)):
        values = info.get(key)
        if isinstance(values, dict):
            tracks.extend(SubtitleTrack(language, source) for language, formats in values.items()
                          if isinstance(language, str) and _LANGUAGE.fullmatch(language)
                          and isinstance(formats, list)
                          and any(isinstance(item, dict) and item.get("ext") in {"srt", "vtt"} for item in formats))
    return tuple(sorted(tracks, key=lambda track: (track.source is SubtitleSource.AUTOMATIC, track.language.casefold())))


def metadata_text(value) -> str:
    text = unicodedata.normalize("NFC", redact_technical_detail(str(value or "")))
    text = "".join(char if unicodedata.category(char)[0] != "C" else " " for char in text)
    return " ".join(text.split())[:200]


def _filename_part(value, fallback: str) -> str:
    safe = re.sub(r'[<>:"/\\|?*]', "_", metadata_text(value)).strip(" .") or fallback
    safe = safe.encode("utf-8")[:145].decode("utf-8", "ignore").rstrip(" .") or fallback
    return f"_{safe}" if PureWindowsPath(safe).is_reserved() else safe


def final_filename(request: DownloadRequest, default_name: str, info: dict, title: str) -> str:
    template = request.options.filename
    if template is FilenameTemplate.TITLE_ID:
        return default_name
    title = _filename_part(title, "Video")
    if template is FilenameTemplate.CHANNEL_TITLE:
        channel = _filename_part(info.get("channel") or info.get("uploader"), "Kanal")
        channel = channel.encode("utf-8")[:55].decode("utf-8", "ignore").rstrip(" .")
        title = f"{channel} - {title}"
    elif template is FilenameTemplate.POSITION_TITLE:
        title = f"{request.playlist_position or 1:03d} - {title}"
    return _filename_part(title, "Video") + Path(default_name).suffix
