from __future__ import annotations

from dataclasses import replace

from youtube_downloader.core.errors import ErrorCode, InvalidMediaURL, classify_error
from youtube_downloader.core.formats import quality_options_from_formats, sorted_quality_options
from youtube_downloader.core.media_options import discovered_subtitles
from youtube_downloader.core.models import AnalysisResult, CapabilityEvidence, EntryAvailability, MediaEntry, QualityIntent
from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.core.urls import MediaURL, URLIntent, normalize_youtube_url
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.services.engine_adapter import EmbeddedEngine, MetadataEngine, StandaloneEngine
from youtube_downloader.services.engine_config import EngineConfig, EngineRuntime, discover_runtime, shared_options


PLAYLIST_SAMPLE_BUDGET = 6


def _availability(info: dict) -> EntryAvailability:
    title = str(info.get("title") or "").strip().casefold()
    raw = info.get("availability")
    status = raw if isinstance(raw, str) else None
    if title == "[deleted video]" or status == "deleted":
        return EntryAvailability.DELETED
    if title == "[private video]" or status == "private":
        return EntryAvailability.PRIVATE
    if title == "[unavailable video]" or status in {"unavailable", "not_available"}:
        return EntryAvailability.UNAVAILABLE
    if status in {"needs_auth", "subscriber_only", "premium_only", "needs_premium"}:
        return EntryAvailability.RESTRICTED
    if status in {"public", "unlisted"}:
        return EntryAvailability.AVAILABLE
    return EntryAvailability.UNKNOWN


def _sampling_targets(entries: list[MediaEntry]) -> list[MediaEntry]:
    unique: dict[str, MediaEntry] = {}
    for entry in entries:
        if entry.can_attempt:
            unique.setdefault(entry.id or entry.url, entry)
    candidates = list(unique.values())
    if len(candidates) <= PLAYLIST_SAMPLE_BUDGET:
        return candidates
    return [candidates[index * (len(candidates) - 1) // (PLAYLIST_SAMPLE_BUDGET - 1)]
            for index in range(PLAYLIST_SAMPLE_BUDGET)]


class MediaAnalyzer:
    def __init__(self, dependencies: DependencyService | None = None, *, url_policy=normalize_youtube_url):
        self.dependencies = dependencies or DependencyService()
        self._url_policy = url_policy

    def analyze(self, url: str, *, config: EngineConfig | None = None,
                token: CancellationToken | None = None) -> AnalysisResult:
        token = token or CancellationToken()
        token.check()
        media = self._url_policy(url)
        config = config if config is not None else EngineConfig()
        runtime = discover_runtime(self.dependencies)
        if media.intent is URLIntent.VIDEO:
            return self._analyze_video(media, config, runtime, token)
        return self._analyze_playlist(media, config, runtime, token)

    def analyze_single(self, url: str, *, config: EngineConfig | None = None,
                       token: CancellationToken | None = None,
                       runtime: EngineRuntime | None = None) -> AnalysisResult:
        token = token or CancellationToken()
        token.check()
        media = self._url_policy(url)
        if media.intent is not URLIntent.VIDEO:
            raise InvalidMediaURL("A single video URL is required")
        return self._analyze_video(media, config if config is not None else EngineConfig(),
                                   runtime if runtime is not None else discover_runtime(self.dependencies), token)

    def _base_options(self, config: EngineConfig | None = None, runtime: EngineRuntime | None = None) -> dict:
        return shared_options(config if config is not None else EngineConfig(),
                              runtime if runtime is not None else discover_runtime(self.dependencies))

    def _extract(self, media: MediaURL, config: EngineConfig, runtime: EngineRuntime,
                 token: CancellationToken) -> dict:
        playlist = media.intent is URLIntent.PLAYLIST
        options = self._base_options(config, runtime)
        options.update({"skip_download": True, "noplaylist": not playlist, "ignoreerrors": playlist})
        if playlist:
            options["extract_flat"] = "in_playlist"
        token.check()
        try:
            executable = (getattr(self.dependencies, "standalone_path", lambda: None)()
                          if config.prefer_standalone else None)
            engine: MetadataEngine = StandaloneEngine(executable, config, runtime) if executable else EmbeddedEngine()
            info = engine.metadata(media.url, options, token)
        except Exception:
            token.check()
            raise
        token.check()
        if not isinstance(info, dict) or not info:
            raise RuntimeError("Video bilgisi alınamadı.")
        return info

    def _analyze_video(self, media: MediaURL, config: EngineConfig, runtime: EngineRuntime,
                       token: CancellationToken) -> AnalysisResult:
        info = self._extract(media, config, runtime, token)
        if info.get("entries") is not None:
            raise InvalidMediaURL("The engine returned a playlist for a single-video request")
        entry = self._entry_from_info(info, 1, media.video_id or "video", config,
                                      source_url=media.url, verified=True)
        if (entry.availability is EntryAvailability.UNKNOWN
                and entry.capability_status is CapabilityEvidence.VERIFIED):
            entry.availability = EntryAvailability.AVAILABLE
        token.check()
        return AnalysisResult(media.url, entry.title, False, [entry],
                              sorted_quality_options(entry.qualities), thumbnail=entry.thumbnail,
                              uploader=entry.uploader, duration=entry.duration, config=config)

    def _analyze_playlist(self, media: MediaURL, config: EngineConfig, runtime: EngineRuntime,
                          token: CancellationToken) -> AnalysisResult:
        info = self._extract(media, config, runtime, token)
        if info.get("entries") is None:
            raise InvalidMediaURL("The engine did not return an explicit playlist")
        entries = []
        warnings = []
        try:
            for position, value in enumerate(info["entries"], 1):
                token.check()
                entries.append(self._entry_from_info(value, position, media.playlist_id or "playlist", config))
        except OperationCancelled:
            raise
        except Exception:
            token.check()
            if not entries:
                raise
            warnings.append("Oynatma listesinin tamamı alınamadı. Gösterilen öğeler kısmi listedir.")

        thumbnail = info.get("thumbnail")
        uploader = info.get("uploader") or info.get("channel") or ""
        targets = _sampling_targets(entries)
        for entry in targets:
            token.check()
            try:
                detail = self.analyze_single(entry.url, config=config, token=token, runtime=runtime)
            except OperationCancelled:
                raise
            except Exception as exc:
                token.check()
                status = {
                    ErrorCode.PRIVATE: EntryAvailability.PRIVATE,
                    ErrorCode.VIDEO_UNAVAILABLE: EntryAvailability.UNAVAILABLE,
                    ErrorCode.GEO_RESTRICTED: EntryAvailability.RESTRICTED,
                    ErrorCode.AGE_RESTRICTED: EntryAvailability.RESTRICTED,
                    ErrorCode.LOGIN_REQUIRED: EntryAvailability.RESTRICTED,
                }.get(classify_error(exc).code)
                if status is not None:
                    entry.availability = status
                continue
            verified = detail.entries[0]
            if entry.id and verified.id and entry.id != verified.id:
                continue
            if verified.availability in {EntryAvailability.DELETED, EntryAvailability.UNAVAILABLE}:
                entry.availability = verified.availability
                continue
            if verified.availability is not EntryAvailability.UNKNOWN:
                entry.availability = verified.availability
            if verified.capability_status is CapabilityEvidence.VERIFIED:
                entry.availability = EntryAvailability.AVAILABLE
                entry.capability_status = verified.capability_status
                entry.qualities = verified.qualities
                entry.format_hints = verified.format_hints
            entry.subtitles = verified.subtitles
            thumbnail = thumbnail or verified.thumbnail
            uploader = uploader or verified.uploader

        token.check()
        known_missing = sum(entry.availability in {EntryAvailability.UNAVAILABLE, EntryAvailability.PRIVATE,
                                                   EntryAvailability.DELETED} for entry in entries)
        unknown = sum(entry.availability is EntryAvailability.UNKNOWN for entry in entries)
        verified_count = sum(entry.capability_status is CapabilityEvidence.VERIFIED for entry in entries)
        warnings.append(
            f"{len(entries)} öğe · {known_missing} erişilemeyen/özel · {unknown} erişimi bilinmeyen. "
            f"{verified_count} öğenin formatı doğrulandı ({len(targets)} ayrıntı isteği). "
            "Kalite seçenekleri gözlenen örneklerdir. Her öğenin formatı indirmede ayrı seçilir."
        )
        if not any(entry.can_attempt for entry in entries):
            warnings.append("İndirmeye uygun bağlantısı olan öğe bulunamadı.")
        return AnalysisResult(
            media.url, info.get("title") or "Oynatma listesi", True, entries,
            sorted_quality_options(replace(quality, sampled=True) for entry in entries if entry.can_attempt
                                   for quality in entry.qualities),
            thumbnail=thumbnail, uploader=uploader, warnings=warnings, config=config, sample_count=len(targets),
        )

    def _entry_from_info(self, info, position: int, collection_key: str, config: EngineConfig,
                         *, source_url: str | None = None, verified: bool = False) -> MediaEntry:
        info = info if isinstance(info, dict) else {}
        video_id = str(info.get("id") or "")
        raw_url = source_url or info.get("webpage_url") or info.get("url")
        if video_id and (not isinstance(raw_url, str) or "://" not in raw_url):
            raw_url = f"https://www.youtube.com/watch?v={video_id}"
        url = ""
        if isinstance(raw_url, str):
            try:
                parsed = self._url_policy(raw_url)
                if parsed.intent is URLIntent.VIDEO:
                    url = parsed.url
                    video_id = video_id or parsed.video_id or ""
            except InvalidMediaURL:
                pass
        formats = info.get("formats")
        candidates = formats if isinstance(formats, list) else [info]
        qualities = [quality for quality in quality_options_from_formats(formats if isinstance(formats, list) else [info])
                     if quality.intent is not QualityIntent.BEST]
        capability_status = CapabilityEvidence.UNKNOWN
        if qualities:
            capability_status = CapabilityEvidence.VERIFIED if verified else CapabilityEvidence.OBSERVED
        return MediaEntry(
            id=video_id, url=url, title=info.get("title") or "Video",
            uploader=info.get("uploader") or info.get("channel") or "", duration=info.get("duration"),
            thumbnail=info.get("thumbnail"), is_live=bool(info.get("is_live")), availability=_availability(info),
            position=position, item_key=f"{collection_key}:{position}", capability_status=capability_status,
            qualities=qualities, private_access_requested=config.browser_cookies is not None,
            subtitles=discovered_subtitles(info),
            format_hints=tuple({"protocol": "https", **{key: value for key, value in item.items()
                               if key in {"format_id", "format", "ext", "protocol", "vcodec", "acodec", "width", "height",
                                          "fps", "dynamic_range", "vbr", "tbr", "abr", "asr", "audio_channels",
                                          "filesize", "filesize_approx", "has_drm"}
                               and isinstance(value, (str, int, float, bool))}}
                               for item in candidates if isinstance(item, dict)) if verified else (),
        )
