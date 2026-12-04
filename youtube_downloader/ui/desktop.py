from __future__ import annotations

from collections import deque
from hashlib import sha256

from PySide6.QtCore import QObject, Qt, QTimer, QUrl
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QPlainTextEdit, QStyle, QSystemTrayIcon

from youtube_downloader.core.batch import DownloadAttemptResult
from youtube_downloader.core.errors import InvalidMediaURL, redact_technical_detail
from youtube_downloader.core.models import DownloadResult
from youtube_downloader.core.results import BatchState, summarize_results
from youtube_downloader.core.urls import normalize_youtube_url
from youtube_downloader.ui.localization import bind, m, render, tr
from youtube_downloader.ui.workers import OperationKind, OperationState, QueueOutcome


_MAX_LINK_TEXT = 256 * 1024


def supported_links(text: str) -> tuple[str, ...]:
    """Validate a complete gesture before letting any link reach the form or queue."""
    if not isinstance(text, str) or len(text) > _MAX_LINK_TEXT:
        return ()
    try:
        return tuple(normalize_youtube_url(line).url for raw in text.splitlines() if (line := raw.strip()))
    except InvalidMediaURL:
        return ()


def dropped_links(mime) -> tuple[str, ...]:
    if mime.hasUrls():
        return supported_links("\n".join(url.toString(QUrl.ComponentFormattingOption.FullyEncoded) for url in mime.urls()))
    if mime.hasText():
        return supported_links(mime.text())
    return ()


class DesktopIntegration(QObject):
    def __init__(self, window, *, clipboard=None, tray=None):
        super().__init__(window)
        self.window = window
        self._clipboard = clipboard if clipboard is not None else QApplication.clipboard()
        self._observing = False
        self._candidate = ""
        self._clipboard_digest: bytes | None = None
        self._close_to_tray = False
        self._notifications = False
        self.hidden = False
        self._finished = deque(maxlen=128)
        self._tray_monitor = QTimer(self)
        self._tray_monitor.setInterval(2500)
        self._tray_monitor.timeout.connect(self._verify_tray)
        icon = QIcon.fromTheme("folder-download", window.style().standardIcon(QStyle.StandardPixmap.SP_ArrowDown))
        self.tray = tray if tray is not None else QSystemTrayIcon(icon, self)
        self.menu = QMenu(window)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._activated)
        self._actions = {}
        self._menu_action("show", m("Uygulamayı göster"), self.restore)
        self._menu_action("download", m("Yeni indirme"), lambda: self.navigate("download", focus=True))
        self._menu_action("queue", m("İndirmeler"), lambda: self.navigate("queue"))
        self.menu.addSeparator()
        self.status = self.menu.addAction("")
        self.status.setEnabled(False)
        self._menu_action("cancel", m("Etkin işlemi iptal et"), window.cancel_download)
        self.menu.addSeparator()
        self._menu_action("settings", m("Ayarlar"), lambda: self.navigate("settings"))
        self._menu_action("exit", m("Uygulamadan çık"), window.request_exit)
        self.menu.aboutToShow.connect(self.refresh_menu)
        self.tray.setToolTip("YouTube Downloader")

        window.setAcceptDrops(True)
        for field in window.shell.findChildren(QLineEdit):
            field.setAcceptDrops(False)
        for field in window.shell.findChildren(QPlainTextEdit):
            field.setAcceptDrops(False)
            field.viewport().setAcceptDrops(False)
        window.download_page.paste_requested.connect(self.paste)
        window.download_page.clipboard_requested.connect(self.accept_offer)
        window.download_page.clipboard_dismissed.connect(self.dismiss_offer)

        self.shortcuts = []
        bindings = {"Ctrl+L": lambda: self.navigate("download", focus=True), "Ctrl+Shift+V": self.paste,
                    "Ctrl+N": lambda: self.navigate("download", focus=True), "Ctrl+Q": window.request_exit}
        for index, page in enumerate(("download", "queue", "history", "engine", "settings"), 1):
            bindings[f"Ctrl+{index}"] = lambda key=page: self.navigate(key)
        for key, action in bindings.items():
            shortcut = QShortcut(QKeySequence(key), window)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(lambda callback=action: self._shortcut(callback))
            self.shortcuts.append(shortcut)

    def _menu_action(self, key, message, slot):
        action = self.menu.addAction(render(message))
        action.triggered.connect(lambda _checked=False: slot())
        self._actions[key] = (action, message)

    def _shortcut(self, action):
        if self.window.isVisible() and not self.window._closing and QApplication.activeModalWidget() is None:
            action()

    def set_preferences(self, preferences):
        self.set_clipboard_enabled(preferences.clipboard_detection)
        self._close_to_tray = preferences.close_to_tray
        self._notifications = preferences.desktop_notifications
        available = self.tray.isSystemTrayAvailable()
        if self._close_to_tray or self._notifications:
            if available:
                self.tray.show()
            else:
                self.tray.hide()
        else:
            self.tray.hide()
        if self.hidden and not self.can_hide():
            self.restore()
        note = ""
        if not available:
            note = m("Sistem tepsisi bu oturumda kullanılamıyor. Pencere normal şekilde kapanır.")
        elif not self.tray.supportsMessages():
            note = m("Masaüstü bildirimleri bu oturumda kullanılamıyor.")
        bind(self.window.settings_page.desktop_status, note)
        self.window.settings_page.desktop_status.setVisible(bool(note))
        self.refresh_menu()

    def set_clipboard_enabled(self, enabled):
        if enabled == self._observing:
            return
        self._observing = enabled
        if enabled:
            self._clipboard.dataChanged.connect(self._clipboard_changed)
        else:
            self._clipboard.dataChanged.disconnect(self._clipboard_changed)
            self._clipboard_digest = None
            self.dismiss_offer()

    def _clipboard_changed(self):
        if not self._observing:
            return
        links = supported_links(self._clipboard.text())
        if len(links) != 1:
            self._clipboard_digest = None
            self.dismiss_offer()
            return
        digest = sha256(links[0].encode()).digest()
        if digest == self._clipboard_digest:
            return
        self._clipboard_digest = digest
        if supported_links(self.window.download_page.url_input.text()) == links:
            self.dismiss_offer()
            return
        self._candidate = links[0]
        self.window.download_page.clipboard_offer.show()

    def dismiss_offer(self):
        self._candidate = ""
        self.window.download_page.clipboard_offer.hide()

    def accept_offer(self):
        if self._candidate and self.window.accept_desktop_links((self._candidate,)):
            self.dismiss_offer()

    def paste(self):
        if not self.window._can_start_operation():
            return
        links = supported_links(self._clipboard.text())
        if self.window.accept_desktop_links(links) and supported_links(self._candidate) == links:
            self.dismiss_offer()

    def copy_text(self, text: str):
        self._clipboard.setText(text)

    def navigate(self, page, *, focus=False):
        self.restore()
        self.window.shell.navigate(page)
        if focus and self.window.download_page.url_input.isEnabled():
            self.window.download_page.url_input.setFocus()

    def _activated(self, reason):
        if reason in {QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick}:
            self.restore()

    def refresh_menu(self):
        for action, message in self._actions.values():
            action.setText(render(message))
        active = self.window._active_operation
        if active is None:
            text = tr("Etkin işlem yok")
        elif active.terminal is not None:
            text = tr("İşlem sonlandırılıyor…")
        else:
            text = redact_technical_detail(self.window.activity.status_label.text())[:96]
        self.status.setText(text.replace("&", "&&"))
        self._actions["queue"][0].setEnabled(self.window.queue_panel is not None)
        self._actions["cancel"][0].setEnabled(self.window.activity.cancel_button.isEnabled() and active is not None)

    def can_hide(self) -> bool:
        return self._close_to_tray and self.tray.isSystemTrayAvailable() and self.tray.isVisible()

    def hide_window(self):
        self.hidden = True
        self.window.hide()
        self._tray_monitor.start()

    def _verify_tray(self):
        if self.hidden and not self.can_hide():
            self.restore()

    def restore(self):
        self.hidden = False
        self._tray_monitor.stop()
        if self.window.isMinimized():
            self.window.setWindowState(self.window.windowState() & ~Qt.WindowState.WindowMinimized)
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def shutdown(self):
        self.set_clipboard_enabled(False)
        self._tray_monitor.stop()
        self.tray.hide()

    def notify_outcome(self, outcome):
        if (outcome.kind is not OperationKind.DOWNLOAD or outcome.operation_id in self._finished
                or not self._notifications or not self.tray.isSystemTrayAvailable() or not self.tray.supportsMessages()):
            return
        self._finished.append(outcome.operation_id)
        payload = outcome.payload
        icon = QSystemTrayIcon.MessageIcon.Information
        if isinstance(payload, QueueOutcome) and payload.ran_tasks:
            if outcome.state is OperationState.CANCELLED:
                return
            title = m("Kuyruk çalışması sona erdi")
            if outcome.state is OperationState.FAILED:
                title = m("Kuyruk işlemi tamamlanamadı")
                icon = QSystemTrayIcon.MessageIcon.Warning
            detail = m("Görev sonuçları İndirmeler sayfasında.")
        else:
            if isinstance(payload, DownloadAttemptResult):
                results = payload.results
            elif isinstance(payload, tuple) and all(isinstance(item, DownloadResult) for item in payload):
                results = payload
            elif payload is None and outcome.state is OperationState.FAILED and outcome.error is not None:
                results = ()
            else:
                return
            summary = summarize_results(results)
            if summary.state is BatchState.COMPLETED and outcome.state is OperationState.COMPLETED:
                title, detail = m("İndirme tamamlandı"), m("{0} dosya doğrulandı ve kaydedildi.", len(summary.successes))
            elif summary.successes:
                title = m("İndirme kısmen tamamlandı")
                detail = m("{0} dosya doğrulandı ve kaydedildi.", len(summary.successes))
            elif summary.state is BatchState.CANCELLED or outcome.state is OperationState.CANCELLED:
                return
            else:
                title, detail = m("İndirme başarısız"), m("Ayrıntılar uygulamada gösteriliyor.")
                icon = QSystemTrayIcon.MessageIcon.Warning
        try:
            if not self.tray.isVisible():
                self.tray.show()
            self.tray.showMessage(render(title), render(detail), icon)
        except RuntimeError:
            pass  # A desktop delivery failure cannot change the operation result.
