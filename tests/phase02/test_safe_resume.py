"""Actual embedded HttpFD transfers against a controlled local representation."""
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import subprocess
from threading import Event, Thread
from urllib.parse import urlsplit

import pytest
import yt_dlp

from youtube_downloader.core.errors import ErrorCode
from youtube_downloader.core.models import DownloadRequest, MediaType, VideoProfile
from youtube_downloader.core.operation import CancellationToken
from youtube_downloader.core.urls import MediaURL, URLIntent
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.services.downloader import YtDlpBackend


_ETAG = '"local-media-fixture-v1"'


@pytest.fixture
def local_transfer(tmp_path, monkeypatch):
    deps = DependencyService()
    ffmpeg = deps.ffmpeg_path()
    if not ffmpeg or not deps.ffprobe_path():
        pytest.skip("Native resume fixture needs installed FFmpeg and FFprobe")
    clip = tmp_path / "controlled.mp4"
    subprocess.run([
        ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
        "-i", "testsrc2=s=192x144:r=24:d=0.6", "-c:v", "libx264", "-preset", "ultrafast",
        "-crf", "15", str(clip),
    ], check=True, timeout=30)
    media = clip.read_bytes()
    assert 8192 < len(media) < 1024 * 1024
    state = {"ranges": [], "responses": [], "range_mode": "support", "format_id": "v1",
             "media_id": "local-test", "interrupt": False, "hold": False, "etag": _ETAG}
    range_ready, release_range = Event(), Event()

    class MediaHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            range_header = self.headers.get("Range")
            status, data, byte_range, etag = 200, media, None, state["etag"]
            if range_header:
                offset = int(range_header.removeprefix("bytes=").split("-")[0])
                state["ranges"].append((offset, self.headers.get("If-Range")))
                if state["hold"]:
                    range_ready.set()
                    release_range.wait(10)
                if state["range_mode"] == "reject":
                    status, data = 416, b""
                elif state["range_mode"] != "ignore":
                    status, data = 206, media[offset:]
                    start = offset + (state["range_mode"] == "wrong-offset")
                    etag = '"different-representation"' if state["range_mode"] == "wrong-etag" else etag
                    byte_range = f"bytes {start}-{len(media) - 1}/{len(media)}"
            self.send_response(status)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(data)))
            if etag:
                self.send_header("ETag", etag)
            if byte_range:
                self.send_header("Content-Range", byte_range)
            self.end_headers()
            if not range_header and state["interrupt"]:
                data = data[:4096]
                state["interrupt"] = False
            state["responses"].append((status, len(data)))
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass  # The fixture client can cancel or reject the representation.

    try:
        server = ThreadingHTTPServer(("127.0.0.1", 0), MediaHandler)
    except OSError as exc:
        pytest.skip(f"Loopback HTTP listener unavailable: {type(exc).__name__}")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    url = f"http://127.0.0.1:{server.server_port}/clip.mp4"

    def fixture_policy(value):
        assert value == url
        parts = urlsplit(value)
        assert (parts.scheme, parts.hostname, parts.port) == ("http", "127.0.0.1", server.server_port)
        return MediaURL(value, URLIntent.VIDEO)

    class LocalExtractor(yt_dlp.YoutubeDL):
        def __init__(self, opts):
            super().__init__({**opts, "retries": 0, "noresizebuffer": True, "buffersize": 1024})

        def extract_info(self, url, download=True, **kwargs):
            info = {
                "id": state["media_id"], "title": "Controlled MP4", "webpage_url": url,
                "formats": [{"url": url, "format_id": state["format_id"], "ext": "mp4", "protocol": "http",
                             "vcodec": "avc1", "acodec": "none", "height": 144, "width": 192}],
            }
            return self.process_ie_result(info, download=download)

    monkeypatch.setattr(yt_dlp, "YoutubeDL", LocalExtractor)
    with server:
        service = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        service.start()
        try:
            request = DownloadRequest(url, tmp_path / "downloads", MediaType.VIDEO,
                                      video_profile=VideoProfile.ORIGINAL, recovery_key="batch:0")
            yield YtDlpBackend(url_policy=fixture_policy), request, media, state, range_ready, release_range
        finally:
            release_range.set()
            server.shutdown()
            service.join(timeout=5)


def cancelled_prefix(backend, request, *, initial_bytes=0):
    token = CancellationToken()

    def interrupt(progress):
        value = getattr(progress, "downloaded_bytes", None)
        if value and value > initial_bytes:
            token.cancel()

    result = backend.download(request, interrupt, token=token)
    assert result.error_code == ErrorCode.CANCELLED.value, result.error_detail
    assert not result.success and result.output_path is None
    backend.reset_cancel()
    partials = sorted(request.output_dir.glob(".youtube-downloader-*/*.part"), key=lambda path: path.stat().st_size)
    assert partials
    return result, partials[-1]


def test_eng007_native_interrupted_transfer_resumes_verified_suffix(local_transfer):
    backend, request, media, state, _, _ = local_transfer
    state["interrupt"] = True
    first = backend.download(request)
    assert not first.success and first.output_path is None
    assert backend._checkpoints[request.recovery_key] is not None, first.error_detail
    partial, = request.output_dir.glob(".youtube-downloader-*/*.part")
    assert partial.read_bytes() == media[:4096]
    result = backend.download(request)
    assert result.success and result.output_validated, result.error_detail
    assert result.transfer_mode == "resumed", result.error_detail
    assert state["ranges"] == [(4096, _ETAG)]
    assert state["responses"] == [(200, 4096), (206, len(media) - 4096)]
    assert result.output_path.read_bytes() == media
    assert partial.read_bytes() == media[:4096]


@pytest.mark.parametrize("mode", ["ignore", "reject", "wrong-offset", "wrong-etag"])
def test_eng007_native_invalid_range_restarts_without_mutating_old_prefix(local_transfer, mode):
    backend, request, media, state, _, _ = local_transfer
    _, partial = cancelled_prefix(backend, request)
    assert backend._checkpoints[request.recovery_key] is not None
    prefix = partial.read_bytes()
    assert 0 < len(prefix) < len(media)
    sentinel = request.output_dir / "Controlled MP4 [local-test].mp4.part"
    sentinel.write_bytes(b"unowned partial")
    state["range_mode"] = mode
    result = backend.download(request)
    assert result.success and result.transfer_mode == "restarted", result.error_detail
    assert state["ranges"] == [(len(prefix), _ETAG)], result.error_detail
    assert result.output_path.read_bytes() == media and partial.read_bytes() == prefix
    assert sentinel.read_bytes() == b"unowned partial"
    assert list(request.output_dir.glob("*.mp4")) == [result.output_path]


@pytest.mark.parametrize("changed", ["media_id", "format_id", "request", "substitution", "hardlink"])
def test_eng007_checkpoint_mismatch_restarts_without_using_untrusted_part(local_transfer, changed):
    backend, request, media, state, _, _ = local_transfer
    _, partial = cancelled_prefix(backend, request)
    original = partial.read_bytes()
    if changed in {"media_id", "format_id"}:
        state[changed] += "-new"
    elif changed == "request":
        request = replace(request, video_profile=VideoProfile.BEST_QUALITY)
    elif changed == "substitution":
        partial.write_bytes(b"foreign bytes".ljust(len(original), b"!"))
    else:
        alias = request.output_dir / "external-alias.part"
        try:
            os.link(partial, alias)
        except OSError as exc:
            pytest.skip(f"Hard links unavailable: {type(exc).__name__}")
    before = partial.read_bytes()
    result = backend.download(request)
    assert result.success and result.transfer_mode == "restarted", result.error_detail
    assert not state["ranges"]
    assert partial.read_bytes() == before and result.output_path.read_bytes() == media


@pytest.mark.parametrize("etag", [None, 'W/"weak"'])
def test_eng007_no_strong_validator_never_reuses_a_prefix(local_transfer, etag):
    backend, request, media, state, _, _ = local_transfer
    state["etag"] = etag
    _, partial = cancelled_prefix(backend, request)
    prefix = partial.read_bytes()
    result = backend.download(request)
    assert result.success and result.transfer_mode == "restarted", result.error_detail
    assert not state["ranges"] and partial.read_bytes() == prefix
    assert result.output_path.read_bytes() == media


def test_eng007_cancel_during_resume_retains_new_checkpoint_without_publication(local_transfer):
    backend, request, media, state, _, _ = local_transfer
    _, first = cancelled_prefix(backend, request)
    offset = first.stat().st_size
    second, partial = cancelled_prefix(backend, request, initial_bytes=offset)
    next_offset = partial.stat().st_size
    assert second.transfer_mode == "resumed" and offset < next_offset < len(media)
    assert not list(request.output_dir.glob("*.mp4"))
    third = backend.download(request)
    assert third.success and third.transfer_mode == "resumed", third.error_detail
    assert state["ranges"] == [(offset, _ETAG), (next_offset, _ETAG)]
    assert third.output_path.read_bytes() == media and first.read_bytes() == media[:offset]


def test_eng007_concurrent_operation_cannot_borrow_same_checkpoint(local_transfer):
    backend, request, media, state, range_ready, release_range = local_transfer
    _, partial = cancelled_prefix(backend, request)
    state["hold"] = True
    results = []
    owner = Thread(target=lambda: results.append(backend.download(request)), daemon=True)
    owner.start()
    try:
        assert range_ready.wait(8)
        conflict = backend.download(request)
        assert not conflict.success and conflict.output_path is None
        assert "already active" in conflict.error_detail
    finally:
        release_range.set()
        owner.join(timeout=10)
    result, = results
    assert result.success and result.transfer_mode == "resumed", result.error_detail
    assert state["ranges"] == [(partial.stat().st_size, _ETAG)]
    assert result.output_path.read_bytes() == media
