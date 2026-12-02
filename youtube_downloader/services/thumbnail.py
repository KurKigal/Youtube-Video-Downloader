from __future__ import annotations

import requests

from youtube_downloader.core.operation import CancellationToken


def fetch_thumbnail(url: str | None, *, token: CancellationToken | None = None) -> bytes | None:
    cancellation = token or CancellationToken()
    cancellation.check()
    if not url:
        return None
    response = None
    try:
        response = requests.get(url, timeout=(5, 10))
        cancellation.check()
        response.raise_for_status()
        if len(response.content) > 8 * 1024 * 1024:
            return None
        cancellation.check()
        return response.content
    except requests.RequestException:
        cancellation.check()
        return None
    finally:
        if response is not None:
            response.close()
