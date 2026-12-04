from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import uuid4

from yt_dlp.utils import ISO639Utils, determine_ext

from youtube_downloader.core.errors import AdvancedMediaError, ErrorCode, InvalidOutputError
from youtube_downloader.core.media_options import metadata_text
from youtube_downloader.core.models import AudioFormat, DownloadRequest, SubtitleMode, SubtitleSource
from youtube_downloader.core.progress import FFmpegProgress
from .media_probe import ProbeResult
from .processes import run_owned


_IMAGE_CODECS = {"jpg": "mjpeg", "jpeg": "mjpeg", "png": "png", "webp": "webp"}
_SUBTITLE_CODECS = {"vtt": "webvtt", "srt": "subrip"}
_AUDIO_CODECS = {AudioFormat.MP3: "libmp3lame", AudioFormat.M4A: "aac", AudioFormat.OPUS: "libopus"}
_METADATA_EXTENSIONS = {"mp4", "m4a", "mkv", "webm", "mp3", "flac"}


def engine_assets(request: DownloadRequest) -> dict:
    options = request.options
    result = {}
    if options.subtitle:
        requested_ext = "srt" if options.subtitle_mode is SubtitleMode.EMBED else options.subtitle_mode.value
        alternative = "vtt" if requested_ext == "srt" else "srt"
        result.update(writesubtitles=options.subtitle.source is SubtitleSource.MANUAL,
                      writeautomaticsub=options.subtitle.source is SubtitleSource.AUTOMATIC,
                      subtitleslangs=[f"^{re.escape(options.subtitle.language)}$"],
                      subtitlesformat=f"{requested_ext}/{alternative}")
    if options.thumbnail:
        result["writethumbnail"] = True
    if options.rate_kib is not None:
        result["ratelimit"] = options.rate_kib * 1024
    return result


def check_source_assets(info: dict, options: dict) -> None:
    """Run at yt-dlp's video boundary, before it constructs sidecar paths."""
    if options.get("writesubtitles") or options.get("writeautomaticsub"):
        accepted = info.get("requested_subtitles") or {}
        if len(accepted) != 1:
            raise AdvancedMediaError(ErrorCode.SUBTITLE_UNAVAILABLE, "İstenen dil ve kaynaktan SRT veya VTT altyazısı bulunamadı.")
        language, track = next(iter(accepted.items()))
        if (not re.fullmatch(options["subtitleslangs"][0], language) or track.get("ext") not in _SUBTITLE_CODECS):
            raise AdvancedMediaError(ErrorCode.SUBTITLE_UNAVAILABLE, "İstenen dil ve kaynaktan SRT veya VTT altyazısı bulunamadı.")
        track.pop("filepath", None)
    if options.get("writethumbnail"):
        approved = []
        for thumbnail in info.get("thumbnails") or ():
            url = thumbnail.get("url") if isinstance(thumbnail, dict) else None
            if not isinstance(url, str) or urlsplit(url).scheme not in {"https", "http"}:
                continue
            extension = str(thumbnail.get("ext") or determine_ext(url, "jpg")).lower()
            if extension in _IMAGE_CODECS:
                # The extractor supplies content, never a filesystem path.
                thumbnail = {key: value for key, value in thumbnail.items() if key != "filepath"}
                approved.append({**thumbnail, "ext": extension})
        if not approved:
            raise AdvancedMediaError(ErrorCode.THUMBNAIL_UNAVAILABLE, "Kaydedilebilecek bir JPG, PNG veya WebP küçük resim bulunamadı.")
        info["thumbnails"] = approved


@dataclass(frozen=True, slots=True)
class AdvancedOutput:
    source: Path
    companions: tuple[tuple[str, Path], ...] = ()
    details: tuple[str, ...] = ()
    probe: ProbeResult | None = None


def _asset(artifacts, value, extensions, kind, byte_limit, code) -> tuple[Path, str]:
    if not isinstance(value, str) or not value:
        raise AdvancedMediaError(code, f"İstenen {kind} dosyası oluşturulamadı.")
    path = artifacts.record_created(Path(value))
    extension = path.suffix.lower().lstrip(".")
    if extension not in extensions or not 0 < path.stat().st_size <= byte_limit:
        raise AdvancedMediaError(code, f"İstenen {kind} dosyası geçersiz veya boyut sınırını aşıyor.")
    return path, extension


class AdvancedMediaProcessor:
    def __init__(self, compatibility, artifacts, capacity, token, on_progress):
        self.compatibility, self.artifacts, self.capacity = compatibility, artifacts, capacity
        self.token, self.on_progress = token, on_progress

    def _probe(self, path):
        return self.compatibility.probe_service.probe(path, token=self.token)

    def _render(self, arguments, suffix, inputs, duration=None) -> Path:
        if not self.compatibility.ffmpeg_path:
            raise RuntimeError("Gelişmiş medya işleme için FFmpeg bulunamadı.")
        self.capacity.before_processing({"duration": duration}, source_paths=inputs)
        output = self.artifacts.directory / f"advanced-{uuid4().hex}.{suffix}"
        parser = FFmpegProgress()

        def observe(chunk):
            for seconds in parser.feed(chunk):
                self.on_progress(seconds, duration)

        self.on_progress(None, duration)
        command = [self.compatibility.ffmpeg_path, "-nostdin", "-n", "-hide_banner", "-loglevel", "error",
                   "-progress", "pipe:1", "-stats_period", "0.5", *arguments, str(output)]
        result = run_owned(command, self.token, timeout=24 * 60 * 60, on_stdout=observe)
        if result.returncode:
            raise InvalidOutputError(f"FFmpeg gelişmiş medya işlemi başarısız: {(result.stderr or '').strip()}")
        return self.artifacts.record_created(output)

    def _subtitle(self, request, info):
        track = request.options.subtitle
        selection = (info.get("requested_subtitles") or {}).get(track.language) or {}
        path, extension = _asset(self.artifacts, selection.get("filepath"), _SUBTITLE_CODECS,
                                 "altyazı", 16 * 1024 * 1024, ErrorCode.SUBTITLE_UNAVAILABLE)
        self._verify_subtitle(path, extension)
        mode = request.options.subtitle_mode
        if mode is not SubtitleMode.EMBED and mode.value != extension:
            path = self._render(["-i", str(path), "-map", "0:s:0", "-c:s", mode.value if mode is SubtitleMode.SRT else "webvtt"],
                                mode.value, (path,))
            self._verify_subtitle(path, mode.value)
        return path

    def _verify_subtitle(self, path, extension):
        with path.open("rb") as stream:
            content = stream.read(16 * 1024 * 1024 + 1)
        if (len(content) > 16 * 1024 * 1024 or not re.search(rb"(?m)^\s*(?:\d+:)?\d{2}:\d{2}[.,]\d{3}\s+-->", content)
                or _SUBTITLE_CODECS[extension] not in {codec for codec, _ in self._probe(path).subtitle_tracks}):
            raise AdvancedMediaError(ErrorCode.SUBTITLE_UNAVAILABLE, "Altyazı biçimi FFprobe ile doğrulanamadı.")

    def prepare(self, source, probe, request, info, title) -> AdvancedOutput:
        options = request.options
        captions = self._subtitle(request, info) if options.subtitle else None
        embed = captions is not None and options.subtitle_mode is SubtitleMode.EMBED
        companions, details = [], []
        if options.thumbnail:
            candidates = [entry["filepath"] for entry in info.get("thumbnails") or ()
                          if isinstance(entry, dict) and entry.get("filepath")]
            if len(candidates) != 1:
                raise AdvancedMediaError(ErrorCode.THUMBNAIL_UNAVAILABLE, "İstenen küçük resim dosyası doğrulanamadı.")
            thumb, extension = _asset(self.artifacts, candidates[0], _IMAGE_CODECS, "küçük resim", 25 * 1024 * 1024,
                                      ErrorCode.THUMBNAIL_UNAVAILABLE)
            image = self._probe(thumb)
            if image.video_codec != _IMAGE_CODECS[extension] or not image.width or not image.height or not any(
                part.endswith("_pipe") or part == "image2" for part in image.containers
            ):
                raise AdvancedMediaError(ErrorCode.THUMBNAIL_UNAVAILABLE, "Küçük resim biçimi doğrulanamadı.")
            companions.append((f".{extension}", thumb))
            details.append("küçük resim kaydedildi")
        if captions is not None:
            track = options.subtitle
            origin = "otomatik" if track.source is SubtitleSource.AUTOMATIC else "manuel"
            details.append(f"{track.language} {origin} · {'gömülü' if embed else options.subtitle_mode.value.upper()}")
            if not embed:
                companions.append((f".{track.language}.{options.subtitle_mode.value}", captions))

        bitrate = options.bitrate_kbps
        if bitrate is None and not options.metadata and not embed:
            return AdvancedOutput(source, tuple(companions), tuple(details))
        extension = request.audio_format.value if bitrate is not None else source.suffix.lower().lstrip(".")
        if options.metadata and extension not in _METADATA_EXTENSIONS:
            raise AdvancedMediaError(ErrorCode.UNSUPPORTED_MEDIA_OPTIONS, "Bu çıktı kapsayıcısı başlık ve kanal meta verisini desteklemiyor.")
        if embed and extension not in {"mp4", "mkv"}:
            raise AdvancedMediaError(ErrorCode.UNSUPPORTED_MEDIA_OPTIONS, "Altyazı gömmek için MP4 veya Matroska gerekir.")
        command = ["-i", str(source)]
        if bitrate is not None:
            command += ["-map", "0:a:0", "-c:a", _AUDIO_CODECS[request.audio_format], "-b:a", f"{bitrate}k"]
        elif embed:
            iso = request.options.subtitle.language.split("-", 1)[0].lower()
            language = ISO639Utils.short2long(iso) or (iso if len(iso) == 3 else "und")
            subtitle_codec = "mov_text" if extension == "mp4" else "srt"
            index = len(probe.subtitle_tracks)
            command += ["-i", str(captions), "-map", "0", "-map", "1:s:0", "-c", "copy",
                        f"-c:s:{index}", subtitle_codec, f"-metadata:s:s:{index}", f"language={language}"]
        else:
            command += ["-map", "0", "-c", "copy"]
        clean_title = metadata_text(title)
        channel = metadata_text(info.get("channel") or info.get("uploader"))
        if options.metadata:
            command += ["-metadata", f"title={clean_title}", "-metadata", f"artist={channel}"]
        output = self._render(command, extension, (source, captions) if embed else (source,), probe.duration)
        verified = self._probe(output)
        if embed:
            expected_codec = "mov_text" if extension == "mp4" else "subrip"
            if len(verified.subtitle_tracks) != index + 1 or verified.subtitle_tracks[index] != (expected_codec, language):
                raise InvalidOutputError("Gömülen altyazı akışı doğrulanamadı.")
        if options.metadata:
            if verified.title_tag != clean_title or verified.artist_tag != channel:
                raise InvalidOutputError("Gömülen başlık veya kanal meta verisi doğrulanamadı.")
            details.append("meta veri doğrulandı")
        return AdvancedOutput(output, tuple(companions), tuple(details), verified)
