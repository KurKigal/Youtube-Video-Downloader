from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import re
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

from .errors import InvalidMediaURL


class URLIntent(str, Enum):
    VIDEO = "video"
    PLAYLIST = "playlist"


@dataclass(frozen=True, slots=True)
class MediaURL:
    url: str = field(repr=False)
    intent: URLIntent
    video_id: str | None = None
    playlist_id: str | None = None


_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_PLAYLIST_ID = re.compile(r"[A-Za-z0-9_-]{2,128}")
_LIVE_HANDLE = re.compile(r"/@[\w.\-]{1,100}/live", re.IGNORECASE)
_YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
_QUERY_FIELDS = {"v", "list", "index", "t", "start", "end"}


def normalize_youtube_url(value: str) -> MediaURL:
    """Accept public YouTube URL forms and preserve the user's item/list intent."""
    if not isinstance(value, str):
        raise InvalidMediaURL("A URL string is required")
    value = value.strip()
    if (not value or len(value) > 4096 or "\\" in value
            or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value)
            or re.search(r"%(?![0-9A-Fa-f]{2})", value)):
        raise InvalidMediaURL("Malformed YouTube URL")

    try:
        parts = urlsplit(value)
        host, port = parts.hostname, parts.port
        query = parse_qsl(parts.query, keep_blank_values=True, max_num_fields=64, errors="strict")
        path = unquote(parts.path, errors="strict").rstrip("/")
    except (ValueError, UnicodeError):
        raise InvalidMediaURL("Malformed YouTube URL") from None

    default_ports = {"http": 80, "https": 443}
    if parts.scheme not in default_ports or host not in _YOUTUBE_HOSTS | {"youtu.be"}:
        raise InvalidMediaURL("Only public YouTube HTTP(S) URLs are supported")
    if (parts.username is not None or parts.password is not None or parts.netloc.endswith(":")
            or (port is not None and port != default_ports[parts.scheme])):
        raise InvalidMediaURL("URL credentials and nonstandard ports are unsupported")

    relevant = [(key, item) for key, item in query if key in _QUERY_FIELDS]
    identities: dict[str, str] = {}
    for key, item in relevant:
        if key in {"v", "list"}:
            if key in identities:
                raise InvalidMediaURL("URL contains ambiguous video or playlist identifiers")
            identities[key] = item
    video_id, playlist_id = identities.get("v"), identities.get("list")
    if playlist_id is not None and not _PLAYLIST_ID.fullmatch(playlist_id):
        raise InvalidMediaURL("Invalid playlist identifier")

    intent = URLIntent.VIDEO
    if host == "youtu.be":
        short_id = path.removeprefix("/")
        if not _VIDEO_ID.fullmatch(short_id) or video_id not in {None, short_id}:
            raise InvalidMediaURL("Invalid shortened YouTube video identifier")
        video_id, path = short_id, "/watch"
        if "v" not in identities:
            relevant.insert(0, ("v", video_id))
    elif path == "/playlist":
        if not playlist_id or video_id is not None:
            raise InvalidMediaURL("An explicit playlist URL requires one playlist identifier")
        intent = URLIntent.PLAYLIST
    elif path == "/watch":
        if not video_id or not _VIDEO_ID.fullmatch(video_id):
            raise InvalidMediaURL("Invalid watch video identifier")
    elif match := re.fullmatch(r"/(?:shorts|live)/([A-Za-z0-9_-]{11})", path):
        if video_id not in {None, match[1]}:
            raise InvalidMediaURL("URL contains conflicting video identifiers")
        video_id = match[1]
    elif not _LIVE_HANDLE.fullmatch(path) or video_id is not None:
        raise InvalidMediaURL("Unsupported YouTube URL path")

    fragment = parts.fragment if re.fullmatch(r"t=[A-Za-z0-9]+", parts.fragment) else ""
    normalized = urlunsplit(("https", "www.youtube.com", quote(path, safe="/@"), urlencode(relevant), fragment))
    return MediaURL(normalized, intent, video_id, playlist_id)
