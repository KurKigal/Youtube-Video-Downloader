from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import ExitStack
import subprocess
import tempfile
from time import monotonic

from youtube_downloader.core.operation import CancellationToken


_POLL_SECONDS = 0.1
_TERMINATE_SECONDS = 1.0
_KILL_SECONDS = 2.0
_MAX_CAPTURE_BYTES = 8 * 1024 * 1024


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        process.terminate()
        process.wait(timeout=_TERMINATE_SECONDS)
        return
    except (OSError, subprocess.TimeoutExpired):
        if process.poll() is not None:
            return
    process.kill()
    process.wait(timeout=_KILL_SECONDS)


def _read_capture(capture) -> str | None:
    if capture is None:
        return None
    capture.seek(0)
    payload = capture.read(_MAX_CAPTURE_BYTES + 1)
    if len(payload) > _MAX_CAPTURE_BYTES:
        raise ValueError("Subprocess output exceeded the diagnostic limit")
    return payload.decode("utf-8", errors="replace")


def run_owned(
    args: Sequence[str],
    token: CancellationToken | None = None,
    *,
    timeout: float,
    stdout: int = subprocess.PIPE,
    stderr: int = subprocess.PIPE,
    on_stdout: Callable[[bytes], None] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run and reap a direct child created by this application.

    Temporary captures avoid pipe waits if a child inherits an output handle.
    This runner has no ownership over helper processes launched inside yt-dlp.
    """
    token = token or CancellationToken()
    token.check()
    if on_stdout is not None and stdout != subprocess.PIPE:
        raise ValueError("A stdout progress reader requires captured stdout")
    with ExitStack() as stack:
        progress = None
        if on_stdout is not None:
            out = stack.enter_context(tempfile.NamedTemporaryFile(delete_on_close=False))
            # Open a separate handle so reads cannot change the child writer's offset.
            progress = stack.enter_context(open(out.name, "rb"))
        else:
            out = stack.enter_context(tempfile.TemporaryFile()) if stdout == subprocess.PIPE else None
        err = stack.enter_context(tempfile.TemporaryFile()) if stderr == subprocess.PIPE else None

        def emit_stdout() -> None:
            if progress is not None and on_stdout is not None:
                if chunk := progress.read(64 * 1024):
                    on_stdout(chunk)

        token.check()
        process = subprocess.Popen(
            args, stdin=subprocess.DEVNULL,
            stdout=out if out is not None else stdout,
            stderr=err if err is not None else stderr,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        deadline = monotonic() + timeout
        try:
            while True:
                token.check()
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(args, timeout)
                try:
                    code = process.wait(timeout=min(remaining, _POLL_SECONDS))
                    break
                except subprocess.TimeoutExpired:
                    emit_stdout()
            token.check()
            emit_stdout()
        except BaseException as exc:
            try:
                _stop(process)
            except (OSError, subprocess.TimeoutExpired) as stop_error:
                failure = RuntimeError(f"Could not reap the application-owned subprocess ({type(stop_error).__name__})")
                raise failure from exc
            raise
        return subprocess.CompletedProcess(args, code, None if progress is not None else _read_capture(out),
                                           _read_capture(err))
