from __future__ import annotations

from functools import partial
import json
import math
import re
from typing import Protocol

import yt_dlp
from yt_dlp.postprocessor.common import PostProcessor

from youtube_downloader.core.errors import InvalidOutputError, redact_technical_detail
from youtube_downloader.core.models import AudioFormat, DownloadRequest, MediaType
from youtube_downloader.core.operation import CancellationToken
from .advanced_media import check_source_assets
from .engine_config import EngineConfig, EngineRuntime
from .processes import run_owned


class MetadataEngine(Protocol):
    def metadata(self, url: str, options: dict, token: CancellationToken) -> dict: ...


class _CallbackPP(PostProcessor):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def run(self, info):
        self.callback(info)
        return [], info


class EmbeddedEngine:
    def metadata(self, url, options, token):
        token.check()
        with yt_dlp.YoutubeDL(options) as ydl:
            return ydl.extract_info(url, download=False)

    def transfer(self, url, options, record_final, capacity, recovery):
        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.add_post_processor(_CallbackPP(record_final), when="after_move")

            if any(options.get(key) for key in ("writesubtitles", "writeautomaticsub", "writethumbnail")):
                def before_sidecars(info):
                    capacity.before_publication()
                    check_source_assets(info, options)

                ydl.add_post_processor(_CallbackPP(before_sidecars), when="video")

            def before_download(info):
                if recovery is not None:
                    recovery.prepare(info, ydl.prepare_filename(info, "temp"))
                capacity.before_transfer(info, reusable_bytes=recovery.reused_bytes if recovery else 0)

            ydl.add_post_processor(_CallbackPP(before_download), when="before_dl")
            if recovery is None:
                return ydl.extract_info(url, download=True)
            original = ydl.urlopen
            ydl.urlopen = partial(recovery.open_url, original)
            try:
                return ydl.extract_info(url, download=True)
            finally:
                ydl.urlopen = original


class _TransferRecords:
    def __init__(self, progress):
        self.progress = progress
        self.pending = bytearray()
        self.output: str | None = None

    def feed(self, chunk: bytes) -> None:
        self.pending.extend(chunk)
        lines = self.pending.split(b"\n")
        self.pending = lines.pop()
        if len(self.pending) > 64 * 1024:
            raise InvalidOutputError("Oversized standalone engine record")
        for line in lines:
            if len(line) > 64 * 1024:
                raise InvalidOutputError("Oversized standalone engine record")
            if line.startswith(b"TRANSFER "):
                value = _decode(line[9:])
                if not isinstance(value, dict):
                    raise InvalidOutputError("Invalid standalone transfer record")
                self.progress(value)
            elif line.startswith(b"FINAL "):
                path = _decode(line[6:])
                if self.output is not None or not isinstance(path, str) or not path:
                    raise InvalidOutputError("Expected exactly one standalone output path")
                self.output = path
            elif line.strip():
                raise InvalidOutputError("Unexpected standalone engine output")


def _decode(record):
    try:
        return json.loads(record)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise InvalidOutputError("Malformed standalone engine JSON record") from exc


class StandaloneEngine:
    def __init__(self, executable: str, config: EngineConfig, runtime: EngineRuntime):
        self.command = (executable,)
        self.config = config
        self.runtime = runtime

    def _arguments(self, *, playlist: bool) -> list[str]:
        args = [*self.command, "--ignore-config", "--no-plugin-dirs", "--no-remote-components",
                "--no-js-runtimes", "--no-cache-dir", "--no-colors", "--encoding", "utf-8",
                "--socket-timeout", "20", "--extractor-retries", "3", "--retries", "5",
                "--yes-playlist" if playlist else "--no-playlist"]
        if self.runtime.ffmpeg:
            args += ["--ffmpeg-location", self.runtime.ffmpeg]
        if self.runtime.deno:
            args += ["--js-runtimes", f"deno:{self.runtime.deno}"]
        if self.config.browser_cookies:
            args += ["--cookies-from-browser", self.config.browser_cookies]
        return args

    @staticmethod
    def _check(result) -> None:
        if result.returncode:
            raise RuntimeError(redact_technical_detail(result.stderr or "Standalone yt-dlp failed"))

    def metadata(self, url: str, options: dict, token: CancellationToken) -> dict:
        flat = bool(options.get("extract_flat"))
        args = self._arguments(playlist=flat)
        if flat:
            args += ["--flat-playlist", "--ignore-errors"]
        result = run_owned([*args, "--dump-single-json", "--skip-download", "--", url],
                           token, timeout=180, tree=True)
        self._check(result)
        value = _decode(result.stdout or "null")
        if not isinstance(value, dict) or not value:
            raise InvalidOutputError("Standalone engine did not return metadata")
        return value

    @staticmethod
    def accepts(request: DownloadRequest, info: dict, selected: dict) -> bool:
        return bool(not info.get("entries") and not info.get("is_live")
                    and info.get("live_status") not in {"is_live", "is_upcoming", "post_live"}
                    and not selected.get("requested_formats") and not selected.get("fragments")
                    and selected.get("protocol") in {"http", "https"}
                    and selected.get("ext") in {"mp4", "webm", "m4a", "mp3", "opus", "ogg", "wav", "flac"}
                    and not str(selected.get("container", "")).endswith("_dash")
                    and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", str(selected.get("format_id", "")))
                    and (request.media_type is MediaType.VIDEO or request.audio_format is AudioFormat.BEST))

    def transfer(self, url: str, options: dict, selected: dict, progress, record_final,
                 token: CancellationToken) -> dict:
        records = _TransferRecords(progress)
        # yt-dlp parses an unquoted numeric value as a number, even for format_id.
        selector = f'all[format_id="{selected["format_id"]}"][protocol={selected["protocol"]}]'
        for field in ("height", "fps"):
            value = selected.get(field)
            if type(value) in {int, float} and math.isfinite(value) and 0 < value < 100000:
                selector += f"[{field}={value}]"
        args = [*self._arguments(playlist=False), "--quiet", "--progress", "--newline",
                "--progress-delta", "0.2", "--no-continue", "--no-overwrites", "--fixup", "never",
                "--downloader", "native", "--paths", f"home:{options['paths']['home']}",
                "--paths", f"temp:{options['paths']['temp']}", "--output", options["outtmpl"]["default"],
                "--format", selector,
                "--progress-template", "download:TRANSFER %(progress.{status,downloaded_bytes,total_bytes,total_bytes_estimate,speed,eta})j",
                "--print", "after_move:FINAL %(filepath)j"]
        exact_size = selected.get("filesize")
        if type(exact_size) is int and exact_size > 0:
            args += ["--max-filesize", str(exact_size)]
        if options.get("ratelimit") is not None:
            args += ["--limit-rate", str(options["ratelimit"])]
        if options.get("windowsfilenames"):
            args.append("--windows-filenames")
        result = run_owned([*args, "--", url], token, timeout=24 * 60 * 60, tree=True,
                           on_stdout=records.feed)
        self._check(result)
        if records.output is None or records.pending.strip():
            raise InvalidOutputError("Standalone engine did not report a complete final path")
        final = {**selected, "filepath": records.output}
        record_final(final)
        return final
