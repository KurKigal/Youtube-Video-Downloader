from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from youtube_downloader import __version__
from youtube_downloader.core.media_options import BITRATES
from youtube_downloader.core.models import AudioFormat, MediaType
from youtube_downloader.services.settings import VIDEO_HEIGHTS
from youtube_downloader.ui.components import ActionLayout
from youtube_downloader.ui.components import field_label, page_title, scroll_content, section_label, surface
from youtube_downloader.ui.localization import bind, choice, labeled, m
from youtube_downloader.ui.options import AUDIO_CHOICES, FILENAME_CHOICES, MEDIA_CHOICES, VIDEO_CHOICES, bitrate_label


class SettingsPage(QWidget):
    preference_changed = Signal(str, object)
    folder_requested = Signal()
    reset_requested = Signal()
    open_logs_requested = Signal()
    copy_diagnostics_requested = Signal()
    clear_logs_requested = Signal()
    check_update_requested = Signal()
    open_release_requested = Signal()

    def __init__(self):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll, layout = scroll_content()
        outer.addWidget(self.scroll)
        layout.addWidget(page_title(m("Ayarlar")))
        self.controls = {}

        appearance = self._group(layout, m("Görünüm ve dil"))
        self.theme = self._combo(appearance, "theme", m("Tema"), (
            (m("Sistem"), "system"), (m("Koyu"), "dark"), (m("Açık"), "light"),
        ))
        self.language = self._combo(appearance, "language", m("Dil"), (("Türkçe", "tr"), ("English", "en")))

        download = self._group(layout, m("İndirme varsayılanları"))
        path = QHBoxLayout()
        self.output_path = QLineEdit()
        self.output_path.setReadOnly(True)
        bind(self.output_path, m("Varsayılan kayıt konumu"), "setAccessibleName")
        path.addWidget(self.output_path, 1)
        browse = labeled(QPushButton, m("Klasör seç"))
        browse.clicked.connect(self.folder_requested)
        path.addWidget(browse)
        path_label = field_label(m("Kayıt konumu"))
        path_label.setBuddy(self.output_path)
        download.addRow(path_label, path)
        self._combo(download, "media_type", m("Tür"), MEDIA_CHOICES)
        self._combo(download, "video_height", m("Varsayılan kalite"), (
            (m("En iyi kalite"), None), *((m("{0}p’ye kadar", height), height) for height in reversed(VIDEO_HEIGHTS)),
        ))
        self._combo(download, "video_profile", m("Video profili"), VIDEO_CHOICES)
        self._combo(download, "audio_format", m("Ses formatı"), AUDIO_CHOICES)
        self._combo(download, "audio_bitrate", m("Ses bit hızı"), ())
        self._combo(download, "filename", m("Dosya adı"), FILENAME_CHOICES)

        rate = QSpinBox()
        rate.setRange(0, 1_048_576)
        bind(rate, m("Sınırsız"), "setSpecialValueText")
        bind(rate, m(" KiB/sn"), "setSuffix")
        bind(rate, m("Aktarım sınırı"), "setAccessibleName")
        download.addRow(field_label(m("Aktarım sınırı")), rate)
        rate.valueChanged.connect(lambda value: self.preference_changed.emit("rate_kib", value or None))
        self.controls["rate_kib"] = rate
        self._check(download, "metadata", m("Başlık ve kanal bilgisini göm"))
        self._check(download, "thumbnail", m("Küçük resmi ayrı dosyaya kaydet"))
        self.download_form = download

        engine = self._group(layout, m("Motor tercihleri"))
        self._combo(engine, "engine", m("Tercih edilen motor"), (
            (m("Gömülü yt-dlp"), "embedded"), (m("Bağımsız yt-dlp"), "standalone"),
        ))
        note = labeled(QLabel, m("Bağımsız motor yalnızca kuruluysa ve aktarım uygunsa kullanılır."))
        note.setObjectName("Muted")
        note.setWordWrap(True)
        engine.addRow(note)

        window = self._group(layout, m("Pencere davranışı"))
        self._check(window, "remember_window", m("Pencere konumunu ve boyutunu hatırla"))

        desktop = self._group(layout, m("Masaüstü entegrasyonu"))
        self.desktop_section = desktop.parentWidget()
        self._check(desktop, "clipboard_detection", m("Panodaki YouTube bağlantılarını algıla"))
        self._check(desktop, "close_to_tray", m("Pencereyi kapatınca sistem tepsisine gizle"))
        self._check(desktop, "desktop_notifications", m("Masaüstü bildirimleri göster"))
        self.desktop_status = QLabel()
        self.desktop_status.setWordWrap(True)
        self.desktop_status.setObjectName("Muted")
        desktop.addRow(self.desktop_status)
        self.log_actions = []
        actions = ActionLayout()
        for label, signal in ((m("Günlük klasörünü aç"), self.open_logs_requested),
                              (m("Tanılama özetini kopyala"), self.copy_diagnostics_requested),
                              (m("Uygulama günlüklerini temizle"), self.clear_logs_requested)):
            action = labeled(QPushButton, label)
            action.clicked.connect(signal)
            actions.addWidget(action)
            self.log_actions.append(action)
        desktop.addRow(actions)

        updates = self._group(layout, m("Uygulama sürümü"))
        updates.addRow(labeled(QLabel, f"YouTube Downloader {__version__}"))
        self.check_update = labeled(QPushButton, m("Uygulama güncellemesini denetle"))
        self.check_update.clicked.connect(self.check_update_requested)
        self.open_release = labeled(QPushButton, m("Resmî sürüm sayfasını aç"))
        self.open_release.clicked.connect(self.open_release_requested)
        self.open_release.hide()
        update_actions = ActionLayout()
        update_actions.addWidget(self.check_update)
        update_actions.addWidget(self.open_release)
        updates.addRow(update_actions)
        self.update_message = QLabel()
        self.update_message.setWordWrap(True)
        self.update_message.setObjectName("Muted")
        self.update_message.hide()
        updates.addRow(self.update_message)

        reset = self._group(layout, m("Ayarları sıfırla"))
        button = labeled(QPushButton, m("Varsayılan ayarları geri yükle"))
        button.clicked.connect(self.reset_requested)
        reset_actions = QHBoxLayout()
        reset_actions.addWidget(button)
        reset_actions.addStretch()
        reset.addRow(reset_actions)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setContentsMargins(16, 0, 16, 6)
        outer.addWidget(self.message)
        self.message.hide()
        layout.addStretch()

    @staticmethod
    def _group(layout, caption):
        panel = surface()
        contents = QVBoxLayout(panel)
        contents.setContentsMargins(12, 10, 12, 12)
        contents.addWidget(section_label(caption))
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setVerticalSpacing(6)
        contents.addLayout(form)
        layout.addWidget(panel)
        return form

    def _combo(self, form, key, caption, values):
        combo = QComboBox()
        bind(combo, caption, "setAccessibleName")
        label = field_label(caption)
        label.setBuddy(combo)
        form.addRow(label, combo)
        for text, value in values:
            choice(combo, text, getattr(value, "value", value))
        combo.currentIndexChanged.connect(lambda index: self.preference_changed.emit(key, combo.itemData(index)) if index >= 0 else None)
        self.controls[key] = combo
        return combo

    def _check(self, form, key, caption):
        widget = labeled(QCheckBox, caption)
        form.addRow(widget)
        widget.toggled.connect(lambda value: self.preference_changed.emit(key, value))
        self.controls[key] = widget

    def load_preferences(self, preferences):
        self.output_path.setText(str(preferences.output_path))
        self.output_path.setToolTip(str(preferences.output_path))
        bitrate = self.controls["audio_bitrate"]
        with QSignalBlocker(bitrate):
            bitrate.clear()
            choice(bitrate, bitrate_label())
            for value in BITRATES.get(preferences.audio_format, ()):
                choice(bitrate, bitrate_label(value), value)
        for key, editor in self.controls.items():
            value = getattr(preferences, key)
            with QSignalBlocker(editor):
                if isinstance(editor, QComboBox):
                    editor.setCurrentIndex(max(0, editor.findData(getattr(value, "value", value))))
                elif isinstance(editor, QCheckBox):
                    editor.setChecked(value)
                else:
                    editor.setValue(value or 0)
        audio = preferences.media_type is MediaType.AUDIO
        form = self.download_form
        for key in ("video_height", "video_profile", "audio_format", "audio_bitrate"):
            widget = self.controls[key]
            visible = (not audio if key.startswith("video") else
                       audio if key == "audio_format" else audio and preferences.audio_format in BITRATES)
            form.setRowVisible(widget, visible)
        form.setRowVisible(self.controls["metadata"], not audio or preferences.audio_format not in {AudioFormat.WAV, AudioFormat.OPUS})

    def feedback(self, message):
        bind(self.message, message)
        self.message.setVisible(bool(message))

    def update_feedback(self, message, *, available=False):
        bind(self.update_message, message)
        self.update_message.show()
        self.open_release.setVisible(available)
