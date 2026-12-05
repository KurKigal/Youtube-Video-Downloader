from contextlib import nullcontext
import json

import pytest
import requests

from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.services import app_updates


def release(tag, **fields):
    return json.dumps({"tag_name": tag, "draft": False, "prerelease": False, **fields}).encode()


class Session:
    trust_env = True

    def __init__(self, chunks, status=200):
        self.requests = []
        self.chunks = chunks
        self.status_code = status

    def get(self, url, **kwargs):
        assert not self.trust_env
        self.requests.append((url, kwargs))
        return nullcontext(self)

    def iter_content(self, _size):
        yield from self.chunks


@pytest.mark.parametrize("tag,expected", [("v3.10.0", "3.10.0"), ("v3.0.0", None), ("v2.99.1", None)])
def test_version_check_is_numeric_and_caches_stable_metadata(monkeypatch, tag, expected):
    session = Session([release(tag)])
    monkeypatch.setattr(requests, "Session", lambda: nullcontext(session))
    updates = app_updates.ApplicationUpdates()
    assert updates.check(CancellationToken()) == expected
    assert updates.check(CancellationToken()) == expected
    (url, kwargs), = session.requests
    assert url == "https://api.github.com/repos/KurKigal/Youtube-Video-Downloader/releases/latest"
    assert kwargs["timeout"] == (3, 5) and kwargs["stream"] and not kwargs["allow_redirects"]
    assert "Authorization" not in kwargs["headers"]


@pytest.mark.parametrize("status,body", [
    (301, b""), (503, b""), (200, release("v3.1.0", draft=True)),
    (200, release("v3.1.0", prerelease=True)), (200, release("nightly")), (200, release("v3.1.0-rc.1")),
    (200, b"x" * (app_updates._RESPONSE_LIMIT + 1)),
], ids=["redirect", "offline", "draft", "prerelease", "non-version", "suffix", "body-limit"])
def test_rejects_unavailable_unstable_and_invalid_responses(monkeypatch, status, body):
    session = Session([body], status)
    monkeypatch.setattr(requests, "Session", lambda: nullcontext(session))
    with pytest.raises(app_updates.UpdateCheckError):
        app_updates.ApplicationUpdates().check(CancellationToken())


def test_pre_cancelled_check_makes_no_request(monkeypatch):
    monkeypatch.setattr(requests, "Session", lambda: pytest.fail("unexpected network request"))
    token = CancellationToken()
    token.cancel()
    with pytest.raises(OperationCancelled):
        app_updates.ApplicationUpdates().check(token)
