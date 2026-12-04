from __future__ import annotations

from dataclasses import dataclass, fields, replace
from enum import Enum
from pathlib import Path

from PySide6.QtCore import QLocale, QSettings, QStandardPaths

from youtube_downloader.core.media_options import BITRATES
from youtube_downloader.core.models import AudioFormat, FilenameTemplate, MediaType, VideoProfile


class Language(str, Enum):
    TURKISH = "tr"
    ENGLISH = "en"


class ThemeMode(str, Enum):
    SYSTEM = "system"
    DARK = "dark"
    LIGHT = "light"


class EnginePreference(str, Enum):
    EMBEDDED = "embedded"
    STANDALONE = "standalone"


VIDEO_HEIGHTS = (144, 240, 360, 480, 720, 1080, 1440, 2160, 4320)


def default_output_directory() -> Path:
    path = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation) or Path.home())
    return path if path.is_dir() else Path.home()


@dataclass(frozen=True, slots=True)
class Preferences:
    output_path: Path
    language: Language = Language.TURKISH
    theme: ThemeMode = ThemeMode.SYSTEM
    media_type: MediaType = MediaType.VIDEO
    audio_format: AudioFormat = AudioFormat.MP3
    video_height: int | None = None
    video_profile: VideoProfile = VideoProfile.COMPATIBLE_MP4
    audio_bitrate: int | None = None
    metadata: bool = False
    thumbnail: bool = False
    filename: FilenameTemplate = FilenameTemplate.TITLE_ID
    rate_kib: int | None = None
    engine: EnginePreference = EnginePreference.EMBEDDED
    remember_window: bool = True
    geometry: tuple[int, int, int, int] | None = None
    maximized: bool = False
    clipboard_detection: bool = False
    close_to_tray: bool = False
    desktop_notifications: bool = True


def default_preferences(locale: QLocale | None = None) -> Preferences:
    language = Language.TURKISH if (locale or QLocale.system()).language() == QLocale.Language.Turkish else Language.ENGLISH
    return Preferences(default_output_directory(), language)


def _enum(kind, value, fallback):
    try:
        return kind(value)
    except (ValueError, TypeError):
        return fallback


def _integer(value) -> int | None:
    if type(value) is int:
        return value
    if isinstance(value, str) and len(value) <= 12 and value.removeprefix("-").isascii() and value.removeprefix("-").isdigit():
        return int(value)
    return None


def _boolean(value, fallback: bool) -> bool:
    if type(value) is bool:
        return value
    if value == "true" or value == "false":
        return value == "true"
    return fallback


def _geometry(value) -> tuple[int, int, int, int] | None:
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    x, y, width, height = map(_integer, value)
    if None in (x, y, width, height) or abs(x) > 100_000 or abs(y) > 100_000:
        return None
    return (x, y, width, height) if 0 < width <= 20_000 and 0 < height <= 20_000 else None


def _directory(value, fallback: Path) -> Path:
    if not isinstance(value, (str, Path)) or any(c in str(value) for c in "\x00\r\n"):
        return fallback
    try:
        path = Path(value)
        if path.is_absolute() and path.is_dir():
            return path
    except (OSError, ValueError):
        pass
    return fallback


def validated(values: dict, defaults: Preferences) -> Preferences:
    audio = _enum(AudioFormat, values.get("audio_format"), defaults.audio_format)
    bitrate, height, rate = (_integer(values.get(key)) for key in ("audio_bitrate", "video_height", "rate_kib"))
    remember = _boolean(values.get("remember_window"), defaults.remember_window)
    geometry = _geometry(values.get("geometry")) if remember else None
    return Preferences(
        _directory(values.get("output_path"), defaults.output_path),
        language=_enum(Language, values.get("language"), defaults.language),
        theme=_enum(ThemeMode, values.get("theme"), defaults.theme),
        media_type=_enum(MediaType, values.get("media_type"), defaults.media_type),
        audio_format=audio,
        video_height=height if height in VIDEO_HEIGHTS else None,
        video_profile=_enum(VideoProfile, values.get("video_profile"), defaults.video_profile),
        audio_bitrate=bitrate if bitrate in BITRATES.get(audio, ()) else None,
        metadata=_boolean(values.get("metadata"), defaults.metadata),
        thumbnail=_boolean(values.get("thumbnail"), defaults.thumbnail),
        filename=_enum(FilenameTemplate, values.get("filename"), defaults.filename),
        rate_kib=rate if rate is not None and 1 <= rate <= 1_048_576 else None,
        engine=_enum(EnginePreference, values.get("engine"), defaults.engine),
        remember_window=remember,
        geometry=geometry,
        maximized=bool(geometry and _boolean(values.get("maximized"), False)),
        clipboard_detection=_boolean(values.get("clipboard_detection"), defaults.clipboard_detection),
        close_to_tray=_boolean(values.get("close_to_tray"), defaults.close_to_tray),
        desktop_notifications=_boolean(values.get("desktop_notifications"), defaults.desktop_notifications),
    )


_FIELDS = tuple(field.name for field in fields(Preferences))
_PREFIX = "desktop/"
_VERSION = "desktop/version"


class SettingsError(OSError):
    pass


class SettingsStore:
    def __init__(self, path: Path, *, defaults: Preferences | None = None):
        self.path = path
        self.defaults = defaults or default_preferences()

    def _open(self) -> QSettings:
        settings = QSettings(str(self.path), QSettings.Format.IniFormat)
        settings.setFallbacksEnabled(False)
        settings.sync()
        return settings

    @staticmethod
    def _supported(settings: QSettings) -> bool:
        return _integer(settings.value(_VERSION, 1)) == 1

    def _read(self, settings: QSettings) -> Preferences:
        if not self._supported(settings):
            return self.defaults
        return validated({key: settings.value(_PREFIX + key) for key in _FIELDS}, self.defaults)

    def load(self) -> Preferences:
        return self._read(self._open())

    def update(self, **changes) -> Preferences:
        settings = self._writable()
        current = self._read(settings)
        candidate = replace(current, **changes)
        result = validated({key: getattr(candidate, key) for key in _FIELDS}, self.defaults)
        settings.setValue(_VERSION, 1)
        for key in _FIELDS:
            value = getattr(result, key)
            if key not in changes and value == getattr(current, key):
                continue
            if value is None:
                settings.remove(_PREFIX + key)
            else:
                if isinstance(value, Enum):
                    value = value.value
                elif isinstance(value, Path):
                    value = str(value)
                elif isinstance(value, tuple):
                    value = ",".join(map(str, value))
                settings.setValue(_PREFIX + key, value)
        self._sync(settings)
        return result

    def reset(self) -> Preferences:
        settings = self._writable()
        for key in _FIELDS:
            settings.remove(_PREFIX + key)
        self._sync(settings)
        return self.defaults

    def _writable(self) -> QSettings:
        settings = self._open()
        if settings.status() != QSettings.Status.NoError or not self._supported(settings):
            raise SettingsError("Cannot safely write settings")
        return settings

    @staticmethod
    def _sync(settings: QSettings) -> None:
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            raise SettingsError("Could not save settings")
