from youtube_downloader.core.models import AudioAvailability, AudioFormat, FilenameTemplate, MediaType, QualityIntent, VideoProfile
from youtube_downloader.ui.localization import joined, m, measure


MEDIA_CHOICES = ((m("Video"), MediaType.VIDEO), (m("Sadece ses"), MediaType.AUDIO))
AUDIO_CHOICES = (*((value.value.upper() if value is not AudioFormat.OPUS else "Opus", value)
                  for value in (AudioFormat.MP3, AudioFormat.M4A, AudioFormat.OPUS, AudioFormat.FLAC, AudioFormat.WAV)),
                 (m("En iyi ses · dönüştürme yok"), AudioFormat.BEST))
VIDEO_CHOICES = (
    (m("Uyumlu MP4 · H.264/AAC çıktı"), VideoProfile.COMPATIBLE_MP4),
    (m("En iyi kalite · kaynak codec'leri"), VideoProfile.BEST_QUALITY),
    (m("Orijinale yakın · minimum müdahale"), VideoProfile.ORIGINAL),
)
FILENAME_CHOICES = (
    (m("Başlık ve video kimliği"), FilenameTemplate.TITLE_ID), (m("Video başlığı"), FilenameTemplate.TITLE),
    (m("Kanal ve başlık"), FilenameTemplate.CHANNEL_TITLE), (m("Liste sırası ve başlık"), FilenameTemplate.POSITION_TITLE),
)


def bitrate_label(value=None):
    return m("{0} kb/sn", value) if value is not None else m("Biçimin varsayılanı")


def quality_text(quality):
    if quality.intent is QualityIntent.BEST:
        return m("En iyi kalite")
    if quality.height is None:
        return m("Çözünürlük bilinmiyor")
    if quality.intent is QualityIntent.MAXIMUM:
        return m("{0}p’ye kadar", quality.height)
    parts = [f"{quality.height}p"]
    if quality.fps is not None:
        parts.append(joined(" ", (measure(quality.fps, "number"), "FPS")))
    if quality.hdr:
        parts.append(quality.hdr)
    if quality.codec:
        parts.append(quality.codec.upper())
    if quality.container:
        parts.append(quality.container.upper())
    if audio := {AudioAvailability.UNAVAILABLE: "ses yok", AudioAvailability.SEPARATE: "ayrı ses",
                 AudioAvailability.EMBEDDED: "ses dahil"}.get(quality.audio):
        parts.append(m(audio))
    if quality.sampled:
        parts.append(m("örnekte görüldü"))
    return joined(" · ", parts)
