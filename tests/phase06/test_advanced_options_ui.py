from PySide6.QtWidgets import QApplication

from youtube_downloader.core.models import (
    AnalysisResult, AudioFormat, EntryAvailability, FilenameTemplate, MediaEntry, MediaType, SubtitleSource, SubtitleTrack,
)
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.ui.main_window import MainWindow


def test_playlist_filter_selection_size_and_frozen_request_settings(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(DependencyService, "check_all", lambda self: [])
    window = MainWindow()
    window.save_path = tmp_path
    url = "https://www.youtube.com/watch?v=abcdefghijk"
    track = SubtitleTrack("tr", SubtitleSource.MANUAL)
    hints = ({"format_id": "m", "ext": "mp4", "protocol": "https", "height": 720,
              "vcodec": "avc1", "acodec": "mp4a", "filesize": 1024},)
    entries = [MediaEntry("abcdefghijk", url, "Ders", uploader="Kanal", availability=EntryAvailability.AVAILABLE,
                          position=position, subtitles=(track,), format_hints=hints) for position in (1, 4, 8)]
    entries[0].title = "Giriş"
    entries[0].availability = EntryAvailability.UNAVAILABLE
    result = AnalysisResult("https://www.youtube.com/playlist?list=PLtest123", "Liste", True, entries, [])
    window.show()
    try:
        window._analysis_finished(result, None)
        panel = window.download_page.advanced_options
        assert not panel.fields.isVisible()
        assert panel.subtitle.count() == 2
        panel.subtitle.setCurrentIndex(1)
        panel.filename.setCurrentIndex(panel.filename.findData(FilenameTemplate.POSITION_TITLE.value))
        panel.rate.setValue(256)
        window.download_page.playlist_range.setText("4-8")
        window.download_page.playlist_search.setText("ders")
        assert window.download_page.playlist_table.isRowHidden(0)
        window._set_playlist_checks(True, "visible")
        assert [entry.position for entry in window._selected_entries()] == [4, 8]
        assert "2.0 KiB" in window.download_page.estimate.text() or "2.00 KiB" in window.download_page.estimate.text()

        attempts = []
        monkeypatch.setattr(window, "_launch_download_attempt", lambda request, **_kwargs: attempts.append(request))
        window.start_download()
        items = attempts[0].items
        assert [item.request.playlist_position for item in items] == [4, 8]
        assert items[0].request.recovery_key != items[1].request.recovery_key
        assert all(item.request.options.subtitle == track and item.request.options.rate_kib == 256 for item in items)
        panel.rate.setValue(512)
        assert items[0].request.options.rate_kib == 256
        window.download_page.media_type.setCurrentIndex(window.download_page.media_type.findData(MediaType.AUDIO.value))
        panel.bitrate.setCurrentIndex(panel.bitrate.findData(128))
        assert panel.selection().bitrate_kbps == 128
        window.download_page.audio_combo.setCurrentIndex(window.download_page.audio_combo.findData(AudioFormat.WAV.value))
        assert panel.selection().bitrate_kbps is None
    finally:
        window.close()
        app.processEvents()
