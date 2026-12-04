from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QLabel, QVBoxLayout, QWidget

from youtube_downloader.ui.components import add_field, page_title, scroll_content, surface


class SettingsPage(QWidget):
    theme_changed = Signal(str)

    def __init__(self):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll, layout = scroll_content()
        outer.addWidget(scroll)
        layout.addWidget(page_title("Ayarlar"))
        appearance = surface()
        options = QVBoxLayout(appearance)
        options.setContentsMargins(12, 12, 12, 12)
        self.theme = QComboBox()
        self.theme.addItem("Koyu", "dark")
        self.theme.addItem("Açık", "light")
        self.theme.currentIndexChanged.connect(lambda: self.theme_changed.emit(self.theme.currentData()))
        add_field(options, "Tema önizlemesi", self.theme)
        note = QLabel("Tema seçimi bu oturum boyunca geçerlidir.")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        options.addWidget(note)
        layout.addWidget(appearance)
        layout.addStretch()
