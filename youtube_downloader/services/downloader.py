from __future__ import annotations

import os
from pathlib import Path
import threading
from typing import Callable

import yt_dlp
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.utils import expand_path, sanitize_path

from youtube_downloader.core.errors import InvalidOutputError, LocalDiagnostics, classify_error, redact_technical_detail
from youtube_downloader.core.formats import build_format_selector, build_postprocessors
from youtube_downloader.core.humanize import format_eta, format_speed
from youtube_downloader.core.models import DownloadProgress, DownloadRequest, DownloadResult, MediaType, VideoProfile
from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from .artifacts import AttemptArtifacts
from .compatibility import CompatibilityService
from .dependencies import DependencyService


# Retain the import name used by existing clients; cancellation has one shared type.
DownloadCancelled = OperationCancelled


class _FinalArtifactPP(PostProcessor):
    def __init__(self, record):
        super().__init__()
        self.record = record

    def run(self, info):
        self.record(info)
        return [], info


class YtDlpBackend:
    def __init__(self, dependencies: DependencyService | None = None):
        self.dependencies = dependencies or DependencyService()
        self._cancel = CancellationToken()
        self._lock = threading.Lock()
        self._running = False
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

    def refresh_runtime_dependencies(self) -> None:
        self.compatibility = CompatibilityService(self.dependencies.ffmpeg_path(), self.dependencies.ffprobe_path())

    def download(self, request: DownloadRequest,
                 on_progress: Callable[[DownloadProgress], None] | None = None,
                 *, token: CancellationToken | None = None) -> DownloadResult:
        title = "Video"
        artifacts: AttemptArtifacts | None = None
        acquired = False
        diagnostics = LocalDiagnostics()
        token = token or self._cancel
        try:
            with self._lock:
                if self._running:
                    raise RuntimeError("A download is already active")
                self._running, self._cancel, acquired = True, token, True
            token.check()
            self.refresh_runtime_dependencies()
            token.check()
            artifacts = AttemptArtifacts(request.output_dir)
            final_records: list[tuple[Path, dict]] = []

            def emit(progress):
                token.check()
                if on_progress:
                    on_progress(progress)
                token.check()

            def remember_intermediate(value):
                if value:
                    path = Path(value)
                    if path.exists():
                        artifacts.record_created(path)

            def progress_hook(data):
                token.check()
                filename = data.get("filename") or ""
                status = data.get("status") or ""
                if status == "downloading":
                    total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
                    downloaded = data.get("downloaded_bytes") or 0
                    percent = downloaded / total * 100.0 if total else 0.0
                    emit(DownloadProgress("İndiriliyor", max(0., min(percent, 100.)),
                                          format_speed(data.get("speed")), format_eta(data.get("eta")), filename))
                elif status == "finished":
                    remember_intermediate(filename)
                    emit(DownloadProgress("Birleştiriliyor / dönüştürülüyor", 100., filename=filename))

            def postprocessor_hook(data):
                token.check()
                info = data.get("info_dict") or {}
                if data.get("status") == "started":
                    emit(DownloadProgress("Son işlem uygulanıyor", 100., filename=str(info.get("filepath") or "")))

            def record_final(info):
                token.check()
                value = info.get("filepath")
                if not value or final_records:
                    raise InvalidOutputError("Exactly one authoritative completed media artifact is required")
                path = artifacts.file(Path(value), after_move=True)
                final_records.append((path, dict(info)))

            opts = self._build_options(request, progress_hook, postprocessor_hook, output_dir=artifacts.directory)
            opts["logger"] = diagnostics
            token.check()
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.add_post_processor(_FinalArtifactPP(record_final), when="after_move")
                info = ydl.extract_info(request.url, download=True)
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
            require_audio = self._requires_audio(final_info)
            output_name = source.name
            if request.media_type is MediaType.VIDEO and request.video_profile is VideoProfile.COMPATIBLE_MP4:
                emit(DownloadProgress("Codec uyumluluğu doğrulanıyor", 100., filename=str(source)))
                prepared, probe, converted = self.compatibility.prepare_universal_mp4(source, artifacts, token=token)
                output_name = source.with_suffix(".mp4").name
                if converted:
                    source = prepared
            else:
                probe = self.compatibility.probe_service.probe(source, token=token)
            probe.validate_request(request, require_audio=require_audio)
            self._validate_extension(source, request)
            source = artifacts.file(source)
            # This is the cancellation/completion decision boundary. A later cancel
            # stops subsequent playlist items and cannot undo this validated commit.
            with token.finalize():
                output = artifacts.publish(source, name=output_name)
            warnings = list(diagnostics.messages)
            try:
                artifacts.cleanup_success()
            except Exception as cleanup_error:
                warnings.append(f"Validated output was finalized; private recovery staging retained: {redact_technical_detail(cleanup_error)}")
            if on_progress:
                try:
                    on_progress(DownloadProgress("Tamamlandı", 100., filename=str(output)))
                except Exception as callback_error:
                    warnings.append(f"Final progress notification failed: {redact_technical_detail(callback_error)}")
            return DownloadResult(True, title, output_path=output, output_validated=True,
                                  error_detail="\n".join(warnings) or None)
        except Exception as exc:
            # Preserve actual failures (including commit errors) even if cancellation
            # arrives later; only OperationCancelled means a cancelled task.
            classified = classify_error(exc)
            detail = classified.technical_message
            if artifacts is not None:
                detail += f"\nPrivate partial artifacts retained for recovery: {artifacts.directory}"
            if diagnostics.messages:
                detail += "\n" + "\n".join(diagnostics.messages)
            return DownloadResult(False, title, error_code=classified.code.value,
                                  error_message=classified.user_message,
                                  error_detail=redact_technical_detail(detail))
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
    def _validate_extension(path: Path, request: DownloadRequest) -> None:
        if request.media_type is MediaType.VIDEO:
            if request.video_profile is VideoProfile.COMPATIBLE_MP4 and path.suffix.lower() != ".mp4":
                raise InvalidOutputError("Compatible video must be finalized as MP4")
        elif request.audio_format.value != "best" and path.suffix.lower() != f".{request.audio_format.value}":
            raise InvalidOutputError("Final output extension does not match the audio request")

    def _build_options(self, request: DownloadRequest, progress_hook, postprocessor_hook,
                       *, output_dir: Path | None = None) -> dict:
        output_dir = output_dir or request.output_dir
        # Directories are data, never part of the name template. yt-dlp also
        # expands environment variables in its paths option. Refuse destinations
        # it would interpret differently before handing it control of any writes.
        output_directory = str(output_dir)
        if Path(sanitize_path(expand_path(output_directory), force=os.name == "nt")) != output_dir:
            raise InvalidOutputError("Downloader cannot represent the selected output path literally")
        opts = {
            "format": build_format_selector(request),
            "outtmpl": {"default": "%(title).160B [%(id)s].%(ext)s"},
            "paths": {"home": output_directory, "temp": output_directory},
            "progress_hooks": [progress_hook], "postprocessor_hooks": [postprocessor_hook],
            "noplaylist": True, "quiet": True, "no_warnings": False,
            "overwrites": False, "continuedl": True, "retries": 5, "fragment_retries": 10,
            "extractor_retries": 3, "file_access_retries": 3, "socket_timeout": 20,
            "concurrent_fragment_downloads": 4, "windowsfilenames": os.name == "nt",
        }
        deno = self.dependencies.deno_path()
        if deno:
            opts["js_runtimes"] = {"deno": {"path": deno}}
        ffmpeg = self.dependencies.ffmpeg_path()
        if ffmpeg:
            opts["ffmpeg_location"] = str(Path(ffmpeg).parent)
        if request.browser_cookies:
            opts["cookiesfrombrowser"] = (request.browser_cookies, None, None, None)
        postprocessors = build_postprocessors(request)
        if postprocessors:
            opts["postprocessors"] = postprocessors
        if request.media_type is MediaType.VIDEO and request.video_profile is VideoProfile.COMPATIBLE_MP4:
            opts["merge_output_format"] = "mp4"
        return opts
