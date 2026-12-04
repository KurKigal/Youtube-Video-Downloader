from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget
from youtube_downloader.ui.localization import bind, choice, joined, labeled, m
from youtube_downloader.ui.options import FILENAME_CHOICES, bitrate_label

from youtube_downloader.core.media_options import BITRATES
from youtube_downloader.core.models import AudioFormat, FilenameTemplate, MediaOptions, MediaType, SubtitleMode, SubtitleSource


class AdvancedOptionsPanel(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 2)
        layout.setSpacing(6)
        self.toggle = labeled(QPushButton, m("Gelişmiş seçenekler ▸"))
        bind(self.toggle, m("Gelişmiş seçenekler"), 'setAccessibleName')
        self.toggle.setCheckable(True)
        layout.addWidget(self.toggle)
        self.fields = QWidget()
        form = QFormLayout(self.fields)
        form.setContentsMargins(0, 0, 0, 0)
        form.setVerticalSpacing(5)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.bitrate = QComboBox()
        bind(self.bitrate, m("Dönüşümün hedef bit hızı. Kaynakta kaybolan bilgiyi geri getirmez."), 'setToolTip')
        self.subtitle = QComboBox()
        bind(self.subtitle, m("Analizde görülen manuel ve otomatik kaynaklar ayrı seçilir. Her öğe indirme öncesinde doğrulanır."), 'setToolTip')
        self.subtitle_mode = QComboBox()
        self.filename = QComboBox()
        for name, value in FILENAME_CHOICES:
            choice(self.filename, name, value.value)
        self.rate = QSpinBox()
        self.rate.setRange(0, 1_048_576)
        bind(self.rate, m("Sınırsız"), 'setSpecialValueText')
        bind(self.rate, m(" KiB/sn"), 'setSuffix')
        self.metadata = labeled(QCheckBox, m("Başlık ve kanal bilgisini göm"))
        self.thumbnail = labeled(QCheckBox, m("Küçük resmi ayrı dosyaya kaydet"))
        for title, fields in (
            (m("Altyazılar"), ((m("Dil ve kaynak"), self.subtitle), (m("Altyazı çıktısı"), self.subtitle_mode))),
            (m("Dosya adlandırma"), ((m("Dosya adı"), self.filename),)),
            (m("Aktarım ayarları"), ((m("Aktarım sınırı"), self.rate),)),
            (m("Ek çıktılar"), ((m("Ses bit hızı"), self.bitrate),)),
        ):
            heading = labeled(QLabel, title)
            heading.setObjectName("GroupLabel")
            form.addRow(heading)
            for label, field in fields:
                bind(field, label, 'setAccessibleName')
                caption = labeled(QLabel, label)
                caption.setBuddy(field)
                form.addRow(caption, field)
        form.addRow(self.metadata)
        form.addRow(self.thumbnail)
        layout.addWidget(self.fields)
        self.toggle.toggled.connect(self.fields.setVisible)
        self.toggle.toggled.connect(lambda expanded: bind(self.toggle, m("Gelişmiş seçenekler ▾") if expanded else m("Gelişmiş seçenekler ▸")))
        self.fields.hide()
        self._format = None
        self._media_type = None
        self.set_tracks(())
        self.set_context(MediaType.VIDEO, AudioFormat.MP3)
        for combo in (self.bitrate, self.subtitle, self.subtitle_mode, self.filename):
            combo.currentIndexChanged.connect(self.changed)
        for box in (self.metadata, self.thumbnail):
            box.toggled.connect(self.changed)
        self.rate.valueChanged.connect(self.changed)
        self.subtitle.currentIndexChanged.connect(self._subtitle_visibility)

    def set_tracks(self, tracks):
        selected = self.subtitle.currentData()
        self.subtitle.clear()
        choice(self.subtitle, m("Altyazı alma") if tracks else m("SRT/VTT altyazısı görülmedi"), None)
        for track in tracks:
            source = m("Manuel") if track.source is SubtitleSource.MANUAL else m("Otomatik")
            choice(self.subtitle, joined(" · ", (track.language, source)), track)
        index = self.subtitle.findData(selected)
        self.subtitle.setCurrentIndex(max(index, 0))
        self.subtitle.setEnabled(bool(tracks))
        self._subtitle_visibility()

    def _subtitle_visibility(self):
        visible = self.subtitle.currentData() is not None
        self.fields.layout().labelForField(self.subtitle_mode).setVisible(visible)
        self.subtitle_mode.setVisible(visible)

    def set_thumbnail_available(self, available: bool) -> None:
        self.thumbnail.setEnabled(available)
        if not available:
            self.thumbnail.setChecked(False)

    def set_context(self, media_type, audio_format):
        form = self.fields.layout()
        if media_type != self._media_type:
            self._media_type = media_type
            mode = self.subtitle_mode.currentData()
            self.subtitle_mode.clear()
            for label, value in ((m("Ayrı SRT"), SubtitleMode.SRT), (m("Ayrı VTT"), SubtitleMode.VTT),
                                 (m("Videoya göm · MP4/MKV"), SubtitleMode.EMBED)):
                if value is not SubtitleMode.EMBED or media_type is MediaType.VIDEO:
                    choice(self.subtitle_mode, label, value.value)
            self.subtitle_mode.setCurrentIndex(max(0, self.subtitle_mode.findData(mode)))
        if self._format != audio_format:
            self._format = audio_format
            self.bitrate.clear()
            choice(self.bitrate, m("Varsayılan · 192 kb/sn") if audio_format is AudioFormat.MP3 else m("Biçimin varsayılanı"), None)
            for bitrate in BITRATES.get(audio_format, ()):
                choice(self.bitrate, bitrate_label(bitrate), bitrate)
        bitrate_visible = media_type is MediaType.AUDIO and audio_format in BITRATES
        form.labelForField(self.bitrate).setVisible(bitrate_visible)
        self.bitrate.setVisible(bitrate_visible)
        self.metadata.setVisible(media_type is MediaType.VIDEO or audio_format not in {AudioFormat.WAV, AudioFormat.OPUS})

    def selection(self) -> MediaOptions:
        audio = self._media_type is MediaType.AUDIO
        metadata_supported = not audio or self._format not in {AudioFormat.WAV, AudioFormat.OPUS}
        return MediaOptions(self.bitrate.currentData() if audio else None, self.subtitle.currentData(),
                            SubtitleMode(self.subtitle_mode.currentData() or "srt"),
                            self.metadata.isChecked() and metadata_supported, self.thumbnail.isChecked(),
                            FilenameTemplate(self.filename.currentData()), self.rate.value() or None)
