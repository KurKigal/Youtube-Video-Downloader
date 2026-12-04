import ast
from pathlib import Path
from string import Formatter
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from youtube_downloader.core.download_queue import QueueAddition
from youtube_downloader.core.errors import MEDIA_OPTION_ERRORS
from youtube_downloader.core.models import AnalysisResult, AudioFormat, DownloadRequest, MediaType
from youtube_downloader.core.models import DownloadProgress, FilenameTemplate, ProgressStage, QualityIntent, QualityOption
from youtube_downloader.services.dependencies import DependencyStatus
from youtube_downloader.services.engine_config import EngineConfig
from youtube_downloader.services.history import Availability, HistoryPage
from youtube_downloader.services.queue_store import QueueStore
from youtube_downloader.services.settings import EnginePreference, Language, Preferences, SettingsStore, ThemeMode
from youtube_downloader.ui.catalog import ENGLISH
from youtube_downloader.ui.localization import legacy, render, set_locale
from youtube_downloader.ui.main_window import MainWindow
from youtube_downloader.ui.themes import ThemeController, configure_application
from youtube_downloader.ui.workers import ComponentSnapshot


URL = "https://www.youtube.com/watch?v=abcdefghijk"


@pytest.fixture
def desktop(tmp_path):
    app = QApplication.instance() or QApplication([])
    configure_application(app)
    store = SettingsStore(tmp_path / "settings.ini", defaults=Preferences(tmp_path, Language.TURKISH))
    queue = QueueStore(tmp_path / "queue.sqlite3")
    yield app, store, queue
    set_locale("tr")


def pump(app, predicate):
    deadline = monotonic() + 6
    while not predicate() and monotonic() < deadline:
        app.processEvents()
        sleep(0.005)
    assert predicate()


def select(window, key, value):
    editor = window.settings_page.controls[key]
    index = editor.findData(value)
    assert index >= 0
    editor.setCurrentIndex(index)


def test_localization_catalog_covers_messages_and_legacy_results(desktop):
    root = Path(__file__).resolve().parents[2] / "youtube_downloader" / "ui"
    required = set()
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"m", "tr"}
                    and node.args and isinstance(node.args[0], ast.Constant)):
                required.add(node.args[0].value)
    assert required <= ENGLISH.keys()
    for source, translation in ENGLISH.items():
        assert {field for _, field, _, _ in Formatter().parse(source) if field} == {
            field for _, field, _, _ in Formatter().parse(translation) if field
        }
    set_locale("en")
    assert all(render(legacy(message)) != message for message in MEDIA_OPTION_ERRORS.values())
    assert render(legacy("yt-dlp v2 kurulabilir. Etkin yönetilen sürüm: yok.")) == (
        "yt-dlp v2 is available. Active managed version: none."
    )


def test_settings_drive_new_request_and_frozen_queue_survives_reset(desktop, tmp_path, monkeypatch):
    _app, store, queue = desktop
    existing = DownloadRequest(URL, tmp_path, MediaType.VIDEO, quality=QualityOption(480, intent=QualityIntent.MAXIMUM))
    queue.add((QueueAddition(existing, "İstanbul"),))
    frozen = queue.snapshot()[0].request
    window = MainWindow(queue, store)
    media = tmp_path / "Download"
    media.mkdir()
    sentinel = media / "keep.mp4"
    sentinel.write_bytes(b"existing file")
    try:
        window._save_preference("output_path", media)
        select(window, "video_height", 1080)
        select(window, "video_profile", "original")
        request = window._request_for_url(URL, EngineConfig())
        assert request.quality == QualityOption(1080, intent=QualityIntent.MAXIMUM)
        assert request.output_dir == media and request.video_profile.value == "original"
        assert request.browser_cookies is None
        select(window, "media_type", "audio")
        select(window, "audio_format", "opus")
        select(window, "audio_bitrate", 128)
        select(window, "filename", "channel_title")
        window.settings_page.controls["rate_kib"].setValue(400)
        request = window._request_for_url(URL, EngineConfig())
        assert request.audio_format is AudioFormat.OPUS and request.options.bitrate_kbps == 128
        assert request.options.filename is FilenameTemplate.CHANNEL_TITLE and request.options.rate_kib == 400
        select(window, "engine", "standalone")
        assert store.load().engine is EnginePreference.STANDALONE and not window.engine_page.standalone_option.isChecked()
        window._apply_component_snapshot(ComponentSnapshot((DependencyStatus("Bağımsız yt-dlp", True),)))
        assert window.engine_page.standalone_option.isChecked()
        assert queue.snapshot()[0].request == frozen
        monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
        window._reset_preferences()
        assert store.load().audio_bitrate == 128
        monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
        window._reset_preferences()
        assert store.load() == store.defaults
        assert queue.snapshot()[0].request == frozen and sentinel.read_bytes() == b"existing file"
    finally:
        window.close()


def test_switch_language_and_theme_during_analysis_keeps_operation_and_inputs(desktop):
    app, store, queue = desktop
    window = MainWindow(queue, store)
    started, release = Event(), Event()

    def analyze(_url, *, config, token):
        started.set()
        assert not config.prefer_standalone and config.browser_cookies is None
        while not release.wait(0.01):
            token.check()
        return AnalysisResult(URL, "İstanbul · 東京", False, [], [QualityOption(720)], config=config)

    window.analyzer = SimpleNamespace(analyze=analyze)
    window.resize(720, 560)
    window.show()
    window.download_page.url_input.setText(URL)
    window.analyze_url()
    pump(app, started.is_set)
    original = window._active_operation
    try:
        window.shell.navigate("settings")
        select(window, "language", "en")
        select(window, "theme", "light")
        assert window.shell.current_page == "settings"
        assert window.shell.navigation["download"].text() == "New download"
        assert window.activity.status_label.text() == "Analyzing video…"
        assert window.property("themeName") == "light" and window._active_operation is original
        select(window, "media_type", "audio")
        assert window.download_page.media_type.currentData() == MediaType.VIDEO
        assert store.load().language is Language.ENGLISH
        release.set()
        pump(app, lambda: window._active_operation is None)
        assert window.download_page.url_input.text() == URL
        assert window.download_page.media_title.text() == "İstanbul · 東京"
        assert window.download_page.media_type.currentData() == MediaType.AUDIO
        assert window.download_page.audio_label.text() == "Audio format"
        assert window.activity.status_label.text() == "Analysis complete"
    finally:
        release.set()
        if window._active_operation:
            pump(app, lambda: window._active_operation is None)
        window.close()


def test_retranslate_history_rows_and_restart_geometry(desktop):
    app, store, queue = desktop
    store.update(language="en", theme="dark", geometry=(-90_000, -8_000, 1600, 1300))
    window = MainWindow(queue, store)
    window._apply_initial_window_size()
    window.show()
    app.processEvents()
    area = window.screen().availableGeometry()
    assert area.contains(window.geometry()) and window.property("themeName") == "dark"
    try:
        panel = window.history_panel
        panel.update_page(HistoryPage(({"id": 1, "title": "İstanbul", "ended_at": "2026-12-04T12:00:00+03:00",
                                        "status": "completed", "partial": False, "position": None, "size": 1536,
                                        "format": "mp4", "actual": "720p · ses dahil", "requested": "En iyi kalite",
                                        "availability": Availability.AVAILABLE, "playlist_title": "", "url": URL,
                                        "output": None, "error": None, "companions": None},), 0, False))
        panel.table.setCurrentCell(0, 0)
        assert panel.table.item(0, 2).text() == "Completed"
        assert panel.table.item(0, 5).text() == "1.5 KiB"
        row = panel.table.currentRow()
        select(window, "language", "tr")
        assert panel.table.currentRow() == row and panel.table.item(0, 0).text() == "İstanbul"
        assert panel.table.item(0, 2).text() == "Tamamlandı" and panel.table.item(0, 5).text() == "1,5 KiB"
        assert "12.2026" in panel.table.item(0, 1).text()
        window._download_progress(DownloadProgress("Medya işleniyor", stage=ProgressStage.CONVERTING))
        select(window, "language", "en")
        assert window.activity.status_label.text() == "Processing media" and window.activity.progress.maximum() == 0
    finally:
        window.close()
    assert store.load().geometry != (-90_000, -8_000, 1600, 1300)


def test_system_theme_follows_appearance_signal_and_respects_explicit_override(desktop):
    app, store, queue = desktop
    class Hints(QObject):
        colorSchemeChanged = Signal(Qt.ColorScheme)

        def colorScheme(self):
            return Qt.ColorScheme.Light

    hints = Hints()
    window = MainWindow(queue, store)
    modes = []
    controller = ThemeController(window, modes.append, hints=hints)
    try:
        controller.set_mode(ThemeMode.SYSTEM)
        hints.colorSchemeChanged.emit(Qt.ColorScheme.Dark)
        controller.set_mode(ThemeMode.LIGHT)
        hints.colorSchemeChanged.emit(Qt.ColorScheme.Dark)
        app.processEvents()
        assert modes == ["light", "dark", "light"]
    finally:
        window.close()
