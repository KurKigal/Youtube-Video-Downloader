"""Session-only checkpoints for a single supported HTTP transfer."""
from __future__ import annotations

from dataclasses import dataclass, field, fields
import hashlib
import os
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit

from yt_dlp.networking import Request
from yt_dlp.networking.exceptions import HTTPError

from youtube_downloader.core.models import DownloadRequest
from youtube_downloader.core.operation import CancellationToken
from .artifacts import ArtifactError, AttemptArtifacts


# Snapshotting a larger prefix could delay cancellation and duplicating it would
# consume substantial space. Large or unsupported checkpoints start fresh.
_MAX_PREFIX = 64 * 1024 * 1024
_BUFFER = 1024 * 1024
_STRONG_ETAG = re.compile(r'"[!#-~]{1,200}"')
_OPEN_RANGE = re.compile(r"bytes=([0-9]{1,20})-")
_CONTENT_RANGE = re.compile(r"bytes ([0-9]{1,20})-([0-9]{1,20})/([0-9]{1,20})")


class ResumeRejected(RuntimeError):
    """An owned prefix cannot safely participate in this transfer."""


@dataclass(frozen=True, slots=True)
class _FileStamp:
    device: int
    inode: int
    size: int
    mtime_ns: int
    ctime_ns: int | None

    @classmethod
    def read(cls, value: os.stat_result) -> _FileStamp:
        if not stat.S_ISREG(value.st_mode) or value.st_nlink != 1:
            raise ResumeRejected("Partial file is not an independently owned regular file")
        # Windows stat and fstat can return different ctime values for the same
        # file. Prefix content is independently checked against its saved digest.
        ctime_ns = None if os.name == "nt" else value.st_ctime_ns
        return cls(value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, ctime_ns)


@dataclass(frozen=True, slots=True)
class Representation:
    etag: str = field(repr=False)
    size: int


@dataclass(frozen=True, slots=True)
class PartialCheckpoint:
    artifacts: AttemptArtifacts = field(repr=False)
    path: Path = field(repr=False)
    request_digest: str = field(repr=False)
    selection_digest: str = field(repr=False)
    representation: Representation = field(repr=False)
    stamp: _FileStamp = field(repr=False)
    digest: str = field(repr=False)


def _digest(value: object) -> str:
    return hashlib.sha256(repr(value).encode("utf-8")).hexdigest()


def _length(headers) -> int | None:
    value = headers.get("Content-Length")
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,20}", value):
        return int(value)
    return None


def _plain_response(response) -> bool:
    headers = response.headers
    return (headers.get("Content-Encoding", "identity").lower() == "identity"
            and not headers.get("Transfer-Encoding")
            and not headers.get("Content-Type", "").lower().startswith("multipart/"))


class TransferRecovery:
    """Verify a privately staged prefix before yt-dlp can open it for append."""

    def __init__(self, artifacts: AttemptArtifacts, request: DownloadRequest, normalized_url: str,
                 token: CancellationToken, previous: PartialCheckpoint | None, *,
                 restarting: bool = False):
        self.artifacts = artifacts
        self.request = request
        self.token = token
        self.previous = previous
        self.request_digest = _digest((normalized_url, artifacts.output_dir, tuple(
            getattr(request, item.name) for item in fields(request)
            if item.name not in {"url", "output_dir", "recovery_key"}
        )))
        original = urlsplit(normalized_url)
        # Public input validation supplies HTTPS. Only the injected loopback test
        # policy can keep an HTTP localhost source and enable its native fixture.
        self.loopback_port = (original.port if original.scheme == "http"
                              and original.hostname == "127.0.0.1" else None)
        self.mode = "restarted" if restarting or previous is not None else "fresh"
        self.restart_reason: str | None = None
        self.reused_bytes = 0
        self.part: Path | None = None
        self._selection: str | None = None
        self._resource: str | None = None
        self._representation: Representation | None = None
        self._seed_stamp: _FileStamp | None = None
        self._range_armed = False
        self._observed_partial = False

    def prepare(self, info: dict, filename: str) -> None:
        self.token.check()
        if self.part is not None:
            raise ResumeRejected("An item returned more than one transfer for recovery")
        if (self.request.browser_cookies is not None or info.get("requested_formats")
                or info.get("protocol") not in {"https", "http"} or info.get("is_live")
                or info.get("live_status") in {"is_live", "is_upcoming", "post_live"}
                or info.get("section_start") is not None or info.get("section_end") is not None
                or info.get("request_data") is not None or info.get("fragments")
                or (info.get("downloader_options") or {}).get("http_chunk_size")):
            return
        resource = info.get("url")
        identity = (info.get("id"), info.get("format_id"), info.get("ext"))
        if not isinstance(resource, str) or not all(isinstance(value, str) and value for value in identity):
            return
        parsed = urlsplit(resource)
        if (parsed.username is not None or parsed.password is not None or not parsed.hostname
                or (parsed.scheme != "https" and not (parsed.scheme == "http"
                    and self.loopback_port is not None and parsed.port == self.loopback_port
                    and parsed.hostname == "127.0.0.1"))):
            return
        headers = info.get("http_headers") or {}
        if any(key.lower() in {"range", "if-range", "authorization", "cookie"} for key in headers):
            return
        path = Path(filename)
        if not path.is_absolute() or path.parent != self.artifacts.directory:
            return
        self.artifacts.check_directory()
        self.part = path.with_name(f"{path.name}.part")
        self._resource = _digest(Request(resource).url)
        self._selection = _digest((identity, self._resource, tuple(sorted(
            (key.lower(), str(value)) for key, value in headers.items()
        ))))
        previous = self.previous
        if previous is None:
            return
        if previous.request_digest != self.request_digest or previous.selection_digest != self._selection:
            self.restart_reason = "The request or resolved transfer format has changed"
            return
        self._clone_verified_prefix(previous, self.part)
        self.reused_bytes = previous.stamp.size
        self._representation = previous.representation
        self._range_armed = True

    def _clone_verified_prefix(self, previous: PartialCheckpoint, destination: Path) -> None:
        try:
            previous.artifacts.record_created(previous.path)
            current = _FileStamp.read(previous.path.stat(follow_symlinks=False))
            if current != previous.stamp or not 0 < current.size < previous.representation.size:
                raise ResumeRejected("The previous partial file changed before retry")
            if current.size > _MAX_PREFIX:
                raise ResumeRejected("The previous partial file is too large to clone")
            digest = hashlib.sha256()
            with previous.path.open("rb") as original:
                if _FileStamp.read(os.fstat(original.fileno())) != current:
                    raise ResumeRejected("The previous partial file changed before reading")
                self.artifacts.check_directory()
                with destination.open("xb") as clone:
                    remaining = current.size
                    while remaining:
                        self.token.check()
                        data = original.read(min(remaining, _BUFFER))
                        if not data:
                            raise ResumeRejected("The previous partial file became shorter")
                        remaining -= len(data)
                        digest.update(data)
                        clone.write(data)
                self.artifacts.record_created(destination)
                self._seed_stamp = _FileStamp.read(destination.stat(follow_symlinks=False))
                if (_FileStamp.read(os.fstat(original.fileno())) != current
                        or digest.hexdigest() != previous.digest):
                    raise ResumeRejected("The previous partial file changed during verification")
        except (ArtifactError, FileNotFoundError, FileExistsError) as exc:
            raise ResumeRejected("The previous partial cannot be copied within this attempt") from exc

    def open_url(self, send, request):
        if self.part is None:
            return send(request)
        is_selected = (isinstance(request, Request) and request.method == "GET"
                       and _digest(request.url) == self._resource)
        if not is_selected:
            if self._range_armed:
                raise ResumeRejected("The retry requested a different transfer resource")
            return send(request)

        assert isinstance(request, Request)
        range_header = request.headers.get("Range")
        if not range_header and not self._range_armed:
            response = send(request)
            etag = response.headers.get("ETag", "")
            length = _length(response.headers)
            self._representation = (Representation(etag, length) if response.status == 200 and length
                                    and _STRONG_ETAG.fullmatch(etag) and _plain_response(response)
                                    and _digest(response.url) == self._resource else None)
            return response

        requested = _OPEN_RANGE.fullmatch(range_header or "")
        known = self._representation
        if not requested or not known or request.headers.get("If-Range"):
            raise ResumeRejected("The transfer cannot prove the expected byte range and validator")
        self.token.check()
        start = int(requested[1])
        try:
            self.artifacts.record_created(self.part)
            local = _FileStamp.read(self.part.stat(follow_symlinks=False))
        except (ArtifactError, OSError) as exc:
            raise ResumeRejected("The attempt no longer owns the expected partial file") from exc
        if (not 0 < start == local.size < known.size
                or (self._range_armed and local != self._seed_stamp)):
            raise ResumeRejected("The requested byte range does not equal the owned prefix length")
        request = request.copy()
        request.headers["If-Range"] = known.etag
        try:
            response = send(request)
        except HTTPError as exc:
            if exc.status == 416:
                exc.close()
                raise ResumeRejected("The server declined the verified byte range") from exc
            raise
        bounds = _CONTENT_RANGE.fullmatch(response.headers.get("Content-Range", ""))
        if (response.status != 206 or not bounds or tuple(map(int, bounds.groups())) != (start, known.size - 1, known.size)
                or response.headers.get("ETag") != known.etag or not _plain_response(response)
                or _length(response.headers) != known.size - start or _digest(response.url) != self._resource):
            response.close()
            raise ResumeRejected("The server did not return the validated suffix; restart in new staging")
        try:
            self.token.check()
            self.artifacts.record_created(self.part)
            if _FileStamp.read(self.part.stat(follow_symlinks=False)) != local:
                raise ResumeRejected("The owned prefix changed while waiting for the range response")
        except BaseException:
            response.close()
            raise
        if self._range_armed:
            self.mode = "resumed"
            self._range_armed = False
        return response

    def discard_unmodified_seed(self) -> None:
        """Discard only our rejected, unmodified copy. The original stays intact."""
        if self.part is None or self._seed_stamp is None or self._observed_partial:
            return
        try:
            self.artifacts.record_created(self.part)
            if _FileStamp.read(self.part.stat(follow_symlinks=False)) == self._seed_stamp:
                self.part.unlink()
                self.artifacts.directory.rmdir()
        except (ArtifactError, ResumeRejected, OSError):
            return  # Keep private staging if exact ownership or cleanup cannot be verified.

    def observe(self, data: dict) -> None:
        if self.part is not None and data.get("status") == "downloading" and data.get("tmpfilename"):
            if Path(data["tmpfilename"]) == self.part:
                self.artifacts.record_created(self.part)
                self._observed_partial = True

    def checkpoint(self) -> PartialCheckpoint | None:
        if not self._observed_partial or self.part is None or self._representation is None or self._selection is None:
            return None
        try:
            self.artifacts.record_created(self.part)
            stamp = _FileStamp.read(self.part.stat(follow_symlinks=False))
            if not 0 < stamp.size < self._representation.size or stamp.size > _MAX_PREFIX:
                return None
            with self.part.open("rb") as source:
                if _FileStamp.read(os.fstat(source.fileno())) != stamp:
                    return None
                digest = hashlib.file_digest(source, "sha256").hexdigest()
                if _FileStamp.read(os.fstat(source.fileno())) != stamp:
                    return None
        except (ArtifactError, ResumeRejected, OSError):
            return None
        return PartialCheckpoint(self.artifacts, self.part, self.request_digest, self._selection,
                                 self._representation, stamp, digest)
