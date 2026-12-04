import pytest
from PySide6.QtCore import QLocale, QSettings

from youtube_downloader.core.models import AudioFormat, FilenameTemplate, MediaType, VideoProfile
from youtube_downloader.services.settings import (
    EnginePreference, Language, Preferences, SettingsError, SettingsStore, ThemeMode, default_preferences,
)


def test_restart_and_reset_preserve_other_configuration(tmp_path):
    path = tmp_path / "settings.ini"
    defaults = Preferences(tmp_path, Language.TURKISH)
    unrelated = QSettings(str(path), QSettings.Format.IniFormat)
    unrelated.setValue("other/retained", "sentinel")
    unrelated.setValue("desktop/future_unrecognized", "keep")
    unrelated.sync()
    store = SettingsStore(path, defaults=defaults)
    assert store.load() == defaults
    selected = tmp_path / "media"
    selected.mkdir()
    chosen = store.update(output_path=selected, language="en", theme="light", media_type="audio", audio_format="opus",
                          video_height=1080, video_profile="original", audio_bitrate=128, metadata=True, thumbnail=True,
                          filename="channel_title", rate_kib=550, engine="standalone", geometry=(-500, 20, 800, 600), maximized=True)
    reopened = SettingsStore(path, defaults=defaults)
    assert reopened.load() == chosen == Preferences(
        selected, Language.ENGLISH, ThemeMode.LIGHT, MediaType.AUDIO, AudioFormat.OPUS, 1080, VideoProfile.ORIGINAL,
        128, True, True, FilenameTemplate.CHANNEL_TITLE, 550, EnginePreference.STANDALONE,
        True, (-500, 20, 800, 600), True,
    )
    assert not any(word in path.read_text(encoding="utf-8") for word in ("cookies", "credentials", "https://"))
    assert reopened.reset() == defaults and reopened.load() == defaults
    unrelated.sync()
    assert unrelated.value("other/retained") == "sentinel"
    assert unrelated.value("desktop/future_unrecognized") == "keep"


def test_invalid_fields_recover_without_touching_future_schema(tmp_path):
    path = tmp_path / "settings.ini"
    defaults = Preferences(tmp_path, Language.ENGLISH)
    raw = QSettings(str(path), QSettings.Format.IniFormat)
    for key, value in {"language": "ja", "theme": "pink", "media_type": "both", "engine": "random", "output_path": "../outside",
                       "audio_format": "wav", "audio_bitrate": 320, "video_height": "--720", "rate_kib": "1000000000",
                       "metadata": "invalid", "geometry": "nine,0,0,-3", "maximized": True}.items():
        raw.setValue(f"desktop/{key}", value)
    raw.sync()
    store = SettingsStore(path, defaults=defaults)
    assert store.load().audio_format is AudioFormat.WAV
    assert store.load().audio_bitrate is None
    assert store.load().output_path == tmp_path and store.load().geometry is None
    assert store.load().language is Language.ENGLISH and store.load().theme is ThemeMode.SYSTEM
    assert store.load().video_height is None and store.load().rate_kib is None and not store.load().maximized
    raw.setValue("desktop/version", 72)
    raw.sync()
    before = path.read_bytes()
    assert store.load() == defaults
    with pytest.raises(SettingsError):
        store.update(theme="dark")
    with pytest.raises(SettingsError):
        store.reset()
    assert path.read_bytes() == before


def test_initial_locale_uses_turkish_only_for_turkish_system():
    assert default_preferences(QLocale("tr_TR")).language is Language.TURKISH
    assert default_preferences(QLocale("de_DE")).language is Language.ENGLISH
    assert default_preferences(QLocale("en_GB")).theme is ThemeMode.SYSTEM
