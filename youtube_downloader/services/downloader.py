from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
import os
from pathlib import Path
import threading
from typing import Callable

from yt_dlp.utils import expand_path, sanitize_path

from youtube_downloader.core.errors import (
    InvalidMediaURL, InvalidOutputError, LocalDiagnostics, classify_error, redact_technical_detail,
)
from youtube_downloader.core.formats import build_format_selector, build_postprocessors, codec_family
from youtube_downloader.core.media_options import final_filename, validate_options
from youtube_downloader.core.models import (
    AudioAvailability, AudioFormat, DownloadProgress, DownloadRequest, DownloadResult, FormatDecision,
    MediaType, ProgressStage, QualityIntent, QualityOption, QualityReport, VideoProfile,
)
from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.core.progress import ProgressReporter
from youtube_downloader.core.urls import MediaURL, URLIntent, normalize_youtube_url
from .artifacts import AttemptArtifacts, PublicationProof
from .advanced_media import AdvancedMediaProcessor, engine_assets
from .capacity import CapacityGuard
from .compatibility import CompatibilityService, ConversionPlan
from .dependencies import DependencyService
from .engine_config import EngineConfig, EngineRuntime, discover_runtime, shared_options
from .engine_adapter import EmbeddedEngine, StandaloneEngine
from .media_probe import ProbeResult
from .recovery import PartialCheckpoint, ResumeRejected, TransferRecovery


# Retain the import name used by existing clients; cancellation has one shared type.
DownloadCancelled = OperationCancelled

_IN_PLACE_FIXUPS = frozenset({
    "fixupstretched", "fixupm4a", "fixupm3u8", "fixupduplicatemoov", "fixuptimestamp", "fixupduration",
})


class YtDlpBackend:
    def __init__(self, dependencies: DependencyService | None = None, *,
                 url_policy: Callable[[str], MediaURL] = normalize_youtube_url):
        self.dependencies = dependencies or DependencyService()
        self._url_policy = url_policy
        self._cancel = CancellationToken()
        self._lock = threading.Lock()
        self._running = False
        self._checkpoints: dict[str, PartialCheckpoint | None] = {}
        # Discovery belongs to the guarded execution boundary, not construction.
        self.compatibility = CompatibilityService(None, None)

    def cancel(self) -> None:
        with self._lock:
            token = self._cancel
        token.cancel()

    def reset_cancel(self) -> None:
        with self._lock:
            if self._running:
                raise RuntimeError("Cannot reset cancellation during active work")
            self._cancel = CancellationToken()

    @property
    def cancelled(self) -> bool:
        return self._cancel.cancelled

    def refresh_runtime_dependencies(self) -> EngineRuntime:
        runtime = discover_runtime(self.dependencies)
        self.compatibility = CompatibilityService(runtime.ffmpeg, runtime.ffprobe)
        return runtime

    def download(self, request: DownloadRequest,
                 on_progress: Callable[[DownloadProgress], None] | None = None,
                 *, token: CancellationToken | None = None,
                 before_publish: Callable[[PublicationProof], None] | None = None) -> DownloadResult:
        title = "Video"
        artifacts: AttemptArtifacts | None = None
        recovery: TransferRecovery | None = None
        acquired = False
        recovery_key = request.recovery_key
        previous: PartialCheckpoint | None = None
        retrying = False
        diagnostics = LocalDiagnostics()
        token = token or self._cancel
        try:
            with self._lock:
                if self._running:
                    raise RuntimeError("A download is already active")
                self._running, self._cancel, acquired = True, token, True
                if recovery_key is not None:
                    retrying = recovery_key in self._checkpoints
                    previous = self._checkpoints.pop(recovery_key, None)
            token.check()
            validate_options(request)
            media = self._url_policy(request.url)
            if media.intent is not URLIntent.VIDEO:
                raise InvalidMediaURL("Download requests require a single video")
            config = EngineConfig(request.browser_cookies, request.prefer_standalone)
            runtime = self.refresh_runtime_dependencies()
            token.check()
            final_records: list[tuple[Path, dict]] = []
            intermediates: set[Path] = set()
            active_fixup: tuple[str, dict, Path] | None = None
            selection: FormatDecision | None = None

            def emit(progress):
                token.check()
                if on_progress:
                    on_progress(progress)
                token.check()

            reporter = ProgressReporter(emit)

            def selected(decision: FormatDecision) -> None:
                nonlocal selection
                selection = decision
                reporter.set_streams(decision.format_ids)

            def remember_intermediate(value) -> Path | None:
                if value:
                    path = Path(value)
                    if path.exists():
                        path = artifacts.record_created(path)
                        intermediates.add(path)
                        return path
                return None

            def progress_hook(data):
                token.check()
                if recovery is not None and isinstance(data, dict):
                    recovery.observe(data)
                if isinstance(data, Mapping) and data.get("status") == "finished":
                    filename = data.get("filename")
                    if isinstance(filename, str):
                        remember_intermediate(filename)
                reporter.transfer(data)

            def postprocessor_hook(data):
                nonlocal active_fixup
                token.check()
                reporter.postprocessing(data)
                if not isinstance(data, Mapping):
                    return
                status = data.get("status")
                processor = str(data.get("postprocessor", "")).lower()
                metadata = data.get("info_dict")
                metadata = metadata if isinstance(metadata, dict) else {}
                filename = metadata.get("filepath")
                if status == "finished" and active_fixup is not None:
                    expected, start_info, path = active_fixup
                    active_fixup = None
                    if processor == expected and metadata is start_info and filename == str(path):
                        # FFmpeg replaces the checked private file atomically. Adopt its new
                        # identity before another processor receives the same input path.
                        artifacts.record_created(path, allow_replacement=True)
                if status != "started":
                    return
                active_fixup = None
                if any(kind in processor for kind in ("merger", "extractaudio", "convert", "fixup", "remux")):
                    path = remember_intermediate(filename) if isinstance(filename, str) else None
                    if path is not None and processor in _IN_PLACE_FIXUPS:
                        active_fixup = processor, metadata, path
                    capacity.before_processing(metadata, source_paths=intermediates)

            def record_final(info):
                token.check()
                value = info.get("filepath")
                if not value or final_records:
                    raise InvalidOutputError("Exactly one authoritative completed media artifact is required")
                path = artifacts.file(Path(value), after_move=True)
                final_records.append((path, dict(info)))

            for restart in (False, True):
                artifacts = AttemptArtifacts(request.output_dir)
                capacity = CapacityGuard(artifacts, request)
                final_records.clear()
                intermediates.clear()
                active_fixup = None
                selection = None
                recovery = TransferRecovery(artifacts, request, media.url, token, previous,
                                            restarting=retrying or restart) if recovery_key is not None else None
                reporter.stage(ProgressStage.PREPARING)
                opts = self._build_options(request, progress_hook, postprocessor_hook,
                                           output_dir=artifacts.directory, config=config,
                                           runtime=runtime, diagnostics=diagnostics, on_selected=selected)
                token.check()
                try:
                    executable = (getattr(self.dependencies, "standalone_path", lambda: None)()
                                  if config.prefer_standalone and not restart and previous is None else None)
                    if executable and request.options.requires_embedded:
                        diagnostics.warning("Gelişmiş seçenekler için gömülü motor aktarımdan önce seçildi.")
                    elif executable:
                        standalone = StandaloneEngine(executable, config, runtime)
                        metadata = standalone.metadata(media.url, {}, token)
                        chosen = next(opts["format"]({"formats": metadata.get("formats") or [metadata]}), None)
                        if chosen and standalone.accepts(request, metadata, chosen):
                            recovery = None
                            capacity.before_transfer(chosen)
                            described = {**chosen, **{key: metadata.get(key) for key in ("title", "uploader", "channel", "id")}}
                            info = standalone.transfer(media.url, opts, described, progress_hook, record_final, token)
                            break
                        diagnostics.warning("This format requires embedded processing. Using the embedded adapter before transfer.")
                    info = EmbeddedEngine().transfer(media.url, opts, record_final, capacity, recovery)
                    break
                except ResumeRejected as exc:
                    if restart:
                        raise
                    diagnostics.warning(f"Verified resume rejected. Restarting in fresh staging. {exc}")
                    if recovery is not None:
                        recovery.discard_unmodified_seed()
                    previous = None
                    token.check()
            if recovery is not None and recovery.restart_reason is not None:
                diagnostics.warning(f"Using fresh staging. {recovery.restart_reason}")
            token.check()
            if not info or len(final_records) != 1:
                raise InvalidOutputError("Exactly one authoritative completed media artifact is required")
            source, final_info = final_records[0]
            title = str(final_info.get("title") or info.get("title") or title)
            # Track only specifically reported private intermediates; never scan a shared folder.
            for item in final_info.get("requested_downloads") or []:
                if isinstance(item, dict):
                    remember_intermediate(item.get("filepath"))
            source = artifacts.file(source)
            require_audio = self._requires_audio(final_info) or bool(selection and (
                selection.audio_codec or (selection.source and selection.source.audio in {
                    AudioAvailability.EMBEDDED, AudioAvailability.SEPARATE,
                })
            ))
            output_name = source.name
            conversion: ConversionPlan | None = None
            reporter.stage(ProgressStage.VALIDATING, filename=str(source))
            if request.media_type is MediaType.VIDEO and request.video_profile is VideoProfile.COMPATIBLE_MP4:
                def before_conversion(plan, _probe):
                    nonlocal conversion
                    conversion = plan
                    reporter.stage(ProgressStage.CONVERTING, filename=str(source))
                    capacity.before_conversion(source)

                prepared, probe, converted = self.compatibility.prepare_universal_mp4(
                    source, artifacts, token=token, before_processing=before_conversion,
                    on_progress=reporter.conversion,
                )
                output_name = source.with_suffix(".mp4").name
                if converted:
                    source = prepared
                    reporter.stage(ProgressStage.VALIDATING, filename=str(source))
            else:
                probe = self.compatibility.probe_service.probe(source, token=token)
            companions, advanced_summary = (), ()
            if request.options.requires_embedded:
                advanced = AdvancedMediaProcessor(self.compatibility, artifacts, capacity, token, reporter.conversion)
                prepared = advanced.prepare(source, probe, request, final_info, title)
                source, companions, advanced_summary = prepared.source, prepared.companions, prepared.details
                if prepared.probe is not None:
                    probe = prepared.probe
                    output_name = Path(output_name).with_suffix(source.suffix).name
                    reporter.stage(ProgressStage.VALIDATING, filename=str(source))
            output_name = final_filename(request, output_name, final_info, title)
            probe.validate_request(request, require_audio=require_audio)
            self._validate_extension(source, request)
            source = artifacts.file(source)
            quality_report = self._quality_report(request, selection, probe, source, conversion)
            # This is the cancellation/completion decision boundary. A later cancel
            # stops subsequent playlist items and cannot undo this validated commit.
            reporter.stage(ProgressStage.FINALIZING, filename=output_name)
            capacity.before_publication()
            measured = ()
            requested_audio = ()
            if request.options.bitrate_kbps is not None:
                measured = (f"ölçülen ses bit hızı ≈{probe.audio_bitrate / 1000:g} kb/sn"
                            if probe.audio_bitrate else "çıktı bit hızı bilinmiyor",)
                requested_audio = (f"istenen ses bit hızı {request.options.bitrate_kbps} kb/sn",)
            advanced_summary += measured

            def prepare_history(proof: PublicationProof) -> None:
                if request.media_type is MediaType.VIDEO:
                    actual = quality_report.actual.label if quality_report and quality_report.actual else f"{probe.height}p"
                else:
                    actual = f"{probe.audio_codec.upper()} · {probe.audio_sample_rate} Hz · {probe.audio_channels} kanal"
                actual = " · ".join((actual, *advanced_summary))
                before_publish(replace(proof, title=redact_technical_detail(title)[:250], actual_quality=actual))

            sidecar_paths = ()
            if companions:
                output, sidecar_paths = artifacts.publish_bundle(source, output_name, companions, token=token,
                                                                before_publish=prepare_history if before_publish else None)
            elif before_publish is None:
                with token.finalize():
                    output = artifacts.publish(source, name=output_name)
            else:
                output = artifacts.publish(source, name=output_name, before_publish=prepare_history, token=token)
            warnings = list(diagnostics.messages)
            try:
                artifacts.cleanup_success()
            except Exception as cleanup_error:
                warnings.append(f"Validated output was finalized; private recovery staging retained: {redact_technical_detail(cleanup_error)}")
            if on_progress:
                try:
                    on_progress(DownloadProgress("Tamamlandı", 100., filename=str(output), stage=ProgressStage.COMPLETED))
                except Exception as callback_error:
                    warnings.append(f"Final progress notification failed: {redact_technical_detail(callback_error)}")
            return DownloadResult(True, title, output_path=output, output_validated=True,
                                  error_detail="\n".join(warnings) or None,
                                  quality_report=quality_report,
                                  transfer_mode=recovery.mode if recovery else ("restarted" if retrying else "fresh"),
                                  sidecar_paths=sidecar_paths, advanced_summary=requested_audio + advanced_summary)
        except Exception as exc:
            # Preserve actual failures (including commit errors) even if cancellation
            # arrives later; only OperationCancelled means a cancelled task.
            classified = classify_error(exc)
            detail = classified.technical_message
            if acquired and recovery_key is not None:
                self._checkpoints[recovery_key] = recovery.checkpoint() if recovery is not None else previous
                if len(self._checkpoints) > 128:
                    self._checkpoints.pop(next(iter(self._checkpoints)))
            if artifacts is not None:
                detail += f"\nPrivate partial artifacts retained for recovery: {artifacts.directory}"
            if diagnostics.messages:
                detail += "\n" + "\n".join(diagnostics.messages)
            if acquired and on_progress:
                stage = ProgressStage.CANCELLED if isinstance(exc, OperationCancelled) else ProgressStage.FAILED
                try:
                    on_progress(DownloadProgress(classified.user_message, stage=stage))
                except Exception as callback_error:
                    detail += f"\nTerminal progress notification failed: {redact_technical_detail(callback_error)}"
            return DownloadResult(False, title, error_code=classified.code.value,
                                  error_message=classified.user_message,
                                  error_detail=redact_technical_detail(detail),
                                  transfer_mode=recovery.mode if recovery else None)
        finally:
            if acquired:
                with self._lock:
                    self._running = False

    @staticmethod
    def _requires_audio(info: dict) -> bool:
        selected = info.get("requested_formats") or [info]
        return any(isinstance(item, dict) and item.get("acodec") not in {None, "none", "unknown"}
                   for item in selected)

    @staticmethod
    def _quality_report(request: DownloadRequest, selection: FormatDecision | None,
                        probe: ProbeResult, output: Path, conversion: ConversionPlan | None) -> QualityReport | None:
        if selection is None:
            return None
        output_video, output_audio = codec_family(probe.video_codec), codec_family(probe.audio_codec)
        actual = None
        if output_video:
            actual = QualityOption(
                height=probe.height, fps=probe.fps, hdr=probe.dynamic_range,
                codec=output_video, container=output.suffix.lstrip(".").lower(),
                audio=AudioAvailability.EMBEDDED if output_audio else AudioAvailability.UNAVAILABLE,
            )
            if (selection.requested.intent is QualityIntent.EXACT and request.allow_quality_fallback
                    and not selection.fallback_reason and probe.exact_quality_mismatch(selection.requested)):
                selection = replace(selection, fallback_reason=
                                    "Doğrulanan çıktı, kesin kalite seçiminin ölçülen özelliklerinden farklı.")
        processing = "merged" if selection.merged else "preserved"
        if request.options.bitrate_kbps is not None:
            processing = "transcoded"
        elif conversion is not None:
            processing = "remuxed" if conversion.remux_only else "transcoded"
        elif request.media_type is MediaType.AUDIO and request.audio_format is not AudioFormat.BEST:
            if ((actual and selection.video_codec and selection.video_codec != output_video)
                    or (selection.audio_codec and selection.audio_codec != output_audio)):
                processing = "transcoded"
            elif selection.video_codec:
                processing = "remuxed"
            elif not selection.audio_codec:
                processing = "audio_extracted"
        return QualityReport(selection, actual, output_audio, processing)

    @staticmethod
    def _validate_extension(path: Path, request: DownloadRequest) -> None:
        if request.media_type is MediaType.VIDEO:
            if request.video_profile is VideoProfile.COMPATIBLE_MP4 and path.suffix.lower() != ".mp4":
                raise InvalidOutputError("Compatible video must be finalized as MP4")
        elif request.audio_format.value != "best" and path.suffix.lower() != f".{request.audio_format.value}":
            raise InvalidOutputError("Final output extension does not match the audio request")

    def _build_options(self, request: DownloadRequest, progress_hook, postprocessor_hook,
                       *, output_dir: Path | None = None, config: EngineConfig | None = None,
                       runtime: EngineRuntime | None = None, diagnostics: LocalDiagnostics | None = None,
                       on_selected: Callable[[FormatDecision], None] | None = None) -> dict:
        output_dir = output_dir or request.output_dir
        # Directories are data, never part of the name template. yt-dlp also
        # expands environment variables in its paths option. Refuse destinations
        # it would interpret differently before handing it control of any writes.
        output_directory = str(output_dir)
        if Path(sanitize_path(expand_path(output_directory), force=os.name == "nt")) != output_dir:
            raise InvalidOutputError("Downloader cannot represent the selected output path literally")
        opts = shared_options(config or EngineConfig(request.browser_cookies),
                              runtime or discover_runtime(self.dependencies), diagnostics=diagnostics)
        opts.update({
            "format": build_format_selector(request, on_selected=on_selected),
            "outtmpl": {"default": "%(title).160B [%(id)s].%(ext)s"},
            "paths": {"home": output_directory, "temp": output_directory},
            "progress_hooks": [progress_hook], "postprocessor_hooks": [postprocessor_hook],
            "noplaylist": True,
            "overwrites": False, "continuedl": True, "file_access_retries": 3,
            "concurrent_fragment_downloads": 4, "windowsfilenames": os.name == "nt",
        })
        opts.update(engine_assets(request))
        if request.options.rate_kib is not None:
            opts["concurrent_fragment_downloads"] = 1
        postprocessors = build_postprocessors(request)
        if postprocessors:
            opts["postprocessors"] = postprocessors
        return opts
