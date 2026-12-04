from __future__ import annotations

from time import monotonic

import requests

from youtube_downloader.core.operation import CancellationToken


_MAX_THUMBNAIL_BYTES = 8 * 1024 * 1024


def fetch_thumbnail(url: str | None, *, token: CancellationToken | None = None) -> bytes | None:
    cancellation = token or CancellationToken()
    cancellation.check()
    if not url:
        return None
    response = None
    try:
        deadline = monotonic() + 15
        response = requests.get(url, stream=True, timeout=(5, 10))
        cancellation.check()
        response.raise_for_status()
        content = bytearray()
        for chunk in response.iter_content(chunk_size=64 * 1024):
            cancellation.check()
            if monotonic() > deadline or len(content) + len(chunk) > _MAX_THUMBNAIL_BYTES:
                return None
            content.extend(chunk)
        cancellation.check()
        return bytes(content)
    except requests.RequestException:
        cancellation.check()
        return None
    finally:
        if response is not None:
            response.close()
