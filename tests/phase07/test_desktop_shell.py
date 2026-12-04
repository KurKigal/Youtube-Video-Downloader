from threading import Event, get_ident
from time import monotonic, sleep
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from youtube_downloader.core.models import AnalysisResult, AudioFormat, MediaType
from youtube_downloader.services.component_store import ComponentStore
from youtube_downloader.services.dependencies import DependencyService, DependencyStatus
from youtube_downloader.services.queue_store import QueueStore
from youtube_downloader.ui.main_window import MainWindow
from youtube_downloader.ui.themes import THEMES, configure_application


VIDEO = "https://www.youtube.com/watch?v=abcdefghijk"


def pump(app, predicate):
    deadline = monotonic() + 5
    while not predicate() and monotonic() < deadline:
        app.processEvents()
        sleep(0.005)
    assert predicate()


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    configure_application(app)
    monkeypatch.setattr(DependencyService, "managed_store", property(lambda _service: ComponentStore(tmp_path / "components")))
    window = MainWindow(QueueStore(tmp_path / "queue.sqlite3"))
    window.save_path = tmp_path
    window.show()
    app.processEvents()
    yield app, window
    if window._active_operation:
        window._active_operation.token.cancel()
        pump(app, lambda: window._active_operation is None)
    assert window.close()
    app.processEvents()


def test_startup_reads_components_off_gui_and_restores_queue(desktop, monkeypatch):
    app, window = desktop
    threads = []

    def check_all(_service):
        threads.append(get_ident())
        return [DependencyStatus("yt-dlp", True, "fixture version", source="Gömülü Python")]

    monkeypatch.setattr(DependencyService, "check_all", check_all)
    monkeypatch.setattr(window, "maybe_offer_dependency_repair", lambda: None)
    outcomes = []
    window.operation_settled.connect(outcomes.append)
    window._refresh_components(startup=True)
    pump(app, lambda: len(outcomes) == 2 and window._active_operation is None)
    assert threads and threads[0] != get_ident()
    assert window.engine_page.table.item(0, 1).text() == "fixture version"
    assert window.shell.readiness.accessibleName() == "Motor hazır"
    assert not window.engine_page.buttons["rollback"].isEnabled()


def test_compact_navigation_keyboard_theme_and_form_survives(desktop):
    app, window = desktop
    download = window.download_page
    window.resize(720, 560)
    window.activateWindow()
    download.url_input.setFocus()
    app.processEvents()
    assert window.shell.current_page == "download"
    assert window.shell.sidebar.width() <= 52
    assert download.scroll.horizontalScrollBar().maximum() == 0
    QTest.keyClick(download.url_input, Qt.Key.Key_Tab)
    assert app.focusWidget() is download.paste_button
    app.clipboard().setText(VIDEO)
    QTest.keyClick(download.paste_button, Qt.Key.Key_Space)
    assert download.url_input.text() == VIDEO and window._active_operation is None
    assert window.palette().color(QPalette.ColorRole.Window).name() == THEMES["dark"].background.lower()

    window._analysis_finished(AnalysisResult(VIDEO, "Uzun başlık · İstanbul — 東京", False, [], []), None)
    window._sync_operation_controls()
    assert download.enqueue_button.isEnabled()
    assert not download.advanced_options.fields.isVisible()
    download.advanced_options.toggle.click()
    download.media_type.setCurrentIndex(download.media_type.findData(MediaType.AUDIO))
    assert download.advanced_options.bitrate.isVisible()
    download.advanced_options.rate.setValue(444)
    download.audio_combo.setCurrentIndex(download.audio_combo.findData(AudioFormat.WAV))
    assert not download.advanced_options.bitrate.isVisible()

    for key in ("queue", "engine", "settings", "history", "download"):
        window.shell.navigation[key].click()
        assert window.shell.current_page == key
        if key == "settings":
            window.settings_page.theme.setCurrentIndex(window.settings_page.theme.findData("light"))
    pump(app, lambda: window._active_operation is None)
    assert window.palette().color(QPalette.ColorRole.Window).name() == THEMES["light"].background.lower()
    assert download.url_input.text() == VIDEO and download.advanced_options.rate.value() == 444
    assert download.advanced_options.fields.isVisible()
    download.enqueue_button.click()
    pump(app, lambda: bool(window.queue_panel.tasks) and window._active_operation is None)
    assert window.queue_panel.tasks[0].request.options.rate_kib == 444
    assert window.queue_panel.tasks[0].request.audio_format is AudioFormat.WAV


def test_navigation_during_analysis_preserves_registry_and_deferred_history(desktop):
    app, window = desktop
    started, release = Event(), Event()

    def analyze(*_args, token, **_kwargs):
        started.set()
        while not release.wait(0.01):
            token.check()
        token.check()
        return AnalysisResult(VIDEO, "Fixture", False, [], [])

    window.analyzer = SimpleNamespace(analyze=analyze)
    window.download_page.url_input.setText(VIDEO)
    window.analyze_url()
    pump(app, started.is_set)
    active = window._active_operation
    assert window.activity.progress.maximum() == 0
    try:
        window.shell.navigate("engine")
        assert not window.engine_page.buttons["check-engine"].isEnabled()
        window.shell.navigate("settings")
        window.settings_page.theme.setCurrentIndex(window.settings_page.theme.findData("light"))
        window.shell.navigate("history")
        assert "etkin işlem" in window.history_panel.message.text()
        assert window._active_operation is active and not active.token.cancelled
        assert window.history_panel.table.rowCount() == 0
        window.activity.cancel_button.click()
        pump(app, lambda: active.token.cancelled and window._active_operation is None and
             window.history_panel.message.text() == "Kayıt bulunamadı.")
        assert window.shell.current_page == "history"
    finally:
        release.set()


def test_larger_font_keeps_core_actions_inside_compact_window(desktop):
    app, window = desktop
    font = window.font()
    font.setPointSize(12)
    window.setFont(font)
    window.resize(720, 560)
    app.processEvents()
    assert window.width() == 720
    for key, button in (("download", window.download_page.download_button),
                        ("queue", window.queue_panel.buttons["recover"]),
                        ("history", window.history_panel.buttons["clear"]),
                        ("engine", window.engine_page.buttons["rollback"]),
                        ("settings", window.settings_page.theme)):
        window.shell.navigate(key)
        app.processEvents()
        assert button.isVisible()
        assert button.mapTo(window, button.rect().bottomRight()).x() < window.width(), key


def test_configuring_existing_application_keeps_the_active_style(desktop):
    app, _ = desktop
    style = app.style()
    assert style.objectName().casefold() == "fusion"
    configure_application(app)
    assert app.style() is style


def test_themes_have_readable_text_control_boundaries_and_focus():
    def luminance(color):
        channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
                  for channel in channels]
        return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))

    def contrast(first, second):
        darker, lighter = sorted((luminance(first), luminance(second)))
        return (lighter + 0.05) / (darker + 0.05)

    for theme in THEMES.values():
        for background in (theme.background, theme.surface):
            for foreground in (theme.text, theme.secondary, theme.success, theme.warning, theme.error):
                assert contrast(foreground, background) >= 4.5
            assert contrast(theme.control, background) >= 3
        assert contrast(theme.on_accent, theme.accent) >= 4.5
        assert contrast(theme.accent, theme.selection) >= 3
        assert contrast(theme.accent, theme.hover) >= 3
        assert contrast(theme.text, theme.selection) >= 4.5
        assert contrast(theme.text, theme.header) >= 4.5
        assert contrast(theme.secondary, theme.disabled) >= 4.5
        assert contrast(theme.control, theme.header) >= 3
