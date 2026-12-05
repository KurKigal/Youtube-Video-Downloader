from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep

import pytest
from yt_dlp import YoutubeDL

from youtube_downloader.core.errors import InvalidOutputError
from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.services.engine_adapter import StandaloneEngine, _TransferRecords
from youtube_downloader.services.engine_config import EngineConfig, EngineRuntime
from youtube_downloader.services.processes import run_owned


def test_cancel_reaps_engine_descendant_and_leaves_unrelated_process(tmp_path):
    ready = tmp_path / "child-is-running"
    late = tmp_path / "child-survived"
    child = ("from pathlib import Path; import sys,time; "
             "Path(sys.argv[1]).touch(); time.sleep(1.5); Path(sys.argv[2]).touch()")
    parent = ("import subprocess,sys,time; "
              "subprocess.Popen([sys.executable, '-c', *sys.argv[1:]]); time.sleep(30)")
    token = CancellationToken()
    unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
    try:
        with ThreadPoolExecutor() as workers:
            future = workers.submit(run_owned, [sys.executable, "-c", parent, child, str(ready), str(late)],
                                    token, timeout=8, tree=True)
            deadline = monotonic() + 4
            while not ready.exists() and not future.done() and monotonic() < deadline:
                sleep(0.02)
            assert ready.exists()
            token.cancel()
            with pytest.raises(OperationCancelled):
                future.result(timeout=4)
        sleep(1.6)
        assert not late.exists()
        assert unrelated.poll() is None
    finally:
        unrelated.terminate()
        unrelated.wait(timeout=5)


def test_engine_capture_limit_applies_to_both_streams():
    with pytest.raises(ValueError, match="capture limit"):
        run_owned([sys.executable, "-c", "import sys; sys.stderr.write('x' * 200000)"],
                  timeout=5, tree=True, capture_limit=2048)


def test_structured_records_require_one_json_output_and_bound_records():
    events = []
    records = _TransferRecords(events.append)
    records.feed(b'TRANSFER {"status":"downloading",')
    records.feed(b'"downloaded_bytes":16}\nFINAL "clip.mp4"\n')
    assert records.output == "clip.mp4" and events == [{"status": "downloading", "downloaded_bytes": 16}]
    with pytest.raises(InvalidOutputError):
        records.feed(b'FINAL "second.mp4"\n')
    with pytest.raises(InvalidOutputError):
        _TransferRecords(events.append).feed(b"x" * 65537)
    with pytest.raises(InvalidOutputError, match="Malformed"):
        _TransferRecords(events.append).feed(b'TRANSFER {"status":\n')


def test_analysis_flags_keep_secrets_disabled_and_arguments_literal(monkeypatch):
    calls = []

    def run(args, token, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, '{"title":"fixture"}', "")

    monkeypatch.setattr("youtube_downloader.services.engine_adapter.run_owned", run)
    runtime = EngineRuntime(deno=str(Path("fixtures") / "with spaces" / "deno.exe"))
    url = "https://www.youtube.com/watch?v=abcdefghijk&list=PL12345678"
    for config in (EngineConfig(), EngineConfig("firefox")):
        engine = StandaloneEngine("fixture.exe", config, runtime)
        assert engine.metadata(url, {}, CancellationToken())["title"] == "fixture"
    assert "--cookies-from-browser" not in calls[0]
    assert calls[1][calls[1].index("--cookies-from-browser") + 1] == "firefox"
    for args in calls:
        assert args[-2:] == ["--", url]
        assert "--no-plugin-dirs" in args and "--no-remote-components" in args


def test_standalone_transfer_selects_numeric_format_ids_as_text(monkeypatch):
    selected = {"format_id": "18", "protocol": "https", "height": 360, "fps": 25}

    def run(args, _token, *, on_stdout, **_kwargs):
        selector = args[args.index("--format") + 1]
        with YoutubeDL({"quiet": True}) as ydl:
            select = ydl.build_format_selector(selector)
            assert list(select({"formats": [selected]})) == [selected]
        on_stdout(b'FINAL "clip.mp4"\n')
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("youtube_downloader.services.engine_adapter.run_owned", run)
    engine = StandaloneEngine("fixture.exe", EngineConfig(), EngineRuntime())
    options = {"paths": {"home": ".", "temp": "."}, "outtmpl": {"default": "%(id)s.%(ext)s"}}
    final = []
    engine.transfer("https://www.youtube.com/watch?v=abcdefghijk", options, selected,
                    lambda _: None, final.append, CancellationToken())
    assert final == [{**selected, "filepath": "clip.mp4"}]
