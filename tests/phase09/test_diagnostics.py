from PySide6.QtCore import QSettings

from youtube_downloader.core.errors import ErrorCode
from youtube_downloader.services.diagnostics import Diagnostics, public_version
from youtube_downloader.services.settings import Language, Preferences, SettingsStore, ThemeMode


def test_rotation_is_bounded_and_records_only_safe_identifiers(tmp_path):
    logs = Diagnostics(tmp_path, max_bytes=190, backups=2)
    private = "Cookie: synthetic-credential https://example.test/path?sig=private"
    assert not logs.record(private, "failed") and not logs.record("download", private)
    assert logs.record("download", "failed", private)
    assert logs.recent_errors == ("unknown",)
    for _ in range(24):
        assert logs.record("download", "failed", ErrorCode.NETWORK)
    assert all(path.is_file() and 0 < path.stat().st_size < 190 for path in logs.paths)
    output = "\n".join(path.read_text(encoding="utf-8") for path in logs.paths)
    assert "download failed network" in output
    assert all(value not in output for value in ("Cookie", "credential", "https:", "sig=", "example.test"))
    assert logs.recent_errors == ("network",)
    other = tmp_path / "desktop.log.20"
    other.write_bytes(b"unrelated")
    logs.clear()
    assert list(tmp_path.iterdir()) == [other] and other.read_bytes() == b"unrelated"
    assert not logs.recent_errors


def test_log_write_failure_stays_nonfatal_and_summary_version_excludes_paths(tmp_path):
    occupied = tmp_path / "logs"
    occupied.write_bytes(b"unrelated file")
    logs = Diagnostics(occupied)
    assert not logs.record("analysis", "failed", ErrorCode.LOGIN_REQUIRED)
    assert occupied.read_bytes() == b"unrelated file" and logs.recent_errors == ("login_required",)
    assert public_version("deno 2.4.1 (stable, release)") == "2.4.1"
    assert public_version("ffmpeg version 9.1.0-essentials_build private details") == "9.1.0"
    assert public_version("https://example.test/?sig=secret") == "—"
    assert public_version(r"C:\Users\someone\ffmpeg.exe") == "—"


def test_optional_settings_load_on_old_schema_and_restart(tmp_path):
    path = tmp_path / "settings.ini"
    original = QSettings(str(path), QSettings.Format.IniFormat)
    original.setValue("desktop/version", 1)
    original.setValue("desktop/theme", "dark")
    original.setValue("desktop/language", "en")
    original.setValue("other/value", "untouched")
    original.sync()
    store = SettingsStore(path, defaults=Preferences(tmp_path, Language.TURKISH))
    previous = store.load()
    assert not previous.clipboard_detection and not previous.close_to_tray and previous.desktop_notifications
    chosen = store.update(clipboard_detection=True, close_to_tray=True, desktop_notifications=False)
    assert SettingsStore(path, defaults=store.defaults).load() == chosen
    assert chosen.theme is ThemeMode.DARK and chosen.language is Language.ENGLISH
    original.sync()
    assert original.value("other/value") == "untouched"
