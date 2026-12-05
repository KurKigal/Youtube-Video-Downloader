from __future__ import annotations

import json
import re
from time import monotonic

import requests

from youtube_downloader import __version__
from youtube_downloader.core.operation import CancellationToken


RELEASE_PAGE = "https://github.com/KurKigal/Youtube-Video-Downloader/releases/latest"
_RELEASE_API = "https://api.github.com/repos/KurKigal/Youtube-Video-Downloader/releases/latest"
_VERSION = re.compile(r"v?(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})")
_RESPONSE_LIMIT = 256 * 1024


class UpdateCheckError(RuntimeError):
    pass


class ApplicationUpdates:
    """Check the owner repository only on request and cache successful checks in memory."""

    def __init__(self):
        self._cached: tuple[float, str | None] | None = None

    def check(self, token: CancellationToken) -> str | None:
        token.check()
        if self._cached is not None and monotonic() < self._cached[0]:
            return self._cached[1]
        with requests.Session() as session:
            session.trust_env = False
            deadline = monotonic() + 12
            with session.get(_RELEASE_API, headers={"Accept": "application/vnd.github+json",
                             "User-Agent": "YouTubeDownloader"}, stream=True,
                             allow_redirects=False, timeout=(3, 5)) as response:
                token.check()
                if response.status_code != 200:
                    raise UpdateCheckError("Release metadata unavailable")
                body = bytearray()
                for chunk in response.iter_content(16 * 1024):
                    token.check()
                    if len(body) + len(chunk) > _RESPONSE_LIMIT or monotonic() > deadline:
                        raise UpdateCheckError("Release metadata exceeded its budget")
                    body.extend(chunk)
        token.check()
        metadata = json.loads(body)
        if not isinstance(metadata, dict) or metadata.get("draft") is not False or metadata.get("prerelease") is not False:
            raise UpdateCheckError("Expected stable release metadata")
        tag = metadata.get("tag_name")
        match = _VERSION.fullmatch(tag) if isinstance(tag, str) else None
        if match is None:
            raise UpdateCheckError("Unsupported application version")
        latest = tuple(int(part) for part in match.groups())
        installed = tuple(int(part) for part in __version__.split("."))
        available = tag.removeprefix("v") if latest > installed else None
        self._cached = (monotonic() + 900, available)
        return available
