from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget

from youtube_downloader.core.media_options import BITRATES
from youtube_downloader.core.models import AudioFormat, FilenameTemplate, MediaOptions, MediaType, SubtitleMode, SubtitleSource


class AdvancedOptionsPanel(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 2)
        layout.setSpacing(6)
        self.toggle = QPushButton("Gelişmiş seçenekler ▸")
        self.toggle.setAccessibleName("Gelişmiş seçenekler")
        self.toggle.setCheckable(True)
        layout.addWidget(self.toggle)
        self.fields = QWidget()
        form = QFormLayout(self.fields)
        form.setContentsMargins(0, 0, 0, 0)
        form.setVerticalSpacing(5)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.bitrate = QComboBox()
        self.bitrate.setToolTip("Dönüşümün hedef bit hızı. Kaynakta kaybolan bilgiyi geri getirmez.")
        self.subtitle = QComboBox()
        self.subtitle.setToolTip("Analizde görülen manuel ve otomatik kaynaklar ayrı seçilir. Her öğe indirme öncesinde doğrulanır.")
        self.subtitle_mode = QComboBox()
        self.filename = QComboBox()
        for name, value in (("Başlık ve video kimliği", FilenameTemplate.TITLE_ID), ("Video başlığı", FilenameTemplate.TITLE),
                            ("Kanal ve başlık", FilenameTemplate.CHANNEL_TITLE), ("Liste sırası ve başlık", FilenameTemplate.POSITION_TITLE)):
            self.filename.addItem(name, value.value)
        self.rate = QSpinBox()
        self.rate.setRange(0, 1_048_576)
        self.rate.setSpecialValueText("Sınırsız")
        self.rate.setSuffix(" KiB/sn")
        self.metadata = QCheckBox("Başlık ve kanal bilgisini göm")
        self.thumbnail = QCheckBox("Küçük resmi ayrı dosyaya kaydet")
        for title, fields in (
            ("Altyazılar", (("Dil ve kaynak", self.subtitle), ("Altyazı çıktısı", self.subtitle_mode))),
            ("Dosya adlandırma", (("Dosya adı", self.filename),)),
            ("Aktarım ayarları", (("Aktarım sınırı", self.rate),)),
            ("Ek çıktılar", (("Ses bit hızı", self.bitrate),)),
        ):
            heading = QLabel(title)
            heading.setObjectName("GroupLabel")
            form.addRow(heading)
            for label, field in fields:
                field.setAccessibleName(label)
                form.addRow(label, field)
        form.addRow(self.metadata)
        form.addRow(self.thumbnail)
        layout.addWidget(self.fields)
        self.toggle.toggled.connect(self.fields.setVisible)
        self.toggle.toggled.connect(lambda expanded: self.toggle.setText(
            "Gelişmiş seçenekler ▾" if expanded else "Gelişmiş seçenekler ▸"))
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
        self.subtitle.addItem("Altyazı alma" if tracks else "SRT/VTT altyazısı görülmedi", None)
        for track in tracks:
            source = "Manuel" if track.source is SubtitleSource.MANUAL else "Otomatik"
            self.subtitle.addItem(f"{track.language} · {source}", track)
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
            for label, value in (("Ayrı SRT", SubtitleMode.SRT), ("Ayrı VTT", SubtitleMode.VTT),
                                 ("Videoya göm · MP4/MKV", SubtitleMode.EMBED)):
                if value is not SubtitleMode.EMBED or media_type is MediaType.VIDEO:
                    self.subtitle_mode.addItem(label, value.value)
            self.subtitle_mode.setCurrentIndex(max(0, self.subtitle_mode.findData(mode)))
        if self._format != audio_format:
            self._format = audio_format
            self.bitrate.clear()
            self.bitrate.addItem("Varsayılan · 192 kb/sn" if audio_format is AudioFormat.MP3 else "Biçimin varsayılanı", None)
            for bitrate in BITRATES.get(audio_format, ()):
                self.bitrate.addItem(f"{bitrate} kb/sn", bitrate)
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
